"""Bounded Graph Retrieval Engine (PostgreSQL recursive CTEs + cycle protection + SQLite parity)."""
from __future__ import annotations

from collections import deque
from typing import Any

from .domains import VALIDATION_STATUSES, validate_entity_type, validate_relationship_type
from .repository import KnowledgeRepository, _require_tenant

DEFAULT_DEPTH = 2
MAX_DEPTH = 4
MAX_LIMIT = 200


def validate_depth(depth: int | None) -> int:
    if depth is None:
        return DEFAULT_DEPTH
    d = int(depth)
    if not 1 <= d <= MAX_DEPTH:
        raise ValueError(f"Profundidade de travessia inválida ({d}). Intervalo permitido: 1..{MAX_DEPTH}.")
    return d


def validate_limit(limit: int | None, default: int = 50) -> int:
    if limit is None:
        return default
    lim = int(limit)
    if not 1 <= lim <= MAX_LIMIT:
        raise ValueError(f"Limite inválido ({lim}). Intervalo permitido: 1..{MAX_LIMIT}.")
    return lim


def traverse_graph(
    repo: KnowledgeRepository,
    tenant_id: str,
    start_entity_id: str,
    *,
    depth: int = DEFAULT_DEPTH,
    relationship_types: list[str] | None = None,
    domain: str | None = None,
    validation_status: str | None = None,
    valid_at: str | None = None,
    limit: int = 50,
    allowed_document_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Traverse outgoing & incoming graph neighbors up to MAX_DEPTH=4 with cycle prevention and optional doc ACL."""
    tid = _require_tenant(tenant_id)
    bounded_depth = validate_depth(depth)
    bounded_limit = validate_limit(limit, 50)
    clean_rtypes = [validate_relationship_type(rt) for rt in (relationship_types or [])]
    if validation_status and validation_status.upper() not in VALIDATION_STATUSES:
        raise ValueError("validation_status inválido.")

    if allowed_document_ids is not None:
        if not allowed_document_ids:
            return {
                "seed_entity": None,
                "nodes": [],
                "edges": [],
                "max_depth_applied": bounded_depth,
                "truncated": False,
            }
        ent_docs = repo.list_entity_document_ids(tid, [start_entity_id])
        if not (ent_docs.get(start_entity_id, set()) & allowed_document_ids):
            return {
                "seed_entity": None,
                "nodes": [],
                "edges": [],
                "max_depth_applied": bounded_depth,
                "truncated": False,
            }

    seed = repo.get_entity(tid, start_entity_id)
    if not seed:
        return {
            "seed_entity": None,
            "nodes": [],
            "edges": [],
            "max_depth_applied": bounded_depth,
            "truncated": False,
        }

    if repo.backend == "postgresql":
        return _traverse_postgres_cte(
            repo, tid, seed, bounded_depth, clean_rtypes, domain, validation_status, valid_at, bounded_limit, allowed_document_ids
        )
    return _traverse_bfs_sqlite(
        repo, tid, seed, bounded_depth, clean_rtypes, domain, validation_status, valid_at, bounded_limit, allowed_document_ids
    )


def _traverse_postgres_cte(
    repo: KnowledgeRepository,
    tid: str,
    seed: dict[str, Any],
    bounded_depth: int,
    rel_types: list[str],
    domain: str | None,
    validation_status: str | None,
    valid_at: str | None,
    bounded_limit: int,
    allowed_document_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Use native PostgreSQL WITH RECURSIVE CTE with array-based cycle guard & statement timeout."""
    nodes: dict[str, dict[str, Any]] = {seed["id"]: {**seed, "hop": 0}}
    edges: dict[str, dict[str, Any]] = {}
    allowed_list = sorted(allowed_document_ids) if allowed_document_ids is not None else None
    with repo._cursor(tid, statement_timeout_ms=5000) as cur:
        rel_filter = ""
        if rel_types:
            rel_filter += " AND r.relationship_type = ANY(%s)"
        if valid_at:
            rel_filter += " AND (r.valid_from IS NULL OR r.valid_from <= %s) AND (r.valid_until IS NULL OR r.valid_until >= %s)"
        if allowed_list is not None:
            rel_filter += " AND r.source_document_id = ANY(%s)"

        cur.execute(
            f"""
            WITH RECURSIVE graph_walk AS (
                SELECT
                    r.id AS rel_id,
                    r.source_entity_id,
                    r.target_entity_id,
                    r.relationship_type,
                    r.description AS rel_desc,
                    r.confidence AS rel_conf,
                    r.validation_status AS rel_val,
                    r.source_document_id,
                    r.valid_from,
                    r.valid_until,
                    CASE WHEN r.source_entity_id = %s THEN r.target_entity_id ELSE r.source_entity_id END AS next_entity_id,
                    1 AS hop,
                    ARRAY[r.source_entity_id, r.target_entity_id] AS visited_nodes
                FROM aegisbox_knowledge.knowledge_relationships r
                WHERE r.tenant_id = %s
                  AND (r.source_entity_id = %s OR r.target_entity_id = %s)
                  {rel_filter}
                UNION ALL
                SELECT
                    r.id AS rel_id,
                    r.source_entity_id,
                    r.target_entity_id,
                    r.relationship_type,
                    r.description AS rel_desc,
                    r.confidence AS rel_conf,
                    r.validation_status AS rel_val,
                    r.source_document_id,
                    r.valid_from,
                    r.valid_until,
                    CASE WHEN r.source_entity_id = gw.next_entity_id THEN r.target_entity_id ELSE r.source_entity_id END AS next_entity_id,
                    gw.hop + 1 AS hop,
                    gw.visited_nodes || (CASE WHEN r.source_entity_id = gw.next_entity_id THEN r.target_entity_id ELSE r.source_entity_id END)
                FROM aegisbox_knowledge.knowledge_relationships r
                JOIN graph_walk gw ON (r.source_entity_id = gw.next_entity_id OR r.target_entity_id = gw.next_entity_id)
                WHERE gw.hop < %s
                  AND r.tenant_id = %s
                  AND NOT ((CASE WHEN r.source_entity_id = gw.next_entity_id THEN r.target_entity_id ELSE r.source_entity_id END) = ANY(gw.visited_nodes))
                  {rel_filter}
            )
            SELECT DISTINCT ON (rel_id)
                rel_id, source_entity_id, target_entity_id, relationship_type, rel_desc,
                rel_conf, rel_val, source_document_id, valid_from, valid_until, next_entity_id, hop
            FROM graph_walk
            ORDER BY rel_id, hop ASC
            LIMIT %s
            """,
            _build_cte_params(seed["id"], tid, bounded_depth, rel_types, valid_at, bounded_limit, allowed_list),
        )
        rows = [dict(r) for r in cur.fetchall()]
        neighbor_ids = set()
        for r in rows:
            eid = r["rel_id"]
            edges[eid] = {
                "id": eid,
                "source_entity_id": r["source_entity_id"],
                "target_entity_id": r["target_entity_id"],
                "relationship_type": r["relationship_type"],
                "description": r["rel_desc"],
                "confidence": r["rel_conf"],
                "validation_status": r["rel_val"],
                "source_document_id": r["source_document_id"],
                "valid_from": r["valid_from"],
                "valid_until": r["valid_until"],
                "hop": r["hop"],
            }
            neighbor_ids.add(r["source_entity_id"])
            neighbor_ids.add(r["target_entity_id"])
        neighbor_ids.discard(seed["id"])
        if neighbor_ids:
            cur.execute(
                "SELECT * FROM aegisbox_knowledge.knowledge_entities WHERE tenant_id = %s AND id = ANY(%s)",
                (tid, list(neighbor_ids)),
            )
            for ent_row in cur.fetchall():
                ent = repo._serialize_row(ent_row)
                if not ent:
                    continue
                if domain and ent.get("domain") != domain.lower():
                    continue
                if validation_status and ent.get("validation_status") != validation_status.upper():
                    continue
                nodes[ent["id"]] = {**ent, "hop": min((e["hop"] for e in edges.values() if e["source_entity_id"] == ent["id"] or e["target_entity_id"] == ent["id"]), default=1)}

    filtered_edges = [e for e in edges.values() if e["source_entity_id"] in nodes and e["target_entity_id"] in nodes]
    return {
        "seed_entity": seed,
        "nodes": list(nodes.values()),
        "edges": filtered_edges,
        "max_depth_applied": bounded_depth,
        "truncated": len(rows) >= bounded_limit,
    }


def _build_cte_params(
    seed_id: str,
    tid: str,
    bounded_depth: int,
    rel_types: list[str],
    valid_at: str | None,
    bounded_limit: int,
    allowed_doc_ids: list[str] | None = None,
) -> tuple[Any, ...]:
    base: list[Any] = [seed_id, tid, seed_id, seed_id]
    if rel_types:
        base.append(rel_types)
    if valid_at:
        base.extend([valid_at, valid_at])
    if allowed_doc_ids is not None:
        base.append(allowed_doc_ids)
    rec: list[Any] = [bounded_depth, tid]
    if rel_types:
        rec.append(rel_types)
    if valid_at:
        rec.extend([valid_at, valid_at])
    if allowed_doc_ids is not None:
        rec.append(allowed_doc_ids)
    rec.append(bounded_limit)
    return tuple(base + rec)


def _traverse_bfs_sqlite(
    repo: KnowledgeRepository,
    tid: str,
    seed: dict[str, Any],
    bounded_depth: int,
    rel_types: list[str],
    domain: str | None,
    validation_status: str | None,
    valid_at: str | None,
    bounded_limit: int,
    allowed_document_ids: set[str] | None = None,
) -> dict[str, Any]:
    nodes: dict[str, dict[str, Any]] = {seed["id"]: {**seed, "hop": 0}}
    edges: dict[str, dict[str, Any]] = {}
    queue: deque[tuple[str, int]] = deque([(seed["id"], 0)])
    visited = {seed["id"]}
    truncated = False

    while queue:
        curr_id, hop = queue.popleft()
        if hop >= bounded_depth:
            continue
        rels = repo.get_entity_relationships(tid, curr_id, valid_at=valid_at, limit=bounded_limit)
        for r in rels:
            if allowed_document_ids is not None:
                sdoc = r.get("source_document_id")
                if not sdoc or str(sdoc) not in allowed_document_ids:
                    continue
            if rel_types and r["relationship_type"] not in rel_types:
                continue
            if len(edges) >= bounded_limit:
                truncated = True
                break
            other_id = r["target_entity_id"] if r["source_entity_id"] == curr_id else r["source_entity_id"]
            other = repo.get_entity(tid, other_id)
            if not other:
                continue
            if domain and other.get("domain") != domain.lower():
                continue
            if validation_status and other.get("validation_status") != validation_status.upper():
                continue
            edges[r["id"]] = {**r, "hop": hop + 1}
            if other_id not in nodes:
                nodes[other_id] = {**other, "hop": hop + 1}
            if other_id not in visited:
                visited.add(other_id)
                queue.append((other_id, hop + 1))
        if truncated:
            break

    return {
        "seed_entity": seed,
        "nodes": list(nodes.values()),
        "edges": list(edges.values()),
        "max_depth_applied": bounded_depth,
        "truncated": truncated,
    }


def find_shortest_path(
    repo: KnowledgeRepository,
    tenant_id: str,
    source_entity_id: str,
    target_entity_id: str,
    *,
    max_depth: int = MAX_DEPTH,
    allowed_document_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Find a bounded path (<= MAX_DEPTH hops) between two entities within the tenant graph and optional doc ACL."""
    tid = _require_tenant(tenant_id)
    bounded = validate_depth(max_depth)
    if allowed_document_ids is not None:
        if not allowed_document_ids:
            return {"found": False, "hops": None, "path_nodes": [], "path_edges": []}
        ent_docs = repo.list_entity_document_ids(tid, [source_entity_id, target_entity_id])
        if not (ent_docs.get(source_entity_id, set()) & allowed_document_ids) or not (
            ent_docs.get(target_entity_id, set()) & allowed_document_ids
        ):
            return {"found": False, "hops": None, "path_nodes": [], "path_edges": []}
    src = repo.get_entity(tid, source_entity_id)
    tgt = repo.get_entity(tid, target_entity_id)
    if not src or not tgt:
        return {"found": False, "hops": None, "path_nodes": [], "path_edges": []}
    if src["id"] == tgt["id"]:
        return {"found": True, "hops": 0, "path_nodes": [src], "path_edges": []}

    queue: deque[tuple[str, list[str], list[dict[str, Any]]]] = deque([(src["id"], [src["id"]], [])])
    visited = {src["id"]}
    while queue:
        curr, path_ids, path_edges = queue.popleft()
        if len(path_ids) - 1 >= bounded:
            continue
        for r in repo.get_entity_relationships(tid, curr, limit=100):
            if allowed_document_ids is not None:
                sdoc = r.get("source_document_id")
                if not sdoc or str(sdoc) not in allowed_document_ids:
                    continue
            nxt = r["target_entity_id"] if r["source_entity_id"] == curr else r["source_entity_id"]
            if nxt == tgt["id"]:
                full_ids = path_ids + [nxt]
                nodes = [repo.get_entity(tid, eid) for eid in full_ids]
                return {
                    "found": True,
                    "hops": len(full_ids) - 1,
                    "path_nodes": [n for n in nodes if n],
                    "path_edges": path_edges + [r],
                }
            if nxt not in visited:
                visited.add(nxt)
                queue.append((nxt, path_ids + [nxt], path_edges + [r]))
    return {"found": False, "hops": None, "path_nodes": [], "path_edges": []}


def structured_graph_query(
    repo: KnowledgeRepository,
    tenant_id: str,
    payload: dict[str, Any],
    *,
    allowed_document_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Execute a strictly structured, validated graph query (never arbitrary SQL)."""
    tid = _require_tenant(tenant_id)
    query_text = str(payload.get("query") or "").strip()[:200]
    entity_type = validate_entity_type(payload["entity_type"]) if payload.get("entity_type") else None
    domain = str(payload.get("domain") or "").strip().lower() or None
    validation_status = str(payload.get("validation_status") or "").strip().upper() or None
    if validation_status and validation_status not in VALIDATION_STATUSES:
        raise ValueError("validation_status inválido.")
    depth = validate_depth(payload.get("depth"))
    limit = validate_limit(payload.get("limit"), 25)
    rel_types = [validate_relationship_type(rt) for rt in (payload.get("relationship_types") or [])]

    seeds, total = repo.list_entities(
        tid,
        entity_type=entity_type,
        domain=domain,
        validation_status=validation_status,
        query=query_text or None,
        limit=min(limit, 50) if allowed_document_ids is not None else min(limit, 10),
        offset=0,
    )
    if allowed_document_ids is not None:
        ent_docs = repo.list_entity_document_ids(tid, [s["id"] for s in seeds])
        seeds = [s for s in seeds if ent_docs.get(s["id"], set()) & allowed_document_ids][:min(limit, 10)]
        total = len(seeds)
    if not seeds:
        return {"matched_entities": [], "total_matched": total, "nodes": [], "edges": [], "depth": depth}

    sub = traverse_graph(
        repo,
        tid,
        seeds[0]["id"],
        depth=depth,
        relationship_types=rel_types or None,
        domain=domain,
        validation_status=validation_status,
        limit=limit,
        allowed_document_ids=allowed_document_ids,
    )
    return {
        "matched_entities": seeds,
        "total_matched": total,
        "nodes": sub["nodes"],
        "edges": sub["edges"],
        "depth": sub["max_depth_applied"],
        "truncated": sub["truncated"],
    }
