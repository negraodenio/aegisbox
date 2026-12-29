"""FASE 2 tests — Section-by-section AI refinement & deterministic validation gate."""
from __future__ import annotations

import asyncio
from dataclasses import replace
import json
from pathlib import Path
import re

from fastapi.testclient import TestClient
import httpx

from catalog_support import provision_test_catalog
from test_backend import MUTATION
from talk_to_data.app import create_app
from talk_to_data.config import Settings
from talk_to_data.knowledge.doc_studio import (
    _build_structured_draft,
    generate_document_draft,
    refinement_num_ctx_for_profile,
    validate_refined_draft,
)

USER_A = "6750000000000000000000b1"


def _make_settings(tmp: Path, profile: str = "mid_32gb") -> Settings:
    s = replace(
        Settings.from_env(),
        data_dir=tmp,
        org_id="aaaabbbbccccddddeeeeffff11112222",
        public_url=MUTATION["Origin"],
        chat_model="amalia-9b",
        edition="pt",
        strict_edition_models=True,
        deployment_profile=profile,
        refinement_num_ctx=refinement_num_ctx_for_profile(profile),
        legacy_auth_enabled=False,
        auto_extract_knowledge=False,
        adaptive_ingestion_enabled=False,
        tenancy_mode="single-tenant",
        strict_tenant_membership=False,
    )
    provision_test_catalog(s.data_dir, s.namespace, multi_tenant=False)
    return s


def _baseline_contract() -> str:
    return _build_structured_draft(
        template_id="contrato_prestacao_servicos_pt",
        title="Contrato SLA Alfa",
        company_name="Alfa Lda",
        counterparty="Beta SA",
        objective="Prestação de serviços cloud soberana",
        duration_or_value="Vigência de 12 meses, valor de 24.000 EUR, pré-aviso de 60 dias.",
        limite_responsabilidade="limitada ao valor anual do contrato",
        prazo_sanacao="15 dias úteis",
        foro="comarca da sede da Primeira Outorgante",
        extra_notes="",
        frameworks=["RGPD", "DORA", "GOVERNANCE_ISO27001"],
        reference_excerpts=[],
    )


def test_validate_refined_draft_rejects_dropped_clause():
    base = _baseline_contract()
    # Drop the RGPD clause section completely
    candidate = re.sub(r"## Cláusula 4\.ª.*?(?=## Cláusula 5\.ª)", "", base, flags=re.DOTALL)
    res = validate_refined_draft(
        base,
        candidate,
        frameworks=["RGPD", "DORA", "GOVERNANCE_ISO27001"],
        template_id="contrato_prestacao_servicos_pt",
    )
    assert res["accepted"] is False
    assert any("Secções/cláusulas" in r or "RGPD" in r for r in res["reasons"])


def test_validate_refined_draft_rejects_changed_deadline():
    base = _baseline_contract()
    candidate = base.replace("60 dias", "90 dias")
    res = validate_refined_draft(
        base,
        candidate,
        frameworks=["RGPD", "DORA", "GOVERNANCE_ISO27001"],
        template_id="contrato_prestacao_servicos_pt",
    )
    assert res["accepted"] is False
    assert any("Prazo" in r and "60 dias" in r for r in res["reasons"])


def test_validate_refined_draft_rejects_revoked_law_via_doc_intel():
    base = _baseline_contract()
    candidate = base.replace("Lei n.º 58/2019", "Lei n.º 67/98")
    res = validate_refined_draft(
        base,
        candidate,
        frameworks=["RGPD", "DORA", "GOVERNANCE_ISO27001"],
        template_id="contrato_prestacao_servicos_pt",
    )
    assert res["accepted"] is False
    assert any("doc_intel" in r or "58/2019" in r for r in res["reasons"])


def test_validate_refined_draft_rejects_changed_amount_and_missing_forum():
    base = _baseline_contract()
    bad_amt = base.replace("24.000 EUR", "34.000 EUR")
    r_amt = validate_refined_draft(
        base, bad_amt, frameworks=["RGPD", "DORA", "GOVERNANCE_ISO27001"], template_id="contrato_prestacao_servicos_pt"
    )
    assert r_amt["accepted"] is False
    assert any("Valor" in r for r in r_amt["reasons"])

    bad_forum = base.replace("foro da comarca da sede da Primeira Outorgante", "tribunal arbitral estrangeiro")
    r_forum = validate_refined_draft(
        base, bad_forum, frameworks=["RGPD", "DORA", "GOVERNANCE_ISO27001"], template_id="contrato_prestacao_servicos_pt"
    )
    assert r_forum["accepted"] is False
    assert any("foro" in r.lower() for r in r_forum["reasons"])


def test_generate_draft_refines_per_section_with_16384_ctx_and_accepts_valid():
    captured_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_payloads.append(body)
        user_msg = body["messages"][1]["content"]
        # Return the exact single section with a minor legal phrasing polish
        sec_text = user_msg.split("\n\n", 1)[-1].strip()
        if sec_text.startswith("## Cláusula 1.ª"):
            sec_text = sec_text + " As Partes atuam segundo princípios de boa-fé contratual."
        return httpx.Response(200, json={"message": {"content": sec_text}})

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await generate_document_draft(
                template_id="contrato_prestacao_servicos_pt",
                title="Contrato Válido",
                company_name="Alfa Lda",
                counterparty="Beta SA",
                objective="Serviços geridos locais",
                duration_or_value="Vigência de 12 meses, valor de 24.000 EUR, pré-aviso de 60 dias.",
                frameworks=["RGPD", "DORA"],
                use_ai=True,
                ollama_url="http://ollama:11434",
                chat_model="amalia-9b",
                http_client=client,
                edition="pt",
                strict_edition_models=True,
                deployment_profile="mid_32gb",
            )

    out = asyncio.run(_run())
    assert out["ai_refined"] is True
    assert out["ai_refinement_status"] == "accepted"
    assert out["ai_refinement_num_ctx"] == 16384
    assert out["ai_sections_refined"] >= 4
    assert out["ai_proposed_content"] is None
    assert "boa-fé contratual" in out["content"]
    # Every call used num_ctx=16384 and sent ONLY a single '## ' section
    for p in captured_payloads:
        assert p["options"]["num_ctx"] == 16384
        user_part = p["messages"][1]["content"].split("\n\n", 1)[-1]
        assert user_part.count("\n## ") == 0


def test_generate_draft_api_rejects_bad_ai_and_keeps_deterministic_with_diff(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(200, json={"_id": USER_A, "role": "USER"})
        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            sec_text = body["messages"][1]["content"].split("\n\n", 1)[-1].strip()
            # Mutate deadline in Cláusula 2.ª to force deterministic rejection
            sec_text = sec_text.replace("60 dias", "15 dias")
            return httpx.Response(200, json={"message": {"content": sec_text}})
        return httpx.Response(404, json={})

    app = create_app(_make_settings(tmp_path, profile="mid_32gb"), transport=httpx.MockTransport(handler), start_worker=False)
    with TestClient(app) as client:
        r = client.post(
            "/api/documents/generate",
            headers={"Authorization": "Bearer tok-a", **MUTATION},
            json={
                "template_id": "contrato_prestacao_servicos_pt",
                "title": "Contrato Protegido",
                "duration_or_value": "Vigência de 12 meses, pré-aviso de 60 dias.",
                "frameworks": ["RGPD", "DORA"],
                "use_ai": True,
            },
        )
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["ai_refined"] is False
        assert out["ai_refinement_status"] == "rejected"
        assert "60 dias" in out["content"]
        assert "15 dias" in (out["ai_proposed_content"] or "")
        assert any("Prazo" in reason for reason in out["ai_refinement_reasons"])
        assert isinstance(out["ai_proposed_diff"], list) and len(out["ai_proposed_diff"]) > 0


def test_generate_draft_reports_unavailable_without_silent_fallback():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "model overloaded"})

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await generate_document_draft(
                template_id="contrato_prestacao_servicos_pt",
                title="Contrato Offline",
                use_ai=True,
                ollama_url="http://ollama:11434",
                chat_model="amalia-9b",
                http_client=client,
                edition="pt",
                strict_edition_models=True,
                deployment_profile="entry_16gb",
            )

    out = asyncio.run(_run())
    assert out["ai_refined"] is False
    assert out["ai_refinement_status"] == "unavailable"
    assert out["ai_refinement_num_ctx"] == 8192
    assert len(out["ai_refinement_reasons"]) >= 1
    assert "Cláusula 1.ª" in out["content"]
