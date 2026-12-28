"""Reproducible GraphRAG & Knowledge Extraction Evaluation Harness."""
from __future__ import annotations

import time
from typing import Any

from .graphrag import run_graphrag_search
from .repository import KnowledgeRepository


async def evaluate_knowledge_suite(
    *,
    repo: KnowledgeRepository,
    tenant_id: str,
    cases: list[dict[str, Any]],
    strategy: str = "AUTO",
    catalog: Any | None = None,
    http_client: Any | None = None,
    rag_url: str = "",
    rag_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run ground-truth queries/extraction checks and compute real precision/recall/attribution metrics."""
    started = time.perf_counter()
    case_results = []
    precisions: list[float] = []
    recalls: list[float] = []
    attributions: list[float] = []
    latencies: list[float] = []

    for c in cases:
        q = c["query"]
        expected_docs = set(c.get("expected_documents") or [])
        expected_terms = [t.lower() for t in (c.get("expected_terms") or [])]

        res = await run_graphrag_search(
            repo=repo,
            tenant_id=tenant_id,
            query=q,
            strategy=c.get("strategy") or strategy,
            domain=c.get("domain"),
            catalog=catalog,
            http_client=http_client,
            rag_url=rag_url,
            rag_headers=rag_headers,
            top_k=5,
        )
        latencies.append(res["latency_ms"])
        returned_docs = {r.get("document_name") or r.get("document_id") for r in res["results"]}
        combined_text = " ".join(r.get("excerpt", "").lower() for r in res["results"])
        entity_names = " ".join(n.get("canonical_name", "").lower() for n in res["graph_context"].get("nodes", []))
        haystack = combined_text + " " + entity_names

        if expected_docs:
            tp_docs = len(expected_docs & returned_docs)
            prec = tp_docs / max(1, len(returned_docs))
            rec = tp_docs / len(expected_docs)
        else:
            tp_terms = sum(1 for t in expected_terms if t in haystack)
            prec = 1.0 if tp_terms > 0 and res["results"] else 0.0
            rec = tp_terms / max(1, len(expected_terms))

        term_hits = sum(1 for t in expected_terms if t in haystack)
        attr = term_hits / max(1, len(expected_terms)) if expected_terms else prec

        precisions.append(prec)
        recalls.append(rec)
        attributions.append(attr)
        case_results.append({
            "case_id": c.get("case_id"),
            "query": q,
            "requested_strategy": c.get("strategy") or strategy,
            "effective_strategy": res["effective_strategy"],
            "latency_ms": res["latency_ms"],
            "results_count": res["total_results"],
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "evidence_attribution": round(attr, 4),
        })

    n = max(1, len(case_results))
    return {
        "total_cases": len(case_results),
        "strategy": strategy,
        "mean_retrieval_precision": round(sum(precisions) / n, 4),
        "mean_retrieval_recall": round(sum(recalls) / n, 4),
        "mean_evidence_attribution_accuracy": round(sum(attributions) / n, 4),
        "mean_latency_ms": round(sum(latencies) / n, 2),
        "total_elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
        "cases": case_results,
    }
