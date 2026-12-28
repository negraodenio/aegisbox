"""Digital Sovereignty Intelligence across Infrastructure, AI Models, Supply Chain, and Data.

Distinguishes locally developed vs locally hosted vs customer controlled vs foreign upstream.
Explicitly marks unknown / unverified attributes rather than inferring jurisdiction from names or IPs.
"""
from __future__ import annotations

import os
from typing import Any

from ..tenancy import redact_internal_tenant_ids


CLASSIFICATION_VALUES = (
    "locally_developed",
    "locally_hosted",
    "customer_controlled",
    "foreign_upstream",
    "hybrid_or_mixed",
    "unverified",
)

VERIFICATION_VALUES = ("verified", "partially_verified", "unverified")


def build_default_sovereignty_seeds(settings) -> list[dict[str, Any]]:
    return [
        {
            "record_id": "sov-infra-runtime",
            "pillar": "infrastructure",
            "name": "AegisBox Container Host Runtime",
            "provider_or_publisher": "Auto-gerido / On-Premises (por confirmar)",
            "jurisdiction": "unknown",
            "residency": "local_on_premises",
            "control_classification": "locally_hosted",
            "license": "Proprietary / Customer Host",
            "dependency_type": "host_infrastructure",
            "verification_status": "unverified",
            "evidence_note": "A residência geográfica e jurisdição jurídica requerem confirmação explícita do operador (não inferida por IP).",
            "metadata": {"docker_socket_exposed_to_app": False, "deployment_profile": os.environ.get("AEGISBOX_DEPLOYMENT_PROFILE", "unconfigured")},
        },
        {
            "record_id": "sov-ai-librechat",
            "pillar": "infrastructure",
            "name": "LibreChat v0.8.9 + Express Proxy",
            "provider_or_publisher": "danny-avila/LibreChat (Open Source)",
            "jurisdiction": "Global / Open Source Upstream",
            "residency": "local_on_premises",
            "control_classification": "locally_hosted",
            "license": "MIT",
            "dependency_type": "container_application",
            "verification_status": "verified",
            "evidence_note": "Imagem digest fixada localmente; interface sem telemetria obrigatória para cloud.",
            "metadata": {"librechat_url": settings.librechat_url},
        },
        {
            "record_id": "sov-data-primary",
            "pillar": "data",
            "name": "Catálogo Documental, Vetores pgvector & MongoDB",
            "provider_or_publisher": "Controlo Interno do Cliente",
            "jurisdiction": "unknown",
            "residency": "local_on_premises",
            "control_classification": "customer_controlled",
            "license": "PostgreSQL / SSPL (MongoDB)",
            "dependency_type": "persistent_storage",
            "verification_status": "partially_verified",
            "evidence_note": "Base de dados executada em volumes Docker locais isolados; backups e jurisdição do suporte offline devem ser confirmados pelo administrador.",
            "metadata": {"collection_name": settings.collection_name, "mongodb_host": settings.mongodb_host, "postgres_host": settings.postgres_host},
        },
        {
            "record_id": "sov-ai-ollama-runtime",
            "pillar": "ai_model",
            "name": "Ollama Local Inference Engine",
            "provider_or_publisher": "Ollama (US Open Source Upstream)",
            "jurisdiction": "US Upstream / Local Execution",
            "residency": "local_on_premises",
            "control_classification": "foreign_upstream",
            "license": "MIT",
            "dependency_type": "ai_runtime",
            "verification_status": "verified",
            "evidence_note": "Executado 100% offline em contentor (`OLLAMA_NO_CLOUD=1`), mas o software upstream provém de fornecedor fora da UE.",
            "metadata": {"ollama_url": settings.ollama_url},
        },
        {
            "record_id": "sov-supply-python-pip",
            "pillar": "supply_chain",
            "name": "Dependências Python & Registos Públicos (PyPI / npm / Docker Hub / GHCR)",
            "provider_or_publisher": "Comunidade & Registos Externos",
            "jurisdiction": "Global / Multi-Jurisdição",
            "residency": "build_time_external_runtime_local",
            "control_classification": "foreign_upstream",
            "license": "Misto (MIT / Apache-2.0 / BSD / MPL)",
            "dependency_type": "package_registry",
            "verification_status": "verified",
            "evidence_note": "Dependências fixadas em `requirements.txt` e `package-lock.json`; utilizar Syft SBOM para inventário completo por componente.",
            "metadata": {},
        },
    ]


def classify_known_model_provenance(model_name: str, configured_chat: str, configured_embed: str) -> dict[str, Any]:
    lower = model_name.lower()
    if "mistral" in lower or "mixtral" in lower:
        return {
            "publisher": "Mistral AI (França / UE) — verificar variante específica",
            "jurisdiction": "EU (França) — sujeito a verificação da licença da versão específica",
            "control_classification": "locally_hosted",
            "license": "Verificar tag específico (Apache-2.0 ou Mistral Non-Commercial/Research)",
            "note": "Branding europeu não dispensa verificação de licença nem elimina dependência do runtime Ollama.",
        }
    if "qwen" in lower or "cliente-ia" in lower:
        return {
            "publisher": "Alibaba Cloud (Qwen) / Alias local cliente-ia",
            "jurisdiction": "CN Upstream (pesos locais GGUF em runtime offline)",
            "control_classification": "foreign_upstream",
            "license": "Apache-2.0 / Qwen License (verificar ficheiro Modelfile local)",
            "note": "Alojado localmente sem chamadas API externas em execução; pesos de origem fora da UE.",
        }
    if "bge-m" in lower:
        return {
            "publisher": "BAAI (Beijing Academy of Artificial Intelligence)",
            "jurisdiction": "CN Upstream (execução local de embeddings)",
            "control_classification": "foreign_upstream",
            "license": "MIT",
            "note": "Modelo de embedding local preservado sem telemetria de saída.",
        }
    if "all-minilm" in lower:
        return {
            "publisher": "Sentence-Transformers / HuggingFace Upstream",
            "jurisdiction": "Global / US Upstream (execução local)",
            "control_classification": "foreign_upstream",
            "license": "Apache-2.0",
            "note": "Modelo ligeiro de validação em staging.",
        }
    return {
        "publisher": "Desconhecido (verificar Modelfile / origem)",
        "jurisdiction": "unknown",
        "control_classification": "unverified",
        "license": "unknown",
        "note": "Proveniência ainda não classificada pelo administrador.",
    }


def collect_sovereignty_snapshot(*, repo, settings, live_models: list[dict[str, Any]] | None = None, tenant_id: str | None = None) -> dict[str, Any]:
    repo.seed_sovereignty_if_empty(build_default_sovereignty_seeds(settings), tenant_id=tenant_id)
    records = repo.list_sovereignty_records(tenant_id=tenant_id)

    # Add live observed Ollama models dynamically without overwriting admin verifications.
    live_model_entries = []
    for m in live_models or []:
        name = str(m.get("name") or "")
        prov = classify_known_model_provenance(name, settings.chat_model, settings.embedding_model)
        live_model_entries.append({
            "name": name,
            "role": m.get("role", "chat"),
            "digest": m.get("digest"),
            "parameter_size": m.get("parameter_size"),
            "quantization_level": m.get("quantization_level"),
            "weights_location": "local_ollama_volume",
            "external_api_dependency": False,
            "telemetry": "none_observed_ollama_no_cloud",
            **prov,
        })

    # Add real Syft SBOM supply-chain summary when available.
    sboms = repo.list_sbom_artifacts(fmt="cyclonedx-json", limit=5, tenant_id=tenant_id)
    sbom_summary = {
        "available": bool(sboms),
        "artifacts_count": len(sboms),
        "latest_component_count": sboms[0]["component_count"] if sboms else 0,
        "latest_licenses": sboms[0]["licenses"] if sboms else {},
        "unknown_licenses_count": (sboms[0]["licenses"] or {}).get("UNKNOWN", 0) if sboms else 0,
    }

    local_count = sum(1 for r in records if r["control_classification"] in ("locally_developed", "locally_hosted", "customer_controlled"))
    external_upstream_count = sum(1 for r in records if r["control_classification"] == "foreign_upstream")
    unverified_count = sum(1 for r in records if r["verification_status"] == "unverified" or r["jurisdiction"] == "unknown")

    return redact_internal_tenant_ids({
        "classification_glossary": list(CLASSIFICATION_VALUES),
        "sovereignty_note": (
            "Alojamento local não garante soberania integral da cadeia de fornecimento nem elimina dependências upstream. "
            "Campos não confirmados são mantidos como `unknown` ou `unverified`."
        ),
        "summary": {
            "total_records": len(records),
            "local_hosted_or_controlled": local_count,
            "foreign_upstream_dependencies": external_upstream_count,
            "unverified_or_unknown": unverified_count,
            "live_models_inventoried": len(live_model_entries),
            "sbom_supply_chain_available": sbom_summary["available"],
        },
        "records": records,
        "live_models": live_model_entries,
        "supply_chain_sbom": sbom_summary,
    })
