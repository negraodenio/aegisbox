"""Unit tests for deep RAG facet reranking, slash tokenization, fair-share context, graph isolation, and grounding."""
from __future__ import annotations

import asyncio
from dataclasses import replace
import json
from types import SimpleNamespace

import httpx

from talk_to_data.config import Settings
from talk_to_data.knowledge.repository import KnowledgeRepository
from talk_to_data.upstream import Upstream, _rerank_and_fuse_hits, verify_answer_grounding


def test_rerank_underscore_v1_v2_and_beats_sectionless_minuta():
    ready = {
        "doc_minuta": {"id": "doc_minuta", "name": "Caso_TechLusa_Minuta_DPA_2026.md", "scope": "personal"},
        "doc_v1": {"id": "doc_v1", "name": "Caso_TechLusa_Contrato_v1_Risco.txt", "scope": "personal"},
        "doc_v2": {"id": "doc_v2", "name": "Caso_TechLusa_Contrato_v2_Corrigido.txt", "scope": "personal"},
    }
    selected = [
        (0.35, "TechLusa e FinBank minuta geral de contrato.", {"file_id": "doc_minuta", "section": "Secção Geral"}),
        (0.38, "Entre: FinBank Iberia e TechLusa Cloud.", {"file_id": "doc_v2"}),
        (0.40, "TechLusa Cloud e FinBank Iberia minuta final.", {"file_id": "doc_minuta"}),
    ]
    ref_hits = [
        (0.68, "Cláusula 1.ª: O tratamento rege-se exclusivamente pela Lei n.º 67/98, de 26 de outubro.", {"file_id": "doc_v1", "section": "Cláusula 1.ª"}),
        (0.72, "Cláusula 3.ª: Remuneração anual harmonizada de 38.500 EUR, pagamento em 30 dias.", {"file_id": "doc_v2", "section": "Cláusula 3.ª"}),
    ]
    q = "Com base nos contratos carregados da TechLusa Cloud e FinBank Ibéria, qual é o valor harmonizado na versão 2 corrigida e que lei revogada constava na versão 1?"
    fused = _rerank_and_fuse_hits(q, selected, ref_hits, ready)
    joined = "\n".join(c for _, c, _ in fused)
    assert len(fused) == 4
    assert "38.500 EUR" in joined
    assert "Lei n.º 67/98" in joined


def test_rerank_multi_facet_jurisdiction_deadline_and_liability_v1_v2():
    ready = {
        "doc_minuta": {"id": "doc_minuta", "name": "Caso_TechLusa_Minuta_DPA_2026.md", "scope": "personal"},
        "doc_v1": {"id": "doc_v1", "name": "Caso_TechLusa_Contrato_v1_Risco.txt", "scope": "personal"},
        "doc_v2": {"id": "doc_v2", "name": "Caso_TechLusa_Contrato_v2_Corrigido.txt", "scope": "personal"},
    }
    # C5 pattern: jurisdiction + breach notification deadline
    c5_selected = [
        (0.35, "Minuta DPA geral FinBank TechLusa.", {"file_id": "doc_minuta", "section": "Secção Geral"}),
        (0.40, "Notificação à Primeira Outorgante em 24 horas e à CNPD em 72 horas.", {"file_id": "doc_v2", "section": "Cláusula 2.ª"}),
    ]
    c5_ref = [
        (0.70, "Para resolução de qualquer litígio é competente o foro da Comarca de Lisboa.", {"file_id": "doc_v2", "section": "Cláusula 6.ª — Foro"}),
    ]
    c5_fused = _rerank_and_fuse_hits(
        "Segundo o contrato versão 2 corrigida, qual é o tribunal/foro competente e os prazos de notificação de incidentes?",
        c5_selected,
        c5_ref,
        ready,
    )
    c5_text = "\n".join(c for _, c, _ in c5_fused)
    assert "Comarca de Lisboa" in c5_text
    assert "24 horas" in c5_text

    # C4 pattern: liability + renewal across v1 and v2
    c4_selected = [
        (0.35, "Minuta DPA geral FinBank TechLusa.", {"file_id": "doc_minuta", "section": "Secção Geral"}),
        (0.40, "Entre: FinBank e TechLusa.", {"file_id": "doc_v2"}),
    ]
    c4_ref = [
        (0.55, "Renovação automática por períodos de 5 anos sem pré-aviso escrito.", {"file_id": "doc_v1", "section": "Cláusula 4.ª"}),
        (0.65, "O prestador assume responsabilidade ilimitada por danos indiretos.", {"file_id": "doc_v1", "section": "Cláusula 5.ª"}),
        (0.60, "Não existe renovação automática silenciosa; pré-aviso de 60 dias.", {"file_id": "doc_v2", "section": "Cláusula 4.ª"}),
        (0.66, "Responsabilidade agregada limitada a 12 meses de remuneração (38.500 EUR).", {"file_id": "doc_v2", "section": "Cláusula 5.ª"}),
    ]
    c4_fused = _rerank_and_fuse_hits(
        "Compare a responsabilidade contratual e a renovação automática entre a versão 1 e a versão 2 corrigida.",
        c4_selected,
        c4_ref,
        ready,
    )
    c4_text = "\n".join(c for _, c, _ in c4_fused)
    assert "ilimitada" in c4_text
    assert "12 meses" in c4_text
    assert "5 anos" in c4_text


def test_lexical_search_splits_word_slashes_but_preserves_legal_codes(tmp_path):
    repo = KnowledgeRepository(sqlite_path=tmp_path / "kg.sqlite3")
    tid = "ttd-" + "a" * 32
    repo.record_ingestion_document(
        tid,
        {
            "document_id": "doc_v2",
            "version_number": 1,
            "content_sha256": "h1",
            "filename": "Contrato_v2.txt",
            "extension": ".txt",
            "domain": "legal",
        },
    )
    repo.replace_document_hierarchy(
        tid,
        document_id="doc_v2",
        version_number=1,
        units=[
            {
                "id": "u1",
                "unit_index": 0,
                "title": "Cláusula 6.ª",
                "text": "É exclusivamente competente o foro da Comarca de Lisboa.",
                "content_hash": "uh1",
            },
            {
                "id": "u2",
                "unit_index": 1,
                "title": "Cláusula 1.ª",
                "text": "O tratamento rege-se pela Lei n.º 67/98 de 26 de outubro.",
                "content_hash": "uh2",
            },
        ],
        chunks=[
            {
                "id": "c1",
                "semantic_unit_id": "u1",
                "chunk_index": 0,
                "text": "É exclusivamente competente o foro da Comarca de Lisboa.",
                "section_reference": "Cláusula 6.ª — Foro Competente",
                "page_number": 1,
                "content_hash": "ch1",
            },
            {
                "id": "c2",
                "semantic_unit_id": "u2",
                "chunk_index": 1,
                "text": "O tratamento rege-se pela Lei n.º 67/98 de 26 de outubro.",
                "section_reference": "Cláusula 1.ª",
                "page_number": 1,
                "content_hash": "ch2",
            },
        ],
    )
    foro_hits = repo.search_retrieval_chunks_lexical(tid, "Qual é o tribunal/foro competente?")
    assert any("Comarca de Lisboa" in h["text"] for h in foro_hits)
    law_hits = repo.search_retrieval_chunks_lexical(tid, "Que lei 67/98 constava?")
    assert any("67/98" in h["text"] for h in law_hits)


def test_verify_answer_grounding_catches_hallucinations_and_accepts_grounded():
    sources = [
        {
            "id": "d1",
            "name": "Caso_TechLusa_Contrato_v1_Risco.txt",
            "excerpt": "O tratamento rege-se pela Lei n.º 67/98, de 26 de outubro. Valor: 35.000 EUR.",
        },
        {
            "id": "d2",
            "name": "Caso_TechLusa_Contrato_v2_Corrigido.txt",
            "excerpt": "Remuneração anual harmonizada de 38.500 EUR, pagamento em 30 dias. Diretiva (UE) 2022/2555 (NIS2) e Regulamento (UE) 2022/2554 (DORA).",
        },
    ]
    ok = verify_answer_grounding(
        "Na versão 1 constava a Lei n.º 67/98 [1]. Na versão 2 o valor é 38.500 EUR em conformidade com a Diretiva (UE) 2022/2555 (NIS2) [2].",
        sources,
    )
    assert ok["verified"] is True
    assert ok["warnings"] == []

    bad_money = verify_answer_grounding("O valor do contrato é 999.999 EUR [2].", sources)
    assert bad_money["verified"] is False
    assert any("999.999 EUR" in w for w in bad_money["warnings"])

    bad_law = verify_answer_grounding("Aplica-se a Lei n.º 99/2099 [1].", sources)
    assert bad_law["verified"] is False
    assert any("99/2099" in w for w in bad_law["warnings"])

    bad_cite = verify_answer_grounding("Conforme cláusula [9], o valor é 38.500 EUR.", sources)
    assert bad_cite["verified"] is False
    assert any("[9]" in w for w in bad_cite["warnings"])

    bad_swap = verify_answer_grounding("Aplica-se a Diretiva (UE) 2022/2555 (DORA) [2].", sources)
    assert bad_swap["verified"] is False
    assert any("NIS2" in w for w in bad_swap["warnings"])

    sources_sec = [
        {"id": "s1", "name": "Contrato_v2.txt", "excerpt": "Encriptação AES-256 em repouso, TLS 1.3 em trânsito e norma ISO/IEC 27001."}
    ]
    assert verify_answer_grounding("Usa AES-256 e TLS 1.3 segundo ISO/IEC 27001 [1].", sources_sec)["verified"] is True
    bad_tech = verify_answer_grounding("Usa encriptação AES-276 em repouso [1].", sources_sec)
    assert bad_tech["verified"] is False
    assert any("AES-276" in w for w in bad_tech["warnings"])


def test_rerank_reserves_base_legal_slot_on_normative_queries():
    ready = {
        "doc_v2": {"id": "doc_v2", "name": "Caso_TechLusa_Contrato_v2_Corrigido.txt", "scope": "personal"},
        "doc_minuta": {"id": "doc_minuta", "name": "Caso_TechLusa_Minuta_DPA_2026.md", "scope": "personal"},
        "doc_ref": {"id": "doc_ref", "name": "CNPD_Guia_RGPD.pdf", "scope": "reference"},
    }
    selected = [
        (0.20, "TechLusa notifica violação de dados RGPD e CNPD em 72h.", {"file_id": "doc_v2", "section": "Cláusula 2.ª"}),
        (0.22, "TechLusa e FinBank aplicam RGPD e NIS2.", {"file_id": "doc_v2", "section": "Cláusula 1.ª"}),
        (0.25, "Minuta DPA protege dados RGPD e CNPD.", {"file_id": "doc_minuta", "section": "Cláusula 4.ª"}),
        (0.28, "Minuta inclui auditoria DORA e NIS2.", {"file_id": "doc_minuta", "section": "Cláusula 6.ª"}),
    ]
    ref_hits = [
        (0.45, "Guia oficial CNPD: Artigo 33.º do RGPD exige notificação em 72 horas.", {"file_id": "doc_ref", "section": "Artigo 33.º"}),
    ]
    fused = _rerank_and_fuse_hits(
        "O que prevê a legislação de proteção de dados (RGPD, CNPD, NIS2) na base legal?",
        selected,
        ref_hits,
        ready,
    )
    assert any(ready[m["file_id"]]["scope"] == "reference" for _, _, m in fused)


def test_fair_share_budget_and_graph_isolation(monkeypatch):
    monkeypatch.setenv("RAG_CONTEXT_CHARS", "2000")
    settings = replace(Settings.from_env(), chat_model="amalia-9b", embedding_model="all-minilm:22m")
    ready_docs = [
        {"id": "d1", "name": "Contrato_v1.txt", "extension": ".txt", "status": "ready", "scope": "personal"},
        {"id": "d2", "name": "Contrato_v2.txt", "extension": ".txt", "status": "ready", "scope": "personal"},
        {"id": "d3", "name": "Minuta.md", "extension": ".md", "status": "ready", "scope": "personal"},
    ]
    catalog = SimpleNamespace(list=lambda: ready_docs)

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/query_multiple":
            return httpx.Response(200, json=[
                [{"page_content": "A" * 1200, "metadata": {"file_id": "d1", "page": 0}}, 0.2],
                [{"page_content": "B" * 1200, "metadata": {"file_id": "d2", "page": 0}}, 0.25],
                [{"page_content": "C" * 1200, "metadata": {"file_id": "d3", "page": 0}}, 0.3],
            ])
        if request.url.path == "/api/chat":
            payload = json.loads(request.content)
            user_prompt = payload["messages"][1]["content"]
            assert "Contrato_v1" in user_prompt
            assert "Contrato_v2" in user_prompt
            assert "Minuta" in user_prompt
            assert "OUTRO_TENANT_DOC" not in user_prompt
            return httpx.Response(200, json={"message": {"content": "Resposta fundamentada [1] [2] [3]."}})
        raise AssertionError(f"Unexpected request: {request.url}")

    class FakeKnowledgeRepo:
        def count_active_vector_chunks(self, *a, **kw):
            return 0

        def list_entities(self, *a, **kw):
            return ([], 0)

        def search_evidence_lexical(self, *a, **kw):
            return []

        def search_retrieval_chunks_lexical(self, *a, **kw):
            return []

    import talk_to_data.knowledge.graphrag as gr_mod

    async def fake_graphrag(**kwargs):
        return {
            "results": [],
            "graph_context": {
                "relationships": [
                    {
                        "source_document_id": "foreign_unready_doc",
                        "source_name": "OUTRO_TENANT_DOC",
                        "target_name": "TARGET",
                        "relationship_type": "REFERENCES",
                        "description": "leakage attempt",
                    }
                ]
            },
        }

    monkeypatch.setattr(gr_mod, "run_graphrag_search", fake_graphrag)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            up = Upstream(settings, client, catalog, knowledge_repo=FakeKnowledgeRepo())
            return await up.ask("Qual sistema depende de outro componente?")

    res = asyncio.run(run())
    assert res["retrieval_count"] == 3
    assert "Verificação automática de fontes" not in res["answer"]
