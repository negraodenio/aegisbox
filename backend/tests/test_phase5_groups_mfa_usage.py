"""FASE 5 tests — Department/group pre-retrieval ACL, forced ADMIN MFA/TOTP, and aggregated usage reporting."""
from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx

from catalog_support import provision_test_catalog
from test_backend import MUTATION
from talk_to_data.aegisbox.mfa import totp_code
from talk_to_data.app import create_app
from talk_to_data.config import Settings

ADMIN = "6750000000000000000000a1"
USER_A = "6750000000000000000000b1"
USER_B = "6750000000000000000000b2"


def _h(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}", **MUTATION}


def _make_app(tmp: Path, *, enforce_admin_mfa: bool = False):
    captured: dict = {"queried_file_ids": []}
    users = {
        "Bearer tok-admin": {"_id": ADMIN, "role": "ADMIN", "name": "Admin PT", "email": "admin@empresa.pt"},
        "Bearer tok-a": {"_id": USER_A, "role": "USER", "name": "Ana Fin", "email": "ana.fin@empresa.pt"},
        "Bearer tok-b": {"_id": USER_B, "role": "USER", "name": "Bruno Jur", "email": "bruno.jur@empresa.pt"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(200, json=users[request.headers["authorization"]])
        if request.url.path == "/query_multiple":
            body = json.loads(request.content.decode("utf-8"))
            fids = list(body.get("file_ids") or [])
            captured["queried_file_ids"].append(fids)
            return httpx.Response(
                200,
                json=[[{"page_content": "Informação do departamento autorizado: 100 EUR.", "metadata": {"file_id": fids[0], "page": 0}}, 0.1]]
                if fids
                else [],
            )
        if request.url.path == "/api/chat":
            return httpx.Response(200, json={"message": {"content": "Resposta baseada no documento [1]."}})
        return httpx.Response(404, json={})

    s = replace(
        Settings.from_env(),
        data_dir=tmp,
        org_id="aaaabbbbccccddddeeeeffff11112222",
        public_url=MUTATION["Origin"],
        chat_model="amalia-9b",
        edition="pt",
        strict_edition_models=True,
        legacy_auth_enabled=False,
        auto_extract_knowledge=False,
        adaptive_ingestion_enabled=False,
        tenancy_mode="single-tenant",
        strict_tenant_membership=False,
        enforce_admin_mfa=enforce_admin_mfa,
    )
    provision_test_catalog(s.data_dir, s.namespace, multi_tenant=False)
    return create_app(s, transport=httpx.MockTransport(handler), start_worker=False), captured


def _upload_ready(app, client: TestClient, tok: str, name: str, text: str, group_id: str | None = None) -> str:
    data = {"scope": "corporate"}
    if group_id:
        data["group_id"] = group_id
    r = client.post(
        "/api/documents",
        headers=_h(tok),
        data=data,
        files=[("files", (name, text.encode("utf-8"), "text/plain"))],
    )
    assert r.status_code == 200, r.text
    doc_id = r.json()["documents"][0]["id"]
    app.state.catalog.set_status(doc_id, "ready", tenant_id=app.state.settings.namespace)
    return doc_id


def test_department_acl_isolation_library_direct_url_and_rag(tmp_path: Path):
    app, captured = _make_app(tmp_path, enforce_admin_mfa=False)
    with TestClient(app) as client:
        g_fin = client.post("/api/groups", headers=_h("tok-admin"), json={"name": "Financeiro"}).json()["group"]
        g_jur = client.post("/api/groups", headers=_h("tok-admin"), json={"name": "Jurídico"}).json()["group"]

        assert client.post(f"/api/groups/{g_fin['id']}/members", headers=_h("tok-admin"), json={"user_id": USER_A}).status_code == 200
        assert client.post(f"/api/groups/{g_jur['id']}/members", headers=_h("tok-admin"), json={"user_id": USER_B}).status_code == 200

        doc_fin = _upload_ready(app, client, "tok-admin", "orcamento_fin.txt", "Orçamento confidencial do Financeiro.", g_fin["id"])
        doc_jur = _upload_ready(app, client, "tok-admin", "processo_jur.txt", "Processo litigioso SEGREDO-JUR-999.", g_jur["id"])
        doc_gen = _upload_ready(app, client, "tok-admin", "manual_geral.txt", "Manual geral acessível a toda a empresa.", None)

        # Library list isolation: Financeiro sees Financeiro + General, NEVER Jurídico
        docs_a = client.get("/api/documents", headers={"Authorization": "Bearer tok-a"}).json()["documents"]
        ids_a = {d["id"] for d in docs_a}
        assert doc_fin in ids_a and doc_gen in ids_a and doc_jur not in ids_a
        fin_item = next(d for d in docs_a if d["id"] == doc_fin)
        assert fin_item["group_name"] == "Financeiro"

        # Direct URL isolation (404 on every endpoint for out-of-group doc)
        assert client.get(f"/api/documents/{doc_jur}/download", headers={"Authorization": "Bearer tok-a"}).status_code == 404
        assert client.get(f"/api/documents/{doc_jur}/content", headers={"Authorization": "Bearer tok-a"}).status_code == 404
        assert client.get(f"/api/documents/{doc_jur}/xray", headers={"Authorization": "Bearer tok-a"}).status_code == 404
        assert client.post(f"/api/documents/{doc_jur}/validate", headers=_h("tok-a"), json={}).status_code == 404

        # Pre-retrieval RAG ACL: Jurídico's file_id is NEVER sent to /query_multiple
        ask_a = client.post("/api/ask", headers=_h("tok-a"), json={"question": "Qual o segredo SEGREDO-JUR-999?"})
        assert ask_a.status_code == 200, ask_a.text
        assert len(captured["queried_file_ids"]) == 1
        sent_ids = set(captured["queried_file_ids"][0])
        assert doc_fin in sent_ids and doc_gen in sent_ids
        assert doc_jur not in sent_ids

        # GraphRAG search also excludes Jurídico hits
        gr_a = client.post("/api/knowledge/graphrag/search", headers=_h("tok-a"), json={"query": "SEGREDO-JUR-999"})
        assert gr_a.status_code == 200, gr_a.text
        assert all(r.get("document_id") != doc_jur for r in gr_a.json().get("results", []))

        # Fail-closed group deletion: cannot delete Jurídico while doc is still bound
        del_fail = client.delete(f"/api/groups/{g_jur['id']}", headers=_h("tok-admin"))
        assert del_fail.status_code == 409

        # Non-admin cannot create or modify groups
        assert client.post("/api/groups", headers=_h("tok-a"), json={"name": "Invasor"}).status_code == 403
        assert client.patch(f"/api/documents/{doc_fin}/group", headers=_h("tok-a"), json={"group_id": None}).status_code == 403


def test_mfa_forced_for_admin_and_configurable_for_users(tmp_path: Path):
    app, _ = _make_app(tmp_path, enforce_admin_mfa=True)
    with TestClient(app) as client:
        # ADMIN without MFA is blocked (403 + X-AegisBox-MFA-Required)
        blk = client.get("/api/documents", headers={"Authorization": "Bearer tok-admin"})
        assert blk.status_code == 403
        assert blk.headers.get("x-aegisbox-mfa-required") == "true"

        # /api/me still works so UI knows MFA setup is required
        me = client.get("/api/me", headers={"Authorization": "Bearer tok-admin"}).json()
        assert me["mfa"]["required"] is True and me["mfa"]["enabled"] is False and me["mfa"]["enforced"] is True

        # Regular USER is NOT blocked while users_mfa_required is False
        assert client.get("/api/documents", headers={"Authorization": "Bearer tok-a"}).status_code == 200

        # Enroll & verify TOTP for ADMIN using real RFC 6238 code
        enr = client.post("/api/auth/mfa/enroll", headers=_h("tok-admin"))
        assert enr.status_code == 200, enr.text
        secret = enr.json()["secret"]
        assert enr.json()["otpauth_uri"].startswith("otpauth://totp/")

        # Invalid code rejected
        assert client.post("/api/auth/mfa/verify", headers=_h("tok-admin"), json={"code": "000000"}).status_code in (400,)
        valid_code = totp_code(secret)
        ver = client.post("/api/auth/mfa/verify", headers=_h("tok-admin"), json={"code": valid_code})
        assert ver.status_code == 200, ver.text
        assert ver.json()["mfa"]["enabled"] is True
        assert len(ver.json()["recovery_codes"]) == 8

        # ADMIN is now unlocked!
        assert client.get("/api/documents", headers={"Authorization": "Bearer tok-admin"}).status_code == 200

        # ADMIN CANNOT disable mandatory ADMIN MFA
        bad_pol = client.patch("/api/auth/mfa/policy", headers=_h("tok-admin"), json={"admin_mfa_required": False})
        assert bad_pol.status_code == 400

        # ADMIN enables MFA requirement for ALL users -> USER_A immediately blocked until enrolled
        ok_pol = client.patch("/api/auth/mfa/policy", headers=_h("tok-admin"), json={"users_mfa_required": True})
        assert ok_pol.status_code == 200 and ok_pol.json()["users_mfa_required"] is True
        assert client.get("/api/documents", headers={"Authorization": "Bearer tok-a"}).status_code == 403

        # USER_A enrolls and verifies TOTP -> unlocked
        s_a = client.post("/api/auth/mfa/enroll", headers=_h("tok-a")).json()["secret"]
        assert client.post("/api/auth/mfa/verify", headers=_h("tok-a"), json={"code": totp_code(s_a)}).status_code == 200
        assert client.get("/api/documents", headers={"Authorization": "Bearer tok-a"}).status_code == 200


def test_aggregated_usage_report_has_no_individual_content_or_user_identifiers(tmp_path: Path):
    app, _ = _make_app(tmp_path, enforce_admin_mfa=False)
    with TestClient(app) as client:
        g_fin = client.post("/api/groups", headers=_h("tok-admin"), json={"name": "Financeiro"}).json()["group"]
        g_jur = client.post("/api/groups", headers=_h("tok-admin"), json={"name": "Jurídico"}).json()["group"]
        client.post(f"/api/groups/{g_fin['id']}/members", headers=_h("tok-admin"), json={"user_id": USER_A})
        client.post(f"/api/groups/{g_jur['id']}/members", headers=_h("tok-admin"), json={"user_id": USER_B})

        # Seed events containing sensitive strings (questions, filenames, user IDs)
        tid = app.state.settings.namespace
        app.state.repo.append_audit(
            source="rag", category="document_query", action="rag_question_asked",
            resource="PERGUNTA-ULTRA-SECRETA-FIN", actor_id=USER_A, result="success",
            correlation_id="u1", metadata={"question": "Qual o salario do CEO?"}, tenant_id=tid,
        )
        app.state.repo.append_audit(
            source="document_workspace", category="document_drafting", action="document_draft_generated",
            resource="contrato_sigiloso_jur.md", actor_id=USER_B, result="success",
            correlation_id="u2", metadata={}, tenant_id=tid,
        )

        # Regular user cannot access admin usage report
        assert client.get("/api/control-center/usage-report?days=30", headers={"Authorization": "Bearer tok-a"}).status_code == 403

        rep = client.get("/api/control-center/usage-report?days=30", headers={"Authorization": "Bearer tok-admin"})
        assert rep.status_code == 200, rep.text
        data = rep.json()
        assert data["totals"]["rag_queries"] == 1
        assert data["totals"]["drafts_generated"] == 1
        by_name = {g["group_name"]: g for g in data["groups"]}
        assert by_name["Financeiro"]["rag_queries"] == 1
        assert by_name["Jurídico"]["drafts_generated"] == 1

        # Strict privacy guarantee: ZERO user IDs, emails, filenames, or question content in JSON
        serialized = json.dumps(data, ensure_ascii=False)
        for forbidden in (USER_A, USER_B, ADMIN, "ana.fin@empresa.pt", "bruno.jur@empresa.pt", "PERGUNTA-ULTRA-SECRETA", "contrato_sigiloso_jur.md", "salario do CEO"):
            assert forbidden not in serialized, f"Privacy leak detected: {forbidden}"
