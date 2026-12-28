"""Tests for the 4 lightweight v2.1.3 productivity & sales disruptions."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import re
import zipfile

from docx import Document
from fastapi.testclient import TestClient

from test_doc_workspace import _client, _upload
from talk_to_data.control_center import _compute_productivity_roi
from talk_to_data.knowledge.doc_intel import build_validation_report_markdown
from talk_to_data.knowledge.doc_studio import markdown_to_docx_bytes

SAMPLE_CONTRACT = (
    "CONTRATO DE PRESTAÇÃO DE SERVIÇOS\n"
    "PRIMEIRA: Alfa Soluções Lda\n"
    "SEGUNDA: Beta Tecnologia SA\n"
    "Vigência até 2027-12-31 com pré-aviso de 60 dias.\n"
    "Valor anual: 24.000 EUR (vinte e quatro mil euros).\n"
    "Notificação de incidentes em prazo máximo de 24 horas ao abrigo do RGPD e NIS2.\n"
    "O prestador obriga-se a manter backups diários testados.\n"
)


def test_markdown_to_docx_renders_real_styled_tables():
    md = (
        "# Relatório Executivo\n\n"
        "| # | Secção | Gravidade | Correção Sugerida |\n"
        "|---|---|---|---|\n"
        "| 1 | Cláusula 4.ª | Crítico | Atualizar referência para RGPD. |\n"
        "| 2 | Cláusula 7.ª | Conforme | Sem ação necessária. |\n"
    )
    raw = markdown_to_docx_bytes("Relatório Executivo", md, subtitle="Teste Redline")
    assert raw[:2] == b"PK"
    doc = Document(BytesIO(raw))
    assert len(doc.tables) == 1
    tbl = doc.tables[0]
    assert len(tbl.rows) == 3
    assert tbl.rows[0].cells[0].text == "#"
    assert tbl.rows[1].cells[2].text == "Crítico"
    assert "0B1736" in tbl.rows[0].cells[0]._tc.xml
    assert "FEF2F2" in tbl.rows[1].cells[0]._tc.xml
    assert "ECFDF5" in tbl.rows[2].cells[0]._tc.xml


def test_validation_report_markdown_includes_redline_and_human_signoff():
    md = build_validation_report_markdown(
        {"document_name": "contrato.pdf", "review_type": "contract"},
        [
            {
                "category": "COMPLIANCE_GAP",
                "section_reference": "Cláusula 5.ª",
                "severity": "high",
                "original_text": "Lei n.º 67/98",
                "explanation": "Referência revogada",
                "proposed_correction": "Substituir pelo RGPD",
            }
        ],
        {"score": 68, "verdict_label": "Requer Revisão", "needs_compliance_summary": "RGPD aplicável", "frameworks": []},
        [],
    )
    assert "Quadro Redline de Revisão" in md
    assert "| 1 | Cláusula 5.ª | Crítico | Lei n.º 67/98 | Substituir pelo RGPD |" in md
    assert "Decisão e Validação Humana Final" in md


def test_xray_endpoint_extracts_elements_and_enforces_isolation(tmp_path: Path):
    app = _client(tmp_path)
    with TestClient(app) as client:
        corp_id = _upload(client, "tok-admin", "corporate", "contrato_sla.txt", SAMPLE_CONTRACT)
        priv_b = _upload(client, "tok-b", "personal", "segredo_b.txt", "Contrato confidencial de B · 9.500 EUR.")

        res = client.get(f"/api/documents/{corp_id}/xray", headers={"Authorization": "Bearer tok-a"})
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["document_id"] == corp_id
        assert data["word_count"] > 20
        assert "2027-12-31" in data["dates"]
        assert any("60 dias" in d.lower() or "24 horas" in d.lower() for d in data["deadlines"])
        assert any("24.000" in v for v in data["values"])
        assert any("RGPD" in r or "NIS2" in r for r in data["references"])
        assert data["compliance_summary"]["applicable_count"] >= 1

        # User A cannot inspect User B's personal document X-Ray
        denied = client.get(f"/api/documents/{priv_b}/xray", headers={"Authorization": "Bearer tok-a"})
        assert denied.status_code == 404


def test_productivity_roi_math_and_control_center_overview(tmp_path: Path):
    roi = _compute_productivity_roi(
        [
            {"event": "document_validated"},
            {"event": "document_draft_generated"},
            {"event": "document_compared"},
            {"event": "rag_question_asked"},
            {"event": "graphrag_executed"},
        ],
        documents_total=4,
    )
    assert roi["validations"] == 1
    assert roi["drafts_generated"] == 1
    assert roi["comparisons"] == 1
    assert roi["ai_queries"] == 2
    assert roi["total_actions"] == 5
    # 35 + 45 + 25 + 2*12 + 4*5 = 149 minutes -> 2.5 hours
    assert roi["total_minutes_saved"] == 149
    assert roi["hours_saved"] == 2.5

    app = _client(tmp_path)
    with TestClient(app) as client:
        cc = client.get("/api/control-center", headers={"Authorization": "Bearer tok-a"})
        assert cc.status_code == 200, cc.text
        ov = cc.json()["overview"]
        assert "productivity_roi" in ov
        assert "hours_saved" in ov["productivity_roi"]
        assert "methodology_note" in ov["productivity_roi"]


def test_proxy_allows_xray_get_only():
    proxy_path = Path(__file__).resolve().parents[2] / "librechat-integration" / "company-data-proxy.cjs"
    src = proxy_path.read_text(encoding="utf-8")
    assert "/xray$" in src
    assert "['GET']" in src
    with zipfile.ZipFile(BytesIO(markdown_to_docx_bytes("T", "# T\nTexto."))) as zf:
        assert "word/document.xml" in zf.namelist()
