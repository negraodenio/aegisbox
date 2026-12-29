"""Phase 9.4 tests — Content-free diagnostics (marker absent!) & consented temporary support sessions."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from catalog_support import provision_test_catalog
from test_backend import MUTATION
from talk_to_data.aegisbox.support import SupportSessionError, SupportSessionManager, redact_support_text
from talk_to_data.app import create_app
from talk_to_data.config import Settings

ADMIN_ID = "6750000000000000000000f1"
USER_ID = "6750000000000000000000f2"

MARKER_FILENAME = "MARCADOR_DOC_94_SECRETO.txt"
MARKER_CONTENT = "MARCADOR_CONTEUDO_94_XYZ_CONFIDENCIAL"


def _h(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}", **MUTATION}


def test_diagnostics_never_leaks_marker_filename_content_or_secrets(tmp_path: Path):
    users = {
        "Bearer tok-admin": {"_id": ADMIN_ID, "role": "ADMIN", "name": "Admin", "email": "admin@ex.pt"},
        "Bearer tok-user": {"_id": USER_ID, "role": "USER", "name": "User", "email": "user@ex.pt"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(200, json=users[request.headers["authorization"]])
        return httpx.Response(200, json={})

    s = replace(
        Settings.from_env(),
        data_dir=tmp_path,
        org_id="aaaabbbbccccddddeeeeffff77778888",
        public_url=MUTATION["Origin"],
        chat_model="amalia-9b",
        edition="pt",
        strict_edition_models=True,
        legacy_auth_enabled=False,
        auto_extract_knowledge=False,
        adaptive_ingestion_enabled=False,
        tenancy_mode="single-tenant",
        strict_tenant_membership=False,
        enforce_admin_mfa=False,
    )
    provision_test_catalog(s.data_dir, s.namespace, multi_tenant=False)
    app = create_app(s, transport=httpx.MockTransport(handler), start_worker=False)

    with TestClient(app) as client:
        # Upload a marker document & inject the marker + secret email/NIF/token into error message
        up = client.post(
            "/api/documents",
            headers=_h("tok-admin"),
            data={"scope": "corporate"},
            files=[("files", (MARKER_FILENAME, MARKER_CONTENT.encode("utf-8"), "text/plain"))],
        )
        assert up.status_code == 200, up.text
        doc_id = up.json()["documents"][0]["id"]
        app.state.catalog.set_status(
            doc_id,
            "error",
            error=f"Falha ao ler {MARKER_FILENAME}: trecho '{MARKER_CONTENT}' cliente@empresa.pt NIF 212345678 Bearer tok123456789",
            tenant_id=s.namespace,
        )

        # USER cannot generate diagnostic bundle
        assert client.get("/api/support/diagnostics/preview", headers=_h("tok-user")).status_code == 403

        # ADMIN generates content-free diagnostic bundle
        diag_resp = client.get("/api/support/diagnostics/preview", headers=_h("tok-admin"))
        assert diag_resp.status_code == 200, diag_resp.text
        diag_json = json.dumps(diag_resp.json(), ensure_ascii=False)

        assert MARKER_FILENAME not in diag_json
        assert "MARCADOR_DOC_94_SECRETO" not in diag_json
        assert MARKER_CONTENT not in diag_json
        assert "cliente@empresa.pt" not in diag_json
        assert "212345678" not in diag_json
        assert "tok123456789" not in diag_json
        assert diag_resp.json()["documents_summary"]["total_count"] == 1
        assert diag_resp.json()["documents_summary"]["by_status"]["error"] == 1

    # Direct redactor sanity
    clean = redact_support_text(
        "Erro em C:\\Users\\cliente\\contrato.pdf IBAN PT50000201231234567890154",
        forbidden_terms={"SEGREDO_EXTRA"},
    )
    assert "contrato.pdf" not in clean and "PT50000201231234567890154" not in clean


def test_support_session_code_lifecycle_revoke_expiry_and_audit(tmp_path: Path):
    clock = {"now": datetime(2026, 12, 29, 10, 0, 0, tzinfo=timezone.utc)}
    audits: list[str] = []
    mgr = SupportSessionManager(
        tmp_path / "support",
        audit_callback=lambda action, _actor, _meta: audits.append(action),
        now_fn=lambda: clock["now"],
    )

    # 1. Create 30-min session -> code hashed on disk (never plaintext)
    created = mgr.create_session(ADMIN_ID, ttl_minutes=30, reason="Verificar backup")
    code = created["temporary_code"]
    sid = created["session"]["id"]
    raw_store = (tmp_path / "support" / "sessions.json").read_text(encoding="utf-8")
    assert code not in raw_store
    assert mgr.get_status()["active_session"]["id"] == sid

    # 2. Invalid code denied
    with pytest.raises(SupportSessionError) as exc:
        mgr.verify_access_code("SUP-0000-0000")
    assert exc.value.code == "INVALID_SUPPORT_CODE"

    # 3. Valid code accepted & increments access_count
    acc = mgr.verify_access_code(code)
    assert acc["access_count"] == 1

    # 4. Revoke immediately -> access denied
    mgr.revoke_session(sid, actor_id=ADMIN_ID)
    assert mgr.get_status()["active_session"] is None
    with pytest.raises(SupportSessionError) as exc:
        mgr.verify_access_code(code)
    assert exc.value.code == "SESSION_REVOKED"

    # 5. New session expires after TTL -> denied & marked expired
    c2 = mgr.create_session(ADMIN_ID, ttl_minutes=15, reason="Diagnóstico curto")
    clock["now"] = clock["now"] + timedelta(minutes=16)
    with pytest.raises(SupportSessionError) as exc:
        mgr.verify_access_code(c2["temporary_code"])
    assert exc.value.code == "SESSION_EXPIRED"
    assert mgr.get_status()["active_session"] is None

    assert "support_session_created" in audits
    assert "support_session_access_granted" in audits
    assert "support_session_access_denied" in audits
    assert "support_session_revoked" in audits
    assert "support_session_expired" in audits


def test_support_session_api_access_and_immediate_cut(tmp_path: Path):
    users = {
        "Bearer tok-admin": {"_id": ADMIN_ID, "role": "ADMIN", "name": "Admin", "email": "admin@ex.pt"},
        "Bearer tok-user": {"_id": USER_ID, "role": "USER", "name": "User", "email": "user@ex.pt"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(200, json=users[request.headers["authorization"]])
        return httpx.Response(200, json={})

    s = replace(
        Settings.from_env(),
        data_dir=tmp_path,
        org_id="aaaabbbbccccddddeeeeffff99990000",
        public_url=MUTATION["Origin"],
        chat_model="amalia-9b",
        edition="pt",
        strict_edition_models=True,
        legacy_auth_enabled=False,
        auto_extract_knowledge=False,
        adaptive_ingestion_enabled=False,
        tenancy_mode="single-tenant",
        strict_tenant_membership=False,
        enforce_admin_mfa=False,
    )
    provision_test_catalog(s.data_dir, s.namespace, multi_tenant=False)
    app = create_app(s, transport=httpx.MockTransport(handler), start_worker=False)

    with TestClient(app) as client:
        # USER blocked from creating/listing sessions
        assert client.get("/api/support/sessions", headers=_h("tok-user")).status_code == 403
        assert client.post("/api/support/sessions", headers=_h("tok-user"), json={"ttl_minutes": 30}).status_code == 403

        # Upload marker doc
        client.post(
            "/api/documents",
            headers=_h("tok-admin"),
            data={"scope": "corporate"},
            files=[("files", (MARKER_FILENAME, MARKER_CONTENT.encode("utf-8"), "text/plain"))],
        )

        # Access without code denied
        assert client.post("/api/support/sessions/access", headers=MUTATION, json={}).status_code == 403

        # ADMIN opens 30-min session
        cr = client.post("/api/support/sessions", headers=_h("tok-admin"), json={"ttl_minutes": 30, "reason": "Suporte"})
        assert cr.status_code == 200
        code = cr.json()["temporary_code"]
        sid = cr.json()["session"]["id"]

        # Valid temporary code retrieves ONLY content-free diagnostics (no marker!)
        acc = client.post("/api/support/sessions/access", headers=MUTATION, json={"code": code})
        assert acc.status_code == 200
        acc_json = json.dumps(acc.json()["diagnostics"], ensure_ascii=False)
        assert MARKER_FILENAME not in acc_json and MARKER_CONTENT not in acc_json

        # Admin cuts session -> access immediately denied
        rv = client.post(f"/api/support/sessions/{sid}/revoke", headers=_h("tok-admin"), json={})
        assert rv.status_code == 200 and rv.json()["session"]["status"] == "revoked"
        assert client.post("/api/support/sessions/access", headers=MUTATION, json={"code": code}).status_code == 403
