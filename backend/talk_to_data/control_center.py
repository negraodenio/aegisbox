"""Read-only Control Center v1.0 telemetry, status aggregation, and security/audit contracts.

Strictly preserves existing authentication, runtime state, Docker volumes, and RAG vectors.
No Docker socket access, no arbitrary command execution, and no secret disclosure.
"""
import asyncio
from contextlib import suppress
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import time

import httpx

from .aegisbox.ai_security import get_ai_security_catalog
from .aegisbox.compliance import build_compliance_snapshot
from .aegisbox.correlation import run_correlation
from .aegisbox.scanners import SCANNER_CATALOG_META, load_target_registry
from .aegisbox.sovereignty import collect_sovereignty_snapshot
from .catalog import public_document
from .editions import (
    allowed_chat_prefixes,
    build_edition_catalog,
    get_edition_policy,
    normalize_edition,
)
from .knowledge.domains import DOMAIN_PROFILES, ENTITY_TYPES, RELATIONSHIP_TYPES, VALIDATION_STATUSES
from .knowledge.doc_intel import DISCLAIMER_DOC_INTEL, FINDING_CATEGORIES, HUMAN_DECISIONS
from .knowledge.embedding_manager import EMBEDDING_MODELS, resolve_model_spec
from .knowledge.repository import public_kg_row, tenant_scope_hash
from .knowledge.resource_manager import HARDWARE_PROFILES
from .tenancy import redact_internal_tenant_ids

try:
    import psycopg
except ImportError:  # pragma: no cover
    psycopg = None

CONTROL_CENTER_VERSION = "2.1.3"

_EVENT_LABELS = {
    "uploaded": "Documento carregado",
    "queued": "Documento em fila de indexação",
    "processing": "Indexação em curso",
    "ready": "Documento indexado",
    "error": "Falha na indexação",
    "deleting": "Eliminação iniciada",
    "deleted": "Documento eliminado",
}


_ROI_MINUTES = {
    "validation": 35,
    "draft": 45,
    "comparison": 25,
    "ai_query": 12,
    "document": 5,
}


def _compute_productivity_roi(events: list[dict], *, documents_total: int) -> dict:
    validations = 0
    drafts_generated = 0
    comparisons = 0
    ai_queries = 0
    for evt in events:
        action = str(evt.get("event") or "").lower()
        if action in ("document_intelligence_analyzed", "document_validated", "document_intel_analyzed"):
            validations += 1
        elif action == "document_draft_generated":
            drafts_generated += 1
        elif action in ("document_compared", "document_intelligence_compared"):
            comparisons += 1
        elif action in ("rag_question_asked", "graphrag_executed", "impact_analyzed"):
            ai_queries += 1

    total_minutes = (
        validations * _ROI_MINUTES["validation"]
        + drafts_generated * _ROI_MINUTES["draft"]
        + comparisons * _ROI_MINUTES["comparison"]
        + ai_queries * _ROI_MINUTES["ai_query"]
        + documents_total * _ROI_MINUTES["document"]
    )
    return {
        "hours_saved": round(total_minutes / 60.0, 1),
        "total_minutes_saved": total_minutes,
        "total_actions": validations + drafts_generated + comparisons + ai_queries,
        "validations": validations,
        "drafts_generated": drafts_generated,
        "comparisons": comparisons,
        "ai_queries": ai_queries,
        "documents_indexed": documents_total,
        "methodology_note": (
            "Estimativa conservadora baseada nos eventos auditados: 35 min/validação, "
            "45 min/minuta .DOCX, 25 min/comparação, 12 min/pesquisa IA e 5 min/documento indexado."
        ),
    }


def _is_embedding_model(name: str, configured_embedding: str) -> bool:
    lower = name.lower()
    target = configured_embedding.lower()
    if lower == target or lower.split(":")[0] == target.split(":")[0]:
        return True
    return "embed" in lower or lower.startswith("bge-")


def _is_mistral_model(name: str) -> bool:
    lower = name.lower()
    return "mistral" in lower or "mixtral" in lower or "ministral" in lower


def _classify_model_origin(name: str) -> dict:
    lower = name.lower()
    if _is_mistral_model(lower):
        return {
            "region": "UE · França",
            "provider": "Mistral AI",
            "license": "Apache 2.0",
            "eu_sovereign": True,
            "commercial_approved": True,
        }
    if "amalia" in lower:
        return {
            "region": "UE · Portugal",
            "provider": "Consórcio AMALIA (pt-PT)",
            "license": "Apache 2.0",
            "eu_sovereign": True,
            "commercial_approved": True,
        }
    if "teuken" in lower:
        is_nc = "0.6" in lower or "cc-by-nc" in lower or "-nc" in lower
        return {
            "region": "UE · Alemanha",
            "provider": "OpenGPT-X (Fraunhofer)",
            "license": "CC-BY-NC-4.0 (Não Comercial)" if is_nc else "Apache 2.0 (Commercial v0.4)",
            "eu_sovereign": True,
            "commercial_approved": not is_nc,
        }
    if any(tag in lower for tag in ("qwen", "deepseek", "yi-")) or lower.startswith("yi:"):
        return {
            "region": "Não-UE (Legado/Teste)",
            "provider": "Terceiros",
            "license": "Fora da vitrine UE",
            "eu_sovereign": False,
            "commercial_approved": False,
        }
    if "embed" in lower or "minilm" in lower or lower.startswith("bge-"):
        return {
            "region": "Local (Embeddings)",
            "provider": "Ollama Local",
            "license": "Open Weights",
            "eu_sovereign": False,
            "commercial_approved": True,
        }
    return {
        "region": "Local",
        "provider": "Ollama Local",
        "license": "Personalizado",
        "eu_sovereign": False,
        "commercial_approved": True,
    }


async def _default_tcp_probe(host: str, port: int, timeout: float = 2.0) -> None:
    reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout)
    writer.close()
    with suppress(Exception):
        await writer.wait_closed()
    del reader


class ControlCenterService:
    """Collects bounded, sanitized status for all Control Center v1.0 sections."""

    def __init__(self, settings, client, catalog, *, started_at: float | None = None, tcp_probe=None, repo=None, get_chat_model=None, knowledge_repo=None, adaptive_engine=None, resource_manager=None, embedding_manager=None):
        self.settings = settings
        self.client = client
        self.catalog = catalog
        self.started_at = time.time() if started_at is None else started_at
        self.tcp_probe = tcp_probe or _default_tcp_probe
        self.repo = repo
        self.knowledge_repo = knowledge_repo
        self.adaptive_engine = adaptive_engine
        self.resource_manager = resource_manager
        self.embedding_manager = embedding_manager
        self.get_chat_model = get_chat_model or (lambda: self.settings.chat_model)

    async def _http_probe(self, service_id: str, label: str, role: str, url: str, *, mode: str = "http"):
        started = time.perf_counter()
        try:
            response = await self.client.get(url, timeout=3.5)
            elapsed = round((time.perf_counter() - started) * 1000)
            if response.status_code < 200 or response.status_code >= 300:
                return {
                    "id": service_id,
                    "name": label,
                    "role": role,
                    "status": "error",
                    "latency_ms": elapsed,
                    "probe_type": "http_health",
                    "detail": f"HTTP {response.status_code}",
                    "payload": None,
                }
            payload = None
            if mode in ("json", "rag", "ollama_tags", "ollama_ps"):
                try:
                    payload = response.json()
                except ValueError:
                    return {
                        "id": service_id,
                        "name": label,
                        "role": role,
                        "status": "error",
                        "latency_ms": elapsed,
                        "probe_type": "http_health",
                        "detail": "Resposta JSON inválida",
                        "payload": None,
                    }
            if mode == "rag":
                rag_state = payload.get("status") if isinstance(payload, dict) else None
                if rag_state != "UP":
                    return {
                        "id": service_id,
                        "name": label,
                        "role": role,
                        "status": "degraded",
                        "latency_ms": elapsed,
                        "probe_type": "http_health",
                        "detail": f"Estado RAG: {rag_state or 'desconhecido'}",
                        "payload": payload,
                    }
            return {
                "id": service_id,
                "name": label,
                "role": role,
                "status": "healthy",
                "latency_ms": elapsed,
                "probe_type": "http_health",
                "detail": "Operacional",
                "payload": payload,
            }
        except (httpx.HTTPError, ValueError):
            return {
                "id": service_id,
                "name": label,
                "role": role,
                "status": "unavailable",
                "latency_ms": None,
                "probe_type": "http_health",
                "detail": "Serviço inacessível",
                "payload": None,
            }

    async def _tcp_probe(self, service_id: str, label: str, role: str, host: str, port: int):
        if not self.settings.tcp_probes_enabled:
            return {
                "id": service_id,
                "name": label,
                "role": role,
                "status": "unavailable",
                "latency_ms": None,
                "probe_type": "tcp_disabled",
                "detail": "Verificação TCP desativada por configuração",
            }
        started = time.perf_counter()
        try:
            await self.tcp_probe(host, port, 2.0)
            elapsed = round((time.perf_counter() - started) * 1000)
            return {
                "id": service_id,
                "name": label,
                "role": role,
                "status": "healthy",
                "latency_ms": elapsed,
                "probe_type": "tcp_connectivity",
                "detail": f"Porto {port} acessível (conectividade read-only)",
            }
        except Exception:
            return {
                "id": service_id,
                "name": label,
                "role": role,
                "status": "unavailable",
                "latency_ms": None,
                "probe_type": "tcp_connectivity",
                "detail": f"Porto {port} inacessível",
            }

    def _safe_host_resources(self):
        probe_path = self.catalog.originals if self.catalog.originals.exists() else self.catalog.originals.parent
        disk_total = None
        disk_used = None
        disk_free = None
        try:
            usage = shutil.disk_usage(probe_path)
            disk_total = usage.total
            disk_used = usage.used
            disk_free = usage.free
        except OSError:
            pass

        load_avg_1m = None
        memory_total_bytes = None
        memory_available_bytes = None
        host_metrics_supported = False
        proc_load = Path("/proc/loadavg")
        proc_mem = Path("/proc/meminfo")
        try:
            if proc_load.is_file() and proc_mem.is_file():
                load_tokens = proc_load.read_text(encoding="utf-8").strip().split()
                if load_tokens:
                    load_avg_1m = float(load_tokens[0])
                mem_values: dict[str, int] = {}
                for line in proc_mem.read_text(encoding="utf-8").splitlines():
                    if ":" not in line:
                        continue
                    key, rest = line.split(":", 1)
                    if key in ("MemTotal", "MemAvailable"):
                        parts = rest.strip().split()
                        if parts:
                            mem_values[key] = int(parts[0]) * 1024
                memory_total_bytes = mem_values.get("MemTotal")
                memory_available_bytes = mem_values.get("MemAvailable")
                host_metrics_supported = load_avg_1m is not None or memory_total_bytes is not None
        except (OSError, ValueError):
            host_metrics_supported = False

        return {
            "cpu_count": os.cpu_count(),
            "load_avg_1m": load_avg_1m,
            "memory_total_bytes": memory_total_bytes,
            "memory_available_bytes": memory_available_bytes,
            "host_metrics_supported": host_metrics_supported,
            "disk_total_bytes": disk_total,
            "disk_used_bytes": disk_used,
            "disk_free_bytes": disk_free,
            "container_status_source": "http_and_tcp_probes_no_docker_socket",
        }

    def _safe_catalog_stats(self, tenant_id: str | None = None):
        try:
            cat_tid = tenant_id if getattr(self.catalog, "multi_tenant", False) else None
            return self.catalog.storage_stats(tenant_id=cat_tid)
        except Exception:
            return {"sqlite_ok": False, "sqlite_bytes": 0, "originals_count": 0, "originals_bytes": 0}

    def _local_service_entry(self, ready: bool, storage: dict):
        sqlite_ok = bool(storage.get("sqlite_ok"))
        status = "healthy" if (ready and sqlite_ok) else ("error" if not sqlite_ok else "starting")
        detail = "API pronta e catálogo SQLite acessível" if status == "healthy" else (
            "Catálogo SQLite indisponível" if not sqlite_ok else "Serviço em arranque"
        )
        return {
            "id": "talk_data",
            "name": "Talk to Data API",
            "role": "FastAPI RAG Gateway & Catalog",
            "status": status,
            "latency_ms": 0,
            "probe_type": "in_process",
            "detail": detail,
        }

    async def collect_infrastructure(self, *, ready: bool, tenant_id: str | None = None):
        tid = tenant_id or self.settings.namespace
        storage = self._safe_catalog_stats(tenant_id=tid)
        librechat_probe, rag_probe, ollama_probe, mongo_probe, pg_probe = await asyncio.gather(
            self._http_probe("api", "LibreChat API", "Frontend, Auth & Chat Runtime", self.settings.librechat_url + "/health"),
            self._http_probe("rag_api", "RAG API", "Vector Ingestion & Retrieval", self.settings.rag_url + "/health", mode="rag"),
            self._http_probe("ollama", "Ollama Runtime", "Local LLM Inference", self.settings.ollama_url + "/api/tags", mode="ollama_tags"),
            self._tcp_probe("mongodb", "MongoDB", "LibreChat Primary Database", self.settings.mongodb_host, self.settings.mongodb_port),
            self._tcp_probe("postgresql", "PostgreSQL + pgvector", "Vector Store", self.settings.postgres_host, self.settings.postgres_port),
        )
        services = [
            {k: v for k, v in librechat_probe.items() if k != "payload"},
            self._local_service_entry(ready, storage),
            {k: v for k, v in mongo_probe.items() if k != "payload"},
            {k: v for k, v in pg_probe.items() if k != "payload"},
            {k: v for k, v in ollama_probe.items() if k != "payload"},
            {k: v for k, v in rag_probe.items() if k != "payload"},
        ]
        healthy = sum(1 for s in services if s["status"] == "healthy")
        host_resources = self._safe_host_resources()
        return {
            "services": services,
            "healthy_count": healthy,
            "total_count": len(services),
            "resources": {
                "uptime_seconds": max(0, round(time.time() - self.started_at)),
                "catalog_sqlite_bytes": storage["sqlite_bytes"],
                "originals_bytes": storage["originals_bytes"],
                "docker_socket_exposed": False,
                **host_resources,
            },
            "_probes": {"ollama": ollama_probe, "rag": rag_probe, "postgresql": pg_probe},
        }

    async def collect_models(self, *, tags_probe=None):
        if tags_probe is None:
            tags_probe, ps_probe = await asyncio.gather(
                self._http_probe("ollama", "Ollama Runtime", "Local LLM Inference", self.settings.ollama_url + "/api/tags", mode="ollama_tags"),
                self._http_probe("ollama_ps", "Ollama Active", "Loaded Models", self.settings.ollama_url + "/api/ps", mode="ollama_ps"),
            )
        else:
            ps_probe = await self._http_probe("ollama_ps", "Ollama Active", "Loaded Models", self.settings.ollama_url + "/api/ps", mode="ollama_ps")

        active_map = {}
        ps_payload = ps_probe.get("payload") if isinstance(ps_probe, dict) else None
        if isinstance(ps_payload, dict):
            for entry in ps_payload.get("models") or []:
                if isinstance(entry, dict) and entry.get("name"):
                    active_map[str(entry["name"])] = {
                        "size_vram": entry.get("size_vram"),
                        "size": entry.get("size"),
                        "expires_at": entry.get("expires_at"),
                    }

        raw_models = []
        tags_payload = tags_probe.get("payload") if isinstance(tags_probe, dict) else None
        if isinstance(tags_payload, dict):
            raw_models = tags_payload.get("models") or []

        llm_models = []
        embedding_models = []
        mistral_detected = []

        configured_chat = self.get_chat_model()
        for item in raw_models:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            name = str(item["name"])
            details = item.get("details") if isinstance(item.get("details"), dict) else {}
            is_active = name in active_map
            is_embed = _is_embedding_model(name, self.settings.embedding_model)
            model_record = {
                "name": name,
                "role": "embedding" if is_embed else "chat",
                "size": item.get("size"),
                "modified_at": item.get("modified_at"),
                "digest": str(item.get("digest", ""))[:19] if item.get("digest") else None,
                "family": details.get("family"),
                "parameter_size": details.get("parameter_size"),
                "quantization_level": details.get("quantization_level"),
                "is_active": is_active,
                "is_configured_chat": name == configured_chat,
                "is_configured_embedding": name == self.settings.embedding_model,
                "vram_bytes": active_map[name]["size_vram"] if is_active else None,
                "expires_at": active_map[name]["expires_at"] if is_active else None,
                "sovereignty": _classify_model_origin(name),
            }
            if is_embed:
                embedding_models.append(model_record)
            else:
                llm_models.append(model_record)
            if _is_mistral_model(name):
                mistral_detected.append(name)

        edition = normalize_edition(getattr(self.settings, "edition", "pt"))
        allow_eurollm = bool(getattr(self.settings, "enable_eurollm", False))
        amalia_quant = str(getattr(self.settings, "amalia_quant", "Q5_K_M") or "Q5_K_M")
        ed_policy = get_edition_policy(edition)
        sovereign_catalog = build_edition_catalog(
            edition,
            llm_models,
            allow_eurollm=allow_eurollm,
            amalia_quant=amalia_quant,
        )

        if not active_map:
            igpu_offload_status = "idle"
        elif any(int(v.get("size_vram") or 0) > 0 for v in active_map.values()):
            igpu_offload_status = "gpu_offload"
        else:
            igpu_offload_status = "cpu_only"

        return {
            "edition": edition,
            "edition_policy": ed_policy,
            "allowed_chat_families": list(allowed_chat_prefixes(edition, allow_eurollm=allow_eurollm)),
            "enable_eurollm": allow_eurollm,
            "amalia_quant": amalia_quant,
            "igpu_offload_status": igpu_offload_status,
            "runtime_status": tags_probe["status"] if tags_probe else "unavailable",
            "active_probe_status": ps_probe["status"] if ps_probe else "unavailable",
            "configured_chat_model": configured_chat,
            "configured_embedding_model": self.settings.embedding_model,
            "llm_models": llm_models,
            "embedding_models": embedding_models,
            "active_models": sorted(active_map.keys()),
            "total_models": len(llm_models) + len(embedding_models),
            "sovereign_catalog": sovereign_catalog,
            "mistral_readiness": {
                "preferred_family": "mistral",
                "status": "available" if mistral_detected else "ready_for_integration",
                "detected_models": mistral_detected,
                "preservation_policy": ed_policy["preservation_policy"],
            },
        }

    def _safe_pgvector_chunk_stats(self, postgresql_status: str) -> dict:
        dsn = getattr(self.settings, "aegisbox_db_dsn", None)
        if postgresql_status != "healthy" or not dsn or psycopg is None:
            reason = (
                "Base PostgreSQL indisponível neste momento."
                if postgresql_status != "healthy"
                else "AEGISBOX_DB_DSN não configurado para consulta direta ao pgvector."
            )
            return {"available": False, "count": None, "reason": reason}
        try:
            with psycopg.connect(dsn, connect_timeout=3) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT COUNT(*) FROM langchain_pg_embedding e "
                        "JOIN langchain_pg_collection c ON e.collection_id = c.uuid "
                        "WHERE c.name = %s",
                        (self.settings.collection_name,),
                    )
                    row = cur.fetchone()
                    cnt = int(row[0]) if row else 0
                    if cnt == 0:
                        cur.execute("SELECT COUNT(*) FROM langchain_pg_embedding")
                        fallback = cur.fetchone()
                        cnt = int(fallback[0]) if fallback else 0
            return {
                "available": True,
                "count": cnt,
                "reason": f"Contagem real consultada em PostgreSQL/pgvector (coleção {self.settings.collection_name}).",
            }
        except Exception:
            return {
                "available": False,
                "count": None,
                "reason": "Tabela pgvector ainda não inicializada ou sem permissões de leitura.",
            }

    def _visible_docs(self, *, viewer_user_id: str | None = None, tenant_id: str | None = None):
        if viewer_user_id:
            return self.catalog.list_visible(user_id=viewer_user_id, tenant_id=tenant_id)
        return self.catalog.list(tenant_id=tenant_id)

    async def collect_knowledge(self, *, rag_probe=None, postgresql_status: str | None = None, tenant_id: str | None = None, viewer_user_id: str | None = None):
        tid = tenant_id or self.settings.namespace
        if rag_probe is None:
            rag_probe = await self._http_probe("rag_api", "RAG API", "Vector Ingestion & Retrieval", self.settings.rag_url + "/health", mode="rag")
        if postgresql_status is None:
            pg_probe = await self._tcp_probe("postgresql", "PostgreSQL + pgvector", "Vector Store", self.settings.postgres_host, self.settings.postgres_port)
            postgresql_status = pg_probe["status"]
        storage = self._safe_catalog_stats(tenant_id=tid)
        documents = self._visible_docs(viewer_user_id=viewer_user_id, tenant_id=tid)
        counts = {}
        total_document_bytes = 0
        for row in documents:
            status = str(row.get("status", "unknown"))
            counts[status] = counts.get(status, 0) + 1
            total_document_bytes += int(row.get("size") or 0)
        chunks_stats = await asyncio.to_thread(self._safe_pgvector_chunk_stats, postgresql_status)
        formats = [".txt", ".md", ".pdf"] + ([".docx", ".xlsx", ".csv", ".html", ".htm"] if getattr(self.settings, "extended_formats", False) else [])
        return {
            "rag_status": rag_probe["status"],
            "postgresql_status": postgresql_status,
            "retrieval_health": {
                "status": rag_probe["status"],
                "latency_ms": rag_probe["latency_ms"],
                "detail": rag_probe["detail"],
                "retrieval_distance_threshold": self.settings.retrieval_distance,
            },
            "chunks_stats": chunks_stats,
            "supported_formats": formats,
            "documents_total": len(documents),
            "max_documents": self.settings.max_documents,
            "by_status": counts,
            "total_document_bytes": total_document_bytes,
            "storage_bytes": storage["originals_bytes"],
            "embedding_model": self.settings.embedding_model,
            "collection_name": self.settings.collection_name,
            "management_route": "/company-documents",
            "recent_documents": [public_document(r) for r in documents[:10]],
        }

    def collect_security(self, tenant_id: str | None = None):
        tid = tenant_id or self.settings.namespace
        targets = [t.to_public() for t in load_target_registry().values() if t.allows_tenant(tid)]
        if not self.repo:
            return {
                "status": "interface_ready",
                "execution_enabled": False,
                "notes": "Repositório aegisbox_security não inicializado nesta instância.",
                "scanners": [
                    {
                        "id": sid,
                        "name": meta["name"],
                        "category": meta["category"],
                        "deployment_class": meta["deployment_class"],
                        "min_ram_gb": meta["min_ram_gb"],
                        "status": "not_installed",
                        "installed": False,
                        "ready": False,
                        "version": None,
                        "execution_mode": "external_scanner_worker",
                        "target_scope": meta["category"],
                        "last_scan_at": None,
                        "findings": None,
                        "integration_notes": meta["upstream_url"],
                    }
                    for sid, meta in SCANNER_CATALOG_META.items()
                ],
                "targets": targets,
                "jobs": [],
                "findings_summary": {"total": 0, "open": 0, "by_severity": {}},
                "sboms": [],
                "correlations": [],
                "domains": [],
                "correlation_engine": {
                    "status": "interface_ready",
                    "execution_enabled": False,
                    "normalized_schema_version": "1.0.0",
                    "supported_inputs": list(SCANNER_CATALOG_META.keys()),
                    "last_correlated_at": None,
                    "active_alerts_count": 0,
                },
            }

        stored_scanners = {s["scanner_id"]: s for s in self.repo.list_scanners()}
        jobs = self.repo.list_scan_jobs(limit=30, tenant_id=tid)
        all_findings, total_findings = self.repo.list_findings(limit=200, offset=0, tenant_id=tid)
        sboms = self.repo.list_sbom_artifacts(limit=20, tenant_id=tid)
        correlations = self.repo.list_correlations(limit=100, tenant_id=tid)

        last_by_scanner: dict[str, str] = {}
        for j in jobs:
            if j.get("finished_at") and j["scanner_id"] not in last_by_scanner:
                last_by_scanner[j["scanner_id"]] = j["finished_at"]
        findings_by_scanner: dict[str, int] = {}
        sev_counts: dict[str, int] = {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0}
        open_count = 0
        for f in all_findings:
            findings_by_scanner[f["scanner_id"]] = findings_by_scanner.get(f["scanner_id"], 0) + 1
            if f.get("remediation_status") not in ("resolved", "false_positive"):
                open_count += 1
                sev = f.get("severity", "info")
                if sev in sev_counts:
                    sev_counts[sev] += 1

        scanner_rows = []
        any_ready = False
        for sid, meta in SCANNER_CATALOG_META.items():
            st = stored_scanners.get(sid)
            ready = bool(st["ready"]) if st else False
            installed = bool(st["installed"]) if st else False
            if ready:
                any_ready = True
            status_val = st["status"] if st else ("disabled_by_default" if sid in ("wazuh", "suricata", "zeek") else "not_installed")
            scanner_rows.append({
                "id": sid,
                "name": meta["name"],
                "category": meta["category"],
                "deployment_class": meta["deployment_class"],
                "min_ram_gb": meta["min_ram_gb"],
                "status": status_val,
                "installed": installed,
                "ready": ready,
                "version": st.get("version") if st else None,
                "license": meta["license"],
                "execution_mode": "external_scanner_worker",
                "target_scope": meta["category"],
                "last_scan_at": last_by_scanner.get(sid),
                "findings": findings_by_scanner.get(sid) if sid in last_by_scanner or sid in findings_by_scanner else None,
                "integration_notes": (st.get("detail") if st else f"Worker externo ({meta['upstream_url']})"),
            })

        return redact_internal_tenant_ids({
            "status": "operational" if any_ready else "worker_awaiting_binaries",
            "execution_enabled": any_ready,
            "worker_queue_enabled": True,
            "notes": (
                "Execução real isolada no contentor/worker `scanner_worker` sobre alvos registados; "
                "sem comandos shell arbitrários e sem Docker socket."
            ),
            "scanners": scanner_rows,
            "targets": targets,
            "jobs": jobs[:20],
            "findings_summary": {
                "total": total_findings,
                "open": open_count,
                "by_severity": sev_counts,
            },
            "sboms": [
                {
                    "sbom_id": s["sbom_id"],
                    "asset_id": s["asset_id"],
                    "format": s["format"],
                    "component_count": s["component_count"],
                    "licenses": s["licenses"],
                    "sha256": s["sha256"],
                    "created_at": s["created_at"],
                }
                for s in sboms
            ],
            "correlations": correlations,
            "domains": [
                {
                    "id": "ai_security",
                    "name": "AI Security",
                    "status": "active",
                    "description": "Avaliação sintética controlada OWASP GenAI Top 10 (2026) e MITRE ATLAS.",
                    "controls": ["Gateway RAG estrito", "Bloqueio de tools/functions", "Isolamento vetorial"],
                },
                {
                    "id": "compliance_intelligence",
                    "name": "Compliance Intelligence",
                    "status": "active",
                    "description": "Gestão de conformidade RGPD, NIS2, DORA, EU AI Act e ISO/IEC 27001 com revisão humana.",
                    "controls": ["Catálogo de controlos", "Repositório de evidências", "Relatórios de lacunas"],
                },
                {
                    "id": "digital_sovereignty",
                    "name": "Digital Sovereignty",
                    "status": "active",
                    "description": "Inventário de proveniência de infraestrutura, modelos IA, cadeia SBOM e dados.",
                    "controls": ["Ollama offline", "Proveniência SBOM Syft", "Distinção upstream estrangeiro"],
                },
            ],
            "correlation_engine": {
                "status": "active" if correlations or total_findings > 0 else "ready",
                "execution_enabled": True,
                "normalized_schema_version": "1.0.0",
                "supported_inputs": list(SCANNER_CATALOG_META.keys()),
                "last_correlated_at": correlations[0]["updated_at"] if correlations else None,
                "active_alerts_count": len(correlations),
            },
        })

    def collect_knowledge_graph(
        self,
        tenant_id: str | None = None,
        viewer_user_id: str | None = None,
        *,
        document_id: str | None = None,
        group_id: str | None = None,
    ):
        tid = tenant_id or self.settings.namespace
        if not self.knowledge_repo:
            return {
                "available": False,
                "counts": {},
                "entities": [],
                "relationships": [],
                "jobs": [],
                "domains": list(DOMAIN_PROFILES.keys()),
                "available_groups": [],
                "available_documents": [],
                "active_filters": {"document_id": document_id or None, "group_id": group_id or None},
                "acl_enforced": bool(viewer_user_id),
            }
        stats = dict(self.knowledge_repo.get_statistics(tid))
        visible_rows = self._visible_docs(viewer_user_id=viewer_user_id, tenant_id=tid)
        visible_ids = {str(r["id"]) for r in visible_rows}
        ready_rows = [r for r in visible_rows if r.get("status") == "ready"]
        extracted_set = set(stats.get("extracted_document_ids") or [])

        # Build available groups strictly from visible documents + viewer memberships
        group_name_map: dict[str, str] = {}
        if hasattr(self.catalog, "list_groups"):
            try:
                for grp in self.catalog.list_groups(tenant_id=tid):
                    group_name_map[str(grp["id"])] = str(grp.get("name") or grp["id"])
            except Exception:
                group_name_map = {}
        viewer_group_ids: set[str] = set()
        if viewer_user_id and hasattr(self.catalog, "user_group_ids"):
            try:
                viewer_group_ids = {str(g) for g in self.catalog.user_group_ids(viewer_user_id, tenant_id=tid)}
            except Exception:
                viewer_group_ids = set()
        visible_group_ids = {str(r["group_id"]) for r in visible_rows if r.get("group_id")} | viewer_group_ids
        available_groups = sorted(
            [{"id": gid, "name": group_name_map.get(gid, gid)} for gid in visible_group_ids],
            key=lambda g: g["name"].lower(),
        )

        # Build available documents for dropdown filtering
        available_documents = sorted(
            [
                {
                    "id": str(r["id"]),
                    "name": str(r.get("name") or r["id"]),
                    "scope": str(r.get("scope") or "corporate"),
                    "group_id": str(r["group_id"]) if r.get("group_id") else None,
                    "extracted": str(r["id"]) in extracted_set,
                }
                for r in ready_rows
            ],
            key=lambda d: d["name"].lower(),
        )

        # Fail-closed optional filter narrowing
        clean_group_id = (group_id or "").strip() or None
        clean_doc_id = (document_id or "").strip() or None
        enforce_acl = bool(viewer_user_id) or clean_group_id is not None or clean_doc_id is not None
        allowed_doc_ids = set(visible_ids)
        if clean_group_id is not None:
            if clean_group_id == "__unassigned__":
                allowed_doc_ids = {str(r["id"]) for r in visible_rows if not r.get("group_id")}
            else:
                allowed_doc_ids = {str(r["id"]) for r in visible_rows if str(r.get("group_id") or "") == clean_group_id}
        if clean_doc_id is not None:
            allowed_doc_ids = {clean_doc_id} if clean_doc_id in allowed_doc_ids else set()

        entities, _ = self.knowledge_repo.list_entities(tid, limit=200, offset=0)
        jobs = self.knowledge_repo.list_extraction_jobs(tid, limit=50)
        rels = self.knowledge_repo.list_relationships(tid, limit=200)

        public_entities: list[dict] = []
        if enforce_acl:
            ent_docs = self.knowledge_repo.list_entity_document_ids(tid)
            rels = [r for r in rels if r.get("source_document_id") and str(r["source_document_id"]) in allowed_doc_ids]
            jobs = [j for j in jobs if j.get("document_id") and str(j["document_id"]) in allowed_doc_ids]
            for e in entities:
                matched_docs = sorted(ent_docs.get(str(e["id"]), set()) & allowed_doc_ids)
                if matched_docs:
                    pe = public_kg_row(e)
                    pe["document_ids"] = matched_docs
                    public_entities.append(pe)
            visible_ent_ids = {str(e["id"]) for e in public_entities}
            rels = [
                r for r in rels
                if str(r.get("source_entity_id") or "") in visible_ent_ids
                and str(r.get("target_entity_id") or "") in visible_ent_ids
            ]
            facts_cnt, ev_cnt = self.knowledge_repo.count_facts_and_evidence_for_documents(tid, allowed_doc_ids)
            stats_counts = dict(stats.get("counts") or {})
            stats_counts.update({
                "entities": len(public_entities),
                "relationships": len(rels),
                "facts": facts_cnt,
                "evidence": ev_cnt,
            })
            stats["counts"] = stats_counts
            stats["extracted_document_ids"] = sorted(extracted_set & allowed_doc_ids)
            stats["extraction_failures"] = sum(1 for j in jobs if str(j.get("status") or "").lower() in {"failed", "error"})
            public_entities = public_entities[:60]
            rels = rels[:80]
            jobs = jobs[:25]
        else:
            public_entities = [public_kg_row(e) for e in entities[:60]]
            rels = rels[:80]
            jobs = jobs[:25]

        ready_docs = [public_document(r, viewer_user_id=viewer_user_id) for r in ready_rows if (not enforce_acl or str(r["id"]) in allowed_doc_ids)]
        pending_docs = [d for d in ready_docs if d["id"] not in extracted_set]
        return {
            "available": True,
            "tenant_scope": tenant_scope_hash(tid),
            "acl_enforced": bool(viewer_user_id),
            "active_filters": {"document_id": clean_doc_id, "group_id": clean_group_id},
            "available_groups": available_groups,
            "available_documents": available_documents,
            "stats": stats,
            "pending_extraction_count": len(pending_docs),
            "pending_documents": pending_docs[:20],
            "indexed_documents_total": len(ready_docs),
            "entities": public_entities,
            "relationships": [public_kg_row(r) for r in rels],
            "jobs": [public_kg_row(j) for j in jobs],
            "domains": [p.to_dict() for p in DOMAIN_PROFILES.values()],
            "entity_types": list(ENTITY_TYPES),
            "relationship_types": list(RELATIONSHIP_TYPES),
            "validation_statuses": list(VALIDATION_STATUSES),
        }

    def collect_document_intelligence(self, tenant_id: str | None = None, viewer_user_id: str | None = None):
        tid = tenant_id or self.settings.namespace
        if not self.knowledge_repo:
            return {"available": False, "jobs": [], "findings": [], "categories": list(FINDING_CATEGORIES)}
        visible_rows = self._visible_docs(viewer_user_id=viewer_user_id, tenant_id=tid)
        visible_ids = {r["id"] for r in visible_rows}
        jobs = [j for j in self.knowledge_repo.list_doc_intel_jobs(tid, limit=25) if not viewer_user_id or j.get("document_id") in visible_ids or str(j.get("document_id", "")).startswith("adhoc-")]
        findings = [f for f in self.knowledge_repo.list_doc_intel_findings(tid, limit=100) if not viewer_user_id or f.get("document_id") in visible_ids or str(f.get("document_id", "")).startswith("adhoc-")]
        return {
            "available": True,
            "tenant_scope": tenant_scope_hash(tid),
            "disclaimer": DISCLAIMER_DOC_INTEL,
            "categories": list(FINDING_CATEGORIES),
            "decisions": list(HUMAN_DECISIONS),
            "jobs": [public_kg_row(j) for j in jobs],
            "findings": [public_kg_row(f) for f in findings],
            "documents": [public_document(r, viewer_user_id=viewer_user_id) for r in visible_rows][:30],
        }

    def collect_adaptive_ingestion(self, tenant_id: str | None = None):
        tid = tenant_id or self.settings.namespace
        if not self.knowledge_repo:
            return {"available": False, "stats": {}, "jobs": [], "profiles": list(HARDWARE_PROFILES.values())}
        stats = self.knowledge_repo.get_adaptive_ingestion_stats(tid)
        jobs = self.knowledge_repo.list_adaptive_jobs(tid, limit=30)
        res_eval = self.resource_manager.evaluate_resources(priority=2, tenant_id=tid) if self.resource_manager else {
            "profile": "economy",
            "configured_batch_size": 2,
            "effective_batch_size": 2,
            "configured_workers": 1,
            "effective_workers": 1,
            "overlap_tokens": None,
            "paused": False,
            "backpressure": "normal",
            "throttle_reason": None,
            "telemetry": {"total_ram_mb": 0, "available_ram_mb": 0, "cpu_count": 1, "source": "unavailable"},
        }
        emb_metrics = self.embedding_manager.get_metrics() if self.embedding_manager else {
            **resolve_model_spec(self.settings.embedding_model),
            "active_model": self.settings.embedding_model,
            "model_version": "1.0",
            "embeddings_generated": 0,
            "embeddings_reused": 0,
            "cache_hits": 0,
            "cache_misses": 0,
        }
        return {
            "available": True,
            "tenant_scope": tenant_scope_hash(tid),
            "stats": stats,
            "embedding": emb_metrics,
            "candidate_models": list(EMBEDDING_MODELS.values()),
            "resources": res_eval,
            "profiles": list(HARDWARE_PROFILES.values()),
            "jobs": [public_kg_row(j) for j in jobs],
        }

    def collect_ai_security(self, tenant_id: str | None = None):
        tid = tenant_id or self.settings.namespace
        assessments = self.repo.list_ai_assessments(limit=20, tenant_id=tid) if self.repo else []
        latest = self.repo.get_ai_assessment(assessments[0]["assessment_id"], tenant_id=tid) if (self.repo and assessments) else None
        return redact_internal_tenant_ids({
            "status": "active",
            "target_model": self.get_chat_model(),
            "catalog": get_ai_security_catalog(),
            "assessments": assessments,
            "latest_assessment": latest,
            "disclaimer": "Os testes controlados não certificam um modelo como seguro em absoluto; fornecem evidência reproduzível para mitigação.",
        })

    def _collect_merged_audit(self, *, source: str | None = None, query: str | None = None, tenant_id: str | None = None) -> list[dict]:
        tid = tenant_id or self.settings.namespace
        docs_by_id = {row["id"]: row["name"] for row in self.catalog.list(tenant_id=tid)}

        merged: list[dict] = []
        if source in (None, "", "catalog"):
            doc_rows = self.catalog.list_audit(limit=200, offset=0, tenant_id=tid)
            for row in doc_rows:
                event_code = str(row.get("event") or "unknown")
                doc_id = str(row.get("document_id") or "")
                doc_name = docs_by_id.get(doc_id) or doc_id
                evt = {
                    "seq": row["seq"],
                    "event_id": f"cat-{row['seq']}",
                    "category": "knowledge_management",
                    "event": event_code,
                    "label": _EVENT_LABELS.get(event_code, event_code),
                    "document_id": doc_id,
                    "document_name": docs_by_id.get(doc_id),
                    "resource": doc_name,
                    "actor_id": row.get("actor_id"),
                    "result": "success",
                    "correlation_id": f"cat-{row['seq']}",
                    "timestamp": row.get("timestamp"),
                    "source": "catalog.sqlite3:audit",
                    "metadata": {},
                }
                if query:
                    q_low = query.lower()
                    hay = f"{evt['label']} {evt['event']} {doc_name} {evt['actor_id'] or ''}".lower()
                    if q_low not in hay:
                        continue
                merged.append(evt)

        if self.repo and source != "catalog":
            repo_source = None if source in (None, "", "all") else source
            repo_rows, _ = self.repo.list_audit_events(source=repo_source, query=query, limit=200, offset=0, tenant_id=tid)
            for idx, r in enumerate(repo_rows):
                merged.append({
                    "seq": -(idx + 1),
                    "event_id": r["event_id"],
                    "category": r["category"],
                    "event": r["action"],
                    "label": r["action"],
                    "document_id": None,
                    "document_name": None,
                    "resource": r["resource"],
                    "actor_id": r.get("actor_id"),
                    "result": r.get("result"),
                    "correlation_id": r.get("correlation_id"),
                    "timestamp": r["created_at"],
                    "source": r["source"],
                    "metadata": r.get("metadata") or {},
                })

        merged.sort(key=lambda item: str(item.get("timestamp") or ""), reverse=True)
        return merged

    def collect_audit(self, *, limit: int = 50, offset: int = 0, source: str | None = None, query: str | None = None, tenant_id: str | None = None):
        tid = tenant_id or self.settings.namespace
        bounded_limit = max(1, min(int(limit), 200))
        bounded_offset = max(0, min(int(offset), 100_000))
        merged = self._collect_merged_audit(source=source, query=query, tenant_id=tid)
        total_count = len(merged)
        page_events = merged[bounded_offset : bounded_offset + bounded_limit]
        has_more = (bounded_offset + len(page_events)) < total_count
        return redact_internal_tenant_ids({
            "events": page_events,
            "total_count": total_count,
            "total_returned": len(page_events),
            "limit": bounded_limit,
            "offset": bounded_offset,
            "has_more": has_more,
            "coverage": {
                "knowledge_events": "active",
                "configuration_changes": "active" if self.repo else "not_instrumented",
                "model_management_events": "active" if self.repo else "not_instrumented",
                "security_scan_events": "active" if self.repo else "not_instrumented",
                "ai_security_events": "active" if self.repo else "not_instrumented",
                "compliance_events": "active" if self.repo else "not_instrumented",
                "knowledge_graph_events": "active" if self.repo else "not_instrumented",
                "document_intelligence_events": "active" if self.repo else "not_instrumented",
                "adaptive_ingestion_events": "active" if self.repo else "not_instrumented",
            },
            "note": "Trilho unificado de auditoria (catálogo SQLite + repositório AegisBox). Segredos nunca são persistidos nos metadados.",
        })

    async def collect_snapshot(self, *, user: dict, can_manage: bool, ready: bool, audit_limit: int = 50, audit_offset: int = 0, tenant_id: str | None = None):
        tid = tenant_id or self.settings.namespace
        viewer_uid = user.get("id")
        infrastructure = await self.collect_infrastructure(ready=ready, tenant_id=tid)
        probes = infrastructure.pop("_probes")
        models, knowledge = await asyncio.gather(
            self.collect_models(tags_probe=probes["ollama"]),
            self.collect_knowledge(rag_probe=probes["rag"], postgresql_status=probes["postgresql"]["status"], tenant_id=tid, viewer_user_id=viewer_uid),
        )
        security = self.collect_security(tenant_id=tid)
        ai_security = self.collect_ai_security(tenant_id=tid)
        compliance = build_compliance_snapshot(self.repo, tenant_id=tid) if self.repo else None
        all_live_models = models["llm_models"] + models["embedding_models"]
        sovereignty = collect_sovereignty_snapshot(repo=self.repo, settings=self.settings, live_models=all_live_models, tenant_id=tid) if self.repo else None
        knowledge_graph = self.collect_knowledge_graph(tid, viewer_user_id=viewer_uid)
        document_intelligence = self.collect_document_intelligence(tid, viewer_user_id=viewer_uid)
        adaptive_ingestion = self.collect_adaptive_ingestion(tid)
        all_audit = self._collect_merged_audit(tenant_id=tid)
        audit = self.collect_audit(limit=audit_limit, offset=audit_offset, tenant_id=tid)
        productivity_roi = _compute_productivity_roi(all_audit, documents_total=knowledge.get("documents_total", 0))

        services = infrastructure["services"]
        svc_by_id = {item["id"]: item for item in services}
        healthy_count = infrastructure["healthy_count"]
        total_count = infrastructure["total_count"]
        if healthy_count == total_count:
            platform_status = "operational"
        elif healthy_count == 0:
            platform_status = "unavailable"
        elif svc_by_id["talk_data"]["status"] == "healthy":
            platform_status = "degraded"
        else:
            platform_status = "critical"

        db_services = [svc_by_id["mongodb"]["status"], svc_by_id["postgresql"]["status"]]
        if all(s == "healthy" for s in db_services):
            db_connectivity = "healthy"
        elif any(s == "healthy" for s in db_services):
            db_connectivity = "degraded"
        else:
            db_connectivity = "unavailable"

        sev_counts = (security.get("findings_summary") or {}).get("by_severity") or {}
        comp_gaps = 0
        if compliance:
            sc = compliance["summary"]["status_counts"]
            comp_gaps = sc.get("not_implemented", 0) + sc.get("partially_implemented", 0) + sc.get("evidence_insufficient", 0) + sc.get("not_assessed", 0)

        generated_at = int(time.time())
        return redact_internal_tenant_ids({
            "version": CONTROL_CENTER_VERSION,
            "identity": {
                "provider": "LibreChat",
                "status": "authenticated",
                "user": user,
                "can_manage": can_manage,
            },
            "overview": {
                "platform_status": platform_status,
                "services_healthy": healthy_count,
                "services_total": total_count,
                "active_llm_runtime": {
                    "status": models["runtime_status"],
                    "configured_chat_model": models["configured_chat_model"],
                    "active_models": models["active_models"],
                    "installed_models_count": models["total_models"],
                },
                "database_connectivity": db_connectivity,
                "rag_availability": knowledge["rag_status"],
                "security_module_status": security["status"],
                "open_findings": (security.get("findings_summary") or {}).get("open", 0),
                "critical_findings": sev_counts.get("critical", 0),
                "compliance_gaps": comp_gaps,
                "sovereignty_unverified": (sovereignty or {}).get("summary", {}).get("unverified_or_unknown", 0),
                "knowledge_graph_entities": (knowledge_graph.get("stats") or {}).get("counts", {}).get("entities", 0),
                "knowledge_graph_relationships": (knowledge_graph.get("stats") or {}).get("counts", {}).get("relationships", 0),
                "doc_intel_findings": len(document_intelligence.get("findings") or []),
                "adaptive_chunks_active": (adaptive_ingestion.get("stats") or {}).get("active_chunks_total", 0),
                "adaptive_profile": (adaptive_ingestion.get("resources") or {}).get("profile", "economy"),
                "adaptive_paused": bool((adaptive_ingestion.get("resources") or {}).get("paused", False)),
                "recent_events_count": audit["total_count"],
                "productivity_roi": productivity_roi,
                "last_updated_at": datetime.now(timezone.utc).isoformat(),
            },
            "infrastructure": infrastructure,
            "models": models,
            "knowledge": knowledge,
            "security": security,
            "ai_security": ai_security,
            "compliance": compliance,
            "sovereignty": sovereignty,
            "knowledge_graph": knowledge_graph,
            "document_intelligence": document_intelligence,
            "adaptive_ingestion": adaptive_ingestion,
            "platform": {
                "version": CONTROL_CENTER_VERSION,
                "deployment_profile": (self.repo.get_config("deployment_profile", self.settings.deployment_profile, tenant_id=tid) if self.repo else self.settings.deployment_profile),
                "repository_backend": self.repo.backend if self.repo else "none",
                "schema_version": self.repo.schema_version() if self.repo else 0,
            },
            "audit": audit,
            "generated_at": generated_at,
        })
