"""Migration 005 integration test; only targets the named disposable test DB."""
import os
from pathlib import Path

import pytest


def _admin_dsn():
    dsn = os.environ.get("AEGISBOX_TEST_ADMIN_DSN", "").strip()
    if not dsn or os.environ.get("AEGISBOX_DISPOSABLE_TEST_ACK") != "YES":
        pytest.skip("Migration test requires an explicitly acknowledged disposable PostgreSQL test DB.")
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    info = conninfo_to_dict(dsn)
    if info.get("dbname") != "aegisbox_v213_test" or info.get("host") not in {"localhost", "127.0.0.1", "::1"}:
        pytest.fail("Migration test accepts only loopback aegisbox_v213_test PostgreSQL.")
    return dsn


def _script(path):
    return Path(__file__).resolve().parents[1].joinpath("migrations", path).read_text(encoding="utf-8")


def _version(cur):
    cur.execute("SELECT COALESCE(MAX(version),0) FROM aegisbox_security.schema_migrations")
    return cur.fetchone()[0]


def test_005_up_down_idempotence_rls_and_v4_data_preservation():
    dsn = _admin_dsn()
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict

    up_sql = _script("005_aegisbox_tenant_memberships_up.sql")
    down_sql = _script("005_aegisbox_tenant_memberships_down.sql")
    app_role = conninfo_to_dict(os.environ["AEGISBOX_TEST_APP_DSN"]).get("user")
    reader_role = conninfo_to_dict(os.environ["AEGISBOX_TEST_READER_DSN"]).get("user")
    with psycopg.connect(dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            assert _version(cur) == 4, "disposable database must be at v4 before this migration test"
            cur.execute(
                "INSERT INTO aegisbox_security.assets "
                "(asset_id,name,asset_type,target_ref,created_at,updated_at,tenant_id) "
                "VALUES ('migration-005-preserve','preserve','application_source','test://preserve',now()::text,now()::text,'migration-test') "
                "ON CONFLICT (tenant_id,asset_id) DO NOTHING"
            )
            cur.execute("SELECT count(*) FROM aegisbox_security.assets WHERE tenant_id='migration-test' AND asset_id='migration-005-preserve'")
            assert cur.fetchone()[0] == 1

            cur.execute(up_sql)
            cur.execute(up_sql)
            cur.execute(sql.SQL("GRANT SELECT ON TABLE aegisbox_security.tenant_memberships TO {}, {}").format(sql.Identifier(app_role), sql.Identifier(reader_role)))
            assert _version(cur) == 5
            cur.execute("SELECT count(*) FROM aegisbox_security.schema_migrations WHERE version=5 AND name='005_aegisbox_tenant_memberships_up'")
            assert cur.fetchone()[0] == 1
            cur.execute(
                "SELECT c.relrowsecurity,c.relforcerowsecurity,p.cmd,p.qual "
                "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                "LEFT JOIN pg_policies p ON p.schemaname=n.nspname AND p.tablename=c.relname "
                "WHERE n.nspname='aegisbox_security' AND c.relname='tenant_memberships'"
            )
            rls = cur.fetchone()
            assert rls and rls[0] and rls[1] and rls[2] == "SELECT" and "app.current_user_id" in rls[3]
            cur.execute(
                "SELECT count(*) FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid "
                "JOIN pg_namespace n ON n.oid=t.relnamespace "
                "WHERE n.nspname='aegisbox_security' AND t.relname='tenant_memberships' "
                "AND c.contype IN ('p','c')"
            )
            assert cur.fetchone()[0] == 2  # user_id primary key and status CHECK
            cur.execute("SELECT indexdef FROM pg_indexes WHERE schemaname='aegisbox_security' AND tablename='tenant_memberships'")
            index_definitions = [row[0].lower() for row in cur.fetchall()]
            assert any("unique index" in item and "user_id" in item for item in index_definitions)
            cur.execute("SELECT count(*) FROM aegisbox_security.assets WHERE tenant_id='migration-test' AND asset_id='migration-005-preserve'")
            assert cur.fetchone()[0] == 1

            cur.execute(
                "INSERT INTO aegisbox_security.tenant_memberships(user_id,tenant_id,role,status) "
                "VALUES ('migration-005-test-user','tenant-a','USER','active')"
            )
            with pytest.raises(psycopg.Error):
                cur.execute(down_sql)
            conn.rollback()
            cur.execute("SELECT count(*) FROM aegisbox_security.tenant_memberships WHERE user_id='migration-005-test-user'")
            assert cur.fetchone()[0] == 1
            assert _version(cur) == 5

            cur.execute("DELETE FROM aegisbox_security.tenant_memberships WHERE user_id='migration-005-test-user'")
            cur.execute(down_sql)
            cur.execute("SELECT to_regclass('aegisbox_security.tenant_memberships')")
            assert cur.fetchone()[0] is None
            assert _version(cur) == 4
            cur.execute("SELECT count(*) FROM aegisbox_security.assets WHERE tenant_id='migration-test' AND asset_id='migration-005-preserve'")
            assert cur.fetchone()[0] == 1

            cur.execute(up_sql)
            cur.execute(sql.SQL("GRANT SELECT ON TABLE aegisbox_security.tenant_memberships TO {}, {}").format(sql.Identifier(app_role), sql.Identifier(reader_role)))
            assert _version(cur) == 5
