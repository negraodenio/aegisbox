"""15-step idempotent & incremental Knowledge Extraction pipeline.

Combines high-precision deterministic extractors for Portuguese/EU legal, compliance,
cybersecurity, technical architecture, and business documents with optional strict
schema-validated Ollama structured JSON extraction (never blindly trusted).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any

import httpx

from .chunking import KnowledgeChunk, chunk_document, load_document_pages
from .domains import (
    classify_document_domain,
    validate_entity_type,
    validate_relationship_type,
)
from .repository import KnowledgeRepository, normalize_entity_name, stable_kg_id


# ── Deterministic Pattern Extractors ──────────────────────────────────────────

_LAW_RE = re.compile(
    r"\b((?:Lei|Decreto-Lei|Decreto Regulamentar|Portaria|Resolução)\s+n\.?[º°]?\s*[0-9]+(?:/[0-9]{2,4})?(?:-[A-Z])?|Regulamento\s+\(UE\)\s*[0-9]{4}/[0-9]+|Diretiva\s+\(UE\)\s*[0-9]{4}/[0-9]+|RGPD|GDPR|NIS2|DORA|EU AI Act|ISO/IEC\s*27001(?::[0-9]{4})?|ISO\s*42001)\b",
    re.IGNORECASE,
)
_ARTICLE_RE = re.compile(r"\b(Artigo\s+[0-9]+[.º°]?(?:\s*n\.?[º°]?\s*[0-9]+)?|Cláusula\s+[0-9]+[ªº.]?)\b", re.IGNORECASE)
_CVE_RE = re.compile(r"\b(CVE-20[0-9]{2}-[0-9]{4,7})\b", re.IGNORECASE)
_CONTROL_RE = re.compile(r"\b((?:GDPR|RGPD|NIS2|DORA|AIACT|ISO|CTRL)-[0-9]{2,3}|Annex\s+A\.[0-9]+(?:\.[0-9]+)?|OWASP\s+(?:LLM[0-9]{2}(?::2026)?|API[0-9]{2}|Top\s*10)|MITRE\s+AT(?:LAS|T&CK))\b", re.IGNORECASE)
_SYSTEM_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9_-]{2,32}\s+(?:API|Gateway|Service|Portal|Core|Engine)|LibreChat|Talk to Data|PostgreSQL|pgvector|MongoDB|Ollama|FastAPI|Nginx|Caddy|Suricata|Wazuh|Zeek|Trivy|Grype|Syft)\b")
_COMPONENT_RE = re.compile(r"\b(urllib3|requests|PyYAML|fastapi|psycopg|openpyxl|python-docx|bge-m3(?::[a-z0-9]+)?|qwen[0-9.]+(?::[a-z0-9.]+)?|mistral(?::[a-z0-9.-]+)?|react|uvicorn)\b", re.IGNORECASE)
_ORG_RE = re.compile(r"\b([A-ZÀ-Ý][A-Za-zÀ-ÿ0-9&,.\- ]{2,60}?(?:\s+(?:Lda\.?|S\.?A\.?|Unipessoal|SGPS|GmbH|SAS|Inc\.?|Bank|Banco)))\b")
_POLICY_RE = re.compile(r"\b(Pol[íi]tica\s+de\s+[A-Za-zÀ-ÿ0-9\- ]{3,55}|Procedimento\s+de\s+[A-Za-zÀ-ÿ0-9\- ]{3,55}|Norma\s+Interna\s+[A-Za-z0-9\-]{2,30})\b", re.IGNORECASE)
_CONTRACT_RE = re.compile(r"\b(Contrato\s+(?:de\s+)?[A-Za-zÀ-ÿ0-9\- ]{3,60})\b", re.IGNORECASE)
_DATE_ISO_RE = re.compile(r"\b(20[0-9]{2}-[01][0-9]-[0-3][0-9])\b")
_DATE_PT_RE = re.compile(r"\b([0-3]?[0-9]/[01]?[0-9]/20[0-9]{2})\b")
_MONEY_EUR_RE = re.compile(r"(?:€\s*([0-9][0-9.\s]*(?:,[0-9]{2})?)|([0-9][0-9.\s]*(?:,[0-9]{2})?)\s*(?:EUR|euros?))", re.IGNORECASE)


def _norm_date(raw: str) -> str:
    if "/" in raw:
        parts = raw.split("/")
        if len(parts) == 3:
            d, m, y = parts
            return f"{y.zfill(4)}-{m.zfill(2)}-{d.zfill(2)}"
    return raw


def resolve_tenant_id(settings, user: dict[str, Any] | None = None) -> str:
    """Resolve tenant strictly from server settings & authenticated LibreChat identity; NEVER trust client tenant_id."""
    base = str(settings.namespace)
    # Single-organization appliance isolates all authorized org docs under TTD_ORG_ID namespace,
    # unless an explicit organization claim is attached by the trusted auth authority.
    if isinstance(user, dict) and isinstance(user.get("tenant_id"), str) and user["tenant_id"].strip():
        raw_t = user["tenant_id"].strip()
        if re.fullmatch(r"[a-zA-Z0-9_-]{3,64}", raw_t):
            return raw_t
    return base


def _extract_chunk_deterministic(chunk: KnowledgeChunk) -> dict[str, Any]:
    text = chunk.text
    low = text.lower()
    entities: list[dict[str, Any]] = []
    facts: list[dict[str, Any]] = []
    relationships: list[dict[str, Any]] = []

    doc_entity_name = chunk.filename
    entities.append({
        "entity_type": "CONTRACT" if chunk.strategy == "contract" else "DOCUMENT",
        "canonical_name": doc_entity_name,
        "domain": chunk.domain,
        "description": f"Documento origem ({chunk.domain}) · estratégia {chunk.strategy}",
        "confidence": 0.98,
        "attributes": {"document_id": chunk.document_id, "source_url": chunk.source_url},
    })

    # Temporal cues
    dates = [_norm_date(d) for d in _DATE_ISO_RE.findall(text)] + [_norm_date(d) for d in _DATE_PT_RE.findall(text)]
    valid_from = dates[0] if dates else chunk.document_date
    valid_until = None
    m_until = re.search(r"(?:vig[êe]ncia\s+at[ée]|v[áa]lido\s+at[ée]|expira\s+em|termo\s+em)\s+([0-9]{4}-[0-9]{2}-[0-9]{2}|[0-3]?[0-9]/[01]?[0-9]/20[0-9]{2})", text, re.IGNORECASE)
    if m_until:
        valid_until = _norm_date(m_until.group(1))

    laws = sorted({m.strip() for m in _LAW_RE.findall(text)})
    for law in laws:
        etype = "SECURITY_FRAMEWORK" if any(k in law.upper() for k in ("ISO", "NIS2", "DORA", "GDPR", "RGPD", "AI ACT")) else ("REGULATION" if "REGULAMENTO" in law.upper() or "DIRETIVA" in law.upper() else "LAW")
        entities.append({"entity_type": etype, "canonical_name": law, "domain": chunk.domain, "description": f"Referência normativa em {chunk.section_reference}", "confidence": 0.9})
        if "revogad" in low or "revoga" in low:
            rtype = "REPEALS"
        elif "altera" in low or "alteraç" in low:
            rtype = "AMENDS"
        elif "substitui" in low or "supersede" in low:
            rtype = "SUPERSEDES"
        else:
            rtype = "REFERENCES"
        relationships.append({
            "source_name": doc_entity_name,
            "source_type": "CONTRACT" if chunk.strategy == "contract" else "DOCUMENT",
            "target_name": law,
            "target_type": etype,
            "relationship_type": rtype,
            "description": f"{chunk.filename} ({chunk.section_reference}) -> {law}",
            "confidence": 0.85,
            "valid_from": valid_from,
            "valid_until": valid_until,
        })

    for art in sorted({m.strip() for m in _ARTICLE_RE.findall(text)}):
        etype = "CLAUSE" if "cláusula" in art.lower() else "ARTICLE"
        entities.append({"entity_type": etype, "canonical_name": f"{doc_entity_name} · {art}", "domain": chunk.domain, "description": text[:240], "confidence": 0.85})
        relationships.append({
            "source_name": doc_entity_name,
            "source_type": "CONTRACT" if chunk.strategy == "contract" else "DOCUMENT",
            "target_name": f"{doc_entity_name} · {art}",
            "target_type": etype,
            "relationship_type": "CONTAINS",
            "confidence": 0.9,
            "valid_from": valid_from,
        })

    cves = sorted({m.upper() for m in _CVE_RE.findall(text)})
    for cve in cves:
        entities.append({"entity_type": "VULNERABILITY", "canonical_name": cve, "domain": "cybersecurity", "description": f"CVE identificado em {chunk.filename}", "confidence": 0.95})

    systems = sorted({m.strip() for m in _SYSTEM_RE.findall(text)})
    for sys_name in systems:
        entities.append({"entity_type": "SYSTEM", "canonical_name": sys_name, "domain": "technical", "description": f"Sistema/serviço referido em {chunk.filename}", "confidence": 0.82})

    components = sorted({m.strip() for m in _COMPONENT_RE.findall(text)})
    for comp in components:
        entities.append({"entity_type": "SOFTWARE_COMPONENT", "canonical_name": comp, "domain": "technical", "description": f"Componente de software referido em {chunk.filename}", "confidence": 0.86})
        for sys_name in systems[:3]:
            if any(w in low for w in ("depend", "usa", "utiliza", "requer", "integra")):
                relationships.append({
                    "source_name": sys_name,
                    "source_type": "SYSTEM",
                    "target_name": comp,
                    "target_type": "SOFTWARE_COMPONENT",
                    "relationship_type": "DEPENDS_ON",
                    "description": f"{sys_name} depende de {comp} ({chunk.section_reference})",
                    "confidence": 0.8,
                })
        for cve in cves[:4]:
            relationships.append({
                "source_name": cve,
                "source_type": "VULNERABILITY",
                "target_name": comp,
                "target_type": "SOFTWARE_COMPONENT",
                "relationship_type": "AFFECTS",
                "description": f"{cve} afeta {comp} conforme {chunk.filename}",
                "confidence": 0.85,
            })

    if "depende de" in low or "depends on" in low:
        for i in range(len(systems) - 1):
            relationships.append({
                "source_name": systems[i],
                "source_type": "SYSTEM",
                "target_name": systems[i + 1],
                "target_type": "SYSTEM",
                "relationship_type": "DEPENDS_ON",
                "description": f"Dependência extraída em {chunk.section_reference}",
                "confidence": 0.76,
            })

    controls = sorted({m.strip() for m in _CONTROL_RE.findall(text)})
    for ctrl in controls:
        etype = "SECURITY_FRAMEWORK" if any(w in ctrl.upper() for w in ("OWASP", "MITRE")) else "CONTROL"
        entities.append({"entity_type": etype, "canonical_name": ctrl, "domain": "compliance", "description": f"Controlo/referência em {chunk.filename}", "confidence": 0.88})

    policies = sorted({m.strip() for m in _POLICY_RE.findall(text)})
    for pol in policies:
        etype = "PROCEDURE" if pol.lower().startswith("procedimento") else "POLICY"
        entities.append({"entity_type": etype, "canonical_name": pol, "domain": chunk.domain, "description": f"Instrumento interno em {chunk.filename}", "confidence": 0.85})
        for ctrl in controls[:4]:
            relationships.append({
                "source_name": pol,
                "source_type": etype,
                "target_name": ctrl,
                "target_type": "CONTROL",
                "relationship_type": "IMPLEMENTS",
                "description": f"{pol} implementa/endereça {ctrl}",
                "confidence": 0.78,
            })
        for law in laws[:4]:
            relationships.append({
                "source_name": pol,
                "source_type": etype,
                "target_name": law,
                "target_type": "LAW" if "LEI" in law.upper() else "REGULATION",
                "relationship_type": "APPLIES_TO" if "aplica" in low else "REFERENCES",
                "description": f"{pol} referencia {law}",
                "confidence": 0.8,
            })

    for org in sorted({m.strip() for m in _ORG_RE.findall(text)})[:6]:
        if len(org) >= 5 and org.lower() not in ("dos termos lda",):
            entities.append({"entity_type": "ORGANIZATION", "canonical_name": org, "domain": chunk.domain, "description": f"Entidade mencionada em {chunk.filename}", "confidence": 0.8})
            relationships.append({
                "source_name": doc_entity_name,
                "source_type": "CONTRACT" if chunk.strategy == "contract" else "DOCUMENT",
                "target_name": org,
                "target_type": "ORGANIZATION",
                "relationship_type": "REFERENCES",
                "confidence": 0.8,
            })

    # Atomic facts
    amounts = [m[0] or m[1] for m in _MONEY_EUR_RE.findall(text) if (m[0] or m[1])]
    if amounts:
        facts.append({
            "subject_name": doc_entity_name,
            "subject_type": "CONTRACT" if chunk.strategy == "contract" else "DOCUMENT",
            "predicate": "monetary_value_eur",
            "object_value": {"values": amounts[:5], "section": chunk.section_reference},
            "confidence": 0.85,
            "valid_from": valid_from,
            "valid_until": valid_until,
        })
    if dates:
        facts.append({
            "subject_name": doc_entity_name,
            "subject_type": "CONTRACT" if chunk.strategy == "contract" else "DOCUMENT",
            "predicate": "temporal_reference",
            "object_value": {"dates": dates[:8], "valid_from": valid_from, "valid_until": valid_until, "section": chunk.section_reference},
            "confidence": 0.88,
            "valid_from": valid_from,
            "valid_until": valid_until,
        })
    for m_obl in re.finditer(r"([^.\n]{12,180}\b(?:deve|obrigatório|obriga-se|prazo de [0-9]+ dias|tem de)\b[^.\n]{0,160}\.)", text, re.IGNORECASE):
        facts.append({
            "subject_name": policies[0] if policies else doc_entity_name,
            "subject_type": "POLICY" if policies else ("CONTRACT" if chunk.strategy == "contract" else "DOCUMENT"),
            "predicate": "obligation",
            "object_value": {"statement": m_obl.group(1).strip(), "section": chunk.section_reference},
            "confidence": 0.78,
            "valid_from": valid_from,
            "valid_until": valid_until,
        })
        if len(facts) >= 8:
            break

    return {"entities": entities, "relationships": relationships, "facts": facts, "valid_from": valid_from, "valid_until": valid_until}


async def _try_ollama_enrichment(chunk: KnowledgeChunk, *, ollama_url: str, model: str, client: httpx.AsyncClient | None) -> dict[str, Any] | None:
    """Optional schema-validated structured LLM extraction; strictly bounded and never trusted unvalidated."""
    if not client:
        return None
    prompt = (
        "Extrai JSON estrito com chaves `entities` ([{entity_type, canonical_name, description}]) e "
        "`relationships` ([{source_name, target_name, relationship_type, description}]). "
        "Usa apenas factos explícitos no texto. Não inventes nomes nem leis.\nTEXTO:\n" + chunk.text[:1200]
    )
    try:
        resp = await client.post(
            ollama_url + "/api/chat",
            json={
                "model": model,
                "stream": False,
                "format": "json",
                "messages": [{"role": "user", "content": prompt}],
                "options": {"num_ctx": 2048, "num_predict": 256, "temperature": 0.0},
            },
            timeout=15.0,
        )
        if resp.status_code != 200:
            return None
        content = ((resp.json().get("message") or {}).get("content") or "").strip()
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            return None
        clean_ents = []
        for e in (parsed.get("entities") or [])[:8]:
            if isinstance(e, dict) and e.get("entity_type") and e.get("canonical_name"):
                try:
                    et = validate_entity_type(str(e["entity_type"]))
                except ValueError:
                    continue
                cn = str(e["canonical_name"]).strip()
                # Grounding check: entity must actually appear in chunk text
                if len(cn) >= 3 and cn.lower() in chunk.text.lower():
                    clean_ents.append({"entity_type": et, "canonical_name": cn[:180], "domain": chunk.domain, "description": str(e.get("description") or "")[:300], "confidence": 0.72, "extraction_status": "INFERRED"})
        clean_rels = []
        for r in (parsed.get("relationships") or [])[:8]:
            if isinstance(r, dict) and r.get("source_name") and r.get("target_name") and r.get("relationship_type"):
                try:
                    rt = validate_relationship_type(str(r["relationship_type"]))
                except ValueError:
                    continue
                clean_rels.append({
                    "source_name": str(r["source_name"]).strip()[:180],
                    "target_name": str(r["target_name"]).strip()[:180],
                    "relationship_type": rt,
                    "description": str(r.get("description") or "")[:300],
                    "confidence": 0.68,
                    "extraction_status": "INFERRED",
                })
        return {"entities": clean_ents, "relationships": clean_rels}
    except (httpx.HTTPError, ValueError, TypeError):
        return None


async def extract_document_to_graph(
    *,
    knowledge_repo: KnowledgeRepository,
    security_repo: Any | None,
    catalog: Any,
    settings: Any,
    tenant_id: str,
    document_id: str,
    actor_id: str,
    explicit_domain: str | None = None,
    incremental: bool = True,
    use_llm: bool = False,
    http_client: httpx.AsyncClient | None = None,
    chat_model: str | None = None,
    job_id: str | None = None,
) -> dict[str, Any]:
    """Execute the 15-step idempotent Knowledge Extraction pipeline for a catalog document."""
    cat_tid = tenant_id if getattr(catalog, "multi_tenant", False) else None
    row = catalog.get(document_id, tenant_id=cat_tid)
    if not row:
        raise ValueError(f"Documento '{document_id}' não encontrado no catálogo.")
    doc_path: Path = catalog.path(row, tenant_id=cat_tid)
    if not doc_path.is_file():
        raise FileNotFoundError(f"Ficheiro original ausente em disco: {document_id}")

    if not job_id:
        job = knowledge_repo.create_extraction_job(
            tenant_id,
            document_id,
            extraction_model=f"deterministic+{(chat_model or settings.chat_model) if use_llm else 'rules'}",
        )
        job_id = job["id"]

    pages = load_document_pages(doc_path, row["extension"])
    full_text = "\n\n".join(t for _, t in pages)
    domain, strategy = classify_document_domain(row["name"], full_text, explicit_domain=explicit_domain)
    source_url = f"{settings.public_url}/company-documents?document={document_id}"

    chunks = chunk_document(
        document_id=document_id,
        filename=row["name"],
        source_url=source_url,
        tenant_id=tenant_id,
        domain=domain,
        strategy=strategy,
        pages=pages,
        version=str(row.get("updated_at") or "1.0")[:19],
    )

    existing_hashes = knowledge_repo.list_document_evidence_hashes(tenant_id, document_id) if incremental else set()
    chunks_processed = 0
    entities_count = 0
    rels_count = 0
    facts_count = 0
    errors: list[str] = []

    entity_index: dict[tuple[str, str], str] = {}

    for chunk in chunks:
        if incremental and chunk.content_hash in existing_hashes:
            continue
        chunks_processed += 1
        ev = knowledge_repo.add_evidence(
            tenant_id,
            {
                "document_id": document_id,
                "chunk_id": chunk.chunk_id,
                "page_number": chunk.page_number,
                "section_reference": chunk.section_reference,
                "quoted_text": chunk.text,
                "source_url": chunk.source_url,
                "evidence_type": f"{domain}:{strategy}",
                "content_hash": chunk.content_hash,
                "domain": domain,
            },
        )
        det = _extract_chunk_deterministic(chunk)
        llm_extra = None
        if use_llm:
            llm_extra = await _try_ollama_enrichment(
                chunk,
                ollama_url=settings.ollama_url,
                model=chat_model or settings.chat_model,
                client=http_client,
            )

        all_entities = list(det["entities"]) + (llm_extra["entities"] if llm_extra else [])
        for e in all_entities:
            try:
                etype = validate_entity_type(e["entity_type"])
            except ValueError as exc:
                errors.append(str(exc))
                continue
            saved_ent, created = knowledge_repo.upsert_entity(
                tenant_id,
                {
                    "entity_type": etype,
                    "canonical_name": e["canonical_name"],
                    "description": e.get("description") or "",
                    "domain": e.get("domain") or domain,
                    "attributes": e.get("attributes") or {},
                    "confidence": float(e.get("confidence", 0.75)),
                    "extraction_status": e.get("extraction_status") or "EXTRACTED",
                    "validation_status": e.get("extraction_status") or "EXTRACTED",
                    "source_document_id": document_id,
                    "effective_date": det.get("valid_from"),
                },
            )
            norm = normalize_entity_name(saved_ent["canonical_name"])
            entity_index[(etype, norm)] = saved_ent["id"]
            if created:
                entities_count += 1

        all_rels = list(det["relationships"]) + (llm_extra["relationships"] if llm_extra else [])
        for r in all_rels:
            try:
                rtype = validate_relationship_type(r["relationship_type"])
            except ValueError:
                continue
            src_type = r.get("source_type") or "DOCUMENT"
            tgt_type = r.get("target_type") or "CONCEPT"
            src_id = entity_index.get((src_type, normalize_entity_name(r["source_name"])))
            tgt_id = entity_index.get((tgt_type, normalize_entity_name(r["target_name"])))
            if not src_id:
                src_ent, _ = knowledge_repo.upsert_entity(
                    tenant_id,
                    {"entity_type": validate_entity_type(src_type), "canonical_name": r["source_name"], "domain": domain, "confidence": 0.7, "source_document_id": document_id},
                )
                src_id = src_ent["id"]
                entity_index[(src_type, normalize_entity_name(r["source_name"]))] = src_id
            if not tgt_id:
                tgt_ent, _ = knowledge_repo.upsert_entity(
                    tenant_id,
                    {"entity_type": validate_entity_type(tgt_type), "canonical_name": r["target_name"], "domain": domain, "confidence": 0.7, "source_document_id": document_id},
                )
                tgt_id = tgt_ent["id"]
                entity_index[(tgt_type, normalize_entity_name(r["target_name"]))] = tgt_id
            _, rel_created = knowledge_repo.upsert_relationship(
                tenant_id,
                {
                    "source_entity_id": src_id,
                    "target_entity_id": tgt_id,
                    "relationship_type": rtype,
                    "description": r.get("description") or "",
                    "properties": {"evidence_id": ev["id"], "section": chunk.section_reference},
                    "confidence": float(r.get("confidence", 0.75)),
                    "extraction_status": r.get("extraction_status") or "EXTRACTED",
                    "validation_status": r.get("extraction_status") or "EXTRACTED",
                    "source_document_id": document_id,
                    "source_chunk_id": chunk.chunk_id,
                    "valid_from": r.get("valid_from") or det.get("valid_from"),
                    "valid_until": r.get("valid_until") or det.get("valid_until"),
                },
            )
            if rel_created:
                rels_count += 1

        for f in det["facts"]:
            subj_id = entity_index.get((f["subject_type"], normalize_entity_name(f["subject_name"])))
            if not subj_id:
                subj_id = stable_kg_id("ent", tenant_id, f["subject_type"], normalize_entity_name(f["subject_name"]))
            knowledge_repo.add_fact(
                tenant_id,
                {
                    "subject_entity_id": subj_id,
                    "predicate": f["predicate"],
                    "object_value": f["object_value"],
                    "source_document_id": document_id,
                    "source_chunk_id": chunk.chunk_id,
                    "confidence": f["confidence"],
                    "valid_from": f.get("valid_from"),
                    "valid_until": f.get("valid_until"),
                },
            )
            facts_count += 1

    final_job = knowledge_repo.finish_extraction_job(
        tenant_id,
        job_id,
        status="completed",
        chunks_processed=chunks_processed,
        entities_extracted=entities_count,
        relationships_extracted=rels_count,
        facts_extracted=facts_count,
        errors=errors,
    )
    if security_repo:
        security_repo.append_audit(
            source="knowledge_graph",
            category="knowledge_extraction",
            action="document_extracted",
            resource=row["name"],
            actor_id=actor_id,
            result="success",
            correlation_id=job_id,
            metadata={"document_id": document_id, "domain": domain, "strategy": strategy, "chunks_processed": chunks_processed, "entities_created": entities_count, "relationships_created": rels_count, "facts": facts_count},
            tenant_id=tenant_id,
        )
    return {
        "job": final_job,
        "domain": domain,
        "strategy": strategy,
        "total_chunks": len(chunks),
        "chunks_processed": chunks_processed,
        "entities_created": entities_count,
        "relationships_created": rels_count,
        "facts_created": facts_count,
    }
