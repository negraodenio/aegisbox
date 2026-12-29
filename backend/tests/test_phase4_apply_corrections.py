"""FASE 4 tests — Close the analyze -> human decide -> apply -> version -> OOXML redline loop."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import zipfile

from docx import Document
from fastapi.testclient import TestClient

from test_doc_workspace import ADMIN, USER_A, USER_B, _client, _h


def _upload_bytes(client: TestClient, tok: str, scope: str, name: str, data: bytes, mime: str) -> str:
    r = client.post(
        "/api/documents",
        headers=_h(tok),
        data={"scope": scope},
        files=[("files", (name, data, mime))],
    )
    assert r.status_code == 200, r.text
    return r.json()["documents"][0]["id"]


def test_apply_2_of_3_accepted_corrections_creates_new_version_and_valid_ooxml_redline(tmp_path: Path):
    app = _client(tmp_path)
    # Contract triggers exactly 3 clear findings: deprecated Lei 67/98, missing Confidentiality, missing Forum
    contract_v1 = (
        "# Contrato de Prestação de Serviços\n\n"
        "Cláusula 1.ª — Objeto e Cessação\n"
        "A rescisão contratual requer aviso prévio de 30 dias.\n\n"
        "Cláusula 2.ª — Proteção de Dados\n"
        "O tratamento de dados segue a Lei n.º 67/98.\n"
    ).encode("utf-8")

    with TestClient(app) as client:
        doc_id = _upload_bytes(client, "tok-a", "personal", "contrato_revisao.md", contract_v1, "text/markdown")

        val = client.post(f"/api/documents/{doc_id}/validate", headers=_h("tok-a"), json={"review_type": "contract"})
        assert val.status_code == 200, val.text
        vbody = val.json()
        job_id = vbody["job"]["id"]
        findings = vbody["findings"]
        assert len(findings) >= 3

        f_law = next(f for f in findings if "67/98" in f["original_text"])
        f_conf = next(f for f in findings if "Confidencialidade" in f["section_reference"])
        f_forum = next(f for f in findings if "Foro" in f["section_reference"])

        # Human accepts 2 of 3, rejects the 3rd (Foro)
        assert client.post(
            f"/api/document-intelligence/findings/{f_law['id']}/decision",
            headers=_h("tok-a"),
            json={"decision": "ACCEPTED", "note": "Atualizar para RGPD"},
        ).status_code == 200
        assert client.post(
            f"/api/document-intelligence/findings/{f_conf['id']}/decision",
            headers=_h("tok-a"),
            json={"decision": "ACCEPTED"},
        ).status_code == 200
        assert client.post(
            f"/api/document-intelligence/findings/{f_forum['id']}/decision",
            headers=_h("tok-a"),
            json={"decision": "REJECTED", "note": "Manter foro fora desta revisão"},
        ).status_code == 200

        # Apply ONLY the accepted corrections -> creates v2 while preserving v1
        applied = client.post(
            f"/api/documents/{doc_id}/apply-corrections",
            headers=_h("tok-a"),
            json={"job_id": job_id},
        )
        assert applied.status_code == 200, applied.text
        ares = applied.json()
        assert ares["previous_version"] == 1
        assert ares["version_number"] == 2
        assert ares["applied_count"] == 2
        assert {r["finding_id"] for r in ares["applied_findings"]} == {f_law["id"], f_conf["id"]}
        assert ares["audit"]["applied_by"] == USER_A
        assert ares["audit"]["accepted_by"] == [USER_A]

        # Inspect v2 content: 67/98 replaced, Confidencialidade inserted, Foro NOT inserted
        c2 = client.get(f"/api/documents/{doc_id}/content", headers={"Authorization": "Bearer tok-a"}).json()
        assert c2["version_number"] == 2
        assert "67/98" not in c2["content"]
        assert "Regulamento (UE) 2016/679 (RGPD)" in c2["content"]
        assert "## Cláusula de Confidencialidade" in c2["content"]
        assert "## Lei Aplicável e Foro" not in c2["content"]

        # Genuine OOXML Tracked Changes redline v1 -> v2 opens cleanly in Word/LibreOffice
        red = client.get(
            f"/api/documents/{doc_id}/versions/2/redline-docx?against=1",
            headers={"Authorization": "Bearer tok-a"},
        )
        assert red.status_code == 200, red.text
        assert "wordprocessingml" in red.headers["content-type"]
        with zipfile.ZipFile(BytesIO(red.content)) as zf:
            xml = zf.read("word/document.xml").decode("utf-8")
            settings_xml = zf.read("word/settings.xml").decode("utf-8")
        assert "<w:del " in xml
        assert "<w:ins " in xml
        assert "trackRevisions" in settings_xml

        # Previous version v1 remains fully recoverable
        rst = client.post(f"/api/documents/{doc_id}/versions/1/restore", headers=_h("tok-a"))
        assert rst.status_code == 200 and rst.json()["version_number"] == 3
        c3 = client.get(f"/api/documents/{doc_id}/content", headers={"Authorization": "Bearer tok-a"}).json()
        assert "67/98" in c3["content"]
        assert "## Cláusula de Confidencialidade" not in c3["content"]

        # Audit trail captures who accepted, who applied, and when
        audit_rows, _ = app.state.repo.list_audit_events(tenant_id=app.state.settings.namespace, limit=50)
        ev = next(e for e in audit_rows if e.get("action") == "document_corrections_applied")
        assert ev["actor_id"] == USER_A
        meta = ev["metadata"]
        assert meta["applied_by"] == USER_A
        assert meta["previous_version"] == 1 and meta["new_version"] == 2
        assert len(meta["applied_findings"]) == 2
        assert all(x["accepted_by"] == USER_A and x["accepted_at"] for x in meta["applied_findings"])


def test_apply_corrections_blocked_without_human_acceptance(tmp_path: Path):
    app = _client(tmp_path)
    with TestClient(app) as client:
        doc_id = _upload_bytes(
            client,
            "tok-a",
            "personal",
            "pendente.md",
            b"# Contrato\n\nDados pessoais tratados sob Lei n.\xc2\xba 67/98.\n",
            "text/markdown",
        )
        val = client.post(f"/api/documents/{doc_id}/validate", headers=_h("tok-a"), json={"review_type": "contract"}).json()
        fid = val["findings"][0]["id"]

        # Zero accepted findings -> HTTP 400
        r1 = client.post(f"/api/documents/{doc_id}/apply-corrections", headers=_h("tok-a"), json={})
        assert r1.status_code == 400

        # Explicitly passing an unaccepted finding_id -> HTTP 400
        r2 = client.post(
            f"/api/documents/{doc_id}/apply-corrections",
            headers=_h("tok-a"),
            json={"finding_ids": [fid]},
        )
        assert r2.status_code == 400

        # Version remains untouched at v1
        vers = client.get(f"/api/documents/{doc_id}/versions", headers={"Authorization": "Bearer tok-a"}).json()
        assert vers["current_version"] == 1


def test_apply_corrections_rbac_isolation_and_cross_actor_audit(tmp_path: Path):
    app = _client(tmp_path)
    with TestClient(app) as client:
        pers_a = _upload_bytes(
            client,
            "tok-a",
            "personal",
            "pessoal_a.md",
            b"# Contrato\n\nLei n.\xc2\xba 67/98 aplicavel.\n",
            "text/markdown",
        )
        corp = _upload_bytes(
            client,
            "tok-admin",
            "corporate",
            "corp.md",
            b"# Contrato Corp\n\nLei n.\xc2\xba 67/98 aplicavel.\n",
            "text/markdown",
        )

        # User B cannot apply or fetch redline on User A's personal document
        assert client.post(f"/api/documents/{pers_a}/apply-corrections", headers=_h("tok-b"), json={}).status_code == 404
        assert client.get(
            f"/api/documents/{pers_a}/versions/2/redline-docx?against=1",
            headers={"Authorization": "Bearer tok-b"},
        ).status_code == 404

        # Regular user A can review/accept a corporate finding, but only ADMIN can apply to corporate doc
        val_corp = client.post(f"/api/documents/{corp}/validate", headers=_h("tok-a"), json={"review_type": "contract"}).json()
        f_law = next(f for f in val_corp["findings"] if "67/98" in f["original_text"])
        assert client.post(
            f"/api/document-intelligence/findings/{f_law['id']}/decision",
            headers=_h("tok-a"),
            json={"decision": "ACCEPTED"},
        ).status_code == 200

        # User A blocked (403) applying to corporate
        assert client.post(f"/api/documents/{corp}/apply-corrections", headers=_h("tok-a"), json={}).status_code == 403

        # ADMIN applies -> audit distinguishes accepted_by=USER_A vs applied_by=ADMIN
        ok = client.post(f"/api/documents/{corp}/apply-corrections", headers=_h("tok-admin"), json={})
        assert ok.status_code == 200, ok.text
        aud = ok.json()["audit"]
        assert aud["applied_by"] == ADMIN
        assert aud["accepted_by"] == [USER_A]


def test_apply_corrections_on_docx_and_proxy_routes(tmp_path: Path):
    buf = BytesIO()
    d = Document()
    d.add_heading("Contrato DOCX", level=1)
    d.add_paragraph("Tratamento de dados sob a Lei n.º 67/98.")
    d.save(buf)

    app = _client(tmp_path)
    with TestClient(app) as client:
        doc_id = _upload_bytes(
            client,
            "tok-a",
            "personal",
            "contrato.docx",
            buf.getvalue(),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        val = client.post(f"/api/documents/{doc_id}/validate", headers=_h("tok-a"), json={"review_type": "contract"}).json()
        f_law = next(f for f in val["findings"] if "67/98" in f["original_text"])
        assert client.post(
            f"/api/document-intelligence/findings/{f_law['id']}/decision",
            headers=_h("tok-a"),
            json={"decision": "ACCEPTED"},
        ).status_code == 200

        ap = client.post(f"/api/documents/{doc_id}/apply-corrections", headers=_h("tok-a"), json={})
        assert ap.status_code == 200 and ap.json()["version_number"] == 2

        red = client.get(
            f"/api/documents/{doc_id}/versions/2/redline-docx?against=1",
            headers={"Authorization": "Bearer tok-a"},
        )
        assert red.status_code == 200
        with zipfile.ZipFile(BytesIO(red.content)) as zf:
            xml = zf.read("word/document.xml").decode("utf-8")
        assert "<w:del " in xml and "<w:ins " in xml

        dl = client.get(f"/api/documents/{doc_id}/download", headers={"Authorization": "Bearer tok-a"})
        parsed = Document(BytesIO(dl.content))
        full_txt = "\n".join(p.text for p in parsed.paragraphs)
        assert "58/2019" in full_txt and "67/98" not in full_txt

    proxy_src = (
        Path(__file__).resolve().parents[2] / "librechat-integration" / "company-data-proxy.cjs"
    ).read_text(encoding="utf-8")
    assert "apply-corrections$" in proxy_src
    assert "redline-docx" in proxy_src
