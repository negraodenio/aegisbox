"""Real PostgreSQL integration test for AegisBox's startup read-only mode.

Only LibreChat identity HTTP is replaced. PostgreSQL uses the disposable app-role
DSN supplied by the isolated test harness.
"""
from dataclasses import replace
import os

import httpx
import pytest
from fastapi.testclient import TestClient

from catalog_support import provision_test_catalog
from test_backend import FakeServices, MUTATION
from talk_to_data.catalog import Catalog
from talk_to_data.aegisbox.db import KNOWLEDGE_RLS_TABLES, SCHEMA_NAME, TENANT_OWNED_TABLES
from talk_to_data.app import create_app
from talk_to_data.config import Settings
from talk_to_data.tenancy import TenantRepository


def _app_dsn():
    dsn = os.environ.get("AEGISBOX_TEST_READER_DSN", "").strip()
    if not dsn:
        pytest.skip("Read-only PostgreSQL startup test requires a SELECT-only disposable reader role.")
    from psycopg.conninfo import conninfo_to_dict
    if conninfo_to_dict(dsn).get("dbname") != "aegisbox_v213_test":
        pytest.fail("Read-only PostgreSQL startup test accepts only the disposable aegisbox_v213_test database.")
    return dsn


def _tenant_table_counts(dsn, tenant_id):
    import psycopg
    from psycopg import sql

    counts = {}
    with psycopg.connect(dsn) as conn:
        with TenantRepository.scoped_connection(conn, tenant_id) as cur:
            for schema, table in [(SCHEMA_NAME, name) for name in TENANT_OWNED_TABLES] + [
                ("aegisbox_knowledge", name) for name in KNOWLEDGE_RLS_TABLES
            ]:
                relation = sql.SQL("{}.{}").format(sql.Identifier(schema), sql.Identifier(table))
                cur.execute(sql.SQL("SELECT count(*) FROM {}").format(relation))
                counts[(schema, table)] = cur.fetchone()[0]
    return counts


def test_read_only_startup_keeps_catalog_and_all_postgres_rls_tables_unchanged(tmp_path):
    dsn = _app_dsn()
    base = Settings.from_env()
    settings = replace(
        base,
        data_dir=tmp_path,
        public_url=MUTATION["Origin"],
        aegisbox_db_dsn=dsn,
        read_only_mode=True,
        start_worker=True,
        auto_extract_knowledge=True,
        tenancy_mode="single-tenant",
    )
    provision_test_catalog(settings.data_dir, settings.namespace)
    catalog = Catalog(settings.data_dir, settings.namespace)
    catalog.insert("doc-read-only-pg", "existing.txt", ".txt", 8, "e" * 64, "test-user")
    catalog.close()
    catalog_path = settings.data_dir / "catalog.sqlite3"

    import sqlite3
    before_catalog = sqlite3.connect(catalog_path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        before_sqlite = (
            tuple(before_catalog.execute("SELECT type,name,sql FROM sqlite_master WHERE type IN ('table','index') ORDER BY type,name")),
            tuple(before_catalog.execute("SELECT * FROM documents ORDER BY id")),
            tuple(before_catalog.execute("SELECT * FROM audit ORDER BY seq")),
        )
    finally:
        before_catalog.close()
    before_pg = _tenant_table_counts(dsn, settings.namespace)

    services = FakeServices(settings)
    app = create_app(settings, transport=httpx.MockTransport(services.handler), start_worker=True)
    with TestClient(app) as client:
        assert app.state.ready is True
        assert app.state.read_only_mode is True
        assert app.state.worker_started is False
        assert client.get("/health").json()["ready"] is True
        response = client.get("/api/documents", headers={"Authorization": "Bearer " + services.token})
        assert response.status_code == 200
        assert response.json()["total"] == 1
        assert response.json()["documents"][0]["id"] == "doc-read-only-pg"
        assert client.post("/api/documents", headers={"Authorization": "Bearer " + services.token}).status_code == 405
        assert client.get(
            "/api/documents?tenant_id=tenant-forged",
            headers={"Authorization": "Bearer " + services.token},
        ).status_code == 403
        assert client.portal.call(app.state.worker.process_once) is False
        with app.state.repo._cursor(settings.namespace) as cur:
            cur.execute("SHOW transaction_read_only")
            assert cur.fetchone()["transaction_read_only"] == "on"
            cur.execute(
                "SELECT has_table_privilege(current_user,'aegisbox_security.assets','SELECT') AS can_read, "
                "has_table_privilege(current_user,'aegisbox_security.assets','INSERT') AS can_insert, "
                "has_table_privilege(current_user,'aegisbox_security.assets','UPDATE') AS can_update, "
                "has_table_privilege(current_user,'aegisbox_security.assets','DELETE') AS can_delete"
            )
            grants = cur.fetchone()
            assert grants["can_read"] is True
            assert grants["can_insert"] is False and grants["can_update"] is False and grants["can_delete"] is False
        with app.state.knowledge_repo._cursor(settings.namespace) as cur:
            cur.execute("SHOW transaction_read_only")
            assert cur.fetchone()["transaction_read_only"] == "on"

    after_catalog = sqlite3.connect(catalog_path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        after_sqlite = (
            tuple(after_catalog.execute("SELECT type,name,sql FROM sqlite_master WHERE type IN ('table','index') ORDER BY type,name")),
            tuple(after_catalog.execute("SELECT * FROM documents ORDER BY id")),
            tuple(after_catalog.execute("SELECT * FROM audit ORDER BY seq")),
        )
    finally:
        after_catalog.close()
    assert after_sqlite == before_sqlite
    assert _tenant_table_counts(dsn, settings.namespace) == before_pg
