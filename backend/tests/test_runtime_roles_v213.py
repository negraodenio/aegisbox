"""AegisBox v2.1.3 runtime-role and PostgreSQL RLS regression checks.

The PostgreSQL suite is opt-in and refuses every database except the disposable
`aegisbox_v213_test` database. It exercises the runtime credentials used by Compose.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import os
import uuid

import pytest

from talk_to_data.aegisbox.db import (
    KNOWLEDGE_RLS_TABLES,
    SCHEMA_NAME,
    SecurityRepository,
    TENANT_OWNED_TABLES,
    build_postgres_dsn,
)
from talk_to_data.tenancy import TenantRepository, TenantResolver


@pytest.mark.parametrize("fallback_key", ["POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "POSTGRES_HOST", "DB_HOST"])
def test_runtime_dsn_never_falls_back_to_bootstrap_credentials(monkeypatch, fallback_key):
    for key in ("AEGISBOX_DB_DSN", "AEGISBOX_APP_DB_USER", "AEGISBOX_APP_DB_PASSWORD", "AEGISBOX_REQUIRE_POSTGRES"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("POSTGRES_DB", "staging21_rag")
    monkeypatch.setenv("POSTGRES_USER", "bootstrap_admin")
    monkeypatch.setenv("POSTGRES_PASSWORD", "do-not-use-admin-password")
    if fallback_key in {"POSTGRES_HOST", "DB_HOST"}:
        monkeypatch.setenv(fallback_key, "vectordb")
    with pytest.raises(RuntimeError, match="AEGISBOX_APP_DB_USER"):
        build_postgres_dsn()


def test_runtime_dsn_uses_only_explicit_app_role(monkeypatch):
    for key in ("AEGISBOX_DB_DSN", "AEGISBOX_REQUIRE_POSTGRES"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("AEGISBOX_APP_DB_USER", "aegisbox_app")
    monkeypatch.setenv("AEGISBOX_APP_DB_PASSWORD", "runtime-secret")
    monkeypatch.setenv("POSTGRES_DB", "staging21_rag")
    monkeypatch.setenv("POSTGRES_USER", "bootstrap_admin")
    monkeypatch.setenv("POSTGRES_PASSWORD", "bootstrap-secret")
    dsn = build_postgres_dsn()
    assert dsn and "aegisbox_app" in dsn and "bootstrap_admin" not in dsn
    assert "runtime-secret" in dsn and "bootstrap-secret" not in dsn


def test_sqlite_membership_lookup_and_sqlite_schema_version(tmp_path):
    repo = SecurityRepository(sqlite_path=tmp_path / "security.sqlite3", default_tenant_id=None)
    try:
        with repo._cursor(require_tenant=False) as cur:
            cur.execute(
                "INSERT INTO tenant_memberships(user_id,tenant_id,role,status,created_at) VALUES(?,?,?,?,?)",
                ("user-test", "tenant-a", "ADMIN", "active", "2026-12-10T00:00:00Z"),
            )
        assert repo.schema_version() == 6
        assert repo.get_tenant_membership("user-test") == {
            "user_id": "user-test", "tenant_id": "tenant-a", "role": "ADMIN", "status": "active"
        }
        assert repo.get_tenant_membership("missing-user") is None
    finally:
        repo.close()


def _runtime_dsns():
    app_dsn = os.environ.get("AEGISBOX_TEST_APP_DSN", "").strip()
    scanner_dsn = os.environ.get("AEGISBOX_TEST_SCANNER_DSN", "").strip()
    admin_dsn = os.environ.get("AEGISBOX_TEST_ADMIN_DSN", "").strip()
    if not (app_dsn and scanner_dsn and admin_dsn):
        pytest.skip("PostgreSQL runtime suite requires isolated app/scanner/admin DSNs.")
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    dbnames = {conninfo_to_dict(value).get("dbname") for value in (app_dsn, scanner_dsn, admin_dsn)}
    if dbnames != {"aegisbox_v213_test"}:
        pytest.fail("PostgreSQL runtime suite accepts only aegisbox_v213_test.")
    return app_dsn, scanner_dsn, admin_dsn


def _value(column: dict, tenant_id: str):
    from psycopg.types.json import Json, Jsonb
    kind = column["data_type"].lower()
    name = column["column_name"]
    suffix = uuid.uuid4().hex
    if name == "tenant_id":
        return tenant_id
    if kind in {"text", "character varying", "character", "USER-DEFINED".lower()}:
        if name == "status":
            return "queued"
        if name == "assessment_status":
            return "not_assessed"
        if name in {"severity", "default_severity"}:
            return "low"
        if name == "role":
            return "USER"
        if name in {"confidence", "result"}:
            return "success"
        return f"test_{name}_{tenant_id}_{suffix}"
    if kind in {"json", "jsonb"}:
        return Json({}) if kind == "json" else Jsonb({})
    if kind in {"boolean"}:
        return False
    if "timestamp" in kind:
        return datetime.now(timezone.utc)
    if kind == "date":
        return date.today()
    if kind in {"smallint", "integer", "bigint"}:
        return 1
    if kind in {"numeric", "real", "double precision"}:
        return Decimal("0.5") if name == "confidence" else Decimal("1")
    if kind == "uuid":
        return uuid.uuid4()
    if kind == "bytea":
        return b"test"
    if kind.endswith("[]"):
        return []
    return f"test_{name}_{tenant_id}_{suffix}"


def _insert_minimal(cur, schema: str, table: str, tenant_id: str):
    import psycopg
    from psycopg import sql
    cur.execute(
        "SELECT column_name,data_type,is_nullable,column_default,is_identity,is_generated "
        "FROM information_schema.columns WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position",
        (schema, table),
    )
    column_names = [description.name for description in cur.description]
    metadata = [dict(zip(column_names, row)) for row in cur.fetchall()]
    columns = []
    values = []
    for item in metadata:
        if item["is_generated"] != "NEVER" or item["is_identity"] == "YES":
            continue
        required = item["is_nullable"] == "NO" and item["column_default"] is None
        if item["column_name"] == "tenant_id" or required:
            columns.append(item["column_name"])
            values.append(_value(item, tenant_id))
    if "tenant_id" not in columns:
        pytest.fail(f"Expected tenant_id in {schema}.{table}")
    cur.execute(
        sql.SQL("INSERT INTO {}.{} ({}) VALUES ({})").format(
            sql.Identifier(schema), sql.Identifier(table),
            sql.SQL(",").join(sql.Identifier(name) for name in columns),
            sql.SQL(",").join(sql.Placeholder() for _ in columns),
        ),
        values,
    )


def test_runtime_roles_and_all_26_rls_tables_are_tenant_isolated():
    app_dsn, scanner_dsn, admin_dsn = _runtime_dsns()
    import psycopg
    from psycopg import sql
    from psycopg.errors import InsufficientPrivilege
    from types import SimpleNamespace

    app_repo = SecurityRepository(dsn=app_dsn, sqlite_path=None, default_tenant_id="tenant_a", role_kind="app")
    scanner_repo = SecurityRepository(dsn=scanner_dsn, sqlite_path=None, default_tenant_id="tenant_a", role_kind="scanner")
    app_repo.close()
    scanner_repo.close()

    tables = [(SCHEMA_NAME, t) for t in TENANT_OWNED_TABLES] + [("aegisbox_knowledge", t) for t in KNOWLEDGE_RLS_TABLES]
    with psycopg.connect(admin_dsn) as admin:
        with admin.cursor() as cur:
            for schema, table in tables:
                for tenant in ("tenant_a", "tenant_b"):
                    _insert_minimal(cur, schema, table, tenant)
            cur.execute(
                "INSERT INTO aegisbox_security.tenant_memberships(user_id,tenant_id,role,status) VALUES(%s,%s,%s,%s)",
                ("aegisbox-test-user", "tenant_a", "USER", "active"),
            )

    membership_repo = SecurityRepository(dsn=app_dsn, sqlite_path=None, default_tenant_id="tenant_a", role_kind="app")
    try:
        user = {"id": "aegisbox-test-user", "role": "USER"}
        membership_settings = SimpleNamespace(strict_tenant_membership=True, namespace="tenant_fallback")
        assert membership_repo.get_tenant_membership(user["id"])["tenant_id"] == "tenant_a"
        assert TenantResolver.resolve_for_user(membership_settings, user, security_repo=membership_repo).tenant_id == "tenant_a"
    finally:
        membership_repo.close()

    try:
        with psycopg.connect(app_dsn, autocommit=True) as app:
            for schema, table in tables:
                relation = sql.SQL("{}.{}").format(sql.Identifier(schema), sql.Identifier(table))
                with app.cursor() as cur:
                    cur.execute(sql.SQL("SELECT count(*) FROM {}").format(relation))
                    assert cur.fetchone()[0] == 0, (schema, table, "missing-context")
                with app.transaction():
                    with app.cursor() as cur:
                        cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", ("tenant_a",))
                        cur.execute(sql.SQL("SELECT count(*) FROM {}").format(relation))
                        assert cur.fetchone()[0] == 1, (schema, table, "tenant-a")
                        cur.execute(sql.SQL("SELECT count(*) FROM {} WHERE tenant_id=%s").format(relation), ("tenant_b",))
                        assert cur.fetchone()[0] == 0, (schema, table, "read-b")
                        cur.execute(sql.SQL("UPDATE {} SET tenant_id=%s WHERE tenant_id=%s").format(relation), ("tenant_b", "tenant_b"))
                        assert cur.rowcount == 0, (schema, table, "update-b")
                        cur.execute(sql.SQL("DELETE FROM {} WHERE tenant_id=%s").format(relation), ("tenant_b",))
                        assert cur.rowcount == 0, (schema, table, "delete-b")
                        with pytest.raises(InsufficientPrivilege):
                            with app.transaction():
                                _insert_minimal(cur, schema, table, "tenant_b")

        # One physical psycopg connection is reused across commit, rollback, exception, and tenants.
        with psycopg.connect(app_dsn) as pooled:
            for tenant in ("tenant_a", "tenant_b"):
                with TenantRepository.scoped_connection(pooled, tenant) as cur:
                    cur.execute("SELECT current_setting('app.current_tenant_id', true)")
                    assert cur.fetchone()[0] == tenant
                    cur.execute("SELECT count(*) FROM aegisbox_security.assets")
                    assert cur.fetchone()[0] == 1
            with pytest.raises(RuntimeError):
                with TenantRepository.scoped_connection(pooled, "tenant_a") as cur:
                    cur.execute("SELECT 1")
                    raise RuntimeError("synthetic rollback")
            with pooled.cursor() as cur:
                cur.execute("SELECT current_setting('app.current_tenant_id', true)")
                assert cur.fetchone()[0] == ""

        # Scanner role can see only the explicitly scoped security queue and global scanner catalog.
        with psycopg.connect(scanner_dsn) as scanner:
            with scanner.cursor() as cur:
                cur.execute("SELECT rolsuper,rolbypassrls,rolinherit FROM pg_roles WHERE rolname=current_user")
                assert cur.fetchone() == (False, False, False)
                cur.execute("SELECT count(*) FROM aegisbox_security.scanners")
                assert cur.fetchone()[0] >= 0
                with pytest.raises(InsufficientPrivilege):
                    with scanner.transaction():
                        cur.execute("SELECT count(*) FROM aegisbox_knowledge.knowledge_entities")
        scan_repo = SecurityRepository(dsn=scanner_dsn, sqlite_path=None, default_tenant_id="tenant_a", role_kind="scanner")
        try:
            claimed = scan_repo.claim_next_scan_job(tenant_id="tenant_a")
            assert claimed is not None and claimed["tenant_id"] == "tenant_a"
        finally:
            scan_repo.close()
    finally:
        # The disposable database is discarded by the test harness; no existing staging DB is touched.
        pass
