import sqlite3
import asyncio
from types import SimpleNamespace

import pytest

from catalog_support import provision_test_catalog
from talk_to_data.catalog import Catalog, CatalogSchemaError
from talk_to_data.aegisbox.scanner_worker import process_one_job, refresh_scanner_inventory
from talk_to_data.aegisbox.db import SecurityRepository
from talk_to_data.knowledge.repository import KnowledgeRepository
from talk_to_data.worker import Worker


def _snapshot(path):
    uri = path.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as db:
        schema = tuple(db.execute("SELECT type,name,sql FROM sqlite_master WHERE type IN ('table','index') ORDER BY type,name"))
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        rows = {}
        for table, order in (("documents", "id"), ("audit", "seq"), ("settings", "key"), ("tenant_settings", "namespace,key")):
            if table in tables:
                rows[table] = tuple(db.execute(f"SELECT * FROM {table} ORDER BY {order}"))
    return schema, rows


def test_runtime_constructor_fails_closed_without_creating_database(tmp_path):
    data_dir = tmp_path / "absent"
    for read_only in (False, True):
        with pytest.raises(CatalogSchemaError):
            Catalog(data_dir, "ttd-" + "a" * 32, read_only=read_only)
    assert not data_dir.exists()


def test_read_only_repositories_refuse_sqlite_migration_fallback(tmp_path):
    security_path = tmp_path / "security.sqlite3"
    knowledge_path = tmp_path / "knowledge.sqlite3"
    with pytest.raises(RuntimeError, match="read-only exige PostgreSQL"):
        SecurityRepository(sqlite_path=security_path, read_only=True)
    with pytest.raises(RuntimeError, match="read-only exige PostgreSQL"):
        KnowledgeRepository(sqlite_path=knowledge_path, read_only=True)
    assert not security_path.exists()
    assert not knowledge_path.exists()


def test_runtime_schema_validation_does_not_change_sqlite_schema_or_rows(tmp_path):
    namespace = "ttd-" + "b" * 32
    provision_test_catalog(tmp_path, namespace)
    writer = Catalog(tmp_path, namespace)
    row = writer.insert("doc-read-only", "policy.txt", ".txt", 12, "a" * 64, "test-user")
    writer.close()
    before = _snapshot(tmp_path / "catalog.sqlite3")

    reader = Catalog(tmp_path, namespace, read_only=True)
    try:
        assert reader.list()[0]["id"] == row["id"]
        with pytest.raises(RuntimeError, match="read-only"):
            with reader.transaction():
                pass
        with pytest.raises(sqlite3.OperationalError, match="readonly|read-only"):
            reader.db.execute("UPDATE documents SET status='ready' WHERE id=?", (row["id"],))
    finally:
        reader.close()

    assert _snapshot(tmp_path / "catalog.sqlite3") == before


def test_runtime_rejects_incompatible_catalog_without_repairing_it(tmp_path):
    data_dir = tmp_path / "bad"
    data_dir.mkdir()
    db_path = data_dir / "catalog.sqlite3"
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE documents (id TEXT)")
    before = _snapshot(db_path)
    with pytest.raises(CatalogSchemaError, match="incompleto"):
        Catalog(data_dir, "ttd-" + "c" * 32)
    assert _snapshot(db_path) == before


def test_controlled_provisioner_is_idempotent_and_preserves_catalog_rows(tmp_path):
    namespace = "ttd-" + "d" * 32
    provision_test_catalog(tmp_path, namespace)
    catalog = Catalog(tmp_path, namespace)
    catalog.insert("doc-preserved", "preserved.txt", ".txt", 8, "d" * 64, "test-user")
    catalog.close()
    before = _snapshot(tmp_path / "catalog.sqlite3")

    provision_test_catalog(tmp_path, namespace)

    assert _snapshot(tmp_path / "catalog.sqlite3") == before


def test_read_only_worker_never_claims_catalog_jobs(monkeypatch):
    class NoClaimCatalog:
        def next_job(self):
            raise AssertionError("read-only worker must not claim jobs")

    worker = Worker(NoClaimCatalog(), object(), settings=SimpleNamespace(read_only_mode=True))
    assert asyncio.run(worker.process_once()) is False
    asyncio.run(worker.run())

    class NoClaimRepository:
        default_tenant_id = "tenant-a"

        def claim_next_scan_job(self, **kwargs):
            raise AssertionError("read-only scanner must not claim jobs")

        def upsert_scanner(self, record):
            raise AssertionError("read-only scanner must not update inventory")

    monkeypatch.setenv("AEGISBOX_READ_ONLY_MODE", "true")
    repo = NoClaimRepository()
    assert process_one_job(repo, None, {}) is False
    assert refresh_scanner_inventory(repo) == []
