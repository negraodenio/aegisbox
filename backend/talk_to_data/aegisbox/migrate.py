"""One-shot PostgreSQL migration and least-privilege role provisioner.

Run only as an explicit administrative operation: python -m talk_to_data.aegisbox.migrate
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import psycopg
from psycopg import sql

from .db import _MIGRATIONS_DIR, _PG_DDL, SCHEMA_NAME, utcnow_iso

SECURITY_APP_TABLES = (
    "assets", "scan_jobs", "sbom_artifacts", "findings", "findings_history", "correlations",
    "ai_assessments", "ai_assessment_cases", "compliance_controls", "compliance_evidence",
    "sovereignty_records", "audit_events", "platform_config",
)
KNOWLEDGE_APP_TABLES = (
    "knowledge_entities", "knowledge_relationships", "knowledge_facts", "knowledge_evidence",
    "knowledge_versions", "knowledge_extraction_jobs", "document_intelligence_jobs",
    "document_intelligence_findings", "ingestion_documents", "semantic_units", "retrieval_chunks",
    "embedding_cache", "adaptive_ingestion_jobs",
)
SCANNER_TABLES = (
    "assets", "scan_jobs", "sbom_artifacts", "findings", "findings_history", "correlations", "audit_events",
)


def _admin_connection():
    explicit = os.environ.get("AEGISBOX_MIGRATION_DB_DSN", "").strip()
    if explicit:
        conn = psycopg.connect(explicit, autocommit=True)
    else:
        user = os.environ.get("AEGISBOX_MIGRATION_DB_USER", "").strip()
        password = os.environ.get("AEGISBOX_MIGRATION_DB_PASSWORD", "").strip()
        dbname = os.environ.get("POSTGRES_DB", "").strip()
        if not (user and password and dbname):
            raise RuntimeError("Runner exige credenciais AEGISBOX_MIGRATION_DB_* e POSTGRES_DB.")
        conn = psycopg.connect(
            host=os.environ.get("POSTGRES_HOST", "vectordb"),
            port=int(os.environ.get("POSTGRES_PORT", "5432")),
            dbname=dbname,
            user=user,
            password=password,
            autocommit=True,
        )
    with conn.cursor() as cur:
        cur.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
        row = cur.fetchone()
        if not row or not row[0]:
            conn.close()
            raise RuntimeError("Runner administrativo exige um papel PostgreSQL superuser.")
    return conn


def _version(conn, schema: str) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass(%s)", (f"{schema}.schema_migrations",))
        if cur.fetchone()[0] is None:
            return 0
        cur.execute(sql.SQL("SELECT COALESCE(MAX(version), 0) FROM {}.schema_migrations").format(sql.Identifier(schema)))
        return int(cur.fetchone()[0])


def _apply_file(conn, path: Path):
    if not path.is_file():
        raise RuntimeError(f"Migration controlada em falta: {path.name}")
    with conn.cursor() as cur:
        cur.execute(path.read_text(encoding="utf-8"), prepare=False)


def _record_knowledge_version(conn, version: int, name: str):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO aegisbox_knowledge.schema_migrations(version,name,applied_at) VALUES(%s,%s,%s) ON CONFLICT(version) DO NOTHING",
            (version, name, utcnow_iso()),
        )


def _role_name(key: str) -> str:
    value = os.environ.get(key, "").strip()
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,62}", value):
        raise RuntimeError(f"Nome do papel inválido ou em falta: {key}.")
    return value


def _runtime_secret(key: str) -> str:
    value = os.environ.get(key, "")
    if len(value) < 32:
        raise RuntimeError(f"Segredo runtime em falta ou demasiado curto: {key}.")
    return value


def _create_role(conn, name: str, password: str, *, allow_public_langchain_tables: bool = False):
    ident, literal = sql.Identifier(name), sql.Literal(password)
    with conn.cursor() as cur:
        cur.execute("SELECT oid FROM pg_roles WHERE rolname = %s", (name,))
        row = cur.fetchone()
        if row:
            cur.execute("SELECT count(*) FROM pg_auth_members WHERE member = %s", (row[0],))
            if cur.fetchone()[0]:
                raise RuntimeError(f"O papel runtime {name} tem memberships e não pode ser usado.")
            if allow_public_langchain_tables:
                cur.execute(
                    "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE c.relowner = %s AND c.relkind IN ('r','p') "
                    "AND NOT (n.nspname = 'public' AND c.relname IN ('langchain_pg_collection', 'langchain_pg_embedding'))",
                    (row[0],),
                )
            else:
                cur.execute(
                    "SELECT count(*) FROM pg_class WHERE relowner = %s AND relkind IN ('r','p')",
                    (row[0],),
                )
            if cur.fetchone()[0]:
                raise RuntimeError(f"O papel runtime {name} já é proprietário de tabelas.")
            cur.execute(sql.SQL("ALTER ROLE {} WITH LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD {}").format(ident, literal))
        else:
            cur.execute(sql.SQL("CREATE ROLE {} WITH LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD {}").format(ident, literal))


def _grant_table(conn, role: str, schema: str, table: str, privileges: tuple[str, ...]):
    if not privileges:
        return
    with conn.cursor() as cur:
        cur.execute(sql.SQL("GRANT {} ON TABLE {}.{} TO {}").format(
            sql.SQL(", ").join(sql.SQL(p) for p in privileges),
            sql.Identifier(schema), sql.Identifier(table), sql.Identifier(role),
        ))


def _grant_schema(conn, role: str, schema: str):
    with conn.cursor() as cur:
        cur.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), sql.Identifier(role)))


def _provision_roles(conn):
    dbname = os.environ.get("POSTGRES_DB", "").strip()
    if not dbname:
        raise RuntimeError("POSTGRES_DB obrigatório para provisionar papéis runtime.")
    app = _role_name("AEGISBOX_APP_DB_USER")
    scanner = _role_name("AEGISBOX_SCANNER_DB_USER")
    rag = _role_name("AEGISBOX_RAG_DB_USER")
    roles = ((app, "AEGISBOX_APP_DB_PASSWORD"), (scanner, "AEGISBOX_SCANNER_DB_PASSWORD"), (rag, "AEGISBOX_RAG_DB_PASSWORD"))
    if len({app, scanner, rag}) != 3:
        raise RuntimeError("Os papéis app, scanner e rag devem ser distintos.")
    for name, env_key in roles:
        _create_role(conn, name, _runtime_secret(env_key), allow_public_langchain_tables=(name == rag))
        with conn.cursor() as cur:
            cur.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(dbname), sql.Identifier(name)))

    for role in (app, scanner):
        _grant_schema(conn, role, SCHEMA_NAME)
    _grant_schema(conn, app, "aegisbox_knowledge")
    for table in SECURITY_APP_TABLES:
        _grant_table(conn, app, SCHEMA_NAME, table, ("SELECT", "INSERT", "UPDATE", "DELETE"))
    for table in KNOWLEDGE_APP_TABLES:
        _grant_table(conn, app, "aegisbox_knowledge", table, ("SELECT", "INSERT", "UPDATE", "DELETE"))
    for table in SCANNER_TABLES:
        _grant_table(conn, scanner, SCHEMA_NAME, table, ("SELECT", "INSERT", "UPDATE", "DELETE"))
    for role in (app, scanner):
        _grant_table(conn, role, SCHEMA_NAME, "schema_migrations", ("SELECT",))
    _grant_table(conn, app, "aegisbox_knowledge", "schema_migrations", ("SELECT",))
    for table in ("scanners", "compliance_frameworks"):
        _grant_table(conn, app, SCHEMA_NAME, table, ("SELECT",))
    _grant_table(conn, app, SCHEMA_NAME, "tenant_memberships", ("SELECT",))
    _grant_table(conn, scanner, SCHEMA_NAME, "scanners", ("SELECT", "INSERT", "UPDATE"))

    # RAG API stays confined to the public pgvector objects and does not receive AegisBox schemas.
    with conn.cursor() as cur:
        cur.execute(sql.SQL("GRANT USAGE, CREATE ON SCHEMA public TO {}").format(sql.Identifier(rag)))
        cur.execute(sql.SQL("REVOKE ALL ON SCHEMA aegisbox_security, aegisbox_knowledge FROM {}").format(sql.Identifier(rag)))
        cur.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename IN ('langchain_pg_collection','langchain_pg_embedding')"
        )
        for (table,) in cur.fetchall():
            cur.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.{} TO {}").format(sql.Identifier(table), sql.Identifier(rag)))
        cur.execute(
            "SELECT sequence_name FROM information_schema.sequences WHERE sequence_schema='public' AND sequence_name LIKE 'langchain_pg_%'"
        )
        for (sequence,) in cur.fetchall():
            cur.execute(sql.SQL("GRANT USAGE, SELECT, UPDATE ON SEQUENCE public.{} TO {}").format(sql.Identifier(sequence), sql.Identifier(rag)))
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector")


def migrate_and_provision():
    conn = _admin_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS aegisbox_security")
            for statement in _PG_DDL:
                cur.execute(statement, prepare=False)
            cur.execute(
                "INSERT INTO aegisbox_security.schema_migrations(version,name,applied_at) VALUES(1,'initial_aegisbox_security_v1',%s) ON CONFLICT(version) DO NOTHING",
                (utcnow_iso(),),
            )
        sec_version = _version(conn, SCHEMA_NAME)
        if sec_version < 4:
            with conn.cursor() as cur:
                cur.execute("SELECT set_config('aegisbox.backfill_tenant_id', %s, false)", (os.environ.get("TTD_ORG_ID", "default"),))
            _apply_file(conn, _MIGRATIONS_DIR / "004_aegisbox_security_multitenant_up.sql")
            with conn.cursor() as cur:
                cur.execute("SELECT set_config('aegisbox.backfill_tenant_id', '', false)")
        sec_version = _version(conn, SCHEMA_NAME)
        if sec_version < 5:
            _apply_file(conn, _MIGRATIONS_DIR / "005_aegisbox_tenant_memberships_up.sql")
        sec_version = _version(conn, SCHEMA_NAME)
        if sec_version < 6:
            _apply_file(conn, _MIGRATIONS_DIR / "006_aegisbox_audit_chain_seq_up.sql")

        for version, migration in ((2, "002_aegisbox_knowledge_up.sql"), (3, "003_aegisbox_adaptive_ingestion_up.sql")):
            if _version(conn, "aegisbox_knowledge") < version:
                _apply_file(conn, _MIGRATIONS_DIR / migration)
                _record_knowledge_version(conn, version, migration.removesuffix("_up.sql"))
        _provision_roles(conn)
    finally:
        conn.close()


def main():
    migrate_and_provision()
    print("AegisBox PostgreSQL migrations e papéis runtime configurados.")


if __name__ == "__main__":
    main()
