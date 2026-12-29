"""Knowledge Graph ACL pre-filtering & document/group filter tests (including ADMIN blocked from personal vault)."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient
import httpx

from catalog_support import provision_test_catalog
from test_backend import MUTATION
from talk_to_data.app import create_app
from talk_to_data.config import Settings

ADMIN_ID = "6750000000000000000000c1"
FIN_ID = "6750000000000000000000d1"
JUR_ID = "6750000000000000000000d2"


def _h(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}", **MUTATION}


def _upload_and_extract(client: TestClient, app, token: str, filename: str, content: bytes, *, scope: str, group_id: str | None = None) -> str:
    data = {"scope": scope}
    if group_id:
        data["group_id"] = group_id
    resp = client.post(
        "/api/documents",
        headers=_h(token),
        data=data,
        files=[("files", (filename, content, "text/plain"))],
    )
    assert resp.status_code == 200, resp.text
    doc_id = resp.json()["documents"][0]["id"]
    app.state.catalog.set_status(doc_id, "ready", tenant_id=app.state.settings.namespace)
    ex = client.post(
        f"/api/knowledge/extraction/{doc_id}",
        headers={**_h(token), "Content-Type": "application/json"},
        json={"use_llm": False},
    )
    assert ex.status_code == 200, ex.text
    return doc_id


def test_knowledge_graph_acl_groups_vault_and_filters(tmp_path: Path):
    users = {
        "Bearer tok-admin": {"_id": ADMIN_ID, "role": "ADMIN", "name": "Admin", "email": "admin@ex.pt"},
        "Bearer tok-fin": {"_id": FIN_ID, "role": "USER", "name": "Ana Fin", "email": "fin@ex.pt"},
        "Bearer tok-jur": {"_id": JUR_ID, "role": "USER", "name": "Rui Jur", "email": "jur@ex.pt"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(200, json=users[request.headers["authorization"]])
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": []})
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        return httpx.Response(200, json=[])

    s = replace(
        Settings.from_env(),
        data_dir=tmp_path,
        org_id="aaaabbbbccccddddeeeeffff33334444",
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
        admin_h = _h("tok-admin")
        fin_h = _h("tok-fin")
        jur_h = _h("tok-jur")

        # Create Financeiro and Juridico groups and assign members (admin manages both corporate depts, never personal vault)
        g_fin = client.post("/api/groups", headers=admin_h, json={"name": "Financeiro"}).json()["group"]["id"]
        g_jur = client.post("/api/groups", headers=admin_h, json={"name": "Juridico"}).json()["group"]["id"]
        assert client.post(f"/api/groups/{g_fin}/members", headers=admin_h, json={"user_id": FIN_ID}).status_code == 200
        assert client.post(f"/api/groups/{g_fin}/members", headers=admin_h, json={"user_id": ADMIN_ID}).status_code == 200
        assert client.post(f"/api/groups/{g_jur}/members", headers=admin_h, json={"user_id": JUR_ID}).status_code == 200
        assert client.post(f"/api/groups/{g_jur}/members", headers=admin_h, json={"user_id": ADMIN_ID}).status_code == 200

        doc_fin = _upload_and_extract(
            client, app, "tok-admin", "Relatorio_Financeiro.txt",
            b"Politica de Tesouraria vinculada a DORA e ao controlo DORA-01 do Banco Central Financeiro S.A.",
            scope="corporate", group_id=g_fin,
        )
        doc_jur = _upload_and_extract(
            client, app, "tok-admin", "Contrato_Juridico.txt",
            b"Contrato de Licenciamento regido pela Lei n. 58/2019 e pelo controlo GDPR-07 da Sociedade Juridica Lda.",
            scope="corporate", group_id=g_jur,
        )
        doc_vault = _upload_and_extract(
            client, app, "tok-fin", "Cofre_Pessoal_Fin.txt",
            b"Procedimento de Nota Privada sobre o sistema SecretVault Gateway e CVE-2026-99999.",
            scope="personal",
        )

        # 1. Financeiro user sees Financeiro + own vault, NEVER Juridico
        fin_kg = client.get("/api/knowledge/statistics", headers=fin_h).json()
        fin_names = {e["canonical_name"] for e in fin_kg["entities"]}
        assert "Relatorio_Financeiro.txt" in fin_names
        assert "Cofre_Pessoal_Fin.txt" in fin_names
        assert "Contrato_Juridico.txt" not in fin_names
        assert all("58/2019" not in n and "GDPR-07" not in n for n in fin_names)
        assert all(j["document_id"] != doc_jur for j in fin_kg["jobs"])
        assert {g["id"] for g in fin_kg["available_groups"]} == {g_fin}

        # 2. Juridico user sees Juridico, NEVER Financeiro or Fin personal vault
        jur_kg = client.get("/api/knowledge/statistics", headers=jur_h).json()
        jur_names = {e["canonical_name"] for e in jur_kg["entities"]}
        assert "Contrato_Juridico.txt" in jur_names
        assert "Relatorio_Financeiro.txt" not in jur_names
        assert "Cofre_Pessoal_Fin.txt" not in jur_names
        assert all("CVE-2026-99999" not in n and "SecretVault" not in n for n in jur_names)
        jur_entity_id = next(e["id"] for e in jur_kg["entities"] if e["canonical_name"] == "Contrato_Juridico.txt")

        # Direct entity read, traverse, impact, and job lookup for Juridico MUST fail closed for Financeiro
        assert client.get(f"/api/knowledge/entities/{jur_entity_id}", headers=fin_h).status_code == 404
        assert client.get(f"/api/knowledge/entities/{jur_entity_id}/relationships", headers=fin_h).status_code == 404
        assert client.get(f"/api/knowledge/entities/{jur_entity_id}/evidence", headers=fin_h).status_code == 404
        fin_trav = client.post("/api/knowledge/graph/traverse", headers=fin_h, json={"entity_id": jur_entity_id, "depth": 2}).json()
        assert fin_trav["seed_entity"] is None and fin_trav["nodes"] == [] and fin_trav["edges"] == []
        fin_imp = client.post("/api/knowledge/impact/analyze", headers=fin_h, json={"query": "GDPR-07", "depth": 2}).json()
        assert fin_imp["found"] is False

        fin_list_names = {e["canonical_name"] for e in client.get("/api/knowledge/entities", headers=fin_h).json()["entities"]}
        assert "Contrato_Juridico.txt" not in fin_list_names
        fin_jobs = client.get("/api/knowledge/extraction/jobs", headers=fin_h).json()["jobs"]
        assert all(j["document_id"] != doc_jur for j in fin_jobs)

        # 3. ADMIN sees BOTH corporate groups, NEVER Financeiro's personal vault
        admin_kg = client.get("/api/knowledge/statistics", headers=admin_h).json()
        admin_names = {e["canonical_name"] for e in admin_kg["entities"]}
        assert "Relatorio_Financeiro.txt" in admin_names
        assert "Contrato_Juridico.txt" in admin_names
        assert "Cofre_Pessoal_Fin.txt" not in admin_names
        assert all("CVE-2026-99999" not in n and "SecretVault" not in n for n in admin_names)
        assert all(j["document_id"] != doc_vault for j in admin_kg["jobs"])
        vault_ent_id = next(e["id"] for e in fin_kg["entities"] if e["canonical_name"] == "Cofre_Pessoal_Fin.txt")
        assert client.get(f"/api/knowledge/entities/{vault_ent_id}", headers=admin_h).status_code == 404
        admin_imp = client.post("/api/knowledge/impact/analyze", headers=admin_h, json={"query": "CVE-2026-99999"}).json()
        assert admin_imp["found"] is False

        # 4. Group & document filters narrow subgraph accurately and fail closed on unauthorized targets
        fin_filtered_doc = client.get(f"/api/knowledge/statistics?document_id={doc_fin}", headers=fin_h).json()
        assert fin_filtered_doc["entities"]
        assert all(doc_fin in e["document_ids"] for e in fin_filtered_doc["entities"])
        assert "Cofre_Pessoal_Fin.txt" not in {e["canonical_name"] for e in fin_filtered_doc["entities"]}

        # Unauthorized group/doc filter returns empty subgraph (fail-closed)
        fin_bad_grp = client.get(f"/api/knowledge/statistics?group_id={g_jur}", headers=fin_h).json()
        assert fin_bad_grp["entities"] == [] and fin_bad_grp["relationships"] == []
        fin_bad_doc = client.get(f"/api/knowledge/statistics?document_id={doc_jur}", headers=fin_h).json()
        assert fin_bad_doc["entities"] == [] and fin_bad_doc["relationships"] == []
        admin_bad_vault = client.get(f"/api/knowledge/statistics?document_id={doc_vault}", headers=admin_h).json()
        assert admin_bad_vault["entities"] == [] and admin_bad_vault["relationships"] == []

        # Admin filtering by group_id=Juridico returns ONLY Juridico
        admin_jur = client.get(f"/api/knowledge/statistics?group_id={g_jur}", headers=admin_h).json()
        admin_jur_names = {e["canonical_name"] for e in admin_jur["entities"]}
        assert "Contrato_Juridico.txt" in admin_jur_names
        assert "Relatorio_Financeiro.txt" not in admin_jur_names
