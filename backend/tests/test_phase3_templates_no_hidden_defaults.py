"""FASE 3 tests — Templates without hidden legal defaults, separate reference annex, clause versions, and final export gate."""
from __future__ import annotations

from dataclasses import replace
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
from pypdf import PdfReader

from catalog_support import provision_test_catalog
from test_backend import MUTATION
from talk_to_data.app import create_app
from talk_to_data.config import Settings
from talk_to_data.knowledge.doc_studio import (
    _build_structured_draft,
    find_unfilled_placeholders,
    validate_refined_draft,
)

ADMIN = "6750000000000000000000a1"
USER_A = "6750000000000000000000b1"


def _make_settings(tmp: Path) -> Settings:
    s = replace(
        Settings.from_env(),
        data_dir=tmp,
        org_id="aaaabbbbccccddddeeeeffff11112222",
        public_url=MUTATION["Origin"],
        chat_model="amalia-9b",
        edition="pt",
        strict_edition_models=True,
        deployment_profile="mid_32gb",
        legacy_auth_enabled=False,
        auto_extract_knowledge=False,
        adaptive_ingestion_enabled=False,
        tenancy_mode="single-tenant",
        strict_tenant_membership=False,
    )
    provision_test_catalog(s.data_dir, s.namespace, multi_tenant=False)
    return s


def _app(tmp: Path):
    users = {
        "Bearer tok-admin": {"_id": ADMIN, "role": "ADMIN"},
        "Bearer tok-a": {"_id": USER_A, "role": "USER"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(200, json=users[request.headers["authorization"]])
        return httpx.Response(404, json={})

    return create_app(_make_settings(tmp), transport=httpx.MockTransport(handler), start_worker=False)


def _h(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}", **MUTATION}


def test_contract_template_has_no_silent_legal_defaults_and_emits_placeholders():
    draft = _build_structured_draft(
        template_id="contrato_prestacao_servicos_pt",
        title="Contrato Sem Defaults",
        company_name="Alfa Lda",
        counterparty="Beta SA",
        objective="Prestação de serviços",
        duration_or_value="",
        extra_notes="",
        frameworks=["RGPD", "NIS2"],
    )
    placeholders = find_unfilled_placeholders(draft)
    expected = [
        "[PREENCHER: VIGÊNCIA CONTRATUAL]",
        "[PREENCHER: VALOR E CONDIÇÕES FINANCEIRAS]",
        "[PREENCHER: PRAZO DE PRÉ-AVISO]",
        "[PREENCHER: LIMITE DE RESPONSABILIDADE CONTRATUAL]",
        "[PREENCHER: PRAZO DE SANAÇÃO DE INCUMPRIMENTO]",
        "[PREENCHER: COMARCA DO FORO COMPETENTE]",
    ]
    for marker in expected:
        assert marker in placeholders, f"Missing expected placeholder {marker}"

    low = draft.lower()
    assert "12 meses" not in low
    assert "60 dias" not in low
    assert "limitada ao valor anual do contrato" not in low
    assert "15 dias úteis" not in low
    assert "comarca da sede da primeira outorgante" not in low


def test_non_contract_templates_emit_placeholder_instead_of_silent_12_months():
    for tpl_id in ("politica_seguranca_nis2", "procedimento_sop_interno", "checklist_aipd_cnpd"):
        draft = _build_structured_draft(
            template_id=tpl_id,
            title=f"Doc {tpl_id}",
            company_name="Alfa Lda",
            counterparty="Equipa TI",
            objective="Controlo interno",
            duration_or_value="",
            extra_notes="",
            frameworks=["NIS2"],
        )
        assert "[PREENCHER: VIGÊNCIA E PERIODICIDADE DE REVISÃO]" in draft
        assert "12 meses" not in draft.lower()
        assert "60 dias" not in draft.lower()


def test_filled_legal_fields_clear_placeholders_and_mark_ready_for_final(tmp_path: Path):
    with TestClient(_app(tmp_path)) as client:
        res = client.post(
            "/api/documents/generate",
            headers=_h("tok-a"),
            json={
                "template_id": "contrato_prestacao_servicos_pt",
                "title": "Contrato Completo",
                "company_name": "Alfa Lda",
                "counterparty": "Beta SA",
                "objective": "Serviços de suporte técnico",
                "vigencia": "24 meses",
                "valor": "36.000 EUR/ano",
                "pre_aviso": "90 dias",
                "limite_responsabilidade": "limitada a 36.000 EUR",
                "prazo_sanacao": "20 dias úteis",
                "foro": "Lisboa",
                "frameworks": ["RGPD", "DORA"],
            },
        )
        assert res.status_code == 200, res.text
        out = res.json()
        assert out["unfilled_placeholders"] == []
        assert out["ready_for_final_export"] is True
        assert "foro da comarca de Lisboa" in out["content"]
        assert "20 dias úteis" in out["content"]


def test_export_final_blocked_with_placeholders_and_allowed_when_complete(tmp_path: Path):
    with TestClient(_app(tmp_path)) as client:
        gen = client.post(
            "/api/documents/generate",
            headers=_h("tok-a"),
            json={
                "template_id": "contrato_prestacao_servicos_pt",
                "title": "Contrato Incompleto",
                "company_name": "Alfa Lda",
                "frameworks": ["RGPD"],
            },
        )
        assert gen.status_code == 200, gen.text
        draft_content = gen.json()["content"]
        assert gen.json()["ready_for_final_export"] is False
        assert len(gen.json()["unfilled_placeholders"]) >= 6

        # Draft exports remain allowed even with placeholders
        draft_docx = client.post(
            "/api/documents/export-docx",
            headers=_h("tok-a"),
            json={"title": "Rascunho", "content": draft_content, "export_mode": "draft"},
        )
        assert draft_docx.status_code == 200 and draft_docx.content[:2] == b"PK"
        draft_pdf = client.post(
            "/api/documents/export-pdf",
            headers=_h("tok-a"),
            json={"title": "Rascunho", "content": draft_content, "export_mode": "draft"},
        )
        assert draft_pdf.status_code == 200 and draft_pdf.content.startswith(b"%PDF-")

        # Final exports MUST be blocked (HTTP 400) while [PREENCHER: ...] exists
        final_docx_blk = client.post(
            "/api/documents/export-docx",
            headers=_h("tok-a"),
            json={"title": "Final", "content": draft_content, "export_mode": "final"},
        )
        assert final_docx_blk.status_code == 400
        assert "PREENCHER" in final_docx_blk.json()["detail"]

        final_pdf_blk = client.post(
            "/api/documents/export-pdf",
            headers=_h("tok-a"),
            json={"title": "Final", "content": draft_content, "export_mode": "final"},
        )
        assert final_pdf_blk.status_code == 400
        assert "PREENCHER" in final_pdf_blk.json()["detail"]

        # Once all legal fields are filled, Final DOCX and PDF succeed
        complete = client.post(
            "/api/documents/generate",
            headers=_h("tok-a"),
            json={
                "template_id": "contrato_prestacao_servicos_pt",
                "title": "Contrato Pronto",
                "vigencia": "12 meses",
                "valor": "18.000 EUR",
                "pre_aviso": "45 dias",
                "limite_responsabilidade": "limitada ao montante pago nos últimos 12 meses",
                "prazo_sanacao": "15 dias úteis",
                "foro": "Porto",
                "frameworks": ["RGPD"],
            },
        ).json()
        assert complete["ready_for_final_export"] is True
        ok_docx = client.post(
            "/api/documents/export-docx",
            headers=_h("tok-a"),
            json={"title": "Final", "content": complete["content"], "export_mode": "final"},
        )
        assert ok_docx.status_code == 200 and ok_docx.content[:2] == b"PK"
        ok_pdf = client.post(
            "/api/documents/export-pdf",
            headers=_h("tok-a"),
            json={"title": "Final", "content": complete["content"], "export_mode": "final"},
        )
        assert ok_pdf.status_code == 200 and ok_pdf.content.startswith(b"%PDF-")
        reader = PdfReader(BytesIO(ok_pdf.content))
        assert len(reader.pages) >= 1


def test_reference_excerpts_separated_into_removable_annex_not_in_contract_body(tmp_path: Path):
    with TestClient(_app(tmp_path)) as client:
        up = client.post(
            "/api/documents",
            headers=_h("tok-a"),
            data={"scope": "personal"},
            files=[
                (
                    "files",
                    (
                        "clausula_referencia_alfa.txt",
                        b"Clausula de referencia interna: penalidade de atraso exclusiva ZETA-9988 para alinhamento terminologico.",
                        "text/plain",
                    ),
                )
            ],
        )
        assert up.status_code == 200, up.text
        ref_id = up.json()["documents"][0]["id"]

        gen = client.post(
            "/api/documents/generate",
            headers=_h("tok-a"),
            json={
                "template_id": "contrato_prestacao_servicos_pt",
                "title": "Contrato Limpo",
                "reference_doc_ids": [ref_id],
                "frameworks": ["RGPD"],
            },
        )
        assert gen.status_code == 200, gen.text
        out = gen.json()
        assert out["reference_count"] == 1
        assert "ZETA-9988" not in out["content"]
        assert "Base de Referência Consultada" not in out["content"]
        assert out["reference_annex_markdown"] is not None
        assert "ZETA-9988" in out["reference_annex_markdown"]
        assert "Não integra o texto contratual para assinatura" in out["reference_annex_markdown"]


def test_framework_clauses_are_versioned_in_catalog_and_generated_document(tmp_path: Path):
    with TestClient(_app(tmp_path)) as client:
        cat = client.get("/api/documents/templates", headers={"Authorization": "Bearer tok-a"}).json()
        for fw in cat["frameworks"]:
            assert fw.get("clause_version")
            assert fw.get("clause_updated_at")
            assert fw.get("clause_revision_note")

        gen = client.post(
            "/api/documents/generate",
            headers=_h("tok-a"),
            json={
                "template_id": "acordo_dpa_rgpd",
                "frameworks": ["RGPD", "NIS2"],
            },
        ).json()
        assert len(gen["clause_versions"]) == 2
        assert {cv["framework_id"] for cv in gen["clause_versions"]} == {"RGPD", "NIS2"}
        for cv in gen["clause_versions"]:
            assert f"{cv['framework_id']} v{cv['version']}" in gen["content"]
            assert cv["updated_at"] in gen["content"]


def test_ai_refinement_rejected_if_it_silently_fills_or_removes_placeholders():
    base = _build_structured_draft(
        template_id="contrato_prestacao_servicos_pt",
        title="Contrato com Placeholders",
        company_name="Alfa Lda",
        counterparty="Beta SA",
        objective="Serviços",
        duration_or_value="",
        extra_notes="",
        frameworks=["RGPD"],
    )
    ai_guess = base.replace("[PREENCHER: COMARCA DO FORO COMPETENTE]", "foro da comarca de Coimbra")
    res = validate_refined_draft(
        base,
        ai_guess,
        frameworks=["RGPD"],
        template_id="contrato_prestacao_servicos_pt",
    )
    assert res["accepted"] is False
    assert any("PREENCHER" in r for r in res["reasons"])

    ai_inject_ref = base + "\n## Base de Referência Consultada no AegisBox\n- Excerto indevido\n"
    res2 = validate_refined_draft(
        base,
        ai_inject_ref,
        frameworks=["RGPD"],
        template_id="contrato_prestacao_servicos_pt",
    )
    assert res2["accepted"] is False
    assert any("referência" in r.lower() for r in res2["reasons"])
