"""FASE 6 acceptance tests — Employee Vault privacy, Deposit to Corporate Memory, Dual-Index Invalidation & Offboarding."""
from __future__ import annotations

from dataclasses import replace
import hashlib
from io import BytesIO
import json
from pathlib import Path
import zipfile

from fastapi.testclient import TestClient
import httpx
from pypdf import PdfReader

from catalog_support import provision_test_catalog
from test_backend import MUTATION
from talk_to_data.aegisbox.vault import scan_local_pii
from talk_to_data.app import create_app
from talk_to_data.config import Settings

ADMIN = "6750000000000000000000a1"
USER_A = "6750000000000000000000b1"
USER_B = "6750000000000000000000b2"


def _h(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}", **MUTATION}


def _make_app(tmp: Path):
    captured: dict = {"deleted_rag_ids": [], "queried_file_ids": []}
    users = {
        "Bearer tok-admin": {"_id": ADMIN, "role": "ADMIN", "name": "Admin", "email": "admin@empresa.pt"},
        "Bearer tok-a": {"_id": USER_A, "role": "USER", "name": "Ana", "email": "ana@empresa.pt"},
        "Bearer tok-b": {"_id": USER_B, "role": "USER", "name": "Bruno", "email": "bruno@empresa.pt"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(200, json=users[request.headers["authorization"]])
        if request.url.path == "/documents" and request.method == "DELETE":
            ids = json.loads(request.content.decode("utf-8"))
            captured["deleted_rag_ids"].extend(ids)
            return httpx.Response(200, json={"deleted": ids})
        if request.url.path == "/query_multiple":
            body = json.loads(request.content.decode("utf-8"))
            fids = list(body.get("file_ids") or [])
            captured["queried_file_ids"].append(fids)
            return httpx.Response(200, json=[])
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
        enforce_admin_mfa=False,
    )
    provision_test_catalog(s.data_dir, s.namespace, multi_tenant=False)
    return create_app(s, transport=httpx.MockTransport(handler), start_worker=False), captured


def _upload_personal(app, client: TestClient, tok: str, name: str, text: str) -> str:
    r = client.post(
        "/api/documents",
        headers=_h(tok),
        data={"scope": "personal"},
        files=[("files", (name, text.encode("utf-8"), "text/plain"))],
    )
    assert r.status_code == 200, r.text
    doc_id = r.json()["documents"][0]["id"]
    app.state.catalog.set_status(doc_id, "ready", tenant_id=app.state.settings.namespace)
    return doc_id


def test_vault_strict_privacy_b_and_admin_blocked_and_audited(tmp_path: Path):
    app, captured = _make_app(tmp_path)
    with TestClient(app) as client:
        priv_a = _upload_personal(app, client, "tok-a", "notas_pessoais_ana.txt", "Segredo privado da Ana XYZ-777.")

        # Neither USER_B nor ADMIN sees Ana's personal vault doc in listing
        list_b = client.get("/api/documents", headers={"Authorization": "Bearer tok-b"}).json()["documents"]
        list_adm = client.get("/api/documents", headers={"Authorization": "Bearer tok-admin"}).json()["documents"]
        assert all(d["id"] != priv_a for d in list_b)
        assert all(d["id"] != priv_a for d in list_adm)

        # Neither USER_B nor ADMIN can read, preview, deposit, or download Ana's vault doc
        for tok in ("tok-b", "tok-admin"):
            assert client.get(f"/api/documents/{priv_a}/download", headers={"Authorization": f"Bearer {tok}"}).status_code == 404
            assert client.get(f"/api/documents/{priv_a}/content", headers={"Authorization": f"Bearer {tok}"}).status_code == 404
            assert client.post(f"/api/documents/{priv_a}/deposit-preview", headers=_h(tok)).status_code == 404
            assert client.post(f"/api/documents/{priv_a}/deposit", headers=_h(tok), json={"confirmed": True}).status_code == 404

        # RAG never receives Ana's personal doc for ADMIN or USER_B
        client.post("/api/ask", headers=_h("tok-admin"), json={"question": "XYZ-777"})
        for fids in captured["queried_file_ids"]:
            assert priv_a not in fids

        # Unauthorized access attempts (including ADMIN) were audited without leaking filename/content
        events, _ = app.state.repo.list_audit_events(tenant_id=app.state.settings.namespace, limit=50)
        denied = [e for e in events if e.get("action") == "vault_access_denied"]
        assert any(e.get("actor_id") == USER_B for e in denied)
        assert any(e.get("actor_id") == ADMIN and (e.get("metadata") or {}).get("actor_is_admin") is True for e in denied)
        for e in denied:
            serialized = json.dumps(e, ensure_ascii=False)
            assert "notas_pessoais_ana.txt" not in serialized
            assert "XYZ-777" not in serialized


def test_deposit_to_memory_pii_scan_confirmation_group_and_historical_authorship(tmp_path: Path):
    # Direct PII scanner validation (valid PT NIF mod-11, IBAN, email, phone)
    sample = "Cliente Ana, NIF 123456789, email ana.silva@exemplo.pt, telemóvel +351 912 345 678, IBAN PT50000201231234567890154."
    scan = scan_local_pii(sample)
    assert scan["has_pii"] is True
    types = {f["type"] for f in scan["findings"]}
    assert {"NIF_PT", "EMAIL", "PHONE_PT", "IBAN"}.issubset(types)

    app, _ = _make_app(tmp_path)
    with TestClient(app) as client:
        g_jur = client.post("/api/groups", headers=_h("tok-admin"), json={"name": "Jurídico"}).json()["group"]
        client.post(f"/api/groups/{g_jur['id']}/members", headers=_h("tok-admin"), json={"user_id": USER_A})

        priv_a = _upload_personal(app, client, "tok-a", "minuta_com_pii.txt", sample)
        prev = client.post(f"/api/documents/{priv_a}/deposit-preview", headers=_h("tok-a"))
        assert prev.status_code == 200, prev.text
        pj = prev.json()
        assert pj["pii_scan"]["has_pii"] is True
        assert pj["requires_explicit_confirmation"] is True
        expected_sha = hashlib.sha256(sample.encode("utf-8")).hexdigest()
        assert pj["content_sha256"] == expected_sha

        # Without explicit confirmation -> HTTP 400
        blk = client.post(f"/api/documents/{priv_a}/deposit", headers=_h("tok-a"), json={"confirmed": False, "group_id": g_jur["id"]})
        assert blk.status_code == 400

        # With explicit confirmation -> creates corporate doc with historical authorship & SHA-256
        dep = client.post(
            f"/api/documents/{priv_a}/deposit",
            headers=_h("tok-a"),
            json={"confirmed": True, "group_id": g_jur["id"], "remove_from_vault": False},
        )
        assert dep.status_code == 201, dep.text
        dj = dep.json()
        assert dj["source_sha256"] == expected_sha
        assert dj["deposited_by"] == USER_A
        corp_doc = dj["corporate_document"]
        assert corp_doc["scope"] == "corporate"
        assert corp_doc["group_id"] == g_jur["id"]
        assert corp_doc["deposited_by"] == USER_A
        assert corp_doc["deposited_source_sha256"] == expected_sha

        # Audit preserves authorship + hash
        events, _ = app.state.repo.list_audit_events(tenant_id=app.state.settings.namespace, limit=50)
        dep_ev = next(e for e in events if e.get("action") == "vault_deposited_to_corporate")
        assert dep_ev["metadata"]["deposited_by"] == USER_A
        assert dep_ev["metadata"]["source_sha256"] == expected_sha


def test_dual_index_invalidation_on_edit_deposit_and_delete(tmp_path: Path):
    app, captured = _make_app(tmp_path)
    tid = app.state.settings.namespace
    with TestClient(app) as client:
        priv_a = _upload_personal(app, client, "tok-a", "vivo.md", "# Vivo\n\nVersão original.")
        # Seed an adaptive retrieval chunk in knowledge_repo
        with app.state.knowledge_repo._cursor(tid) as cur:
            p = app.state.knowledge_repo._p()
            cur.execute(
                f"""INSERT INTO {app.state.knowledge_repo._tbl('retrieval_chunks')}
                (id, tenant_id, document_id, version_number, semantic_unit_id, chunk_index, text, token_count, content_hash, is_active, created_at)
                VALUES ({','.join([p]*11)})""",
                ("chk-1", tid, priv_a, 1, "unit-1", 0, "Versão original", 2, "h1", 1, "2026-12-29T00:00:00Z"),
            )
        assert len(app.state.knowledge_repo.get_active_chunks_by_document(tid, priv_a)) == 1

        # 1. Edit invalidates BOTH indexes (pgvector DELETE + adaptive chunks deactivated)
        upd = client.put(
            f"/api/documents/{priv_a}/content",
            headers=_h("tok-a"),
            json={"content": "# Vivo\n\nVersão atualizada."},
        )
        assert upd.status_code == 200
        assert priv_a in captured["deleted_rag_ids"]
        assert len(app.state.knowledge_repo.get_active_chunks_by_document(tid, priv_a)) == 0

        # 2. Deposit with remove_from_vault=True purges old personal doc across BOTH indexes
        captured["deleted_rag_ids"].clear()
        dep = client.post(
            f"/api/documents/{priv_a}/deposit",
            headers=_h("tok-a"),
            json={"confirmed": True, "remove_from_vault": True},
        )
        assert dep.status_code == 201 and dep.json()["removed_from_vault"] is True
        assert priv_a in captured["deleted_rag_ids"]
        assert app.state.catalog.get(priv_a, tenant_id=tid) is None


def test_guided_offboarding_export_erase_pdf_certificate_corporate_intact_and_tombstone_restore(tmp_path: Path):
    app, captured = _make_app(tmp_path)
    tid = app.state.settings.namespace
    with TestClient(app) as client:
        priv1 = _upload_personal(app, client, "tok-a", "pessoal_1.txt", "Ficheiro privado 1 da Ana.")
        priv2 = _upload_personal(app, client, "tok-a", "pessoal_2.txt", "Ficheiro privado 2 da Ana.")

        # Deposit priv1 to corporate memory BEFORE offboarding
        dep = client.post(f"/api/documents/{priv1}/deposit", headers=_h("tok-a"), json={"confirmed": True})
        assert dep.status_code == 201
        corp_id = dep.json()["corporate_document"]["id"]

        # Step 2: Export personal vault as open-format ZIP (docs + conversations)
        exp = client.post(
            f"/api/offboarding/{USER_A}/export-zip",
            headers=_h("tok-admin"),
            json={"conversations": [{"title": "Chat Privado", "messages": [{"role": "user", "text": "Ola"}]}]},
        )
        assert exp.status_code == 200, exp.text
        assert exp.headers["content-type"] == "application/zip"
        zip_sha = exp.headers.get("x-aegisbox-export-sha256")
        assert zip_sha and len(zip_sha) == 64
        with zipfile.ZipFile(BytesIO(exp.content)) as zf:
            names = zf.namelist()
            assert "manifest.json" in names
            assert "conversas/conversations.json" in names
            assert any(n.startswith("documentos/") and "pessoal_1.txt" in n for n in names)
            assert any(n.startswith("documentos/") and "pessoal_2.txt" in n for n in names)

        # Step 3: Erase vault + dual indexes (corporate memory MUST remain intact!)
        ers = client.post(
            f"/api/offboarding/{USER_A}/erase",
            headers=_h("tok-admin"),
            json={"confirmed": True, "deleted_conversations_count": 1},
        )
        assert ers.status_code == 200, ers.text
        cert = ers.json()
        assert cert["deleted_documents_count"] == 2
        assert cert["deleted_conversations_count"] == 1
        assert cert["corporate_preserved_count"] == 1
        assert cert["export_zip_sha256"] == zip_sha
        assert priv1 in captured["deleted_rag_ids"] and priv2 in captured["deleted_rag_ids"]
        assert app.state.catalog.get(priv1, tenant_id=tid) is None
        assert app.state.catalog.get(priv2, tenant_id=tid) is None
        # Corporate doc deposited by Ana remains intact with historical authorship!
        corp_after = app.state.catalog.get(corp_id, tenant_id=tid)
        assert corp_after is not None and corp_after["deposited_by"] == USER_A

        # Step 4: Download PDF Erasure Certificate
        pdf_res = client.get(
            f"/api/offboarding/certificates/{cert['certificate_id']}/pdf",
            headers={"Authorization": "Bearer tok-admin"},
        )
        assert pdf_res.status_code == 200 and pdf_res.content.startswith(b"%PDF-")
        reader = PdfReader(BytesIO(pdf_res.content))
        pdf_txt = "\n".join(p.extract_text() or "" for p in reader.pages)
        assert cert["certificate_id"] in pdf_txt
        assert "tombstone" in pdf_txt.lower()

        # Backup restore simulation: if a deleted personal doc reappears, tombstone guard purges it immediately
        resurrected = _upload_personal(app, client, "tok-a", "ressuscitado.txt", "Copia vinda de backup antigo.")
        purged = app.state.catalog.apply_erasure_tombstones(tenant_id=tid)
        assert resurrected in purged
        assert app.state.catalog.get(resurrected, tenant_id=tid) is None


def test_employee_transparency_endpoint(tmp_path: Path):
    app, _ = _make_app(tmp_path)
    with TestClient(app) as client:
        priv = _upload_personal(app, client, "tok-a", "meu_doc.txt", "Nota privada.")
        client.post(f"/api/documents/{priv}/deposit", headers=_h("tok-a"), json={"confirmed": True})

        tr = client.get("/api/vault/transparency", headers={"Authorization": "Bearer tok-a"})
        assert tr.status_code == 200, tr.text
        data = tr.json()
        assert data["personal_documents_count"] == 1
        assert data["deposited_corporate_count"] == 1
        assert len(data["what_company_cannot_see"]) >= 2
        assert len(data["your_rights"]) >= 2
        assert "tombstone" in data["backup_window_note"].lower()
