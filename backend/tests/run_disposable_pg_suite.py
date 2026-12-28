"""Bootstrap and run PostgreSQL integration tests on a fresh disposable DB.

This helper is deliberately limited to a loopback `aegisbox_v213_test` database.
It refuses an existing AegisBox schema and never drops or cleans a schema.
"""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from talk_to_data.aegisbox import db as security_db


APP_ROLE = "aegisbox_v213_app"
SCANNER_ROLE = "aegisbox_v213_scanner"
READER_ROLE = "aegisbox_v213_reader"


def _admin_dsn() -> str:
    port = os.environ.get("AEGISBOX_DISPOSABLE_PG_PORT", "").strip()
    password = os.environ.get("AEGISBOX_DISPOSABLE_PG_ADMIN_PASSWORD", "")
    if not port.isdecimal() or not password or os.environ.get("AEGISBOX_DISPOSABLE_TEST_ACK") != "YES":
        raise RuntimeError("Defina porta, credencial efémera e confirmação da base PostgreSQL descartável.")
    return make_conninfo(
        dbname="aegisbox_v213_test",
        user="postgres",
        password=password,
        host="127.0.0.1",
        port=int(port),
        sslmode="disable",
    )


def _safe_database(dsn: str):
    info = conninfo_to_dict(dsn)
    if info.get("dbname") != "aegisbox_v213_test" or info.get("host") not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Apenas a base aegisbox_v213_test em loopback é aceite.")


def _execute_file(cur, name: str):
    path = Path(__file__).resolve().parents[1] / "migrations" / name
    cur.execute(path.read_text(encoding="utf-8"))


def _create_role(cur, name: str) -> str:
    password = secrets.token_urlsafe(32)
    cur.execute(
        sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS PASSWORD {}")
        .format(sql.Identifier(name), sql.Literal(password))
    )
    return password


def _grant(cur, schema: str, table: str, privileges: tuple[str, ...], role: str):
    relation = sql.SQL("{}.{}").format(sql.Identifier(schema), sql.Identifier(table))
    cur.execute(
        sql.SQL("GRANT {} ON TABLE {} TO {}").format(
            sql.SQL(", ").join(sql.SQL(value) for value in privileges), relation, sql.Identifier(role)
        )
    )


def _bootstrap(dsn: str):
    _safe_database(dsn)
    with psycopg.connect(dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regnamespace('aegisbox_security'), to_regnamespace('aegisbox_knowledge')")
            if any(cur.fetchone()):
                raise RuntimeError("A base descartável já contém schemas AegisBox; não será limpa nem reutilizada.")

            for statement in security_db._PG_DDL:
                cur.execute(statement)
            _execute_file(cur, "002_aegisbox_knowledge_up.sql")
            _execute_file(cur, "003_aegisbox_adaptive_ingestion_up.sql")
            cur.execute(
                "INSERT INTO aegisbox_knowledge.schema_migrations(version,name,applied_at) VALUES "
                "(2,'002_aegisbox_knowledge_up',now()),(3,'003_aegisbox_adaptive_ingestion_up',now()) "
                "ON CONFLICT(version) DO NOTHING"
            )
            _execute_file(cur, "004_aegisbox_security_multitenant_up.sql")

            app_password = _create_role(cur, APP_ROLE)
            scanner_password = _create_role(cur, SCANNER_ROLE)
            reader_password = _create_role(cur, READER_ROLE)
            cur.execute(sql.SQL("GRANT USAGE ON SCHEMA aegisbox_security,aegisbox_knowledge TO {}").format(sql.Identifier(APP_ROLE)))
            cur.execute(sql.SQL("GRANT USAGE ON SCHEMA aegisbox_security TO {}").format(sql.Identifier(SCANNER_ROLE)))
            cur.execute(sql.SQL("GRANT USAGE ON SCHEMA aegisbox_security,aegisbox_knowledge TO {}").format(sql.Identifier(READER_ROLE)))

            for table in security_db.TENANT_OWNED_TABLES:
                _grant(cur, security_db.SCHEMA_NAME, table, ("SELECT", "INSERT", "UPDATE", "DELETE"), APP_ROLE)
                _grant(cur, security_db.SCHEMA_NAME, table, ("SELECT",), READER_ROLE)
            for table in ("schema_migrations", "scanners", "compliance_frameworks"):
                _grant(cur, security_db.SCHEMA_NAME, table, ("SELECT",), APP_ROLE)
                _grant(cur, security_db.SCHEMA_NAME, table, ("SELECT",), READER_ROLE)
            for table in security_db.KNOWLEDGE_RLS_TABLES:
                _grant(cur, "aegisbox_knowledge", table, ("SELECT", "INSERT", "UPDATE", "DELETE"), APP_ROLE)
                _grant(cur, "aegisbox_knowledge", table, ("SELECT",), READER_ROLE)
            _grant(cur, "aegisbox_knowledge", "schema_migrations", ("SELECT",), APP_ROLE)
            _grant(cur, "aegisbox_knowledge", "schema_migrations", ("SELECT",), READER_ROLE)

            scanner_tables = {"assets", "scan_jobs", "sbom_artifacts", "findings", "findings_history", "correlations", "audit_events"}
            for table in scanner_tables:
                _grant(cur, security_db.SCHEMA_NAME, table, ("SELECT", "INSERT", "UPDATE", "DELETE"), SCANNER_ROLE)
            _grant(cur, security_db.SCHEMA_NAME, "schema_migrations", ("SELECT",), SCANNER_ROLE)
            _grant(cur, security_db.SCHEMA_NAME, "scanners", ("SELECT", "INSERT", "UPDATE"), SCANNER_ROLE)

    return app_password, scanner_password, reader_password


def main() -> int:
    admin_dsn = _admin_dsn()
    app_password, scanner_password, reader_password = _bootstrap(admin_dsn)
    port = int(os.environ["AEGISBOX_DISPOSABLE_PG_PORT"])
    os.environ["AEGISBOX_TEST_ADMIN_DSN"] = admin_dsn
    os.environ["AEGISBOX_TEST_APP_DSN"] = make_conninfo(
        dbname="aegisbox_v213_test", user=APP_ROLE, password=app_password, host="127.0.0.1", port=port, sslmode="disable"
    )
    os.environ["AEGISBOX_TEST_SCANNER_DSN"] = make_conninfo(
        dbname="aegisbox_v213_test", user=SCANNER_ROLE, password=scanner_password, host="127.0.0.1", port=port, sslmode="disable"
    )
    os.environ["AEGISBOX_TEST_READER_DSN"] = make_conninfo(
        dbname="aegisbox_v213_test", user=READER_ROLE, password=reader_password, host="127.0.0.1", port=port, sslmode="disable"
    )
    os.environ["AEGISBOX_DISPOSABLE_TEST_ACK"] = "YES"

    basetemp = Path(os.environ.get("AEGISBOX_TEST_BASETEMP", "")).resolve()
    if not str(basetemp) or basetemp.exists():
        raise RuntimeError("AEGISBOX_TEST_BASETEMP deve apontar para uma pasta curta ainda inexistente.")
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    import pytest

    tests_dir = Path(__file__).resolve().parent
    print("Base PostgreSQL descartável preparada; a iniciar a suíte completa.", flush=True)
    return int(pytest.main(["-p", "no:cacheprovider", "--tb=short", "--basetemp", str(basetemp), "-q", str(tests_dir)]))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print("Suit PostgreSQL descartável falhou: " + type(exc).__name__ + ": " + str(exc), file=sys.stderr)
        raise
