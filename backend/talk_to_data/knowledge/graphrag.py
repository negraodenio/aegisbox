"""GraphRAG Engine combining pgvector semantic hits, PostgreSQL lexical evidence search,
Knowledge Graph relationship expansion, deterministic reranking, and source-grounded context assembly.

Supports strategies: VECTOR_ONLY, HYBRID, GRAPH_EXPANDED, GRAPH_FIRST, AUTO.
"""
from __future__ import annotations

import math
import re
import time
from typing import Any

import httpx

from .repository import KnowledgeRepository, _require_tenant
from .retrieval import traverse_graph

GRAPHRAG_STRATEGIES = ("VECTOR_ONLY", "HYBRID", "GRAPH_EXPANDED", "GRAPH_FIRST", "AUTO")


def select_strategy_auto(query: str, *, has_graph_hits: bool) -> str:
    """Choose optimal strategy deterministically based on question phrasing & available graph entities."""
    low = (query or "").lower()
    graph_cues = (
        "afetad", "affected", "depend", "implement", "norma", "política", "policy",
        "control", "vulnerab", "cve-", "contrato", "lei ", "artigo", "impacto", "relaç", "evidence", "evidên",
    )
    if has_graph_hits and any(cue in low for cue in graph_cues):
        if any(strong in low for strong in ("depend", "afetad", "impacto", "quais sistemas", "what internal policies")):
            return "GRAPH_FIRST"
        return "GRAPH_EXPANDED"
    return "HYBRID"


async def _fetch_vector_hits(
    *,
    client: httpx.AsyncClient | None,
    rag_url: str,
    rag_headers: dict[str, str],
    file_ids: list[str],
    query: str,
    retrieval_distance: float,
    k: int = 6,
) -> list[dict[str, Any]]:
    if not client or not file_ids:
        return []
    try:
        resp = await client.post(
            rag_url + "/query_multiple",
            json={"file_ids": file_ids, "query": query, "k": k},
            headers=rag_headers,
            timeout=30.0,
        )
        if resp.status_code != 200:
            return []
        raw = resp.json()
    except (httpx.HTTPError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    ready_set = set(file_ids)
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) != 2 or not isinstance(item[0], dict):
            continue
        doc, dist = item
        if isinstance(dist, bool) or not isinstance(dist, (int, float)) or not math.isfinite(dist):
            continue
        if dist > retrieval_distance:
            continue
        meta = doc.get("metadata") or {}
        fid = meta.get("file_id") if isinstance(meta, dict) else None
        if not isinstance(fid, str) or fid not in ready_set:
            continue
        text = str(doc.get("page_content") or "").strip()
        if not text:
            continue
        vec_score = max(0.0, min(1.0, 1.0 - (float(dist) / max(0.01, retrieval_distance))))
        out.append({
            "document_id": fid,
            "page_number": meta.get("page"),
            "text": text,
            "vector_distance": round(float(dist), 4),
            "vector_score": round(vec_score, 4),
            "source": "vector",
        })
    return out


async def run_graphrag_search(
    *,
    repo: KnowledgeRepository,
    tenant_id: str,
    query: str,
    strategy: str = "AUTO",
    domain: str | None = None,
    catalog: Any | None = None,
    http_client: httpx.AsyncClient | None = None,
    rag_url: str = "",
    rag_headers: dict[str, str] | None = None,
    retrieval_distance: float = 0.65,
    top_k: int = 6,
    embedding_manager: Any | None = None,
    include_semantic_units: bool = True,
) -> dict[str, Any]:
    """Execute GraphRAG retrieval integrating hierarchical chunks without fabricating evidence."""
    t0 = time.perf_counter()
    tid = _require_tenant(tenant_id)
    clean_q = (query or "").strip()
    if not clean_q:
        raise ValueError("Indique uma pergunta ou termo de pesquisa válido.")
    req_strategy = str(strategy or "AUTO").strip().upper()
    if req_strategy not in GRAPHRAG_STRATEGIES:
        raise ValueError(f"Estratégia GraphRAG inválida: {strategy}")

    bounded_k = max(1, min(int(top_k), 25))
    if catalog:
        cat_rows = (
            catalog.list(tenant_id=tid)
            if getattr(catalog, "multi_tenant", False)
            else catalog.list()
        )
        ready_docs = {r["id"]: r for r in cat_rows if r.get("status") == "ready"}
    else:
        ready_docs = {}

    # 1. Seed entity discovery (prioritize specific codes/entities/digits over stop words)
    _stop = {"que", "qual", "quais", "para", "com", "uma", "dos", "das", "pelos", "pelas", "sobre", "afect", "afetad", "sistemas", "the", "and", "for", "what", "are", "this"}
    raw_toks = [w.strip("._:-") for w in re.split(r"[^a-zA-Z0-9à-ÿ._:/-]+", clean_q) if len(w.strip("._:-")) >= 3]
    filtered_toks = [w for w in raw_toks if w.lower() not in _stop]
    # Codes with digits/hyphens/uppercase first (e.g., NIS2-04, CVE-2026-21441, 67/98)
    filtered_toks.sort(key=lambda w: (0 if (any(c.isdigit() for c in w) or "-" in w or w[:1].isupper()) else 1))
    matched_entities: dict[str, dict[str, Any]] = {}
    for probe in [clean_q] + filtered_toks[:10]:
        rows, _ = repo.list_entities(tid, domain=domain, query=probe, limit=5)
        for ent in rows:
            matched_entities[ent["id"]] = ent

    # 2. Resolve AUTO strategy
    effective_strategy = select_strategy_auto(clean_q, has_graph_hits=bool(matched_entities)) if req_strategy == "AUTO" else req_strategy

    # 3. Execute enabled retrieval legs
    vector_hits: list[dict[str, Any]] = []
    if effective_strategy in ("VECTOR_ONLY", "HYBRID", "GRAPH_EXPANDED", "GRAPH_FIRST"):
        if ready_docs and rag_url:
            vector_hits.extend(
                await _fetch_vector_hits(
                    client=http_client,
                    rag_url=rag_url,
                    rag_headers=rag_headers or {},
                    file_ids=list(ready_docs.keys()),
                    query=clean_q,
                    retrieval_distance=retrieval_distance,
                    k=bounded_k,
                )
            )
        if embedding_manager is not None and repo.count_active_vector_chunks(
            tid,
            model_id=embedding_manager.model_id,
            model_version=embedding_manager.model_version,
            vector_dim=embedding_manager.vector_dim,
        ) > 0:
            q_vec = await embedding_manager.embed_query(clean_q, client=http_client)
            if q_vec:
                try:
                    cached_vec_hits = repo.search_retrieval_chunks_vector(
                        tid,
                        q_vec,
                        model_id=embedding_manager.model_id,
                        model_version=embedding_manager.model_version,
                        vector_dim=embedding_manager.vector_dim,
                        limit=bounded_k,
                    )
                    for cv in cached_vec_hits:
                        vector_hits.append({
                            "document_id": cv["document_id"],
                            "chunk_id": cv["id"],
                            "semantic_unit_id": cv.get("semantic_unit_id"),
                            "semantic_unit_title": cv.get("semantic_unit_title"),
                            "semantic_unit_text": cv.get("semantic_unit_text"),
                            "section_reference": cv.get("section_reference") or "Vector chunk",
                            "sheet_name": cv.get("sheet_name"),
                            "page_number": cv.get("page_number"),
                            "text": cv["text"],
                            "vector_score": float(cv.get("vector_score") or 0.0),
                            "source": "adaptive_vector",
                        })
                except ValueError:
                    pass

    lexical_hits: list[dict[str, Any]] = []
    chunk_lexical_hits: list[dict[str, Any]] = []
    if effective_strategy in ("HYBRID", "GRAPH_EXPANDED", "GRAPH_FIRST"):
        lexical_hits = repo.search_evidence_lexical(tid, clean_q, domain=domain, limit=bounded_k)
        chunk_lexical_hits = repo.search_retrieval_chunks_lexical(tid, clean_q, domain=domain, limit=bounded_k)

    graph_nodes: dict[str, dict[str, Any]] = {}
    graph_edges: dict[str, dict[str, Any]] = {}
    graph_evidence: dict[str, dict[str, Any]] = {}
    if effective_strategy in ("GRAPH_EXPANDED", "GRAPH_FIRST") and matched_entities:
        for seed in list(matched_entities.values())[:3]:
            sub = traverse_graph(repo, tid, seed["id"], depth=2, domain=domain, limit=30)
            for n in sub["nodes"]:
                graph_nodes[n["id"]] = n
            for e in sub["edges"]:
                graph_edges[e["id"]] = e
            for ev in repo.get_entity_evidence(tid, seed["id"], limit=6):
                graph_evidence[ev["id"]] = ev

    # 4. Consolidation & Deterministic Weighted Reranking
    consolidated: dict[str, dict[str, Any]] = {}

    def _doc_name(doc_id: str) -> str:
        if doc_id in ready_docs:
            return ready_docs[doc_id]["name"]
        return doc_id

    for vh in vector_hits:
        key = f"rc|{vh['document_id']}|{vh.get('chunk_id') or vh['text'][:80]}"
        unit_txt = (vh.get("semantic_unit_text") or "")[:1400] if include_semantic_units else ""
        if key in consolidated:
            consolidated[key]["vector_score"] = max(consolidated[key]["vector_score"], vh["vector_score"])
            if "vector" not in consolidated[key]["channels"]:
                consolidated[key]["channels"].append("vector")
            continue
        consolidated[key] = {
            "chunk_id": vh.get("chunk_id"),
            "semantic_unit_id": vh.get("semantic_unit_id"),
            "semantic_unit_title": vh.get("semantic_unit_title"),
            "semantic_unit_excerpt": unit_txt,
            "document_id": vh["document_id"],
            "document_name": _doc_name(vh["document_id"]),
            "page_number": vh.get("page_number"),
            "sheet_name": vh.get("sheet_name"),
            "section_reference": vh.get("section_reference") or "Vector chunk",
            "excerpt": vh["text"][:1000],
            "vector_score": vh["vector_score"],
            "lexical_score": 0.0,
            "graph_score": 0.0,
            "channels": ["vector"],
        }

    for ch in chunk_lexical_hits:
        key = f"rc|{ch['document_id']}|{ch['id']}"
        lex = min(1.0, float(ch.get("lexical_score") or 0.4))
        unit_txt = (ch.get("semantic_unit_text") or "")[:1400] if include_semantic_units else ""
        g_boost = 0.2 if ch["document_id"] in {e.get("source_document_id") for e in graph_edges.values()} else 0.0
        if key in consolidated:
            consolidated[key]["lexical_score"] = max(consolidated[key]["lexical_score"], round(lex, 4))
            consolidated[key]["graph_score"] = max(consolidated[key]["graph_score"], g_boost)
            if "hierarchical_lexical" not in consolidated[key]["channels"]:
                consolidated[key]["channels"].append("hierarchical_lexical")
            continue
        consolidated[key] = {
            "chunk_id": ch["id"],
            "semantic_unit_id": ch.get("semantic_unit_id"),
            "semantic_unit_title": ch.get("semantic_unit_title"),
            "semantic_unit_excerpt": unit_txt,
            "document_id": ch["document_id"],
            "document_name": _doc_name(ch["document_id"]),
            "page_number": ch.get("page_number"),
            "sheet_name": ch.get("sheet_name"),
            "section_reference": ch.get("section_reference") or "Hierarchical chunk",
            "excerpt": ch["text"][:1000],
            "vector_score": 0.0,
            "lexical_score": round(lex, 4),
            "graph_score": g_boost,
            "channels": ["hierarchical_lexical"],
        }

    for lh in lexical_hits:
        key = f"ev|{lh['id']}"
        lex = min(1.0, float(lh.get("lexical_score") or 0.35))
        if key in consolidated:
            continue
        consolidated[key] = {
            "evidence_id": lh["id"],
            "document_id": lh["document_id"],
            "document_name": _doc_name(lh["document_id"]),
            "page_number": lh.get("page_number"),
            "section_reference": lh.get("section_reference") or "Evidence chunk",
            "excerpt": lh["quoted_text"][:1000],
            "source_url": lh.get("source_url") or "",
            "vector_score": 0.0,
            "lexical_score": round(lex, 4),
            "graph_score": 0.15 if lh["document_id"] in {e.get("source_document_id") for e in graph_edges.values()} else 0.0,
            "channels": ["lexical"],
        }

    for ge in graph_evidence.values():
        key = f"ev|{ge['id']}"
        if key in consolidated:
            consolidated[key]["graph_score"] = max(consolidated[key]["graph_score"], 0.85)
            if "graph" not in consolidated[key]["channels"]:
                consolidated[key]["channels"].append("graph")
        else:
            consolidated[key] = {
                "evidence_id": ge["id"],
                "document_id": ge["document_id"],
                "document_name": _doc_name(ge["document_id"]),
                "page_number": ge.get("page_number"),
                "section_reference": ge.get("section_reference") or "Graph-linked evidence",
                "excerpt": ge["quoted_text"][:1000],
                "source_url": ge.get("source_url") or "",
                "vector_score": 0.0,
                "lexical_score": 0.2,
                "graph_score": 0.8,
                "channels": ["graph"],
            }

    # Rerank by strategy weighting
    results = []
    for item in consolidated.values():
        if effective_strategy == "VECTOR_ONLY":
            score = item["vector_score"]
        elif effective_strategy == "HYBRID":
            score = 0.55 * item["vector_score"] + 0.45 * item["lexical_score"]
        elif effective_strategy == "GRAPH_FIRST":
            score = 0.50 * item["graph_score"] + 0.30 * item["lexical_score"] + 0.20 * item["vector_score"]
        else:  # GRAPH_EXPANDED
            score = 0.40 * item["vector_score"] + 0.30 * item["lexical_score"] + 0.30 * item["graph_score"]
        item["score"] = round(score, 4)
        results.append(item)

    results.sort(key=lambda x: x["score"], reverse=True)
    top_results = results[:bounded_k]

    rels_out = []
    for rel in list(graph_edges.values())[:40]:
        rel_copy = dict(rel)
        rel_copy["is_validated"] = rel_copy.get("validation_status") == "VALIDATED"
        rels_out.append(rel_copy)

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
    return {
        "query": clean_q,
        "requested_strategy": req_strategy,
        "effective_strategy": effective_strategy,
        "latency_ms": elapsed_ms,
        "results": top_results,
        "graph_context": {
            "matched_entities": list(matched_entities.values())[:10],
            "nodes": list(graph_nodes.values())[:30],
            "relationships": rels_out,
        },
        "total_results": len(top_results),
    }
