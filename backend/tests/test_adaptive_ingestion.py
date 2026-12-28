"""Comprehensive automated verification for the AegisBox v2.1 Adaptive Ingestion Engine."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
from pathlib import Path
import secrets
import time

import docx
from fastapi.testclient import TestClient
import httpx
import jwt
import openpyxl
import pytest

from test_backend import MUTATION  # noqa: F401 - populates required env vars before importing app
from talk_to_data.app import create_app
from talk_to_data.config import Settings
from catalog_support import provision_test_catalog
from talk_to_data.knowledge.adaptive_chunker import (
    PREPROCESSING_VERSION,
    AdaptiveChunkingEngine,
    analyze_document_structure,
)
from talk_to_data.knowledge.adaptive_eval import (
    build_synthetic_xlsx_bytes,
    default_benchmark_corpus,
    run_reproducible_benchmark,
)
from talk_to_data.knowledge.adaptive_ingestion import (
    AdaptiveIngestionEngine,
    AdaptiveIngestionPausedError,
)
from talk_to_data.knowledge.embedding_manager import (
    EmbeddingManager,
    EmbeddingProviderError,
    build_cache_key,
    validate_vector_compatibility,
)
from talk_to_data.knowledge.graphrag import run_graphrag_search
from talk_to_data.knowledge.repository import KnowledgeRepository
from talk_to_data.knowledge.resource_manager import ResourceManager

JWT_SECRET = secrets.token_urlsafe(32)
ORG_ID = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4"
SERVICE_KEY = secrets.token_urlsafe(32)
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "v21_adaptive_dataset"


def _deterministic_vec(text: str, dim: int = 1024) -> list[float]:
    seed = hashlib.sha256(text.encode("utf-8")).digest()
    base = [((seed[i % len(seed)] / 255.0) - 0.5) for i in range(dim)]
    return [round(x, 6) for x in base]


class _FakeServices:
    def __init__(self, *, fail_after_calls: int | None = None):
        self.user_id = "0123456789abcdef01234567"
        self.role = "ADMIN"
        self.email = "admin@aegisbox.local"
        self.embed_calls = 0
        self.fail_after_calls = fail_after_calls

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "api" and path == "/api/user":
            return httpx.Response(200, json={"_id": self.user_id, "email": self.email, "name": "Admin", "role": self.role})
        if request.url.host == "rag_api" and path == "/health":
            return httpx.Response(200, json={"status": "UP"})
        if request.url.host == "rag_api" and path in ("/documents", "/embed"):
            return httpx.Response(200, json={"status": True, "known_type": True, "file_id": "ok"})
        if request.url.host == "rag_api" and path == "/query_multiple":
            return httpx.Response(200, json=[])
        if request.url.host == "ollama" and path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "bge-m3:567m"}, {"name": "qwen2.5:0.5b"}]})
        if request.url.host == "ollama" and path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        if request.url.host == "ollama" and path == "/api/embed":
            self.embed_calls += 1
            if self.fail_after_calls is not None and self.embed_calls >= self.fail_after_calls:
                return httpx.Response(503, json={"error": "simulated ollama overload"})
            body = json.loads(request.content.decode("utf-8"))
            inputs = body.get("input") or []
            return httpx.Response(200, json={"embeddings": [_deterministic_vec(str(t), 1024) for t in inputs]})
        if request.url.host == "ollama" and path == "/api/chat":
            return httpx.Response(200, json={"message": {"content": "Resposta fundamentada [1]."}})
        return httpx.Response(404, json={"detail": "not found"})


def _bearer(services: _FakeServices, *, mutate: bool = False) -> dict[str, str]:
    tok = jwt.encode({"id": services.user_id, "exp": int(time.time()) + 600}, JWT_SECRET, algorithm="HS256")
    headers = {"Authorization": f"Bearer {tok}"}
    if mutate:
        headers["Origin"] = "http://localhost:3080"
        headers["X-TTD-Client"] = "library"
    return headers


def _make_docx_bytes(paragraphs: list[str]) -> bytes:
    d = docx.Document()
    for p in paragraphs:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _make_pdf_bytes(text: str) -> bytes:
    """Build a minimal valid single-page PDF containing selectable ASCII text."""
    esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({esc}) Tj ET"
    objs = [
        "1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        "2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        "3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n{stream}\nendstream endobj\n",
        "5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = ["%PDF-1.4\n"]
    offsets = []
    pos = len(out[0].encode("latin1"))
    for o in objs:
        offsets.append(pos)
        out.append(o)
        pos += len(o.encode("latin1"))
    xref_pos = pos
    out.append(f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n")
    for off in offsets:
        out.append(f"{off:010d} 00000 n \n")
    out.append(f"trailer << /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n")
    return "".join(out).encode("latin1")


@pytest.fixture
def adaptive_client(tmp_path):
    services = _FakeServices()
    settings = Settings(
        data_dir=tmp_path / "data",
        librechat_url="http://api:3080",
        rag_url="http://rag_api:8000",
        ollama_url="http://ollama:11434",
        jwt_secret=JWT_SECRET,
        service_key=SERVICE_KEY,
        org_id=ORG_ID,
        admin_ids=frozenset(),
        public_url="http://localhost:3080",
        librechat_public_url="http://localhost:3080",
        chat_model="qwen2.5:0.5b",
        embedding_model="bge-m3:567m",
        tcp_probes_enabled=False,
        extended_formats=True,
    )
    provision_test_catalog(settings.data_dir, settings.namespace)
    app = create_app(settings, transport=httpx.MockTransport(services.handler), start_worker=False)
    with TestClient(app) as client:
        yield client, app, services


def test_migration_003_rls_and_tables():
    mig_dir = Path(__file__).resolve().parents[1] / "migrations"
    up_sql = (mig_dir / "003_aegisbox_adaptive_ingestion_up.sql").read_text(encoding="utf-8")
    down_sql = (mig_dir / "003_aegisbox_adaptive_ingestion_down.sql").read_text(encoding="utf-8")
    for tbl in (
        "ingestion_documents",
        "semantic_units",
        "retrieval_chunks",
        "embedding_cache",
        "adaptive_ingestion_jobs",
    ):
        assert tbl in up_sql
        assert f"DROP TABLE IF EXISTS aegisbox_knowledge.{tbl}" in down_sql
    assert "ENABLE ROW LEVEL SECURITY" in up_sql
    assert "FORCE ROW LEVEL SECURITY" in up_sql
    assert "current_setting(''app.current_tenant_id'', true)" in up_sql


def test_all_seven_formats_and_structure_preservation():
    chunker = AdaptiveChunkingEngine()

    # 1. Legal PDF with article + alíneas kept together
    pdf_bytes = _make_pdf_bytes("Artigo 15. Objeto a) Protecao de dados b) Retencao 5 anos.")
    d1, u1, c1 = chunker.build_hierarchy(
        document_id="pdf-1", filename="lei.pdf", extension=".pdf", raw_bytes=pdf_bytes, tenant_id="t1"
    )
    assert d1.extension == ".pdf"
    assert len(c1) == 1
    assert "Artigo 15" in c1[0].text and "Retencao 5 anos" in c1[0].text

    # 2. Long legal article with alíneas from fixture (not split between Artigo and alíneas)
    legal_raw = (FIXTURES_DIR / "doc1_diploma_lei_rgpd.txt").read_bytes()
    d_leg, u_leg, c_leg = chunker.build_hierarchy(
        document_id="leg-1", filename="doc1_diploma_lei_rgpd.txt", extension=".txt", raw_bytes=legal_raw, tenant_id="t1"
    )
    assert d_leg.strategy == "legal"
    art1_units = [u for u in u_leg if "Artigo 1" in u.title]
    assert art1_units and "a) Encriptação forte" in art1_units[0].text and "c) Retenção mínima" in art1_units[0].text

    # 3. DOCX Contract with oversized clause generating parent-linked subchunks repeating clause header
    long_paras = ["CLÁUSULA 4.ª — Segurança de Sistemas"] + [
        f"Subparágrafo {i}: O prestador obriga-se a manter controlos de acesso e auditoria contínua durante {i} dias." for i in range(1, 55)
    ]
    docx_bytes = _make_docx_bytes(long_paras)
    d_doc, u_doc, c_doc = chunker.build_hierarchy(
        document_id="docx-1", filename="contrato_extenso.docx", extension=".docx", raw_bytes=docx_bytes, tenant_id="t1"
    )
    assert d_doc.strategy == "contract"
    assert len(c_doc) >= 2
    assert len({c.semantic_unit_id for c in c_doc}) == 1
    assert all(c.metadata.get("split_from_oversized") for c in c_doc)
    assert all("CLÁUSULA 4" in c.text for c in c_doc)

    # 4. Large multi-row Excel workbook with formulas preserving headers & sheet in EVERY chunk
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Inventario_Hardware"
    ws.append(["Ativo", "Custo_EUR", "RAM_GB", "Formula_Total"])
    for r in range(2, 45):
        ws.append([f"MicroPC-{r:02d}", 950 + r, 32, f"=B{r}*1.23"])
    xbuf = io.BytesIO()
    wb.save(xbuf)
    d_xls, u_xls, c_xls = chunker.build_hierarchy(
        document_id="xls-1", filename="hardware.xlsx", extension=".xlsx", raw_bytes=xbuf.getvalue(), tenant_id="t1"
    )
    assert d_xls.strategy == "spreadsheet"
    assert len(c_xls) >= 2
    assert all("Folha: Inventario_Hardware" in c.text and "Custo_EUR" in c.text for c in c_xls)
    assert u_xls[0].metadata.get("formulas")

    # 5. CSV, Markdown (technical), HTML (generic/report)
    csv_bytes = (FIXTURES_DIR / "doc5_custos_fornecedores.csv").read_bytes()
    d_csv, _, c_csv = chunker.build_hierarchy(
        document_id="csv-1", filename="doc5.csv", extension=".csv", raw_bytes=csv_bytes, tenant_id="t1"
    )
    assert d_csv.strategy == "spreadsheet" and "IberiaSec" in c_csv[0].text

    md_bytes = (FIXTURES_DIR / "doc4_architecture_runbook.md").read_bytes()
    d_md, u_md, _ = chunker.build_hierarchy(
        document_id="md-1", filename="runbook.md", extension=".md", raw_bytes=md_bytes, tenant_id="t1"
    )
    assert d_md.strategy == "technical"
    assert any(u.metadata.get("has_code_block") for u in u_md)

    html_bytes = b"<html><body><h1>Relatorio Auditoria</h1><p>Conclusao: conformidade controlada com revisao.</p></body></html>"
    d_html, _, c_html = chunker.build_hierarchy(
        document_id="htm-1", filename="audit.html", extension=".html", raw_bytes=html_bytes, tenant_id="t1"
    )
    assert c_html and "Conclusao" in " ".join(c.text for c in c_html)


def test_incremental_versioning_cache_isolation_and_ollama_retry(tmp_path):
    async def _run():
        repo = KnowledgeRepository(sqlite_path=tmp_path / "kg.sqlite3")
        services = _FakeServices(fail_after_calls=2)  # 1st batch succeeds, 2nd batch fails with 503
        client = httpx.AsyncClient(transport=httpx.MockTransport(services.handler))
        emb = EmbeddingManager(repo=repo, ollama_url="http://ollama:11434", model_id="bge-m3:567m", http_client=client, max_retries=0)
        res_mgr = ResourceManager(
            default_profile="economy",
            ram_probe=lambda: {"total_ram_mb": 16384.0, "available_ram_mb": 8192.0, "cpu_count": 8, "source": "sim"},
        )
        engine = AdaptiveIngestionEngine(knowledge_repo=repo, embedding_manager=emb, resource_manager=res_mgr)

        four_clauses = "\n\n".join(
            f"CLÁUSULA {i}.ª — Obrigação Setor {i}\nA entidade garante controlo contínuo {i} durante 24 meses."
            for i in range(1, 5)
        ).encode("utf-8")

        with pytest.raises(EmbeddingProviderError) as exc_info:
            await engine.ingest_bytes(
                tenant_id="tenant-A",
                document_id="doc-multi",
                filename="contrato_4.txt",
                extension=".txt",
                raw_bytes=four_clauses,
                generate_embeddings=True,
                sync_kg=False,
            )
        assert exc_info.value.partial_generated == 2

        services.fail_after_calls = None
        res1 = await engine.ingest_bytes(
            tenant_id="tenant-A",
            document_id="doc-multi",
            filename="contrato_4.txt",
            extension=".txt",
            raw_bytes=four_clauses,
            generate_embeddings=True,
            sync_kg=False,
        )
        assert res1["embeddings_reused"] == 2
        assert res1["embeddings_generated"] == 2
        assert res1["chunks_total"] == 4

        res_dup = await engine.ingest_bytes(
            tenant_id="tenant-A",
            document_id="doc-multi",
            filename="contrato_4.txt",
            extension=".txt",
            raw_bytes=four_clauses,
            generate_embeddings=True,
            sync_kg=False,
        )
        assert res_dup["idempotent_skip"] is True
        assert res_dup["duplicates_avoided"] == 1
        assert res_dup["embeddings_generated"] == 0

        four_clauses_v2 = four_clauses.replace(b"controlo cont\xc3\xadnuo 4", b"controlo reforcado 4 modificado")
        res_v2 = await engine.ingest_bytes(
            tenant_id="tenant-A",
            document_id="doc-multi",
            filename="contrato_4.txt",
            extension=".txt",
            raw_bytes=four_clauses_v2,
            generate_embeddings=True,
            sync_kg=False,
        )
        assert res_v2["version_number"] == 2
        assert res_v2["chunks_reused"] == 3
        assert res_v2["chunks_created"] == 1
        assert res_v2["embeddings_reused"] == 3
        assert res_v2["embeddings_generated"] == 1

        ck_a = emb.cache_key_for("tenant-A", repo.get_active_chunks_by_document("tenant-A", "doc-multi")[0]["content_hash"])
        assert repo.get_cached_embedding("tenant-B", ck_a) is None
        assert repo.get_active_chunks_by_document("tenant-B", "doc-multi") == []
        gr_b = await run_graphrag_search(repo=repo, tenant_id="tenant-B", query="Obrigação Setor 1", strategy="HYBRID")
        assert gr_b["total_results"] == 0

        ok_compat, _ = validate_vector_compatibility(
            stored_model_id="bge-m3:567m", stored_dim=1024, active_model_id="multilingual-e5-small", active_dim=384
        )
        assert ok_compat is False
        # Same-dim search under another model never returns 1024d bge-m3 chunks; mismatched query dim raises ValueError
        assert repo.search_retrieval_chunks_vector(
            "tenant-A", [0.1] * 384, model_id="multilingual-e5-small", model_version="1.0", vector_dim=384
        ) == []
        with pytest.raises(ValueError):
            repo.search_retrieval_chunks_vector(
                "tenant-A", [0.1] * 384, model_id="bge-m3:567m", model_version="1.0", vector_dim=1024
            )

        await client.aclose()
        repo.close()

    asyncio.run(_run())


def test_resource_manager_profiles_backpressure_and_priority(tmp_path):
    sim_ram = {"avail": 8000.0, "total": 16384.0}
    rm = ResourceManager(
        default_profile="balanced",
        ram_probe=lambda: {"total_ram_mb": sim_ram["total"], "available_ram_mb": sim_ram["avail"], "cpu_count": 8, "source": "sim"},
    )
    ev_normal = rm.evaluate_resources(priority=3)
    assert ev_normal["profile"] == "balanced"
    assert ev_normal["effective_batch_size"] == 4
    assert ev_normal["should_pause_job"] is False

    # Critical RAM drop pauses non-urgent jobs (prio 2,3,4) while urgent priority 1 continues
    sim_ram["avail"] = 1024.0
    ev_crit_p3 = rm.evaluate_resources(priority=3)
    ev_crit_p1 = rm.evaluate_resources(priority=1)
    assert ev_crit_p3["backpressure"] == "critical"
    assert ev_crit_p3["effective_batch_size"] == 1
    assert ev_crit_p3["should_pause_job"] is True
    assert ev_crit_p1["should_pause_job"] is False

    # Recovery auto-resumes
    sim_ram["avail"] = 8000.0
    assert rm.evaluate_resources(priority=3)["should_pause_job"] is False

    # Priority ordering in job queue (1 claimed before 4)
    repo = KnowledgeRepository(sqlite_path=tmp_path / "prio.sqlite3")
    repo.enqueue_adaptive_job("t1", document_id="d-low", filename="low.txt", priority=4)
    repo.enqueue_adaptive_job("t1", document_id="d-urg", filename="urgent.txt", priority=1)
    claimed = repo.claim_next_adaptive_job(max_priority=4)
    assert claimed is not None and claimed["document_id"] == "d-urg"
    repo.close()


def test_control_center_adaptive_api_rbac_and_benchmark(adaptive_client):
    client, app, services = adaptive_client
    doc_bytes = (FIXTURES_DIR / "doc2_contrato_cloud.txt").read_bytes()
    up = client.post("/api/documents", files=[("files", ("doc2_contrato_cloud.txt", doc_bytes, "text/plain"))], headers=_bearer(services, mutate=True))
    assert up.status_code == 200
    doc_id = up.json()["documents"][0]["id"]

    # Auth gates: 401 unauth, authenticated USER allowed inside own tenant
    assert client.get("/api/adaptive-ingestion/status").status_code == 401
    services.role = "USER"
    assert client.get("/api/adaptive-ingestion/status", headers=_bearer(services)).status_code == 200
    assert client.patch("/api/adaptive-ingestion/config", json={"profile": "balanced"}, headers=_bearer(services, mutate=True)).status_code == 200

    # Admin workflow: config, pause/resume, manual trigger with embeddings, status redaction, unit lookup, benchmark
    services.role = "ADMIN"
    cfg = client.patch(
        "/api/adaptive-ingestion/config",
        json={"profile": "balanced", "batch_size": 3, "max_workers": 2},
        headers=_bearer(services, mutate=True),
    )
    assert cfg.status_code == 200 and cfg.json()["profile"] == "balanced"

    assert client.post("/api/adaptive-ingestion/pause", json={}, headers=_bearer(services, mutate=True)).json()["paused"] is True
    paused_try = client.post(
        f"/api/adaptive-ingestion/ingest/{doc_id}",
        json={"priority": 2, "generate_embeddings": True},
        headers=_bearer(services, mutate=True),
    )
    assert paused_try.status_code == 409

    assert client.post("/api/adaptive-ingestion/resume", json={}, headers=_bearer(services, mutate=True)).json()["paused"] is False
    ing = client.post(
        f"/api/adaptive-ingestion/ingest/{doc_id}",
        json={"priority": 1, "generate_embeddings": True},
        headers=_bearer(services, mutate=True),
    )
    assert ing.status_code == 200
    assert ing.json()["result"]["embeddings_generated"] >= 1

    # GraphRAG uses hierarchical retrieval chunks + vector cache + semantic units
    gr = client.post("/api/knowledge/graphrag/search", json={"query": "disponibilidade HSM IberiaSec", "strategy": "HYBRID"}, headers=_bearer(services, mutate=True))
    assert gr.status_code == 200 and gr.json()["total_results"] >= 1
    first_res = gr.json()["results"][0]
    assert first_res.get("semantic_unit_id")

    unit_resp = client.get(f"/api/adaptive-ingestion/units/{first_res['semantic_unit_id']}", headers=_bearer(services))
    assert unit_resp.status_code == 200 and ORG_ID not in unit_resp.text

    # Snapshot + TTD_ORG_ID non-disclosure check
    snap = client.get("/api/control-center", headers=_bearer(services))
    assert snap.status_code == 200
    assert ORG_ID not in snap.text
    assert snap.json()["adaptive_ingestion"]["stats"]["documents_processed"] >= 1

    # Reproducible benchmark endpoint
    bench = client.post("/api/adaptive-ingestion/benchmark", json={}, headers=_bearer(services, mutate=True))
    assert bench.status_code == 200
    assert set(bench.json()["comparison"].keys()) == {"fixed", "semantic", "hierarchical"}
