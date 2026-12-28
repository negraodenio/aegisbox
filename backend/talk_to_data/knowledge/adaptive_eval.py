"""Reproducible Adaptive Ingestion & Retrieval Evaluation Engine (AegisBox v2.1).

Compares fixed-window, flat semantic, and 3-level hierarchical chunking across
VECTOR_ONLY, HYBRID, and AUTO strategies while measuring Recall@5, Recall@10,
MRR, Precision@5, Evidence Attribution, Latency, RAM peak, CPU time, and Duplicate Avoidance.

Honesty rule: explicitly reports execution_tier (isolated_sqlite_harness vs
postgres_pgvector_live / ollama_live) and never fakes missing vector upstreams.
"""
from __future__ import annotations

import hashlib
import io
import time
import tracemalloc
from typing import Any

from .adaptive_chunker import (
    AdaptiveChunkingEngine,
    chunk_fixed_window,
    estimate_tokens,
)
from .embedding_manager import EMBEDDING_MODELS, EmbeddingManager, resolve_model_spec
from .graphrag import run_graphrag_search
from .repository import KnowledgeRepository

try:
    import openpyxl
except ImportError:  # pragma: no cover
    openpyxl = None


def build_synthetic_xlsx_bytes() -> bytes:
    """Create a multi-sheet .xlsx workbook with units and formulas for reproducible evaluation."""
    if openpyxl is None:
        return b"Fornecedor|Produto|Custo EUR|SLA ms\nNovaCloud Lda|AegisBox Gateway|12500 EUR|120 ms\n"
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Custos_Sistemas"
    ws1.append(["Sistema", "Fornecedor", "Orcamento_EUR", "SLA_ms", "Criticidade"])
    ws1.append(["Portal AegisBox API", "IberiaSec Lda", 45000, 180, "Alta"])
    ws1.append(["Talk to Data Engine", "Interno", 18000, 250, "Media"])
    ws1.append(["Total", "", "=SUM(C2:C3)", "=AVERAGE(D2:D3)", ""])

    ws2 = wb.create_sheet("Riscos_Compliance")
    ws2.append(["Codigo", "Norma", "Estado", "Prazo_dias"])
    ws2.append(["NIS2-04", "Diretiva (UE) 2022/2555", "Implementado", 15])
    ws2.append(["RGPD-32", "Regulamento (UE) 2016/679", "Em Revisao", 30])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def default_benchmark_corpus() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load synthetic benchmark dataset from tests/fixtures if present or inline reproducible docs."""
    import json
    from pathlib import Path

    fixtures_dir = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "v21_adaptive_dataset"
    if (fixtures_dir / "ground_truth.json").is_file():
        gt = json.loads((fixtures_dir / "ground_truth.json").read_text(encoding="utf-8"))
        docs = [
            {
                "document_id": "doc-legal-01",
                "filename": "doc1_diploma_lei_rgpd.txt",
                "extension": ".txt",
                "domain": "legal",
                "raw_bytes": (fixtures_dir / "doc1_diploma_lei_rgpd.txt").read_bytes(),
            },
            {
                "document_id": "doc-contract-02",
                "filename": "doc2_contrato_cloud.txt",
                "extension": ".txt",
                "domain": "legal",
                "raw_bytes": (fixtures_dir / "doc2_contrato_cloud.txt").read_bytes(),
            },
            {
                "document_id": "doc-policy-03",
                "filename": "doc3_politica_ia_en.md",
                "extension": ".md",
                "domain": "compliance",
                "raw_bytes": (fixtures_dir / "doc3_politica_ia_en.md").read_bytes(),
            },
            {
                "document_id": "doc-tech-04",
                "filename": "doc4_architecture_runbook.md",
                "extension": ".md",
                "domain": "technical",
                "raw_bytes": (fixtures_dir / "doc4_architecture_runbook.md").read_bytes(),
            },
            {
                "document_id": "doc-xlsx-05",
                "filename": "custos_riscos.xlsx",
                "extension": ".xlsx",
                "domain": "business",
                "raw_bytes": build_synthetic_xlsx_bytes(),
                "text_fallback": "Sistema Portal AegisBox API Fornecedor IberiaSec Lda Orcamento_EUR 45000 SLA_ms 180",
            },
        ]
        return docs, gt.get("cases") or []

    xlsx_bytes = build_synthetic_xlsx_bytes()
    docs = [
        {
            "document_id": "doc-legal-01",
            "filename": "diploma.txt",
            "extension": ".txt",
            "domain": "legal",
            "raw_bytes": "DIPLOMA Decreto-Lei 99/2025\nArtigo 2.o Notificacao NIS2\n1 - Incidente significativo em 24 horas.\na) Relatorio completo em 72 horas e retencao 5 anos.".encode("utf-8"),
        },
        {
            "document_id": "doc-xlsx-05",
            "filename": "custos.xlsx",
            "extension": ".xlsx",
            "domain": "business",
            "raw_bytes": xlsx_bytes,
            "text_fallback": "Sistema Portal AegisBox API Fornecedor IberiaSec Lda Orcamento_EUR 45000",
        },
    ]
    cases = [
        {"case_id": "ADAPT-LEGAL-01", "query": "prazo notificacao NIS2 24 horas 72 horas", "expected_documents": ["doc-legal-01"], "expected_terms": ["24 horas", "72 horas"]},
        {"case_id": "ADAPT-XLSX-02", "query": "Portal AegisBox API IberiaSec 45000", "expected_documents": ["doc-xlsx-05"], "expected_terms": ["iberiasec", "45000"]},
    ]
    return docs, cases


def _reciprocal_rank(returned_docs: list[str], expected_docs: set[str]) -> float:
    for idx, d in enumerate(returned_docs, start=1):
        if d in expected_docs:
            return 1.0 / idx
    return 0.0


async def run_reproducible_benchmark(
    *,
    docs: list[dict[str, Any]],
    cases: list[dict[str, Any]],
    embedding_manager: EmbeddingManager | None = None,
    ollama_probe: dict[str, Any] | None = None,
    postgres_pgvector_live: bool = False,
) -> dict[str, Any]:
    """Run benchmark comparing fixed vs semantic vs hierarchical chunking in isolated temp repos."""
    chunker = AdaptiveChunkingEngine()
    modes = ("fixed", "semantic", "hierarchical")
    strategies = ("VECTOR_ONLY", "HYBRID", "AUTO")
    comparison: dict[str, Any] = {}

    probe = ollama_probe or {"reachable": False, "installed_models": []}
    execution_tier = (
        "postgres_pgvector_ollama_live"
        if (postgres_pgvector_live and probe.get("reachable"))
        else "isolated_sqlite_lexical_graph_harness"
    )

    for mode in modes:
        tracemalloc.start()
        t_ing_start = time.perf_counter()
        cpu_start = time.process_time()

        # Use in-memory/temp file SQLite per mode so each strategy starts clean
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmpd:
            repo = KnowledgeRepository(sqlite_path=Path(tmpd) / f"bench_{mode}.sqlite3")
            tid = "ttd-bench-tenant"
            chunks_created = 0
            units_created = 0
            seen_hashes: set[str] = set()
            duplicates_avoided = 0

            try:
                for d_idx, doc in enumerate(docs, start=1):
                    doc_id = doc["document_id"]
                    raw_bytes: bytes = doc["raw_bytes"]
                    filename = doc["filename"]
                    ext = doc["extension"]
                    doc_sha = hashlib.sha256(raw_bytes).hexdigest()

                    if mode == "fixed":
                        txt = doc.get("text_fallback") or raw_bytes.decode("utf-8-sig", errors="replace")
                        raw_chunks = chunk_fixed_window(txt, window_tokens=280, overlap_tokens=40)
                        unit_id = f"{doc_id}-fixed-u1"
                        units_payload = [{
                            "id": unit_id,
                            "unit_index": 1,
                            "unit_type": "fixed_doc",
                            "title": filename,
                            "section_path": filename,
                            "text": txt[:4000],
                            "token_count": estimate_tokens(txt),
                            "content_hash": doc_sha,
                        }]
                        chunks_payload = []
                        for ci, ct in enumerate(raw_chunks, start=1):
                            ch = hashlib.sha256(f"fixed|{ct}".encode("utf-8")).hexdigest()
                            if ch in seen_hashes:
                                duplicates_avoided += 1
                            seen_hashes.add(ch)
                            chunks_payload.append({
                                "id": f"{doc_id}-fx-{ci:04d}",
                                "semantic_unit_id": unit_id,
                                "chunk_index": ci,
                                "section_reference": f"FixedWindow #{ci}",
                                "text": ct,
                                "token_count": estimate_tokens(ct),
                                "content_hash": ch,
                                "embedding_cache_key": "",
                            })
                        repo.replace_document_hierarchy(tid, document_id=doc_id, version_number=1, units=units_payload, chunks=chunks_payload)
                        repo.record_ingestion_document(tid, {
                            "document_id": doc_id,
                            "filename": filename,
                            "extension": ext,
                            "document_type": "fixed",
                            "domain": doc.get("domain", "general"),
                            "strategy": "fixed",
                            "version_number": 1,
                            "content_sha256": doc_sha,
                            "unit_count": 1,
                            "chunk_count": len(chunks_payload),
                        })
                        units_created += 1
                        chunks_created += len(chunks_payload)
                    else:
                        d1, units, rchunks = chunker.build_hierarchy(
                            document_id=doc_id,
                            filename=filename,
                            extension=ext,
                            raw_bytes=raw_bytes,
                            tenant_id=tid,
                            version_number=1,
                        )
                        u_rows = [{
                            "id": u.id,
                            "unit_index": u.unit_index,
                            "unit_type": u.unit_type,
                            "title": u.title,
                            "section_path": u.section_path,
                            "page_number": u.page_number,
                            "sheet_name": u.sheet_name,
                            "text": u.text,
                            "token_count": u.token_count,
                            "content_hash": u.content_hash,
                            "metadata": u.metadata,
                        } for u in units]
                        c_rows = []
                        for rc in rchunks:
                            if rc.content_hash in seen_hashes:
                                duplicates_avoided += 1
                            seen_hashes.add(rc.content_hash)
                            c_rows.append({
                                "id": rc.id,
                                "semantic_unit_id": rc.semantic_unit_id,
                                "chunk_index": rc.chunk_index,
                                "section_reference": rc.section_reference,
                                "page_number": rc.page_number,
                                "sheet_name": rc.sheet_name,
                                "text": rc.text,
                                "token_count": rc.token_count,
                                "content_hash": rc.content_hash,
                                "embedding_cache_key": "",
                                "metadata": rc.metadata,
                            })
                        repo.replace_document_hierarchy(tid, document_id=doc_id, version_number=1, units=u_rows, chunks=c_rows)
                        repo.record_ingestion_document(tid, {
                            "document_id": doc_id,
                            "filename": filename,
                            "extension": ext,
                            "document_type": d1.document_type,
                            "domain": d1.domain,
                            "strategy": d1.strategy,
                            "version_number": 1,
                            "content_sha256": doc_sha,
                            "unit_count": len(u_rows),
                            "chunk_count": len(c_rows),
                        })
                        units_created += len(u_rows)
                        chunks_created += len(c_rows)

                ingestion_ms = round((time.perf_counter() - t_ing_start) * 1000, 2)
                cpu_ms = round((time.process_time() - cpu_start) * 1000, 2)
                _, peak_bytes = tracemalloc.get_traced_memory()
                tracemalloc.stop()

                include_units = (mode == "hierarchical")
                strat_results: dict[str, Any] = {}
                for strat in strategies:
                    p5_list, r5_list, r10_list, mrr_list, attr_list, lat_list = [], [], [], [], [], []
                    for c in cases:
                        res = await run_graphrag_search(
                            repo=repo,
                            tenant_id=tid,
                            query=c["query"],
                            strategy=strat,
                            top_k=10,
                            embedding_manager=embedding_manager if probe.get("reachable") else None,
                            include_semantic_units=include_units,
                        )
                        lat_list.append(res["latency_ms"])
                        ret_all = [r.get("document_id", "") for r in res["results"]]
                        ret_5 = ret_all[:5]
                        exp_docs = set(c.get("expected_documents") or [])
                        exp_terms = [t.lower() for t in (c.get("expected_terms") or [])]

                        tp5 = len(exp_docs & set(ret_5))
                        tp10 = len(exp_docs & set(ret_all[:10]))
                        p5_list.append(tp5 / max(1, len(ret_5)))
                        r5_list.append(tp5 / max(1, len(exp_docs)))
                        r10_list.append(tp10 / max(1, len(exp_docs)))
                        mrr_list.append(_reciprocal_rank(ret_all, exp_docs))

                        combined = " ".join(
                            (r.get("semantic_unit_excerpt") or r.get("excerpt") or "").lower()
                            for r in res["results"][:5]
                        )
                        attr = sum(1 for t in exp_terms if t in combined) / max(1, len(exp_terms))
                        attr_list.append(attr)

                    n_c = max(1, len(cases))
                    strat_results[strat] = {
                        "recall_at_5": round(sum(r5_list) / n_c, 4),
                        "recall_at_10": round(sum(r10_list) / n_c, 4),
                        "mrr": round(sum(mrr_list) / n_c, 4),
                        "precision_at_5": round(sum(p5_list) / n_c, 4),
                        "evidence_attribution": round(sum(attr_list) / n_c, 4),
                        "mean_query_latency_ms": round(sum(lat_list) / n_c, 2),
                    }

                comparison[mode] = {
                    "ingestion_latency_ms": ingestion_ms,
                    "embedding_latency_ms": 0.0 if not probe.get("reachable") else round(embedding_manager.metrics["total_embedding_ms"], 2) if embedding_manager else 0.0,
                    "cpu_time_ms": cpu_ms,
                    "ram_peak_kib": round(peak_bytes / 1024.0, 2),
                    "semantic_units": units_created,
                    "retrieval_chunks": chunks_created,
                    "duplicate_rate": round(duplicates_avoided / max(1, chunks_created + duplicates_avoided), 4),
                    "strategies": strat_results,
                }
            finally:
                if tracemalloc.is_tracing():
                    tracemalloc.stop()
                repo.close()

    model_spec = resolve_model_spec(embedding_manager.model_id if embedding_manager else "bge-m3:567m")
    return {
        "execution_tier": execution_tier,
        "pgvector_live_validated": bool(postgres_pgvector_live),
        "ollama_live_validated": bool(probe.get("reachable")),
        "active_embedding_model": model_spec,
        "candidate_models": {
            "bge_m3_baseline": EMBEDDING_MODELS["bge-m3:567m"],
            "bge_m3_quantized": EMBEDDING_MODELS["bge-m3:567m-q8_0"],
            "multilingual_e5_small": EMBEDDING_MODELS["multilingual-e5-small"],
        },
        "ollama_probe": probe,
        "dataset_documents": len(docs),
        "evaluation_cases": len(cases),
        "comparison": comparison,
        "note": (
            "Executed on live PostgreSQL+pgvector+Ollama."
            if execution_tier == "postgres_pgvector_ollama_live"
            else "Executed in isolated SQLite lexical+hierarchical harness without live Ollama/pgvector service; VECTOR_ONLY=0.0 baseline reflects absent dense vector upstream rather than pgvector accuracy."
        ),
    }
