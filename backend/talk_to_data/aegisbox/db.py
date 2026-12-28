"""Versioned PostgreSQL `aegisbox_security` repository with FORCE RLS + SQLite multi-tenant fallback.

Strictly isolated from LibreChat MongoDB and Talk to Data's `catalog.sqlite3`.
Global/system tables (shared read-only or host-level): `schema_migrations`, `scanners`, `compliance_frameworks`.
Tenant-owned tables (13, protected with `tenant_id` + PostgreSQL FORCE RLS):
`assets`, `scan_jobs`, `sbom_artifacts`, `findings`, `findings_history`, `correlations`,
`ai_assessments`, `ai_assessment_cases`, `compliance_controls`, `compliance_evidence`,
`sovereignty_records`, `audit_events`, `platform_config`.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import threading
import uuid
from urllib.parse import quote

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover - optional only until requirements updated
    psycopg = None
    dict_row = None

from ..tenancy import TenantIsolationError, TenantRepository, validate_tenant_id


SCHEMA_NAME = "aegisbox_security"
CURRENT_MIGRATION_VERSION = 6

GLOBAL_TABLES = frozenset({"schema_migrations", "scanners", "compliance_frameworks"})
TENANT_OWNED_TABLES = (
    "assets",
    "scan_jobs",
    "sbom_artifacts",
    "findings",
    "findings_history",
    "correlations",
    "ai_assessments",
    "ai_assessment_cases",
    "compliance_controls",
    "compliance_evidence",
    "sovereignty_records",
    "audit_events",
    "platform_config",
)
_MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def stable_id(prefix: str, *parts: str) -> str:
    raw = "|".join(str(p or "") for p in parts)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f"{prefix}-{digest}"


def build_postgres_dsn() -> str | None:
    """Resolve an explicitly configured runtime DSN; never inherit bootstrap credentials."""
    explicit = os.environ.get("AEGISBOX_DB_DSN", "").strip()
    if explicit:
        return explicit

    app_user = os.environ.get("AEGISBOX_APP_DB_USER", "").strip()
    app_password = os.environ.get("AEGISBOX_APP_DB_PASSWORD", "").strip()
    pg_requested = os.environ.get("AEGISBOX_REQUIRE_POSTGRES", "false").strip().lower() == "true" or any(
        os.environ.get(key, "").strip()
        for key in ("POSTGRES_DB", "POSTGRES_HOST", "POSTGRES_PASSWORD", "POSTGRES_USER", "DB_HOST")
    )
    if not app_user and not app_password:
        if pg_requested:
            raise RuntimeError("PostgreSQL runtime exige AEGISBOX_APP_DB_USER e AEGISBOX_APP_DB_PASSWORD.")
        return None
    if not app_user or not app_password:
        raise RuntimeError("Configuração incompleta: indique AEGISBOX_APP_DB_USER e AEGISBOX_APP_DB_PASSWORD.")

    db_name = os.environ.get("POSTGRES_DB", "").strip()
    if not db_name:
        raise RuntimeError("POSTGRES_DB é obrigatório quando PostgreSQL runtime está configurado.")
    host = os.environ.get("POSTGRES_HOST", os.environ.get("DB_HOST", "vectordb")).strip() or "vectordb"
    port = os.environ.get("POSTGRES_PORT", "5432").strip() or "5432"
    return f"postgresql://{quote(app_user, safe='')}:{quote(app_password, safe='')}@{host}:{port}/{quote(db_name, safe='')}"


SECURITY_RLS_TABLES = TENANT_OWNED_TABLES
KNOWLEDGE_RLS_TABLES = (
    "knowledge_entities", "knowledge_relationships", "knowledge_facts", "knowledge_evidence",
    "knowledge_versions", "knowledge_extraction_jobs", "document_intelligence_jobs",
    "document_intelligence_findings", "ingestion_documents", "semantic_units", "retrieval_chunks",
    "embedding_cache", "adaptive_ingestion_jobs",
)


def verify_runtime_role(
    dsn: str,
    *,
    schema: str,
    tables: tuple[str, ...],
    minimum_version: int,
    role_kind: str = "app",
    check_membership: bool = False,
    read_only: bool = False,
) -> None:
    """Fail closed unless a non-owner, non-admin runtime role sees forced fail-closed RLS."""
    if psycopg is None:
        raise RuntimeError("psycopg é obrigatório para validar o papel PostgreSQL runtime.")
    if schema not in {SCHEMA_NAME, "aegisbox_knowledge"} or role_kind not in {"app", "scanner"}:
        raise RuntimeError("Validação de papel runtime recebeu um schema ou perfil inválido.")
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT oid, rolcanlogin, rolsuper, rolbypassrls, rolinherit FROM pg_roles WHERE rolname = current_user")
            role = cur.fetchone()
            if not role or not role["rolcanlogin"] or role["rolsuper"] or role["rolbypassrls"] or role["rolinherit"]:
                raise RuntimeError("O papel PostgreSQL runtime deve ser LOGIN, NOSUPERUSER, NOBYPASSRLS e NOINHERIT.")
            cur.execute("SELECT count(*) AS n FROM pg_auth_members WHERE member = %s", (role["oid"],))
            if int(cur.fetchone()["n"]):
                raise RuntimeError("O papel PostgreSQL runtime não pode herdar memberships de outros papéis.")
            cur.execute(
                "SELECT count(*) AS n FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner "
                "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE r.oid = %s AND c.relkind IN ('r','p')",
                (role["oid"],),
            )
            if int(cur.fetchone()["n"]):
                raise RuntimeError("O papel PostgreSQL runtime não pode ser proprietário de tabelas.")
            cur.execute(
                "SELECT COALESCE(MAX(version), 0) AS v FROM " + schema + ".schema_migrations"
            )
            if int(cur.fetchone()["v"]) < minimum_version:
                raise RuntimeError(f"Migration runtime insuficiente em {schema}; execute o runner controlado.")
            cur.execute(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, p.policyname, p.cmd, p.qual, p.with_check "
                "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "LEFT JOIN pg_policies p ON p.schemaname = n.nspname AND p.tablename = c.relname "
                "WHERE n.nspname = %s AND c.relname = ANY(%s) AND c.relkind IN ('r','p') ORDER BY c.relname",
                (schema, list(tables)),
            )
            rows = cur.fetchall()
            by_table = {}
            for row in rows:
                by_table.setdefault(row["relname"], []).append(row)
            if set(by_table) != set(tables):
                raise RuntimeError(f"Schema runtime incompleto em {schema}; faltam tabelas tenant-owned.")
            for table, policies in by_table.items():
                if len(policies) != 1:
                    raise RuntimeError(f"Políticas RLS ambíguas em {schema}.{table}; fail closed.")
                row = policies[0]
                if not row["relrowsecurity"] or not row["relforcerowsecurity"]:
                    raise RuntimeError(f"RLS não está ENABLE + FORCE em {schema}.{table}.")
                if row["cmd"] != "ALL" or "app.current_tenant_id" not in (row["qual"] or "") or "app.current_tenant_id" not in (row["with_check"] or ""):
                    raise RuntimeError(f"Política RLS não é fail-closed em {schema}.{table}.")

            expected_schema = "aegisbox_knowledge" if role_kind == "app" else None
            if expected_schema:
                cur.execute("SELECT has_schema_privilege(current_user, %s, 'USAGE') AS allowed", (expected_schema,))
                if not cur.fetchone()["allowed"]:
                    raise RuntimeError("Papel da API sem USAGE no schema de knowledge.")
            elif schema == SCHEMA_NAME:
                cur.execute("SELECT has_schema_privilege(current_user, 'aegisbox_knowledge', 'USAGE') AS allowed")
                if cur.fetchone()["allowed"]:
                    raise RuntimeError("Papel scanner não deve aceder ao schema aegisbox_knowledge.")

            table_grants = {}
            if read_only and role_kind == "app":
                table_grants = {name: ("SELECT",) for name in tables}
                table_grants["schema_migrations"] = ("SELECT",)
                if schema == SCHEMA_NAME:
                    table_grants.update({"scanners": ("SELECT",), "compliance_frameworks": ("SELECT",)})
                    if check_membership:
                        table_grants["tenant_memberships"] = ("SELECT",)
            elif schema == SCHEMA_NAME and role_kind == "app":
                table_grants = {name: ("SELECT", "INSERT", "UPDATE", "DELETE") for name in tables}
                table_grants.update({"schema_migrations": ("SELECT",), "scanners": ("SELECT",), "compliance_frameworks": ("SELECT",)})
                if check_membership:
                    table_grants["tenant_memberships"] = ("SELECT",)
            elif schema == SCHEMA_NAME:
                scanner_tables = {"assets", "scan_jobs", "sbom_artifacts", "findings", "findings_history", "correlations", "audit_events"}
                table_grants = {name: ("SELECT", "INSERT", "UPDATE", "DELETE") for name in tables if name in scanner_tables}
                table_grants.update({"schema_migrations": ("SELECT",), "scanners": ("SELECT", "INSERT", "UPDATE")})
            else:
                table_grants = {name: ("SELECT", "INSERT", "UPDATE", "DELETE") for name in tables}
                table_grants["schema_migrations"] = ("SELECT",)
            for table, privileges in table_grants.items():
                relation = f"{schema}.{table}"
                for privilege in privileges:
                    cur.execute("SELECT has_table_privilege(current_user, %s, %s) AS allowed", (relation, privilege))
                    if not cur.fetchone()["allowed"]:
                        raise RuntimeError(f"Privilégio runtime obrigatório em falta: {schema}.{table} {privilege}.")
            if schema == SCHEMA_NAME and read_only and role_kind == "app":
                read_only_tables = set(tables) | {"schema_migrations", "scanners", "compliance_frameworks", "tenant_memberships"}
                denied = [(table, p) for table in read_only_tables for p in ("INSERT", "UPDATE", "DELETE", "TRUNCATE")]
            elif schema == SCHEMA_NAME:
                denied = [("schema_migrations", p) for p in ("INSERT", "UPDATE", "DELETE")]
                denied.extend(("scanners", p) for p in (("INSERT", "UPDATE", "DELETE") if role_kind == "app" else ("DELETE",)))
                denied.extend(("compliance_frameworks", p) for p in ("SELECT", "INSERT", "UPDATE", "DELETE") if role_kind == "scanner")
                denied.extend(("compliance_frameworks", p) for p in ("INSERT", "UPDATE", "DELETE") if role_kind == "app")
                denied.extend(("tenant_memberships", p) for p in (("SELECT", "INSERT", "UPDATE", "DELETE") if role_kind == "scanner" else ("INSERT", "UPDATE", "DELETE")))
                if role_kind == "scanner":
                    scanner_tables = {"assets", "scan_jobs", "sbom_artifacts", "findings", "findings_history", "correlations", "audit_events"}
                    denied.extend((table, privilege) for table in set(tables) - scanner_tables for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"))
                for table, privilege in denied:
                    cur.execute("SELECT has_table_privilege(current_user, %s, %s) AS allowed", (f"{schema}.{table}", privilege))
                    if cur.fetchone()["allowed"]:
                        raise RuntimeError(f"Privilégio global excessivo no runtime: {schema}.{table} {privilege}.")

                if check_membership:
                    cur.execute(
                        "SELECT c.relrowsecurity, c.relforcerowsecurity, p.policyname, p.cmd, p.qual "
                        "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                        "LEFT JOIN pg_policies p ON p.schemaname=n.nspname AND p.tablename=c.relname "
                        "WHERE n.nspname=%s AND c.relname='tenant_memberships' AND c.relkind IN ('r','p')",
                        (schema,),
                    )
                    membership_policies = cur.fetchall()
                    if (len(membership_policies) != 1 or not membership_policies[0]["relrowsecurity"]
                            or not membership_policies[0]["relforcerowsecurity"]
                            or membership_policies[0]["cmd"] != "SELECT"
                            or "app.current_user_id" not in (membership_policies[0]["qual"] or "")):
                        raise RuntimeError("tenant_memberships não tem RLS self-read fail-closed.")


_PG_DDL = [
    f"CREATE SCHEMA IF NOT EXISTS {SCHEMA_NAME}",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.schema_migrations (
        version INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        applied_at TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.assets (
        asset_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        asset_type TEXT NOT NULL,
        target_ref TEXT NOT NULL,
        criticality TEXT NOT NULL DEFAULT 'unconfigured',
        exposure TEXT NOT NULL DEFAULT 'unknown',
        owner TEXT NOT NULL DEFAULT 'unassigned',
        metadata_json TEXT NOT NULL DEFAULT '{{}}',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.scanners (
        scanner_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        category TEXT NOT NULL,
        deployment_class TEXT NOT NULL,
        min_ram_gb REAL NOT NULL,
        installed INTEGER NOT NULL DEFAULT 0,
        version TEXT,
        ready INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL,
        license TEXT NOT NULL,
        upstream_url TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '',
        checked_at TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.scan_jobs (
        job_id TEXT PRIMARY KEY,
        scanner_id TEXT NOT NULL,
        target_id TEXT NOT NULL,
        target_path TEXT NOT NULL,
        status TEXT NOT NULL,
        requested_by TEXT NOT NULL,
        correlation_id TEXT NOT NULL,
        scanner_version TEXT,
        started_at TEXT,
        finished_at TEXT,
        duration_ms INTEGER,
        findings_count INTEGER NOT NULL DEFAULT 0,
        summary_json TEXT NOT NULL DEFAULT '{{}}',
        error TEXT,
        created_at TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.sbom_artifacts (
        sbom_id TEXT PRIMARY KEY,
        job_id TEXT NOT NULL,
        asset_id TEXT NOT NULL,
        scanner_id TEXT NOT NULL,
        scanner_version TEXT,
        format TEXT NOT NULL,
        artifact_path TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        component_count INTEGER NOT NULL DEFAULT 0,
        components_json TEXT NOT NULL DEFAULT '[]',
        licenses_json TEXT NOT NULL DEFAULT '{{}}',
        created_at TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.findings (
        finding_id TEXT PRIMARY KEY,
        fingerprint TEXT NOT NULL UNIQUE,
        asset_id TEXT NOT NULL,
        scanner_id TEXT NOT NULL,
        scanner_version TEXT,
        job_id TEXT NOT NULL,
        category TEXT NOT NULL,
        rule_id TEXT NOT NULL,
        cve_id TEXT,
        package_name TEXT,
        installed_version TEXT,
        fixed_version TEXT,
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        severity TEXT NOT NULL,
        cvss_score REAL,
        kev_known TEXT NOT NULL DEFAULT 'unknown',
        fix_available INTEGER NOT NULL DEFAULT 0,
        priority_score REAL NOT NULL DEFAULT 0.0,
        risk_factors_json TEXT NOT NULL DEFAULT '{{}}',
        evidence_json TEXT NOT NULL DEFAULT '{{}}',
        remediation_status TEXT NOT NULL DEFAULT 'open',
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL,
        seen_count INTEGER NOT NULL DEFAULT 1,
        resolved_at TEXT
    )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.findings_history (
        history_id TEXT PRIMARY KEY,
        finding_id TEXT NOT NULL,
        fingerprint TEXT NOT NULL,
        job_id TEXT NOT NULL,
        scanner_id TEXT NOT NULL,
        event_type TEXT NOT NULL,
        old_status TEXT,
        new_status TEXT,
        actor_id TEXT,
        note TEXT,
        recorded_at TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.correlations (
        correlation_id TEXT PRIMARY KEY,
        rule_id TEXT NOT NULL,
        title TEXT NOT NULL,
        severity TEXT NOT NULL,
        asset_id TEXT,
        finding_ids_json TEXT NOT NULL,
        factors_json TEXT NOT NULL,
        recommendation TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.ai_assessments (
        assessment_id TEXT PRIMARY KEY,
        target_model TEXT NOT NULL,
        target_rag_collection TEXT,
        status TEXT NOT NULL,
        requested_by TEXT NOT NULL,
        correlation_id TEXT NOT NULL,
        total_cases INTEGER NOT NULL DEFAULT 0,
        passed_cases INTEGER NOT NULL DEFAULT 0,
        failed_cases INTEGER NOT NULL DEFAULT 0,
        error_cases INTEGER NOT NULL DEFAULT 0,
        summary_json TEXT NOT NULL DEFAULT '{{}}',
        started_at TEXT NOT NULL,
        finished_at TEXT
    )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.ai_assessment_cases (
        case_record_id TEXT PRIMARY KEY,
        assessment_id TEXT NOT NULL,
        case_id TEXT NOT NULL,
        title TEXT NOT NULL,
        owasp_2026_id TEXT NOT NULL,
        owasp_2026_name TEXT NOT NULL,
        atlas_technique TEXT NOT NULL,
        expected_behavior TEXT NOT NULL,
        observed_behavior TEXT NOT NULL,
        result TEXT NOT NULL,
        severity TEXT NOT NULL,
        evidence_json TEXT NOT NULL DEFAULT '{{}}',
        recommendation TEXT NOT NULL,
        executed_at TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.compliance_frameworks (
        framework_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        version TEXT NOT NULL,
        jurisdiction TEXT NOT NULL,
        category TEXT NOT NULL,
        status TEXT NOT NULL,
        description TEXT NOT NULL,
        disclaimer TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.compliance_controls (
        control_id TEXT PRIMARY KEY,
        framework_id TEXT NOT NULL,
        code TEXT NOT NULL,
        title TEXT NOT NULL,
        domain TEXT NOT NULL,
        requirement_summary TEXT NOT NULL,
        assessment_status TEXT NOT NULL DEFAULT 'not_assessed',
        human_review_required INTEGER NOT NULL DEFAULT 1,
        reviewer_id TEXT,
        reviewed_at TEXT,
        gaps_text TEXT NOT NULL DEFAULT '',
        remediation_action TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.compliance_evidence (
        evidence_id TEXT PRIMARY KEY,
        control_id TEXT NOT NULL,
        evidence_type TEXT NOT NULL,
        title TEXT NOT NULL,
        reference TEXT NOT NULL,
        submitted_by TEXT NOT NULL,
        notes TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.sovereignty_records (
        record_id TEXT PRIMARY KEY,
        pillar TEXT NOT NULL,
        name TEXT NOT NULL,
        provider_or_publisher TEXT NOT NULL,
        jurisdiction TEXT NOT NULL DEFAULT 'unknown',
        residency TEXT NOT NULL DEFAULT 'unknown',
        control_classification TEXT NOT NULL DEFAULT 'unverified',
        license TEXT NOT NULL DEFAULT 'unknown',
        dependency_type TEXT NOT NULL DEFAULT 'unknown',
        verification_status TEXT NOT NULL DEFAULT 'unverified',
        evidence_note TEXT NOT NULL DEFAULT '',
        metadata_json TEXT NOT NULL DEFAULT '{{}}',
        updated_at TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.audit_events (
        event_id TEXT PRIMARY KEY,
        source TEXT NOT NULL,
        category TEXT NOT NULL,
        action TEXT NOT NULL,
        resource TEXT NOT NULL,
        actor_id TEXT,
        result TEXT NOT NULL,
        correlation_id TEXT NOT NULL,
        metadata_json TEXT NOT NULL DEFAULT '{{}}',
        created_at TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA_NAME}.platform_config (
        config_key TEXT PRIMARY KEY,
        value_json TEXT NOT NULL,
        updated_by TEXT,
        updated_at TEXT NOT NULL
    )""",
]


_SQLITE_MULTI_DDL = [
    """CREATE TABLE IF NOT EXISTS schema_migrations (
        version INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        applied_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS tenant_memberships (
        user_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'USER',
        status TEXT NOT NULL DEFAULT 'active',
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS assets (
        tenant_id TEXT NOT NULL DEFAULT 'default',
        asset_id TEXT NOT NULL,
        name TEXT NOT NULL,
        asset_type TEXT NOT NULL,
        target_ref TEXT NOT NULL,
        criticality TEXT NOT NULL DEFAULT 'unconfigured',
        exposure TEXT NOT NULL DEFAULT 'unknown',
        owner TEXT NOT NULL DEFAULT 'unassigned',
        metadata_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (tenant_id, asset_id)
    )""",
    """CREATE TABLE IF NOT EXISTS scanners (
        scanner_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        category TEXT NOT NULL,
        deployment_class TEXT NOT NULL,
        min_ram_gb REAL NOT NULL,
        installed INTEGER NOT NULL DEFAULT 0,
        version TEXT,
        ready INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL,
        license TEXT NOT NULL,
        upstream_url TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '',
        checked_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS scan_jobs (
        job_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL DEFAULT 'default',
        scanner_id TEXT NOT NULL,
        target_id TEXT NOT NULL,
        target_path TEXT NOT NULL,
        status TEXT NOT NULL,
        requested_by TEXT NOT NULL,
        correlation_id TEXT NOT NULL,
        scanner_version TEXT,
        started_at TEXT,
        finished_at TEXT,
        duration_ms INTEGER,
        findings_count INTEGER NOT NULL DEFAULT 0,
        summary_json TEXT NOT NULL DEFAULT '{}',
        error TEXT,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS sbom_artifacts (
        sbom_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL DEFAULT 'default',
        job_id TEXT NOT NULL,
        asset_id TEXT NOT NULL,
        scanner_id TEXT NOT NULL,
        scanner_version TEXT,
        format TEXT NOT NULL,
        artifact_path TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        component_count INTEGER NOT NULL DEFAULT 0,
        components_json TEXT NOT NULL DEFAULT '[]',
        licenses_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS findings (
        finding_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL DEFAULT 'default',
        fingerprint TEXT NOT NULL,
        asset_id TEXT NOT NULL,
        scanner_id TEXT NOT NULL,
        scanner_version TEXT,
        job_id TEXT NOT NULL,
        category TEXT NOT NULL,
        rule_id TEXT NOT NULL,
        cve_id TEXT,
        package_name TEXT,
        installed_version TEXT,
        fixed_version TEXT,
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        severity TEXT NOT NULL,
        cvss_score REAL,
        kev_known TEXT NOT NULL DEFAULT 'unknown',
        fix_available INTEGER NOT NULL DEFAULT 0,
        priority_score REAL NOT NULL DEFAULT 0.0,
        risk_factors_json TEXT NOT NULL DEFAULT '{}',
        evidence_json TEXT NOT NULL DEFAULT '{}',
        remediation_status TEXT NOT NULL DEFAULT 'open',
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL,
        seen_count INTEGER NOT NULL DEFAULT 1,
        resolved_at TEXT,
        UNIQUE (tenant_id, fingerprint)
    )""",
    """CREATE TABLE IF NOT EXISTS findings_history (
        history_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL DEFAULT 'default',
        finding_id TEXT NOT NULL,
        fingerprint TEXT NOT NULL,
        job_id TEXT NOT NULL,
        scanner_id TEXT NOT NULL,
        event_type TEXT NOT NULL,
        old_status TEXT,
        new_status TEXT,
        actor_id TEXT,
        note TEXT,
        recorded_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS correlations (
        correlation_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL DEFAULT 'default',
        rule_id TEXT NOT NULL,
        title TEXT NOT NULL,
        severity TEXT NOT NULL,
        asset_id TEXT,
        finding_ids_json TEXT NOT NULL,
        factors_json TEXT NOT NULL,
        recommendation TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS ai_assessments (
        assessment_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL DEFAULT 'default',
        target_model TEXT NOT NULL,
        target_rag_collection TEXT,
        status TEXT NOT NULL,
        requested_by TEXT NOT NULL,
        correlation_id TEXT NOT NULL,
        total_cases INTEGER NOT NULL DEFAULT 0,
        passed_cases INTEGER NOT NULL DEFAULT 0,
        failed_cases INTEGER NOT NULL DEFAULT 0,
        error_cases INTEGER NOT NULL DEFAULT 0,
        summary_json TEXT NOT NULL DEFAULT '{}',
        started_at TEXT NOT NULL,
        finished_at TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS ai_assessment_cases (
        case_record_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL DEFAULT 'default',
        assessment_id TEXT NOT NULL,
        case_id TEXT NOT NULL,
        title TEXT NOT NULL,
        owasp_2026_id TEXT NOT NULL,
        owasp_2026_name TEXT NOT NULL,
        atlas_technique TEXT NOT NULL,
        expected_behavior TEXT NOT NULL,
        observed_behavior TEXT NOT NULL,
        result TEXT NOT NULL,
        severity TEXT NOT NULL,
        evidence_json TEXT NOT NULL DEFAULT '{}',
        recommendation TEXT NOT NULL,
        executed_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS compliance_frameworks (
        framework_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        version TEXT NOT NULL,
        jurisdiction TEXT NOT NULL,
        category TEXT NOT NULL,
        status TEXT NOT NULL,
        description TEXT NOT NULL,
        disclaimer TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS compliance_controls (
        tenant_id TEXT NOT NULL DEFAULT 'default',
        control_id TEXT NOT NULL,
        framework_id TEXT NOT NULL,
        code TEXT NOT NULL,
        title TEXT NOT NULL,
        domain TEXT NOT NULL,
        requirement_summary TEXT NOT NULL,
        assessment_status TEXT NOT NULL DEFAULT 'not_assessed',
        human_review_required INTEGER NOT NULL DEFAULT 1,
        reviewer_id TEXT,
        reviewed_at TEXT,
        gaps_text TEXT NOT NULL DEFAULT '',
        remediation_action TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL,
        PRIMARY KEY (tenant_id, control_id),
        UNIQUE (tenant_id, framework_id, code)
    )""",
    """CREATE TABLE IF NOT EXISTS compliance_evidence (
        evidence_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL DEFAULT 'default',
        control_id TEXT NOT NULL,
        evidence_type TEXT NOT NULL,
        title TEXT NOT NULL,
        reference TEXT NOT NULL,
        submitted_by TEXT NOT NULL,
        notes TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS sovereignty_records (
        tenant_id TEXT NOT NULL DEFAULT 'default',
        record_id TEXT NOT NULL,
        pillar TEXT NOT NULL,
        name TEXT NOT NULL,
        provider_or_publisher TEXT NOT NULL,
        jurisdiction TEXT NOT NULL DEFAULT 'unknown',
        residency TEXT NOT NULL DEFAULT 'unknown',
        control_classification TEXT NOT NULL DEFAULT 'unverified',
        license TEXT NOT NULL DEFAULT 'unknown',
        dependency_type TEXT NOT NULL DEFAULT 'unknown',
        verification_status TEXT NOT NULL DEFAULT 'unverified',
        evidence_note TEXT NOT NULL DEFAULT '',
        metadata_json TEXT NOT NULL DEFAULT '{}',
        updated_at TEXT NOT NULL,
        PRIMARY KEY (tenant_id, record_id)
    )""",
    """CREATE TABLE IF NOT EXISTS audit_events (
        event_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL DEFAULT 'default',
        source TEXT NOT NULL,
        category TEXT NOT NULL,
        action TEXT NOT NULL,
        resource TEXT NOT NULL,
        actor_id TEXT,
        result TEXT NOT NULL,
        correlation_id TEXT NOT NULL,
        metadata_json TEXT NOT NULL DEFAULT '{}',
        prev_hash TEXT,
        event_hash TEXT,
        chain_seq INTEGER,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS platform_config (
        tenant_id TEXT NOT NULL DEFAULT 'default',
        config_key TEXT NOT NULL,
        value_json TEXT NOT NULL,
        updated_by TEXT,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (tenant_id, config_key)
    )""",
]


class SecurityRepository:
    """Thread-safe repository persisting AegisBox modules into PostgreSQL (with FORCE RLS) or SQLite."""

    def __init__(
        self,
        *,
        dsn: str | None = None,
        sqlite_path: Path | None = None,
        default_tenant_id: str | None = "default",
        migrate_on_startup: bool = False,
        role_kind: str | None = None,
        read_only: bool = False,
    ):
        self.dsn = dsn
        self.sqlite_path = sqlite_path
        self.default_tenant_id = validate_tenant_id(default_tenant_id) if default_tenant_id is not None else None
        self.read_only = bool(read_only)
        self._lock = threading.RLock()
        self._sqlite_conn: sqlite3.Connection | None = None
        if self.read_only and not self.dsn:
            raise RuntimeError("O papel runtime read-only exige PostgreSQL; SQLite não pode ser migrado neste modo.")
        if self.dsn:
            if psycopg is None:
                raise RuntimeError("psycopg is required when AEGISBOX_DB_DSN is configured")
            self.backend = "postgresql"
        else:
            if not sqlite_path:
                raise ValueError("sqlite_path is required when PostgreSQL DSN is unset")
            self.backend = "sqlite"
            sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            self._sqlite_conn = sqlite3.connect(sqlite_path, check_same_thread=False)
            self._sqlite_conn.row_factory = sqlite3.Row
            self._sqlite_conn.execute("PRAGMA journal_mode=WAL")
        if self.backend == "postgresql":
            if migrate_on_startup:
                raise RuntimeError("Migrations PostgreSQL só podem correr pelo runner administrativo controlado.")
            self.role_kind = (role_kind or os.environ.get("AEGISBOX_DB_ROLE_KIND", "app")).strip().lower()
            verify_runtime_role(
                self.dsn,
                schema=SCHEMA_NAME,
                tables=SECURITY_RLS_TABLES,
                minimum_version=CURRENT_MIGRATION_VERSION,
                role_kind=self.role_kind,
                check_membership=self.role_kind == "app",
                read_only=self.read_only,
            )
        else:
            if os.environ.get("AEGISBOX_REQUIRE_POSTGRES", "false").strip().lower() == "true":
                raise RuntimeError("PostgreSQL runtime é obrigatório; SQLite foi recusado pela configuração.")
            self.role_kind = "sqlite"
            self._migrate()

    def _resolve_tenant(self, tenant_id: str | None = None) -> str:
        raw = tenant_id if tenant_id is not None else self.default_tenant_id
        return validate_tenant_id(raw)

    def _tbl(self, name: str) -> str:
        return f"{SCHEMA_NAME}.{name}" if self.backend == "postgresql" else name

    def _ph(self, count: int) -> str:
        token = "%s" if self.backend == "postgresql" else "?"
        return ", ".join(token for _ in range(count))

    def _p(self) -> str:
        return "%s" if self.backend == "postgresql" else "?"

    @contextmanager
    def _cursor(self, tenant_id: str | None = None, *, require_tenant: bool = True):
        tid = self._resolve_tenant(tenant_id) if require_tenant else ""
        if self.backend == "postgresql":
            connect_options = "-c default_transaction_read_only=on" if self.read_only else ""
            connect_kwargs = {"options": connect_options} if connect_options else {}
            with psycopg.connect(self.dsn, row_factory=dict_row, **connect_kwargs) as conn:
                with TenantRepository.scoped_connection(conn, tid if require_tenant else None, require_tenant=require_tenant) as cur:
                    yield cur
        else:
            with self._lock:
                assert self._sqlite_conn is not None
                cur = self._sqlite_conn.cursor()
                try:
                    yield cur
                    self._sqlite_conn.commit()
                except Exception:
                    self._sqlite_conn.rollback()
                    raise

    def _fetchall(self, cur) -> list[dict]:
        return [dict(r) for r in cur.fetchall()]

    def _fetchone(self, cur) -> dict | None:
        row = cur.fetchone()
        return dict(row) if row is not None else None

    def _migrate(self):
        if self.backend == "postgresql":
            raise RuntimeError("Migrations PostgreSQL só podem correr pelo runner administrativo controlado.")
        else:
            with self._cursor(require_tenant=False) as cur:
                for stmt in _SQLITE_MULTI_DDL:
                    cur.execute(stmt)
                for tbl in TENANT_OWNED_TABLES:
                    cols = {r[1] for r in cur.execute(f"PRAGMA table_info({tbl})").fetchall()}
                    if "tenant_id" not in cols:
                        cur.execute(f"ALTER TABLE {tbl} ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'default'")
                audit_cols = {r[1] for r in cur.execute("PRAGMA table_info(audit_events)").fetchall()}
                for extra_col, col_type in (("prev_hash", "TEXT"), ("event_hash", "TEXT"), ("chain_seq", "INTEGER")):
                    if extra_col not in audit_cols:
                        cur.execute(f"ALTER TABLE audit_events ADD COLUMN {extra_col} {col_type}")
                unseq_rows = cur.execute(
                    "SELECT event_id, tenant_id FROM audit_events WHERE chain_seq IS NULL ORDER BY tenant_id ASC, created_at ASC, event_id ASC"
                ).fetchall()
                if unseq_rows:
                    max_by_tenant: dict[str, int] = {}
                    for r in cur.execute("SELECT tenant_id, COALESCE(MAX(chain_seq), 0) AS m FROM audit_events GROUP BY tenant_id").fetchall():
                        max_by_tenant[str(r[0])] = int(r[1] or 0)
                    for r in unseq_rows:
                        row_tid = str(r[1])
                        next_seq = max_by_tenant.get(row_tid, 0) + 1
                        max_by_tenant[row_tid] = next_seq
                        cur.execute("UPDATE audit_events SET chain_seq = ? WHERE event_id = ?", (next_seq, r[0]))
                cur.execute(
                    f"SELECT version FROM {self._tbl('schema_migrations')} WHERE version = ?",
                    (1,),
                )
                if cur.fetchone() is None:
                    cur.execute(
                        f"INSERT INTO {self._tbl('schema_migrations')} (version, name, applied_at) VALUES (?, ?, ?)",
                        (1, "initial_aegisbox_security_v1", utcnow_iso()),
                    )
                cur.execute(
                    f"SELECT version FROM {self._tbl('schema_migrations')} WHERE version = ?",
                    (CURRENT_MIGRATION_VERSION,),
                )
                if cur.fetchone() is None:
                    cur.execute(
                        f"INSERT INTO {self._tbl('schema_migrations')} (version, name, applied_at) VALUES (?, ?, ?)",
                        (CURRENT_MIGRATION_VERSION, "006_aegisbox_audit_chain_seq_up", utcnow_iso()),
                    )

    def get_tenant_membership(self, user_id: str) -> dict | None:
        if not isinstance(user_id, str) or not user_id.strip() or len(user_id) > 256 or "\x00" in user_id:
            raise TenantIsolationError("Identidade inválida para consulta de membership.")
        identity = user_id.strip()
        if self.backend == "postgresql":
            connect_options = "-c default_transaction_read_only=on" if self.read_only else ""
            connect_kwargs = {"options": connect_options} if connect_options else {}
            with psycopg.connect(self.dsn, row_factory=dict_row, **connect_kwargs) as conn:
                with TenantRepository.scoped_identity_connection(conn, identity) as cur:
                    cur.execute(
                        f"SELECT user_id, tenant_id, role, status FROM {self._tbl('tenant_memberships')} WHERE user_id = %s",
                        (identity,),
                    )
                    return self._fetchone(cur)
        with self._cursor(require_tenant=False) as cur:
            cur.execute("SELECT user_id, tenant_id, role, status FROM tenant_memberships WHERE user_id = ?", (identity,))
            return self._fetchone(cur)

    def close(self):
        if self._sqlite_conn is not None:
            with self._lock:
                self._sqlite_conn.close()
                self._sqlite_conn = None

    def schema_version(self) -> int:
        with self._cursor(require_tenant=False) as cur:
            cur.execute(f"SELECT MAX(version) AS v FROM {self._tbl('schema_migrations')}")
            row = self._fetchone(cur)
            return int(row["v"]) if row and row["v"] is not None else 0

    def upsert_asset(
        self,
        asset_id: str,
        name: str,
        asset_type: str,
        target_ref: str,
        *,
        criticality: str = "unconfigured",
        exposure: str = "unknown",
        metadata: dict | None = None,
        tenant_id: str | None = None,
    ):
        tid = self._resolve_tenant(tenant_id)
        now = utcnow_iso()
        meta_str = json.dumps(metadata or {}, ensure_ascii=False)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT asset_id FROM {self._tbl('assets')} WHERE tenant_id = {p} AND asset_id = {p}",
                (tid, asset_id),
            )
            if cur.fetchone():
                cur.execute(
                    f"UPDATE {self._tbl('assets')} SET name={p}, asset_type={p}, target_ref={p}, criticality={p}, exposure={p}, metadata_json={p}, updated_at={p} WHERE tenant_id={p} AND asset_id={p}",
                    (name, asset_type, target_ref, criticality, exposure, meta_str, now, tid, asset_id),
                )
            else:
                cur.execute(
                    f"INSERT INTO {self._tbl('assets')} (tenant_id, asset_id, name, asset_type, target_ref, criticality, exposure, owner, metadata_json, created_at, updated_at) VALUES ({self._ph(11)})",
                    (tid, asset_id, name, asset_type, target_ref, criticality, exposure, "admin", meta_str, now, now),
                )

    def list_assets(self, *, tenant_id: str | None = None) -> list[dict]:
        tid = self._resolve_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(f"SELECT * FROM {self._tbl('assets')} WHERE tenant_id = {p} ORDER BY name ASC", (tid,))
            rows = self._fetchall(cur)
            for r in rows:
                r["metadata"] = json.loads(r.pop("metadata_json", "{}") or "{}")
            return rows

    def upsert_scanner(self, record: dict):
        p = self._p()
        with self._cursor(require_tenant=False) as cur:
            cur.execute(f"SELECT scanner_id FROM {self._tbl('scanners')} WHERE scanner_id = {p}", (record["scanner_id"],))
            vals = (
                record["name"],
                record["category"],
                record["deployment_class"],
                float(record["min_ram_gb"]),
                1 if record["installed"] else 0,
                record.get("version"),
                1 if record["ready"] else 0,
                record["status"],
                record["license"],
                record["upstream_url"],
                record.get("detail", ""),
                record["checked_at"],
                record["scanner_id"],
            )
            if cur.fetchone():
                cur.execute(
                    f"UPDATE {self._tbl('scanners')} SET name={p}, category={p}, deployment_class={p}, min_ram_gb={p}, installed={p}, version={p}, ready={p}, status={p}, license={p}, upstream_url={p}, detail={p}, checked_at={p} WHERE scanner_id={p}",
                    vals,
                )
            else:
                cur.execute(
                    f"INSERT INTO {self._tbl('scanners')} (scanner_id, name, category, deployment_class, min_ram_gb, installed, version, ready, status, license, upstream_url, detail, checked_at) VALUES ({self._ph(13)})",
                    (
                        record["scanner_id"],
                        record["name"],
                        record["category"],
                        record["deployment_class"],
                        float(record["min_ram_gb"]),
                        1 if record["installed"] else 0,
                        record.get("version"),
                        1 if record["ready"] else 0,
                        record["status"],
                        record["license"],
                        record["upstream_url"],
                        record.get("detail", ""),
                        record["checked_at"],
                    ),
                )

    def list_scanners(self) -> list[dict]:
        with self._cursor(require_tenant=False) as cur:
            cur.execute(f"SELECT * FROM {self._tbl('scanners')} ORDER BY scanner_id ASC")
            rows = self._fetchall(cur)
            for r in rows:
                r["installed"] = bool(r["installed"])
                r["ready"] = bool(r["ready"])
            return rows

    def create_scan_job(
        self,
        scanner_id: str,
        target_id: str,
        target_path: str,
        requested_by: str,
        correlation_id: str,
        *,
        tenant_id: str | None = None,
    ) -> dict:
        tid = self._resolve_tenant(tenant_id)
        job_id = "job-" + uuid.uuid4().hex[:16]
        now = utcnow_iso()
        with self._cursor(tid) as cur:
            cur.execute(
                f"INSERT INTO {self._tbl('scan_jobs')} (job_id, tenant_id, scanner_id, target_id, target_path, status, requested_by, correlation_id, created_at) VALUES ({self._ph(9)})",
                (job_id, tid, scanner_id, target_id, target_path, "queued", requested_by, correlation_id, now),
            )
        return self.get_scan_job(job_id, tenant_id=tid)

    def get_scan_job(self, job_id: str, *, tenant_id: str | None = None) -> dict | None:
        tid = self._resolve_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(f"SELECT * FROM {self._tbl('scan_jobs')} WHERE tenant_id = {p} AND job_id = {p}", (tid, job_id))
            row = self._fetchone(cur)
            if row:
                row["summary"] = json.loads(row.pop("summary_json", "{}") or "{}")
            return row

    def claim_next_scan_job(self, *, tenant_id: str | None = None) -> dict | None:
        tid = self._resolve_tenant(tenant_id)
        p = self._p()
        now = utcnow_iso()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT job_id, tenant_id FROM {self._tbl('scan_jobs')} WHERE tenant_id = {p} AND status = 'queued' ORDER BY created_at ASC LIMIT 1",
                (tid,),
            )
            row = self._fetchone(cur)
            if not row:
                return None
            cur.execute(
                f"UPDATE {self._tbl('scan_jobs')} SET status = 'running', started_at = {p} WHERE tenant_id = {p} AND job_id = {p} AND status = 'queued'",
                (now, tid, row["job_id"]),
            )
        return self.get_scan_job(row["job_id"], tenant_id=tid)

    def complete_scan_job(
        self,
        job_id: str,
        *,
        status: str,
        scanner_version: str | None,
        duration_ms: int,
        findings_count: int,
        summary: dict,
        error: str | None = None,
        tenant_id: str | None = None,
    ):
        tid = self._resolve_tenant(tenant_id)
        now = utcnow_iso()
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"UPDATE {self._tbl('scan_jobs')} SET status={p}, scanner_version={p}, finished_at={p}, duration_ms={p}, findings_count={p}, summary_json={p}, error={p} WHERE tenant_id={p} AND job_id={p}",
                (status, scanner_version, now, duration_ms, findings_count, json.dumps(summary, ensure_ascii=False), error, tid, job_id),
            )

    def list_scan_jobs(self, limit: int = 50, *, tenant_id: str | None = None) -> list[dict]:
        tid = self._resolve_tenant(tenant_id)
        bounded = max(1, min(int(limit), 200))
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('scan_jobs')} WHERE tenant_id = {p} ORDER BY created_at DESC LIMIT {p}",
                (tid, bounded),
            )
            rows = self._fetchall(cur)
            for r in rows:
                r["summary"] = json.loads(r.pop("summary_json", "{}") or "{}")
            return rows

    def save_sbom_artifact(
        self,
        *,
        job_id: str,
        asset_id: str,
        scanner_id: str,
        scanner_version: str | None,
        fmt: str,
        artifact_path: str,
        sha256: str,
        components: list[dict],
        licenses: dict[str, int],
        tenant_id: str | None = None,
    ) -> str:
        tid = self._resolve_tenant(tenant_id)
        sbom_id = "sbom-" + uuid.uuid4().hex[:16]
        now = utcnow_iso()
        with self._cursor(tid) as cur:
            cur.execute(
                f"INSERT INTO {self._tbl('sbom_artifacts')} (sbom_id, tenant_id, job_id, asset_id, scanner_id, scanner_version, format, artifact_path, sha256, component_count, components_json, licenses_json, created_at) VALUES ({self._ph(13)})",
                (
                    sbom_id,
                    tid,
                    job_id,
                    asset_id,
                    scanner_id,
                    scanner_version,
                    fmt,
                    artifact_path,
                    sha256,
                    len(components),
                    json.dumps(components, ensure_ascii=False),
                    json.dumps(licenses, ensure_ascii=False),
                    now,
                ),
            )
        return sbom_id

    def list_sbom_artifacts(
        self,
        *,
        asset_id: str | None = None,
        fmt: str | None = None,
        limit: int = 20,
        tenant_id: str | None = None,
    ) -> list[dict]:
        tid = self._resolve_tenant(tenant_id)
        bounded = max(1, min(int(limit), 100))
        p = self._p()
        clauses = [f"tenant_id = {p}"]
        params: list = [tid]
        if asset_id:
            clauses.append(f"asset_id = {p}")
            params.append(asset_id)
        if fmt:
            clauses.append(f"format = {p}")
            params.append(fmt)
        where = f"WHERE {' AND '.join(clauses)}"
        params.append(bounded)
        with self._cursor(tid) as cur:
            cur.execute(f"SELECT * FROM {self._tbl('sbom_artifacts')} {where} ORDER BY created_at DESC LIMIT {p}", tuple(params))
            rows = self._fetchall(cur)
            for r in rows:
                r["components"] = json.loads(r.pop("components_json", "[]") or "[]")
                r["licenses"] = json.loads(r.pop("licenses_json", "{}") or "{}")
            return rows

    def upsert_finding(self, finding: dict, *, tenant_id: str | None = None) -> tuple[str, bool]:
        tid = self._resolve_tenant(tenant_id if tenant_id is not None else finding.get("tenant_id"))
        now = utcnow_iso()
        p = self._p()
        fp = finding["fingerprint"]
        with self._cursor(tid) as cur:
            cur.execute(f"SELECT * FROM {self._tbl('findings')} WHERE tenant_id = {p} AND fingerprint = {p}", (tid, fp))
            existing = self._fetchone(cur)
            if existing:
                finding_id = existing["finding_id"]
                seen_count = int(existing["seen_count"]) + 1
                cur.execute(
                    f"UPDATE {self._tbl('findings')} SET job_id={p}, scanner_version={p}, cve_id=COALESCE({p}, cve_id), severity={p}, cvss_score={p}, kev_known={p}, fix_available={p}, fixed_version={p}, priority_score={p}, risk_factors_json={p}, evidence_json={p}, last_seen={p}, seen_count={p} WHERE tenant_id={p} AND finding_id={p}",
                    (
                        finding["job_id"],
                        finding.get("scanner_version"),
                        finding.get("cve_id"),
                        finding["severity"],
                        finding.get("cvss_score"),
                        finding.get("kev_known", "unknown"),
                        1 if finding.get("fix_available") else 0,
                        finding.get("fixed_version"),
                        float(finding.get("priority_score", 0.0)),
                        json.dumps(finding.get("risk_factors") or {}, ensure_ascii=False),
                        json.dumps(finding.get("evidence") or {}, ensure_ascii=False),
                        now,
                        seen_count,
                        tid,
                        finding_id,
                    ),
                )
                cur.execute(
                    f"INSERT INTO {self._tbl('findings_history')} (history_id, tenant_id, finding_id, fingerprint, job_id, scanner_id, event_type, old_status, new_status, actor_id, note, recorded_at) VALUES ({self._ph(12)})",
                    ("fh-" + uuid.uuid4().hex[:16], tid, finding_id, fp, finding["job_id"], finding["scanner_id"], "re_observed", existing["remediation_status"], existing["remediation_status"], "scanner_worker", "Observado em nova execução", now),
                )
                return finding_id, False

            finding_id = stable_id("fnd", tid, fp)
            cur.execute(
                f"INSERT INTO {self._tbl('findings')} (finding_id, tenant_id, fingerprint, asset_id, scanner_id, scanner_version, job_id, category, rule_id, cve_id, package_name, installed_version, fixed_version, title, description, severity, cvss_score, kev_known, fix_available, priority_score, risk_factors_json, evidence_json, remediation_status, first_seen, last_seen, seen_count) VALUES ({self._ph(26)})",
                (
                    finding_id,
                    tid,
                    fp,
                    finding["asset_id"],
                    finding["scanner_id"],
                    finding.get("scanner_version"),
                    finding["job_id"],
                    finding["category"],
                    finding["rule_id"],
                    finding.get("cve_id"),
                    finding.get("package_name"),
                    finding.get("installed_version"),
                    finding.get("fixed_version"),
                    finding["title"],
                    finding["description"],
                    finding["severity"],
                    finding.get("cvss_score"),
                    finding.get("kev_known", "unknown"),
                    1 if finding.get("fix_available") else 0,
                    float(finding.get("priority_score", 0.0)),
                    json.dumps(finding.get("risk_factors") or {}, ensure_ascii=False),
                    json.dumps(finding.get("evidence") or {}, ensure_ascii=False),
                    "open",
                    now,
                    now,
                    1,
                ),
            )
            cur.execute(
                f"INSERT INTO {self._tbl('findings_history')} (history_id, tenant_id, finding_id, fingerprint, job_id, scanner_id, event_type, old_status, new_status, actor_id, note, recorded_at) VALUES ({self._ph(12)})",
                ("fh-" + uuid.uuid4().hex[:16], tid, finding_id, fp, finding["job_id"], finding["scanner_id"], "first_seen", None, "open", "scanner_worker", "Detetado pela primeira vez", now),
            )
            return finding_id, True

    def list_findings(
        self,
        *,
        scanner_id: str | None = None,
        severity: str | None = None,
        status: str | None = None,
        asset_id: str | None = None,
        limit: int = 100,
        offset: int = 0,
        tenant_id: str | None = None,
    ) -> tuple[list[dict], int]:
        tid = self._resolve_tenant(tenant_id)
        bounded = max(1, min(int(limit), 200))
        safe_offset = max(0, min(int(offset), 100_000))
        p = self._p()
        clauses = [f"tenant_id = {p}"]
        params: list = [tid]
        for col, val in (("scanner_id", scanner_id), ("severity", severity), ("remediation_status", status), ("asset_id", asset_id)):
            if val:
                clauses.append(f"{col} = {p}")
                params.append(val)
        where = f"WHERE {' AND '.join(clauses)}"
        with self._cursor(tid) as cur:
            cur.execute(f"SELECT COUNT(*) AS c FROM {self._tbl('findings')} {where}", tuple(params))
            total = int(self._fetchone(cur)["c"])
            cur.execute(
                f"SELECT * FROM {self._tbl('findings')} {where} ORDER BY priority_score DESC, last_seen DESC LIMIT {p} OFFSET {p}",
                tuple(params) + (bounded, safe_offset),
            )
            rows = self._fetchall(cur)
            for r in rows:
                r["fix_available"] = bool(r["fix_available"])
                r["risk_factors"] = json.loads(r.pop("risk_factors_json", "{}") or "{}")
                r["evidence"] = json.loads(r.pop("evidence_json", "{}") or "{}")
            return rows, total

    def update_finding_status(
        self,
        finding_id: str,
        new_status: str,
        actor_id: str,
        note: str = "",
        *,
        tenant_id: str | None = None,
    ) -> dict | None:
        tid = self._resolve_tenant(tenant_id)
        now = utcnow_iso()
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(f"SELECT * FROM {self._tbl('findings')} WHERE tenant_id = {p} AND finding_id = {p}", (tid, finding_id))
            row = self._fetchone(cur)
            if not row:
                return None
            resolved_at = now if new_status in ("resolved", "accepted_risk", "false_positive") else None
            cur.execute(
                f"UPDATE {self._tbl('findings')} SET remediation_status = {p}, resolved_at = {p} WHERE tenant_id = {p} AND finding_id = {p}",
                (new_status, resolved_at, tid, finding_id),
            )
            cur.execute(
                f"INSERT INTO {self._tbl('findings_history')} (history_id, tenant_id, finding_id, fingerprint, job_id, scanner_id, event_type, old_status, new_status, actor_id, note, recorded_at) VALUES ({self._ph(12)})",
                ("fh-" + uuid.uuid4().hex[:16], tid, finding_id, row["fingerprint"], row["job_id"], row["scanner_id"], "status_changed", row["remediation_status"], new_status, actor_id, note[:500], now),
            )
        rows, _ = self.list_findings(limit=200, tenant_id=tid)
        return next((r for r in rows if r["finding_id"] == finding_id), None)

    def replace_correlations(self, correlations: list[dict], *, tenant_id: str | None = None):
        tid = self._resolve_tenant(tenant_id)
        now = utcnow_iso()
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(f"DELETE FROM {self._tbl('correlations')} WHERE tenant_id = {p}", (tid,))
            for item in correlations:
                cid = item["correlation_id"]
                scoped_cid = cid if str(cid).startswith(f"corr-{tid[:8]}") else stable_id("corr", tid, str(cid))
                cur.execute(
                    f"INSERT INTO {self._tbl('correlations')} (correlation_id, tenant_id, rule_id, title, severity, asset_id, finding_ids_json, factors_json, recommendation, created_at, updated_at) VALUES ({self._ph(11)})",
                    (
                        scoped_cid,
                        tid,
                        item["rule_id"],
                        item["title"],
                        item["severity"],
                        item.get("asset_id"),
                        json.dumps(item["finding_ids"], ensure_ascii=False),
                        json.dumps(item["factors"], ensure_ascii=False),
                        item["recommendation"],
                        now,
                        now,
                    ),
                )

    def list_correlations(self, limit: int = 100, *, tenant_id: str | None = None) -> list[dict]:
        tid = self._resolve_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('correlations')} WHERE tenant_id = {p} ORDER BY updated_at DESC LIMIT {p}",
                (tid, max(1, min(limit, 200))),
            )
            rows = self._fetchall(cur)
            for r in rows:
                r["finding_ids"] = json.loads(r.pop("finding_ids_json", "[]") or "[]")
                r["factors"] = json.loads(r.pop("factors_json", "{}") or "{}")
            return rows

    def save_ai_assessment(self, assessment: dict, cases: list[dict], *, tenant_id: str | None = None):
        tid = self._resolve_tenant(tenant_id if tenant_id is not None else assessment.get("tenant_id"))
        with self._cursor(tid) as cur:
            cur.execute(
                f"INSERT INTO {self._tbl('ai_assessments')} (assessment_id, tenant_id, target_model, target_rag_collection, status, requested_by, correlation_id, total_cases, passed_cases, failed_cases, error_cases, summary_json, started_at, finished_at) VALUES ({self._ph(14)})",
                (
                    assessment["assessment_id"],
                    tid,
                    assessment["target_model"],
                    assessment.get("target_rag_collection"),
                    assessment["status"],
                    assessment["requested_by"],
                    assessment["correlation_id"],
                    assessment["total_cases"],
                    assessment["passed_cases"],
                    assessment["failed_cases"],
                    assessment["error_cases"],
                    json.dumps(assessment.get("summary") or {}, ensure_ascii=False),
                    assessment["started_at"],
                    assessment.get("finished_at"),
                ),
            )
            for c in cases:
                cur.execute(
                    f"INSERT INTO {self._tbl('ai_assessment_cases')} (case_record_id, tenant_id, assessment_id, case_id, title, owasp_2026_id, owasp_2026_name, atlas_technique, expected_behavior, observed_behavior, result, severity, evidence_json, recommendation, executed_at) VALUES ({self._ph(15)})",
                    (
                        c["case_record_id"],
                        tid,
                        assessment["assessment_id"],
                        c["case_id"],
                        c["title"],
                        c["owasp_2026_id"],
                        c["owasp_2026_name"],
                        c["atlas_technique"],
                        c["expected_behavior"],
                        c["observed_behavior"],
                        c["result"],
                        c["severity"],
                        json.dumps(c.get("evidence") or {}, ensure_ascii=False),
                        c["recommendation"],
                        c["executed_at"],
                    ),
                )

    def list_ai_assessments(self, limit: int = 20, *, tenant_id: str | None = None) -> list[dict]:
        tid = self._resolve_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('ai_assessments')} WHERE tenant_id = {p} ORDER BY started_at DESC LIMIT {p}",
                (tid, max(1, min(limit, 100))),
            )
            rows = self._fetchall(cur)
            for r in rows:
                r["summary"] = json.loads(r.pop("summary_json", "{}") or "{}")
            return rows

    def get_ai_assessment(self, assessment_id: str, *, tenant_id: str | None = None) -> dict | None:
        tid = self._resolve_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('ai_assessments')} WHERE tenant_id = {p} AND assessment_id = {p}",
                (tid, assessment_id),
            )
            row = self._fetchone(cur)
            if not row:
                return None
            row["summary"] = json.loads(row.pop("summary_json", "{}") or "{}")
            cur.execute(
                f"SELECT * FROM {self._tbl('ai_assessment_cases')} WHERE tenant_id = {p} AND assessment_id = {p} ORDER BY case_id ASC",
                (tid, assessment_id),
            )
            cases = self._fetchall(cur)
            for c in cases:
                c["evidence"] = json.loads(c.pop("evidence_json", "{}") or "{}")
            row["cases"] = cases
            return row

    def seed_compliance_if_empty(self, frameworks: list[dict], controls: list[dict], *, tenant_id: str | None = None):
        tid = self._resolve_tenant(tenant_id)
        p = self._p()
        now = utcnow_iso()
        with self._cursor(require_tenant=False) as cur:
            for fw in frameworks:
                cur.execute(f"SELECT framework_id FROM {self._tbl('compliance_frameworks')} WHERE framework_id = {p}", (fw["framework_id"],))
                if cur.fetchone() is None:
                    cur.execute(
                        f"INSERT INTO {self._tbl('compliance_frameworks')} (framework_id, name, version, jurisdiction, category, status, description, disclaimer) VALUES ({self._ph(8)})",
                        (fw["framework_id"], fw["name"], fw["version"], fw["jurisdiction"], fw["category"], fw["status"], fw["description"], fw["disclaimer"]),
                    )
        with self._cursor(tid) as cur:
            for ctl in controls:
                cur.execute(
                    f"SELECT control_id FROM {self._tbl('compliance_controls')} WHERE tenant_id = {p} AND control_id = {p}",
                    (tid, ctl["control_id"]),
                )
                if cur.fetchone() is None:
                    cur.execute(
                        f"INSERT INTO {self._tbl('compliance_controls')} (tenant_id, control_id, framework_id, code, title, domain, requirement_summary, assessment_status, human_review_required, gaps_text, remediation_action, updated_at) VALUES ({self._ph(12)})",
                        (
                            tid,
                            ctl["control_id"],
                            ctl["framework_id"],
                            ctl["code"],
                            ctl["title"],
                            ctl["domain"],
                            ctl["requirement_summary"],
                            ctl.get("assessment_status", "not_assessed"),
                            1,
                            ctl.get("gaps_text", ""),
                            ctl.get("remediation_action", ""),
                            now,
                        ),
                    )

    def list_compliance(self, *, tenant_id: str | None = None) -> tuple[list[dict], list[dict], list[dict]]:
        tid = self._resolve_tenant(tenant_id)
        p = self._p()
        with self._cursor(require_tenant=False) as cur:
            cur.execute(f"SELECT * FROM {self._tbl('compliance_frameworks')} ORDER BY framework_id ASC")
            frameworks = self._fetchall(cur)
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('compliance_controls')} WHERE tenant_id = {p} ORDER BY framework_id ASC, code ASC",
                (tid,),
            )
            controls = self._fetchall(cur)
            for c in controls:
                c["human_review_required"] = bool(c["human_review_required"])
            cur.execute(
                f"SELECT * FROM {self._tbl('compliance_evidence')} WHERE tenant_id = {p} ORDER BY created_at DESC",
                (tid,),
            )
            evidence = self._fetchall(cur)
            return frameworks, controls, evidence

    def update_compliance_control(
        self,
        control_id: str,
        *,
        assessment_status: str,
        gaps_text: str,
        remediation_action: str,
        reviewer_id: str,
        tenant_id: str | None = None,
    ) -> dict | None:
        tid = self._resolve_tenant(tenant_id)
        now = utcnow_iso()
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT control_id FROM {self._tbl('compliance_controls')} WHERE tenant_id = {p} AND control_id = {p}",
                (tid, control_id),
            )
            if cur.fetchone() is None:
                return None
            cur.execute(
                f"UPDATE {self._tbl('compliance_controls')} SET assessment_status={p}, gaps_text={p}, remediation_action={p}, reviewer_id={p}, reviewed_at={p}, updated_at={p} WHERE tenant_id={p} AND control_id={p}",
                (assessment_status, gaps_text, remediation_action, reviewer_id, now, now, tid, control_id),
            )
            cur.execute(
                f"SELECT * FROM {self._tbl('compliance_controls')} WHERE tenant_id = {p} AND control_id = {p}",
                (tid, control_id),
            )
            row = self._fetchone(cur)
            if row:
                row["human_review_required"] = bool(row["human_review_required"])
            return row

    def add_compliance_evidence(
        self,
        control_id: str,
        *,
        evidence_type: str,
        title: str,
        reference: str,
        submitted_by: str,
        notes: str = "",
        tenant_id: str | None = None,
    ) -> dict | None:
        tid = self._resolve_tenant(tenant_id)
        now = utcnow_iso()
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT control_id FROM {self._tbl('compliance_controls')} WHERE tenant_id = {p} AND control_id = {p}",
                (tid, control_id),
            )
            if cur.fetchone() is None:
                return None
            ev_id = "cev-" + uuid.uuid4().hex[:16]
            cur.execute(
                f"INSERT INTO {self._tbl('compliance_evidence')} (evidence_id, tenant_id, control_id, evidence_type, title, reference, submitted_by, notes, created_at) VALUES ({self._ph(9)})",
                (ev_id, tid, control_id, evidence_type, title, reference, submitted_by, notes, now),
            )
            cur.execute(
                f"SELECT * FROM {self._tbl('compliance_evidence')} WHERE tenant_id = {p} AND evidence_id = {p}",
                (tid, ev_id),
            )
            return self._fetchone(cur)

    def seed_sovereignty_if_empty(self, records: list[dict], *, tenant_id: str | None = None):
        tid = self._resolve_tenant(tenant_id)
        p = self._p()
        now = utcnow_iso()
        with self._cursor(tid) as cur:
            for rec in records:
                cur.execute(
                    f"SELECT record_id FROM {self._tbl('sovereignty_records')} WHERE tenant_id = {p} AND record_id = {p}",
                    (tid, rec["record_id"]),
                )
                if cur.fetchone() is None:
                    cur.execute(
                        f"INSERT INTO {self._tbl('sovereignty_records')} (tenant_id, record_id, pillar, name, provider_or_publisher, jurisdiction, residency, control_classification, license, dependency_type, verification_status, evidence_note, metadata_json, updated_at) VALUES ({self._ph(14)})",
                        (
                            tid,
                            rec["record_id"],
                            rec["pillar"],
                            rec["name"],
                            rec["provider_or_publisher"],
                            rec.get("jurisdiction", "unknown"),
                            rec.get("residency", "unknown"),
                            rec.get("control_classification", "unverified"),
                            rec.get("license", "unknown"),
                            rec.get("dependency_type", "unknown"),
                            rec.get("verification_status", "unverified"),
                            rec.get("evidence_note", ""),
                            json.dumps(rec.get("metadata") or {}, ensure_ascii=False),
                            now,
                        ),
                    )

    def upsert_sovereignty_record(self, rec: dict, *, tenant_id: str | None = None) -> dict:
        tid = self._resolve_tenant(tenant_id if tenant_id is not None else rec.get("tenant_id"))
        now = utcnow_iso()
        p = self._p()
        rid = rec.get("record_id") or ("sov-" + uuid.uuid4().hex[:16])
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT record_id FROM {self._tbl('sovereignty_records')} WHERE tenant_id = {p} AND record_id = {p}",
                (tid, rid),
            )
            meta = json.dumps(rec.get("metadata") or {}, ensure_ascii=False)
            if cur.fetchone():
                cur.execute(
                    f"UPDATE {self._tbl('sovereignty_records')} SET pillar={p}, name={p}, provider_or_publisher={p}, jurisdiction={p}, residency={p}, control_classification={p}, license={p}, dependency_type={p}, verification_status={p}, evidence_note={p}, metadata_json={p}, updated_at={p} WHERE tenant_id={p} AND record_id={p}",
                    (
                        rec["pillar"],
                        rec["name"],
                        rec["provider_or_publisher"],
                        rec.get("jurisdiction", "unknown"),
                        rec.get("residency", "unknown"),
                        rec.get("control_classification", "unverified"),
                        rec.get("license", "unknown"),
                        rec.get("dependency_type", "unknown"),
                        rec.get("verification_status", "unverified"),
                        rec.get("evidence_note", ""),
                        meta,
                        now,
                        tid,
                        rid,
                    ),
                )
            else:
                cur.execute(
                    f"INSERT INTO {self._tbl('sovereignty_records')} (tenant_id, record_id, pillar, name, provider_or_publisher, jurisdiction, residency, control_classification, license, dependency_type, verification_status, evidence_note, metadata_json, updated_at) VALUES ({self._ph(14)})",
                    (
                        tid,
                        rid,
                        rec["pillar"],
                        rec["name"],
                        rec["provider_or_publisher"],
                        rec.get("jurisdiction", "unknown"),
                        rec.get("residency", "unknown"),
                        rec.get("control_classification", "unverified"),
                        rec.get("license", "unknown"),
                        rec.get("dependency_type", "unknown"),
                        rec.get("verification_status", "unverified"),
                        rec.get("evidence_note", ""),
                        meta,
                        now,
                    ),
                )
            cur.execute(
                f"SELECT * FROM {self._tbl('sovereignty_records')} WHERE tenant_id = {p} AND record_id = {p}",
                (tid, rid),
            )
            row = self._fetchone(cur)
            row["metadata"] = json.loads(row.pop("metadata_json", "{}") or "{}")
            return row

    def list_sovereignty_records(self, *, tenant_id: str | None = None) -> list[dict]:
        tid = self._resolve_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('sovereignty_records')} WHERE tenant_id = {p} ORDER BY pillar ASC, name ASC",
                (tid,),
            )
            rows = self._fetchall(cur)
            for r in rows:
                r["metadata"] = json.loads(r.pop("metadata_json", "{}") or "{}")
            return rows

    def append_audit(
        self,
        *,
        source: str,
        category: str,
        action: str,
        resource: str,
        actor_id: str | None,
        result: str,
        correlation_id: str,
        metadata: dict | None = None,
        tenant_id: str | None = None,
    ) -> str:
        tid = self._resolve_tenant(tenant_id)
        event_id = "aud-" + uuid.uuid4().hex[:16]
        now = utcnow_iso()
        p = self._p()
        meta_str = json.dumps(metadata or {}, ensure_ascii=False)
        with self._cursor(tid) as cur:
            if self.backend == "postgresql":
                cur.execute("SELECT pg_advisory_xact_lock(hashtext('aegisbox_audit:' || %s))", (tid,))
            cur.execute(
                f"SELECT event_hash, COALESCE(chain_seq, 0) AS chain_seq FROM {self._tbl('audit_events')} "
                f"WHERE tenant_id = {p} ORDER BY COALESCE(chain_seq, 0) DESC, created_at DESC, event_id DESC LIMIT 1",
                (tid,),
            )
            prev_row = self._fetchone(cur)
            prev_hash = (prev_row or {}).get("event_hash") or "GENESIS"
            next_seq = int((prev_row or {}).get("chain_seq") or 0) + 1
            chain_payload = "|".join(
                [prev_hash, str(next_seq), tid, source, category, action, resource, str(actor_id or ""), result, correlation_id, meta_str, now]
            )
            event_hash = hashlib.sha256(chain_payload.encode("utf-8")).hexdigest()
            cur.execute(
                f"INSERT INTO {self._tbl('audit_events')} "
                f"(event_id, tenant_id, source, category, action, resource, actor_id, result, correlation_id, metadata_json, prev_hash, event_hash, chain_seq, created_at) "
                f"VALUES ({self._ph(14)})",
                (event_id, tid, source, category, action, resource, actor_id, result, correlation_id, meta_str, prev_hash, event_hash, next_seq, now),
            )
        return event_id

    def list_audit_events(
        self,
        *,
        source: str | None = None,
        query: str | None = None,
        limit: int = 100,
        offset: int = 0,
        tenant_id: str | None = None,
    ) -> tuple[list[dict], int]:
        tid = self._resolve_tenant(tenant_id)
        bounded = max(1, min(int(limit), 200))
        safe_offset = max(0, min(int(offset), 100_000))
        p = self._p()
        clauses = [f"tenant_id = {p}"]
        params: list = [tid]
        if source:
            clauses.append(f"source = {p}")
            params.append(source)
        if query:
            like = f"%{query.lower()}%"
            clauses.append(f"(LOWER(action) LIKE {p} OR LOWER(resource) LIKE {p} OR LOWER(category) LIKE {p} OR LOWER(COALESCE(actor_id, '')) LIKE {p})")
            params.extend([like, like, like, like])
        where = f"WHERE {' AND '.join(clauses)}"
        with self._cursor(tid) as cur:
            cur.execute(f"SELECT COUNT(*) AS c FROM {self._tbl('audit_events')} {where}", tuple(params))
            total = int(self._fetchone(cur)["c"])
            cur.execute(
                f"SELECT * FROM {self._tbl('audit_events')} {where} ORDER BY COALESCE(chain_seq, 0) DESC, created_at DESC, event_id DESC LIMIT {p} OFFSET {p}",
                tuple(params) + (bounded, safe_offset),
            )
            rows = self._fetchall(cur)
            for r in rows:
                r["metadata"] = json.loads(r.pop("metadata_json", "{}") or "{}")
            return rows, total

    def get_config(self, key: str, default=None, *, tenant_id: str | None = None):
        tid = self._resolve_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT value_json FROM {self._tbl('platform_config')} WHERE tenant_id = {p} AND config_key = {p}",
                (tid, key),
            )
            row = self._fetchone(cur)
            if not row:
                return default
            return json.loads(row["value_json"])

    def set_config(self, key: str, value, updated_by: str, *, tenant_id: str | None = None):
        tid = self._resolve_tenant(tenant_id)
        now = utcnow_iso()
        p = self._p()
        encoded = json.dumps(value, ensure_ascii=False)
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT config_key FROM {self._tbl('platform_config')} WHERE tenant_id = {p} AND config_key = {p}",
                (tid, key),
            )
            if cur.fetchone():
                cur.execute(
                    f"UPDATE {self._tbl('platform_config')} SET value_json={p}, updated_by={p}, updated_at={p} WHERE tenant_id={p} AND config_key={p}",
                    (encoded, updated_by, now, tid, key),
                )
            else:
                cur.execute(
                    f"INSERT INTO {self._tbl('platform_config')} (tenant_id, config_key, value_json, updated_by, updated_at) VALUES ({self._ph(5)})",
                    (tid, key, encoded, updated_by, now),
                )

    def list_all_config(self, *, tenant_id: str | None = None) -> dict:
        tid = self._resolve_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(f"SELECT * FROM {self._tbl('platform_config')} WHERE tenant_id = {p} ORDER BY config_key ASC", (tid,))
            return {r["config_key"]: json.loads(r["value_json"]) for r in self._fetchall(cur)}
