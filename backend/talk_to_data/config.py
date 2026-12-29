"""Configuration for the local, single-company appliance."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from .aegisbox.db import build_postgres_dsn
from .editions import default_quant_for_profile, normalize_edition
from .tenancy import validate_tenant_id


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    librechat_url: str
    rag_url: str
    ollama_url: str
    jwt_secret: str
    service_key: str
    org_id: str
    admin_ids: frozenset[str]
    public_url: str
    librechat_public_url: str
    chat_model: str
    gateway_model: str = "cliente-dados:4b"
    embedding_model: str = "bge-m3:567m"
    collection_name: str = "ia_box_bgem3_v1"
    mongodb_host: str = "mongodb"
    mongodb_port: int = 27017
    postgres_host: str = "vectordb"
    postgres_port: int = 5432
    tcp_probes_enabled: bool = True
    extended_formats: bool = False
    aegisbox_db_dsn: str | None = None
    deployment_profile: str = "unconfigured"
    knowledge_worker_concurrency: int = 1
    graph_max_depth: int = 4
    auto_extract_knowledge: bool = True
    adaptive_ingestion_enabled: bool = True
    read_only_mode: bool = False
    start_worker: bool = True
    adaptive_ingestion_profile: str = "economy"
    max_file_bytes: int = 10 * 1024 * 1024
    max_documents: int = 200
    max_batch: int = 10
    ollama_num_ctx: int = 4096
    ollama_num_predict: int = 512
    refinement_num_ctx: int = 16384
    rag_top_k: int = 4
    stream_responses: bool = False
    edition: str = "pt"
    enable_eurollm: bool = False
    strict_edition_models: bool = False
    amalia_quant: str = "Q5_K_M"
    session_seconds: int = 3600
    retrieval_distance: float = 0.65  # Initial cosine-distance heuristic, NOT a probability.
    legacy_auth_enabled: bool = False  # Compatibility tests only; integrated UI uses LibreChat bearer.
    strict_tenant_membership: bool = False  # Require active tenant_memberships row per user when enabled.
    tenancy_mode: str = "single-tenant"
    enforce_admin_mfa: bool = False
    worker_tenant_ids: tuple[str, ...] = ()

    @property
    def namespace(self) -> str:
        return "ttd-" + self.org_id

    @classmethod
    def from_env(cls):
        secrets = {}
        for key in ("JWT_SECRET", "TTD_SERVICE_KEY", "TTD_ORG_ID"):
            value = os.environ.get(key, "").strip()
            if not value:
                raise RuntimeError(f"Configuração obrigatória em falta: {key}")
            secrets[key] = value
        for key in ("TTD_SERVICE_KEY", "TTD_ORG_ID"):
            if not re.fullmatch(r"[a-fA-F0-9]{32,128}", secrets[key]):
                raise RuntimeError(f"{key} deve ser hexadecimal aleatório com pelo menos 32 caracteres")
        def url(key, default):
            value = os.environ.get(key, default).rstrip("/")
            parsed = urlsplit(value)
            if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.username or parsed.query or parsed.fragment:
                raise RuntimeError(f"URL inválido: {key}")
            return value
        def port_number(key, default):
            raw = os.environ.get(key, str(default)).strip()
            try:
                value = int(raw)
            except ValueError:
                raise RuntimeError(f"Porto inválido: {key}") from None
            if not 1 <= value <= 65535:
                raise RuntimeError(f"Porto fora do intervalo permitido: {key}")
            return value
        tenancy_mode = os.environ.get("AEGISBOX_TENANCY_MODE", "single-tenant").strip().lower()
        if tenancy_mode not in {"single-tenant", "multi-tenant"}:
            raise RuntimeError("AEGISBOX_TENANCY_MODE deve ser single-tenant ou multi-tenant.")
        configured_strict = os.environ.get("AEGISBOX_STRICT_TENANT_MEMBERSHIP")
        if tenancy_mode == "multi-tenant" and configured_strict is not None and configured_strict.strip().lower() != "true":
            raise RuntimeError("Multi-tenant exige AEGISBOX_STRICT_TENANT_MEMBERSHIP=true.")
        if tenancy_mode == "single-tenant" and configured_strict is not None and configured_strict.strip().lower() == "true":
            raise RuntimeError("Membership estrita exige AEGISBOX_TENANCY_MODE=multi-tenant.")
        database_dsn = build_postgres_dsn()
        if tenancy_mode == "multi-tenant" and not database_dsn:
            raise RuntimeError("Multi-tenant exige PostgreSQL com papel runtime dedicado.")
        default_namespace = "ttd-" + secrets["TTD_ORG_ID"]
        if tenancy_mode == "multi-tenant":
            raw_tenants = os.environ.get("AEGISBOX_TENANT_IDS", "").split(",")
            worker_tenant_ids = tuple(dict.fromkeys(validate_tenant_id(x.strip()) for x in raw_tenants if x.strip()))
            if not worker_tenant_ids:
                raise RuntimeError("Multi-tenant exige AEGISBOX_TENANT_IDS para limitar o worker scanner.")
        else:
            worker_tenant_ids = (validate_tenant_id(default_namespace),)
        return cls(
            data_dir=Path(os.environ.get("DATA_DIR", "/data")),
            librechat_url=url("LIBRECHAT_URL", "http://api:3080"),
            rag_url=url("RAG_URL", "http://rag_api:8000"),
            ollama_url=url("OLLAMA_URL", "http://ollama:11434"),
            jwt_secret=secrets["JWT_SECRET"], service_key=secrets["TTD_SERVICE_KEY"],
            org_id=secrets["TTD_ORG_ID"],
            admin_ids=frozenset(x.strip() for x in os.environ.get("TTD_ADMIN_USER_IDS", "").split(",") if x.strip()),
            public_url=url("TTD_PUBLIC_URL", "http://localhost:3080"),
            librechat_public_url=url("LIBRECHAT_PUBLIC_URL", "http://localhost:3080"),
            chat_model=os.environ.get("CHAT_MODEL", "cliente-ia:4b"),
            embedding_model=os.environ.get("EMBEDDINGS_MODEL", "bge-m3:567m").strip() or "bge-m3:567m",
            collection_name=os.environ.get("COLLECTION_NAME", "ia_box_bgem3_v1").strip() or "ia_box_bgem3_v1",
            mongodb_host=os.environ.get("MONGODB_HOST", "mongodb").strip() or "mongodb",
            mongodb_port=port_number("MONGODB_PORT", 27017),
            postgres_host=os.environ.get("POSTGRES_HOST", os.environ.get("DB_HOST", "vectordb")).strip() or "vectordb",
            postgres_port=port_number("POSTGRES_PORT", 5432),
            tcp_probes_enabled=os.environ.get("CONTROL_CENTER_TCP_PROBES", "true").lower() != "false",
            extended_formats=os.environ.get("TTD_EXTENDED_FORMATS", "false").lower() == "true",
            aegisbox_db_dsn=database_dsn,
            deployment_profile=os.environ.get("AEGISBOX_DEPLOYMENT_PROFILE", "unconfigured").strip() or "unconfigured",
            knowledge_worker_concurrency=max(1, min(int(os.environ.get("AEGISBOX_KNOWLEDGE_WORKER_CONCURRENCY", "1")), 4)),
            graph_max_depth=max(1, min(int(os.environ.get("AEGISBOX_GRAPH_MAX_DEPTH", "4")), 4)),
            auto_extract_knowledge=os.environ.get("AEGISBOX_AUTO_EXTRACT_KNOWLEDGE", "true").lower() == "true",
            adaptive_ingestion_enabled=os.environ.get("AEGISBOX_ADAPTIVE_INGESTION", "true").lower() == "true",
            read_only_mode=os.environ.get("AEGISBOX_READ_ONLY_MODE", "false").strip().lower() == "true",
            start_worker=os.environ.get("AEGISBOX_START_WORKER", "true").strip().lower() == "true",
            adaptive_ingestion_profile=(
                os.environ.get("AEGISBOX_INGESTION_PROFILE", "").strip()
                or os.environ.get("AEGISBOX_DEPLOYMENT_PROFILE", "economy").strip()
                or "economy"
            ),
            max_file_bytes=max(1, min(int(os.environ.get("TTD_MAX_FILE_MB", "10")), 100)) * 1024 * 1024,
            max_documents=max(50, min(int(os.environ.get("TTD_MAX_DOCUMENTS", "200")), 5000)),
            ollama_num_ctx=max(2048, min(int(os.environ.get("OLLAMA_NUM_CTX", "4096")), 16384)),
            ollama_num_predict=max(256, min(int(os.environ.get("OLLAMA_NUM_PREDICT", "512")), 2048)),
            refinement_num_ctx=max(
                4096,
                min(
                    int(
                        os.environ.get("AEGISBOX_REFINEMENT_NUM_CTX", "").strip()
                        or (
                            "8192"
                            if (os.environ.get("AEGISBOX_DEPLOYMENT_PROFILE", "mid_32gb").strip().lower().replace("-", "_") == "entry_16gb")
                            else "16384"
                        )
                    ),
                    32768,
                ),
            ),
            rag_top_k=max(2, min(int(os.environ.get("RAG_TOP_K", "4")), 8)),
            stream_responses=os.environ.get("TTD_TRUE_STREAMING", "false").strip().lower() == "true",
            edition=normalize_edition(os.environ.get("AEGISBOX_EDITION", "pt")),
            enable_eurollm=os.environ.get("AEGISBOX_ENABLE_EUROLLM", "false").strip().lower() == "true",
            strict_edition_models=(
                ("AEGISBOX_EDITION" in os.environ)
                or os.environ.get("AEGISBOX_STRICT_EDITION_MODELS", "false").strip().lower() == "true"
            ),
            amalia_quant=(
                os.environ.get("AMALIA_QUANT", "").strip().upper()
                or default_quant_for_profile(os.environ.get("AEGISBOX_DEPLOYMENT_PROFILE", "mid_32gb"))
            ),
            legacy_auth_enabled=os.environ.get("TTD_ENABLE_LEGACY_AUTH", "false").lower() == "true",
            strict_tenant_membership=tenancy_mode == "multi-tenant",
            tenancy_mode=tenancy_mode,
            worker_tenant_ids=worker_tenant_ids,
            enforce_admin_mfa=os.environ.get("AEGISBOX_ENFORCE_ADMIN_MFA", "false").strip().lower() == "true",
        )
