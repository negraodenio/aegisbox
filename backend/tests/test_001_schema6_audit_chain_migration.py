"""Migration 006 integration test; only targets the named disposable test DB."""
import os
from pathlib import Path

import pytest


def _admin_dsn():
    dsn = os.environ.get("AEGISBOX_TEST_ADMIN_DSN", "").strip()
    if not dsn or os.environ.get("AEGISBOX_DISPOSABLE_TEST_ACK") != "YES":
        pytest.skip("Migration 006 test requires an explicitly acknowledged disposable PostgreSQL test DB.")
    from psycopg.conninfo import conninfo_to_dict

    info = conninfo_to_dict(dsn)
    if info.get("dbname") != "aegisbox_v213_test" or info.get("host") not in {"localhost", "127.0.0.1", "::1"}:
        pytest.fail("Migration test accepts only loopback aegisbox_v213_test PostgreSQL.")
    return dsn


def _script(name: str) -> str:
    return Path(__file__).resolve().parents[1].joinpath("migrations", name).read_text(encoding="utf-8")


def _version(cur) -> int:
    cur.execute("SELECT COALESCE(MAX(version),0) FROM aegisbox_security.schema_migrations")
    return int(cur.fetchone()[0])


def test_006_up_down_up_idempotence_and_chain_seq_backfill():
    dsn = _admin_dsn()
    import psycopg

    up_sql = _script("006_aegisbox_audit_chain_seq_up.sql")
    down_sql = _script("006_aegisbox_audit_chain_seq_down.sql")

    with psycopg.connect(dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            assert _version(cur) == 5, "disposable DB must be at v5 after test_000_schema5_migration"
            cur.execute(
                "INSERT INTO aegisbox_security.audit_events "
                "(event_id,tenant_id,source,category,action,resource,actor_id,result,correlation_id,metadata_json,prev_hash,event_hash,created_at) "
                "VALUES "
                "('aud-mig006-1','migration-test','test','cat','act1','res','u1','success','corr1','{}','GENESIS','h1','2026-12-14T00:00:01Z'),"
                "('aud-mig006-2','migration-test','test','cat','act2','res','u1','success','corr2','{}','h1','h2','2026-12-14T00:00:02Z') "
                "ON CONFLICT (event_id) DO NOTHING"
            )

            cur.execute(up_sql)
            cur.execute(up_sql)
            assert _version(cur) == 6
            cur.execute(
                "SELECT event_id, chain_seq FROM aegisbox_security.audit_events "
                "WHERE tenant_id='migration-test' ORDER BY chain_seq ASC"
            )
            assert cur.fetchall() == [("aud-mig006-1", 1), ("aud-mig006-2", 2)]

            cur.execute(down_sql)
            assert _version(cur) == 5
            cur.execute(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_schema='aegisbox_security' AND table_name='audit_events' AND column_name='chain_seq'"
            )
            assert cur.fetchone()[0] == 0

            cur.execute(up_sql)
            assert _version(cur) == 6
            cur.execute("DELETE FROM aegisbox_security.audit_events WHERE tenant_id='migration-test'")
