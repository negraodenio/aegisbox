"""Comprehensive automated tests for AegisBox Europe v2.1.0 Knowledge Intelligence & GraphRAG."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
import pytest

from test_backend import MUTATION
from test_control_center import ControlCenterServices, bearer
from talk_to_data.app import create_app
from talk_to_data.config import Settings
from catalog_support import provision_test_catalog
from talk_to_data.knowledge.chunking import chunk_document
from talk_to_data.knowledge.doc_intel import DISCLAIMER_DOC_INTEL, extract_contract_elements
from talk_to_data.knowledge.domains import (
    DOMAIN_PROFILES,
    ENTITY_TYPES,
    RELATIONSHIP_TYPES,
    classify_document_domain,
    validate_entity_type,
    validate_relationship_type,
)
from talk_to_data.knowledge.evaluation import evaluate_knowledge_suite
from talk_to_data.knowledge.repository import KnowledgeRepository
from talk_to_data.knowledge.retrieval import find_shortest_path, traverse_graph


FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "v21_eval_dataset"


class V21Services(ControlCenterServices):
    async def handler(self, request):
        url_str = str(request.url)
        if url_str.startswith(self.settings.rag_url) and request.url.path == "/embed":
            body_text = request.content.decode("utf-8", errors="ignore")
            m_fid = None
            import re

            m = re.search(r'name="file_id"\r\n\r\n([a-f0-9]+)', body_text)
            fid = m.group(1) if m else "doc"
            return httpx.Response(200, json={"status": True, "known_type": True, "file_id": fid})
        if url_str.startswith(self.settings.rag_url) and request.url.path == "/query_multiple":
            return httpx.Response(200, json=[])
        if url_str.startswith(self.settings.ollama_url) and request.url.path == "/api/chat":
            return httpx.Response(200, json={"message": {"role": "assistant", "content": "Resposta fundamentada pelo Grafo [1]."}})
        return await super().handler(request)


@pytest.fixture
def v21_app(tmp_path):
    settings = replace(
        Settings.from_env(),
        data_dir=tmp_path,
        public_url=MUTATION["Origin"],
        legacy_auth_enabled=False,
        extended_formats=True,
        auto_extract_knowledge=False,
    )
    provision_test_catalog(settings.data_dir, settings.namespace)
    services = V21Services(settings)

    async def ok_tcp(host, port, timeout=2.0):
        return None

    app = create_app(settings, transport=httpx.MockTransport(services.handler), start_worker=False, tcp_probe=ok_tcp)
    with TestClient(app) as client:
        yield client, app, services, settings


def test_migrations_entity_types_relationships_and_rls_sql():
    mig_dir = Path(__file__).resolve().parents[1] / "migrations"
    up_sql = (mig_dir / "002_aegisbox_knowledge_up.sql").read_text(encoding="utf-8")
    down_sql = (mig_dir / "002_aegisbox_knowledge_down.sql").read_text(encoding="utf-8")

    for tbl in (
        "knowledge_entities",
        "knowledge_relationships",
        "knowledge_facts",
        "knowledge_evidence",
        "knowledge_versions",
        "knowledge_extraction_jobs",
        "document_intelligence_jobs",
        "document_intelligence_findings",
    ):
        assert tbl in up_sql
    assert "ENABLE ROW LEVEL SECURITY" in up_sql
    assert "FORCE ROW LEVEL SECURITY" in up_sql
    assert "current_setting(''app.current_tenant_id'', true)" in up_sql
    assert "DROP SCHEMA IF EXISTS aegisbox_knowledge CASCADE" in down_sql

    assert len(ENTITY_TYPES) == 26
    assert len(RELATIONSHIP_TYPES) == 23
    assert validate_entity_type("CUSTOM_REGULATORY_BODY") == "CUSTOM_REGULATORY_BODY"
    assert validate_relationship_type("CUSTOM_LINKS_TO") == "CUSTOM_LINKS_TO"
    assert set(DOMAIN_PROFILES.keys()) == {"legal", "cybersecurity", "compliance", "technical", "business"}


def test_domain_specific_chunking_all_six_strategies():
    # Legal, Contract, Technical, Compliance, Spreadsheet, Report
    legal_chunks = chunk_document(
        document_id="doc-leg",
        filename="lei.txt",
        source_url="http://local/doc-leg",
        tenant_id="t1",
        domain="legal",
        strategy="legal",
        pages=[(1, "DIPLOMA Lei n.º 58/2019\nArtigo 1.º Objeto\nRegula a execução.\nArtigo 2.º Âmbito\nAplica-se a entidades públicas.")],
    )
    assert len(legal_chunks) >= 2
    assert all(c.page_number == 1 and c.tenant_id == "t1" and c.section_reference for c in legal_chunks)

    contract_chunks = chunk_document(
        document_id="doc-cnt",
        filename="contrato.docx",
        source_url="http://local/doc-cnt",
        tenant_id="t1",
        domain="legal",
        strategy="contract",
        pages=[(None, "CLÁUSULA 1.ª\nServiços.\nCLÁUSULA 2.ª\nPagamento em 30 dias.\nANEXO A\nDescrição.")],
    )
    assert any("CLÁUSULA" in c.section_reference or "ANEXO" in c.section_reference for c in contract_chunks)

    tech_chunks = chunk_document(
        document_id="doc-tec",
        filename="adr.md",
        source_url="http://local/doc-tec",
        tenant_id="t1",
        domain="technical",
        strategy="technical",
        pages=[(None, "# Secção 1: API\nPOST /api/knowledge/graphrag/search\n```python\n# CLÁUSULA ignorada dentro de code block\nprint('ok')\n```")],
    )
    assert tech_chunks and tech_chunks[0].strategy == "technical"

    comp_chunks = chunk_document(
        document_id="doc-cmp",
        filename="nis2.txt",
        source_url="http://local/doc-cmp",
        tenant_id="t1",
        domain="compliance",
        strategy="compliance",
        pages=[(None, "Framework: NIS2\nControlo NIS2-04\nEvidência exigida: SBOM Syft.")],
    )
    assert len(comp_chunks) >= 2

    sheet_chunks = chunk_document(
        document_id="doc-csv",
        filename="fornecedores.csv",
        source_url="http://local/doc-csv",
        tenant_id="t1",
        domain="business",
        strategy="spreadsheet",
        pages=[(None, "## Folha: KPIs\nFornecedor | SLA\nLusitania S.A. | 99.9%")],
    )
    assert sheet_chunks and "Cabeçalho: Fornecedor | SLA" in sheet_chunks[0].text

    rep_chunks = chunk_document(
        document_id="doc-rep",
        filename="cyber.txt",
        source_url="http://local/doc-rep",
        tenant_id="t1",
        domain="cybersecurity",
        strategy="report",
        pages=[(None, "Achado CYBER-01\nCVE-2026-21441 afeta urllib3.\nRecomendação: Atualizar.")],
    )
    assert len(rep_chunks) >= 2


def test_cycle_protection_max_depth_temporal_and_tenant_isolation(tmp_path):
    repo = KnowledgeRepository(sqlite_path=tmp_path / "kg.sqlite3")
    try:
        # Tenant A builds a cyclic graph A -> B -> C -> A plus a 6-hop chain
        chain = []
        for i in range(7):
            ent, _ = repo.upsert_entity("tenant-a", {"entity_type": "SYSTEM", "canonical_name": f"SysNode{i}", "domain": "technical"})
            chain.append(ent)
        for i in range(6):
            repo.upsert_relationship(
                "tenant-a",
                {"source_entity_id": chain[i]["id"], "target_entity_id": chain[i + 1]["id"], "relationship_type": "DEPENDS_ON", "source_document_id": "d1", "valid_from": "2025-01-01", "valid_until": "2027-12-31"},
            )
        # Close cycle SysNode2 -> SysNode0
        repo.upsert_relationship(
            "tenant-a",
            {"source_entity_id": chain[2]["id"], "target_entity_id": chain[0]["id"], "relationship_type": "REFERENCES", "source_document_id": "d1", "valid_from": "2020-01-01", "valid_until": "2021-12-31"},
        )

        # Traverse handles cycle without infinite loop and respects depth=2 vs depth=4
        t2 = traverse_graph(repo, "tenant-a", chain[0]["id"], depth=2, valid_at="2026-06-01")
        assert len(t2["edges"]) >= 2
        with pytest.raises(ValueError):
            traverse_graph(repo, "tenant-a", chain[0]["id"], depth=5)

        # Shortest path works within bounded depth 4 (cycle edge makes SysNode0 -> SysNode2 -> SysNode3 = 2 hops)
        p_ok = find_shortest_path(repo, "tenant-a", chain[0]["id"], chain[3]["id"], max_depth=4)
        assert p_ok["found"] is True and p_ok["hops"] == 2
        # SysNode0 -> SysNode6 requires 5 hops (0->2->3->4->5->6), exceeding max_depth=4
        p_far = find_shortest_path(repo, "tenant-a", chain[0]["id"], chain[6]["id"], max_depth=4)
        assert p_far["found"] is False

        # Cross-tenant isolation: tenant-b sees ZERO of tenant-a's entities/rels/traversal
        ents_b, total_b = repo.list_entities("tenant-b")
        assert total_b == 0 and ents_b == []
        assert repo.get_entity("tenant-b", chain[0]["id"]) is None
        t_cross = traverse_graph(repo, "tenant-b", chain[0]["id"], depth=2)
        assert t_cross["seed_entity"] is None and t_cross["nodes"] == []
    finally:
        repo.close()


def test_full_v21_api_extraction_idempotency_graphrag_impact_doc_intel_and_eval(v21_app):
    client, app, services, settings = v21_app

    # 1. Upload the 6-document synthetic evaluation suite across all 5 domains
    upload_files = []
    for fname in sorted(p.name for p in FIXTURES_DIR.glob("doc*")):
        upload_files.append(("files", (fname, (FIXTURES_DIR / fname).read_bytes(), "text/plain")))

    up = client.post("/api/documents", files=upload_files, headers=bearer(services, mutate=True))
    assert up.status_code == 200
    docs_by_name = {d["name"]: d for d in up.json()["documents"]}
    assert len(docs_by_name) == 6
    contract_doc = docs_by_name["doc1_contrato_servicos.txt"]
    original_contract_bytes = (FIXTURES_DIR / "doc1_contrato_servicos.txt").read_bytes()
    original_contract_sha = hashlib.sha256(original_contract_bytes).hexdigest()

    # Mark docs ready in catalog (simulate RAG worker finished indexing)
    for d in docs_by_name.values():
        app.state.catalog.set_status(d["id"], "ready")

    # 2. Extract every document into PostgreSQL/SQLite Knowledge Graph
    for fname, d in docs_by_name.items():
        ex = client.post(f"/api/knowledge/extraction/{d['id']}", json={}, headers=bearer(services, mutate=True))
        assert ex.status_code == 200, f"Extract {fname} failed: {ex.text}"
        assert ex.json()["job"]["status"] == "completed"
        assert ex.json()["chunks_processed"] >= 1

    # Idempotency & Incremental check: re-extracting unchanged document processes 0 new chunks & duplicates 0 entities
    re_ex = client.post(f"/api/knowledge/extraction/{contract_doc['id']}", json={"incremental": True}, headers=bearer(services, mutate=True))
    assert re_ex.status_code == 200
    assert re_ex.json()["chunks_processed"] == 0
    assert re_ex.json()["entities_created"] == 0

    # 3. Verify RBAC, CSRF & Tenant Spoofing Isolation
    assert client.get("/api/knowledge/health").status_code == 401
    assert client.post("/api/knowledge/extraction/" + contract_doc["id"], json={}, headers=bearer(services, mutate=False)).status_code == 403  # missing CSRF
    assert client.get("/api/knowledge/entities?tenant_id=ttd-forged-other-tenant", headers=bearer(services)).status_code == 403

    services.role = "USER"
    # Ordinary user CAN query, extract, and run document intelligence on shared/own docs within tenant
    assert client.get("/api/knowledge/entities", headers=bearer(services)).status_code == 200
    assert client.post("/api/knowledge/graphrag/search", json={"query": "NIS2-04"}, headers=bearer(services, mutate=True)).status_code == 200
    assert client.post(f"/api/knowledge/extraction/{contract_doc['id']}", json={}, headers=bearer(services, mutate=True)).status_code == 200
    assert client.post("/api/document-intelligence/analyze", json={"document_id": contract_doc["id"]}, headers=bearer(services, mutate=True)).status_code == 201
    assert client.post("/api/document-intelligence/analyze", json={"document_id": contract_doc["id"]}, headers=MUTATION).status_code == 401
    services.role = "ADMIN"

    # Reject raw SQL in structured graph query
    sql_rej = client.post("/api/knowledge/graph/query", json={"sql": "SELECT * FROM users"}, headers=bearer(services, mutate=True))
    assert sql_rej.status_code == 400

    # Enforce depth max 4 via API
    ents = client.get("/api/knowledge/entities?limit=50", headers=bearer(services)).json()["entities"]
    assert len(ents) >= 10
    bad_depth = client.post("/api/knowledge/graph/traverse", json={"entity_id": ents[0]["id"], "depth": 5}, headers=bearer(services, mutate=True))
    assert bad_depth.status_code == 400

    # Promote an entity to VALIDATED and verify version history
    nis_ent = next((e for e in ents if "NIS2-04" in e["canonical_name"]), ents[0])
    val_resp = client.patch(f"/api/knowledge/entities/{nis_ent['id']}/status", json={"validation_status": "VALIDATED"}, headers=bearer(services, mutate=True))
    assert val_resp.status_code == 200 and val_resp.json()["entity"]["validation_status"] == "VALIDATED"
    detail_resp = client.get(f"/api/knowledge/entities/{nis_ent['id']}", headers=bearer(services))
    assert detail_resp.status_code == 200 and len(detail_resp.json()["versions"]) >= 2

    # 4. Impact Analysis separating confirmed vs inferred
    impact = client.post("/api/knowledge/impact/analyze", json={"query": "urllib3", "depth": 3}, headers=bearer(services, mutate=True))
    assert impact.status_code == 200
    imp_data = impact.json()
    assert imp_data["found"] is True and imp_data["total_affected"] >= 1
    assert "CONFIRMED" not in [x.get("impact_confidence") for x in imp_data["inferred_impact"]]

    # 5. Test all 5 GraphRAG strategies + LibreChat /api/ask GraphRAG integration
    for strat in ("VECTOR_ONLY", "HYBRID", "GRAPH_EXPANDED", "GRAPH_FIRST", "AUTO"):
        gr = client.post("/api/knowledge/graphrag/search", json={"query": "Que políticas internas implementam NIS2-04?", "strategy": strat}, headers=bearer(services, mutate=True))
        assert gr.status_code == 200
        if strat != "VECTOR_ONLY":
            assert gr.json()["total_results"] >= 1
    ask_resp = client.post("/api/ask", json={"question": "Quais sistemas dependem de urllib3?"}, headers=bearer(services, mutate=True))
    assert ask_resp.status_code == 200 and ask_resp.json()["retrieval_count"] >= 1

    # 6. Contract & Document Intelligence Review + Human Accept/Reject + Original File Preservation
    di_resp = client.post(
        "/api/document-intelligence/analyze",
        json={"document_id": contract_doc["id"], "review_type": "contract"},
        headers=bearer(services, mutate=True),
    )
    assert di_resp.status_code == 201
    di = di_resp.json()
    findings = di["findings"]
    gt = json.loads((FIXTURES_DIR / "ground_truth.json").read_text(encoding="utf-8"))
    cats_found = {f["category"] for f in findings}
    for req_cat in gt["expected_contract_findings"]["required_categories"]:
        assert req_cat in cats_found, f"Missing finding category {req_cat} in {cats_found}"
    all_orig_text = " ".join(f["original_text"] + " " + f["explanation"] for f in findings)
    for pat in gt["expected_contract_findings"]["expected_patterns"]:
        assert pat.lower() in all_orig_text.lower(), f"Failed to detect planted issue: {pat}"
    assert di["job"]["proposed_revision"] and di["job"]["disclaimer"] == DISCLAIMER_DOC_INTEL

    # Original uploaded contract file MUST remain byte-identical (non-destructive revisions!)
    disk_bytes = app.state.catalog.path(app.state.catalog.get(contract_doc["id"])).read_bytes()
    assert hashlib.sha256(disk_bytes).hexdigest() == original_contract_sha

    # Human decision ACCEPT and REJECT
    dec_acc = client.post(f"/api/document-intelligence/findings/{findings[0]['id']}/decision", json={"decision": "ACCEPTED", "note": "Substituir Lei 67/98 pelo RGPD"}, headers=bearer(services, mutate=True))
    dec_rej = client.post(f"/api/document-intelligence/findings/{findings[1]['id']}/decision", json={"decision": "REJECTED", "note": "Falso positivo revisto"}, headers=bearer(services, mutate=True))
    assert dec_acc.status_code == 200 and dec_acc.json()["finding"]["validation_status"] == "ACCEPTED"
    assert dec_rej.status_code == 200 and dec_rej.json()["finding"]["validation_status"] == "REJECTED"

    # Cross-document compare
    cmp_resp = client.post(
        "/api/document-intelligence/compare",
        json={"left_document_id": contract_doc["id"], "right_document_id": docs_by_name["doc2_diploma_legal_nis2.txt"]["id"]},
        headers=bearer(services, mutate=True),
    )
    assert cmp_resp.status_code == 200 and len(cmp_resp.json()["differences"]) >= 1

    # Control Center v2.1 snapshot includes knowledge_graph & document_intelligence, never TTD_ORG_ID
    cc = client.get("/api/control-center", headers=bearer(services)).json()
    assert settings.org_id not in json.dumps(cc)
    assert cc["version"] == "2.1.3"
    assert cc["knowledge_graph"]["available"] is True
    assert cc["knowledge_graph"]["stats"]["counts"]["entities"] >= 10
    assert cc["document_intelligence"]["available"] is True
    assert len([f for f in cc["document_intelligence"]["findings"] if f["job_id"] == di["job"]["id"]]) == len(findings)

    # 7. Run reproducible synthetic GraphRAG evaluation suite
    import asyncio

    eval_out = asyncio.run(
        evaluate_knowledge_suite(
            repo=app.state.knowledge_repo,
            tenant_id=settings.namespace,
            cases=gt["graphrag_queries"],
            catalog=app.state.catalog,
        )
    )
    assert eval_out["total_cases"] == 4
    assert eval_out["mean_retrieval_recall"] >= 0.75
    assert eval_out["mean_evidence_attribution_accuracy"] >= 0.75
