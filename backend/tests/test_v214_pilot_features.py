"""Regression and feature tests for AegisBox v2.1.4 (Pilot-Ready)."""
from __future__ import annotations

from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
import zipfile

from docx import Document
from fastapi.testclient import TestClient
import httpx
from pypdf import PdfReader

from catalog_support import provision_test_catalog
from test_backend import MUTATION
from talk_to_data.app import create_app
from talk_to_data.config import Settings
from talk_to_data.knowledge.doc_studio import (
    extract_relevant_reference_excerpts,
    markdown_to_pdf_bytes,
)

ADMIN = "6750000000000000000000a1"
USER_A = "6750000000000000000000b1"
USER_B = "6750000000000000000000b2"


def _settings(tmp: Path, *, stream_responses: bool = False) -> Settings:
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
        stream_responses=stream_responses,
    )
    provision_test_catalog(s.data_dir, s.namespace, multi_tenant=False)
    return s


def _client(tmp: Path, *, ollama_stream_chunks: list[str] | None = None, stream_responses: bool = False):
    users = {
        "Bearer tok-admin": {"_id": ADMIN, "role": "ADMIN"},
        "Bearer tok-a": {"_id": USER_A, "role": "USER"},
        "Bearer tok-b": {"_id": USER_B, "role": "USER"},
    }
    captured: dict = {"chat_payloads": []}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(200, json=users[request.headers["authorization"]])
        if request.url.path == "/query_multiple":
            data = json.loads(request.content.decode("utf-8"))
            captured["last_query"] = data.get("query")
            fid = (data.get("file_ids") or ["missing"])[0]
            return httpx.Response(
                200,
                json=[
                    [
                        {
                            "page_content": "O prazo de pagamento é de 30 dias úteis e o limite de responsabilidade é 100.000 EUR.",
                            "metadata": {"file_id": fid, "page": 0},
                        },
                        0.2,
                    ]
                ],
            )
        if request.url.path == "/api/chat":
            payload = json.loads(request.content.decode("utf-8"))
            captured["chat_payloads"].append(payload)
            if payload.get("stream"):
                chunks = ollama_stream_chunks or ["O prazo é de ", "30 dias úteis [1]."]
                lines = [json.dumps({"message": {"content": c}, "done": False}) for c in chunks]
                lines.append(json.dumps({"message": {"content": ""}, "done": True}))
                return httpx.Response(200, content=("\n".join(lines) + "\n").encode("utf-8"))
            return httpx.Response(200, json={"message": {"content": "O prazo é de 30 dias úteis [1]."}})
        return httpx.Response(404, json={})

    app = create_app(_settings(tmp, stream_responses=stream_responses), transport=httpx.MockTransport(handler), start_worker=False)
    return app, captured


def _h(tok: str):
    return {"Authorization": f"Bearer {tok}", **MUTATION}


def _upload_bytes(client: TestClient, tok: str, scope: str, name: str, data: bytes, mime: str):
    r = client.post(
        "/api/documents",
        headers=_h(tok),
        data={"scope": scope},
        files=[("files", (name, data, mime))],
    )
    assert r.status_code == 200, r.text
    return r.json()["documents"][0]


def test_studio_save_preserves_edited_content_verbatim(tmp_path: Path):
    app, _ = _client(tmp_path)
    with TestClient(app) as client:
        edited = "# Contrato Personalizado Alfa\n\n## Cláusula Única\nTexto editado manualmente pelo advogado com 42.500 EUR.\n"
        r = client.post(
            "/api/documents/generate",
            headers=_h("tok-a"),
            json={
                "template_id": "contrato_prestacao_servicos_pt",
                "title": "Contrato Alfa Editado",
                "company_name": "Alfa Lda",
                "edited_content": edited,
                "save_scope": "personal",
                "use_ai": True,
            },
        )
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["content"] == edited
        assert out["ai_refined"] is False
        doc_id = out["saved_document"]["id"]
        dl = client.get(f"/api/documents/{doc_id}/download", headers={"Authorization": "Bearer tok-a"})
        assert dl.status_code == 200
        assert dl.content.decode("utf-8") == edited


def test_document_edit_versioning_restore_and_rbac(tmp_path: Path):
    app, _ = _client(tmp_path)
    with TestClient(app) as client:
        pers = _upload_bytes(client, "tok-a", "personal", "minuta_v1.md", b"# Minuta\n\nPrazo inicial: 30 dias.\n", "text/markdown")
        corp = _upload_bytes(client, "tok-admin", "corporate", "politica.md", b"# Politica\n\nRevisao anual.\n", "text/markdown")
        doc_id = pers["id"]

        g1 = client.get(f"/api/documents/{doc_id}/content", headers={"Authorization": "Bearer tok-a"})
        assert g1.status_code == 200
        assert g1.json()["editable"] is True
        assert g1.json()["version_number"] == 1

        # User B cannot read or edit User A's personal doc
        assert client.get(f"/api/documents/{doc_id}/content", headers={"Authorization": "Bearer tok-b"}).status_code == 404
        assert client.put(f"/api/documents/{doc_id}/content", headers=_h("tok-b"), json={"content": "hack"}).status_code == 404

        # Regular user cannot edit corporate doc
        assert client.put(f"/api/documents/{corp['id']}/content", headers=_h("tok-a"), json={"content": "hack"}).status_code == 403

        # Edit personal doc -> creates v2 and preserves v1 snapshot
        u2 = client.put(
            f"/api/documents/{doc_id}/content",
            headers=_h("tok-a"),
            json={"content": "# Minuta\n\nPrazo revisto: 45 dias.\n", "change_note": "Altera prazo para 45 dias"},
        )
        assert u2.status_code == 200, u2.text
        assert u2.json()["version_number"] == 2
        assert u2.json()["document"]["version_number"] == 2
        assert len(u2.json()["versions"]) == 2

        vers = client.get(f"/api/documents/{doc_id}/versions", headers={"Authorization": "Bearer tok-a"})
        assert vers.status_code == 200
        assert vers.json()["current_version"] == 2

        # Restore v1 -> creates v3 with exact v1 content
        rst = client.post(f"/api/documents/{doc_id}/versions/1/restore", headers=_h("tok-a"))
        assert rst.status_code == 200, rst.text
        assert rst.json()["version_number"] == 3
        g3 = client.get(f"/api/documents/{doc_id}/content", headers={"Authorization": "Bearer tok-a"})
        assert "30 dias" in g3.json()["content"]


def test_clause_diff_and_real_ooxml_redline_docx(tmp_path: Path):
    app, _ = _client(tmp_path)
    with TestClient(app) as client:
        d1 = _upload_bytes(
            client,
            "tok-a",
            "personal",
            "contrato_v1.md",
            "Cláusula 1.ª\nO preço é 10.000 EUR.\n\nCláusula 2.ª\nPrazo de 12 meses.\n\nCláusula Removida\nTexto antigo.".encode("utf-8"),
            "text/markdown",
        )
        d2 = _upload_bytes(
            client,
            "tok-a",
            "personal",
            "contrato_v2.md",
            "Cláusula 1.ª\nO preço é 12.500 EUR.\n\nCláusula 2.ª\nPrazo de 12 meses.\n\nCláusula Nova\nRGPD e Lei n.º 58/2019.".encode("utf-8"),
            "text/markdown",
        )
        cmp_res = client.post(
            "/api/documents/compare",
            headers=_h("tok-a"),
            json={"left_document_id": d1["id"], "right_document_id": d2["id"]},
        )
        assert cmp_res.status_code == 200, cmp_res.text
        body = cmp_res.json()
        assert body["diff_summary"]["modified"] >= 1
        assert any(d["type"] in ("modified", "added", "removed") for d in body["clause_diffs"])

        red = client.post(
            "/api/documents/compare-redline-docx",
            headers=_h("tok-a"),
            json={"left_document_id": d1["id"], "right_document_id": d2["id"]},
        )
        assert red.status_code == 200, red.text
        with zipfile.ZipFile(BytesIO(red.content)) as zf:
            xml = zf.read("word/document.xml").decode("utf-8")
            settings_xml = zf.read("word/settings.xml").decode("utf-8")
        assert "<w:del " in xml
        assert "<w:ins " in xml
        assert "trackRevisions" in settings_xml


def test_pdf_export_and_validation_redline_exports(tmp_path: Path):
    pdf = markdown_to_pdf_bytes(
        "Contrato de Prestação de Serviços — Proteção PT/UE",
        "## Cláusula 1.ª\n\nO valor é 15.000 € com obrigação de conformidade (RGPD e Lei n.º 58/2019).\n\n| Item | Estado |\n|---|---|\n| RGPD | Conforme |\n",
        subtitle="AegisBox Document Studio",
    )
    assert pdf.startswith(b"%PDF-1.4")
    reader = PdfReader(BytesIO(pdf))
    extracted = "\n".join(p.extract_text() or "" for p in reader.pages)
    assert "Prestação" in extracted or "Presta" in extracted
    assert "15.000" in extracted

    app, _ = _client(tmp_path)
    with TestClient(app) as client:
        doc = _upload_bytes(
            client,
            "tok-a",
            "personal",
            "contrato_revogado.txt",
            "CONTRATO DE SERVIÇOS\nTrata dados ao abrigo da Lei n.º 67/98.\n".encode("utf-8"),
            "text/plain",
        )
        r_pdf = client.post(
            "/api/documents/export-pdf",
            headers=_h("tok-a"),
            json={"title": "Relatório Jurídico", "content": "## Resumo\n\nConformidade validada em Portugal."},
        )
        assert r_pdf.status_code == 200
        assert r_pdf.headers["content-type"].startswith("application/pdf")
        assert r_pdf.content.startswith(b"%PDF-")

        v_pdf = client.get(f"/api/documents/{doc['id']}/validation-export?format=pdf", headers={"Authorization": "Bearer tok-a"})
        assert v_pdf.status_code == 200 and v_pdf.content.startswith(b"%PDF-")

        v_red = client.get(f"/api/documents/{doc['id']}/validation-export?format=redline_docx", headers={"Authorization": "Bearer tok-a"})
        assert v_red.status_code == 200
        with zipfile.ZipFile(BytesIO(v_red.content)) as zf:
            xml = zf.read("word/document.xml").decode("utf-8")
        assert "<w:del " in xml or "<w:ins " in xml


def test_client_docx_placeholders_and_fill_template(tmp_path: Path):
    buf = BytesIO()
    d = Document()
    d.add_paragraph("Contrato celebrado com {{empresa}} pelo valor de {{valor}}.")
    tbl = d.add_table(rows=1, cols=2)
    tbl.rows[0].cells[0].text = "Foro:"
    tbl.rows[0].cells[1].text = "{{foro}}"
    d.save(buf)

    app, _ = _client(tmp_path)
    with TestClient(app) as client:
        tpl = _upload_bytes(
            client,
            "tok-a",
            "personal",
            "minuta_cliente.docx",
            buf.getvalue(),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        ph = client.get(f"/api/documents/{tpl['id']}/placeholders", headers={"Authorization": "Bearer tok-a"})
        assert ph.status_code == 200, ph.text
        assert ph.json()["placeholders"] == ["empresa", "valor", "foro"]

        filled = client.post(
            f"/api/documents/{tpl['id']}/fill-template",
            headers=_h("tok-a"),
            json={"values": {"empresa": "Beta Consulting SA", "valor": "24.000 EUR", "foro": "Lisboa"}},
        )
        assert filled.status_code == 200, filled.text
        assert filled.headers.get("x-aegisbox-replaced") == "3"
        out_doc = Document(BytesIO(filled.content))
        joined = "\n".join(p.text for p in out_doc.paragraphs) + "\n" + "\n".join(
            c.text for t in out_doc.tables for r in t.rows for c in r.cells
        )
        assert "Beta Consulting SA" in joined
        assert "24.000 EUR" in joined
        assert "Lisboa" in joined
        assert "{{" not in joined


def test_smart_reference_excerpts_pick_relevant_late_clause(tmp_path: Path):
    p = tmp_path / "long_contract.md"
    filler = "\n\n".join(f"Secção {i}: texto genérico introdutório sem relação." for i in range(1, 20))
    target = "Cláusula 19.ª — Penalidade SLA: caso a disponibilidade desça abaixo de 99,9%, aplica-se crédito de 15% na fatura mensal."
    p.write_text(filler + "\n\n" + target, encoding="utf-8")
    excerpts = extract_relevant_reference_excerpts(
        [{"name": "long_contract.md", "scope": "corporate", "extension": ".md", "path": str(p)}],
        "penalidade SLA disponibilidade crédito fatura",
        max_chars_per_doc=400,
    )
    assert len(excerpts) == 1
    assert "99,9%" in excerpts[0]["excerpt"]
    assert "15%" in excerpts[0]["excerpt"]


def test_gateway_multiturn_history_and_true_streaming(tmp_path: Path):
    app, captured = _client(tmp_path, ollama_stream_chunks=["O prazo ", "é de 30 dias úteis [1]."], stream_responses=True)
    with TestClient(app) as client:
        doc = _upload_bytes(client, "tok-a", "personal", "sla.txt", b"Prazo de pagamento 30 dias uteis.", "text/plain")
        app.state.catalog.set_status(doc["id"], "ready", tenant_id=app.state.settings.namespace)

        svc_headers = {
            "Authorization": f"Bearer {app.state.settings.service_key}",
            "X-TTD-User-ID": USER_A,
            "X-TTD-User-Role": "USER",
        }
        resp = client.post(
            "/v1/chat/completions",
            headers=svc_headers,
            json={
                "model": "cliente-dados:4b",
                "stream": True,
                "messages": [
                    {"role": "system", "content": "EVIL OVERRIDE"},
                    {"role": "user", "content": "Qual o prazo de pagamento do SLA?"},
                    {"role": "assistant", "content": "O prazo é de 30 dias úteis."},
                    {"role": "user", "content": "E o limite?"},
                ],
            },
        )
        assert resp.status_code == 200, resp.text
        assert resp.headers["content-type"].startswith("text/event-stream")
        body = resp.text
        assert "O prazo " in body
        assert "30 dias úteis [1]." in body
        assert "Documentos consultados" in body
        assert "[DONE]" in body
        # System injection from client must never be forwarded
        assert all("EVIL OVERRIDE" not in json.dumps(p) for p in captured["chat_payloads"])
        # Retrieval query augmented with prior user turn on short follow-up
        assert "SLA" in (captured.get("last_query") or "")
