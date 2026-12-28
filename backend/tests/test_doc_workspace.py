"""Self-service document validation / compliance / studio endpoints for ALL authenticated users."""
from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx

from catalog_support import provision_test_catalog
from test_backend import MUTATION
from talk_to_data.app import create_app
from talk_to_data.config import Settings
from talk_to_data.knowledge.doc_intel import assess_compliance_applicability

ADMIN = "6750000000000000000000a1"
USER_A = "6750000000000000000000b1"
USER_B = "6750000000000000000000b2"

CONTRACT = (
    "CONTRATO DE PRESTAÇÃO DE SERVIÇOS\n"
    "PRIMEIRA: Alfa Lda\nSEGUNDA: Beta SA\n"
    "O prestador trata dados pessoais ao abrigo da Lei n.º 67/98.\n"
    "A disponibilidade do serviço é de 99,9%. Preço: 10.000 EUR (vinte mil euros).\n"
    "Ver Anexo C para detalhes.\n"
)


def _settings(tmp: Path) -> Settings:
    s = replace(
        Settings.from_env(),
        data_dir=tmp,
        org_id="aaaabbbbccccddddeeeeffff11112222",
        public_url=MUTATION["Origin"],
        legacy_auth_enabled=False,
        extended_formats=True,
        auto_extract_knowledge=False,
        adaptive_ingestion_enabled=False,
        tenancy_mode="single-tenant",
        strict_tenant_membership=False,
    )
    provision_test_catalog(s.data_dir, s.namespace, multi_tenant=False)
    return s


def _client(tmp: Path):
    users = {
        "Bearer tok-admin": {"_id": ADMIN, "role": "ADMIN"},
        "Bearer tok-a": {"_id": USER_A, "role": "USER"},
        "Bearer tok-b": {"_id": USER_B, "role": "USER"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(200, json=users[request.headers["authorization"]])
        return httpx.Response(404, json={})

    app = create_app(_settings(tmp), transport=httpx.MockTransport(handler), start_worker=False)
    return app


def _h(tok: str):
    return {"Authorization": f"Bearer {tok}", **MUTATION}


def _upload(client, tok: str, scope: str, name: str, body: str):
    r = client.post(
        "/api/documents",
        headers=_h(tok),
        data={"scope": scope},
        files={"files": (name, body.encode("utf-8"), "text/plain")},
    )
    assert r.status_code == 200, r.text
    return r.json()["documents"][0]["id"]


def test_compliance_assessment_detects_frameworks_and_repealed_law():
    findings = [{"section_reference": "Referências", "explanation": "Lei n.º 67/98 (revogada)", "severity": "high"}]
    res = assess_compliance_applicability(CONTRACT, "contrato.txt", "contract", findings)
    by_id = {f["framework_id"]: f for f in res["frameworks"]}
    assert {"RGPD", "NIS2", "DORA", "AI_ACT", "LABOUR_PT", "GOVERNANCE_ISO27001"} == set(by_id)
    assert by_id["RGPD"]["needs_compliance"] and by_id["RGPD"]["status"] == "REQUER_ACAO"
    assert 0 <= res["score"] <= 100 and res["verdict"] in {"CONFORME", "REQUER_REVISAO", "RISCO_ELEVADO"}


def test_user_workspace_validate_export_compare_generate_and_isolation(tmp_path: Path):
    app = _client(tmp_path)
    with TestClient(app) as client:
        corp = _upload(client, "tok-admin", "corporate", "contrato.txt", CONTRACT)
        mine_a = _upload(client, "tok-a", "personal", "minha_politica.txt", "Política interna de segurança. Revisão anual obrigatória.\nMFA e cifragem.\n")
        priv_b = _upload(client, "tok-b", "personal", "privado_b.txt", "Documento privado do utilizador B sobre dados pessoais.\n")

        # USER validates a corporate document
        v = client.post(f"/api/documents/{corp}/validate", headers=_h("tok-a"), json={"review_type": "contract"})
        assert v.status_code == 200, v.text
        body = v.json()
        assert body["compliance_assessment"]["frameworks"] and body["findings"]
        assert any("67/98" in f["explanation"] for f in body["findings"])

        # Word export is a real zip (docx) and markdown export works
        d = client.get(f"/api/documents/{corp}/validation-export?format=docx", headers={"Authorization": "Bearer tok-a"})
        assert d.status_code == 200 and d.content[:2] == b"PK"
        m = client.get(f"/api/documents/{corp}/validation-export?format=md", headers={"Authorization": "Bearer tok-a"})
        assert m.status_code == 200 and "Relatório de Validação" in m.text

        # Isolation: user A cannot touch user B's personal document
        assert client.post(f"/api/documents/{priv_b}/validate", headers=_h("tok-a"), json={}).status_code == 404
        assert client.get(f"/api/documents/{priv_b}/validation-export", headers={"Authorization": "Bearer tok-a"}).status_code == 404
        assert client.post("/api/documents/compare", headers=_h("tok-a"), json={"left_document_id": corp, "right_document_id": priv_b}).status_code == 404

        # Compare two accessible docs
        c = client.post("/api/documents/compare", headers=_h("tok-a"), json={"left_document_id": corp, "right_document_id": mine_a})
        assert c.status_code == 200 and "differences" in c.json()

        # Templates + generation + save
        t = client.get("/api/documents/templates", headers={"Authorization": "Bearer tok-a"}).json()
        assert len(t["templates"]) == 6 and len(t["frameworks"]) == 6
        g = client.post(
            "/api/documents/generate",
            headers=_h("tok-a"),
            json={"template_id": "acordo_dpa_rgpd", "company_name": "Alfa Lda", "frameworks": ["RGPD", "NIS2"], "save_scope": "personal"},
        )
        assert g.status_code == 200, g.text
        gj = g.json()
        assert "RGPD" in gj["content"] and gj["saved_document"]["scope"] == "personal"
        assert "67/98" not in gj["content"]

        # USER cannot save to corporate or reference
        for scope in ("corporate", "reference"):
            r = client.post("/api/documents/generate", headers=_h("tok-a"), json={"template_id": "acordo_dpa_rgpd", "save_scope": scope, "title": scope})
            assert r.status_code == 403
        # ADMIN may save to corporate
        ra = client.post("/api/documents/generate", headers=_h("tok-admin"), json={"template_id": "politica_seguranca_nis2", "save_scope": "corporate"})
        assert ra.status_code == 200 and ra.json()["saved_document"]["scope"] == "corporate"

        # DOCX export of draft
        ex = client.post("/api/documents/export-docx", headers=_h("tok-a"), json={"title": gj["title"], "content": gj["content"]})
        assert ex.status_code == 200 and ex.content[:2] == b"PK"
        assert "wordprocessingml" in ex.headers["content-type"]

        # Operational Document Intelligence & Control Center open to ALL authenticated users
        di_u = client.post("/api/document-intelligence/analyze", headers=_h("tok-a"), json={"document_id": corp})
        assert di_u.status_code == 201
        cc_u = client.get("/api/control-center", headers={"Authorization": "Bearer tok-a"})
        assert cc_u.status_code == 200 and cc_u.json()["identity"]["can_manage"] is False
        # Privacy preserved inside Document Intelligence & Control Center (no leak of user B's private doc)
        assert client.post("/api/document-intelligence/analyze", headers=_h("tok-a"), json={"document_id": priv_b}).status_code == 404
        cc_names = {d["name"] for d in cc_u.json()["document_intelligence"]["documents"]}
        assert "privado_b.txt" not in cc_names
        # Unauthenticated blocked
        assert client.get("/api/documents/templates").status_code in (401, 403)
        assert client.get("/api/control-center").status_code in (401, 403)
