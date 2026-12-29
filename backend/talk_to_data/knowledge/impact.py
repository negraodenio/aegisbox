"""Knowledge Impact Analysis engine.

Separates `confirmed_impact` (VALIDATED entities/relationships) from `inferred_impact` (EXTRACTED/INFERRED).
Never fabricates relationships or downstream effects.
"""
from __future__ import annotations

from typing import Any

from .repository import KnowledgeRepository, _require_tenant
from .retrieval import traverse_graph, validate_depth


def analyze_impact(
    repo: KnowledgeRepository,
    tenant_id: str,
    *,
    entity_id: str | None = None,
    query: str | None = None,
    depth: int = 3,
    limit: int = 100,
    allowed_document_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Identify affected documents, policies, controls, systems, contracts, and procedures."""
    tid = _require_tenant(tenant_id)
    bounded_depth = validate_depth(depth)

    seed = None
    if entity_id:
        if allowed_document_ids is None:
            seed = repo.get_entity(tid, entity_id)
        else:
            ent_docs = repo.list_entity_document_ids(tid, [entity_id])
            if ent_docs.get(entity_id, set()) & allowed_document_ids:
                seed = repo.get_entity(tid, entity_id)
    if not seed and query:
        matches, _ = repo.list_entities(tid, query=query.strip(), limit=25 if allowed_document_ids is not None else 5)
        if allowed_document_ids is not None and matches:
            ent_docs = repo.list_entity_document_ids(tid, [m["id"] for m in matches])
            matches = [m for m in matches if ent_docs.get(m["id"], set()) & allowed_document_ids]
        seed = matches[0] if matches else None

    if not seed:
        return {
            "found": False,
            "seed_entity": None,
            "confirmed_impact": [],
            "inferred_impact": [],
            "affected_by_type": {},
            "supporting_evidence": [],
            "disclaimer": "Nenhuma entidade correspondente encontrada no grafo para análise de impacto.",
        }

    sub = traverse_graph(
        repo,
        tid,
        seed["id"],
        depth=bounded_depth,
        limit=min(limit, 200),
        allowed_document_ids=allowed_document_ids,
    )
    edges_by_node: dict[str, list[dict[str, Any]]] = {}
    doc_ids: set[str] = set()
    for e in sub["edges"]:
        edges_by_node.setdefault(e["source_entity_id"], []).append(e)
        edges_by_node.setdefault(e["target_entity_id"], []).append(e)
        if e.get("source_document_id"):
            doc_ids.add(e["source_document_id"])

    confirmed: list[dict[str, Any]] = []
    inferred: list[dict[str, Any]] = []
    by_type: dict[str, int] = {}

    for node in sub["nodes"]:
        if node["id"] == seed["id"]:
            continue
        etype = node["entity_type"]
        by_type[etype] = by_type.get(etype, 0) + 1
        rel_links = edges_by_node.get(node["id"], [])
        all_validated = node.get("validation_status") == "VALIDATED" and all(
            e.get("validation_status") == "VALIDATED" for e in rel_links
        )
        entry = {
            "entity_id": node["id"],
            "entity_type": etype,
            "canonical_name": node["canonical_name"],
            "domain": node.get("domain"),
            "hop": node.get("hop", 1),
            "validation_status": node.get("validation_status"),
            "impact_confidence": "CONFIRMED" if all_validated else "POTENTIAL_INFERRED",
            "via_relationships": [
                {
                    "relationship_id": e["id"],
                    "relationship_type": e["relationship_type"],
                    "description": e.get("description"),
                    "source_document_id": e.get("source_document_id"),
                }
                for e in rel_links[:5]
            ],
        }
        if all_validated:
            confirmed.append(entry)
        else:
            inferred.append(entry)

    evidence = repo.get_entity_evidence(tid, seed["id"], limit=20)
    if allowed_document_ids is not None:
        evidence = [ev for ev in evidence if str(ev.get("document_id") or "") in allowed_document_ids]
    return {
        "found": True,
        "seed_entity": seed,
        "max_depth_applied": bounded_depth,
        "confirmed_impact": confirmed,
        "inferred_impact": inferred,
        "total_affected": len(confirmed) + len(inferred),
        "affected_by_type": by_type,
        "affected_document_ids": sorted(doc_ids),
        "supporting_evidence": evidence,
        "disclaimer": (
            "Distinção obrigatória: apenas ligações `VALIDATED` surgem em `confirmed_impact`; "
            "itens `EXTRACTED`/`INFERRED` requerem confirmação humana antes de alterações operacionais."
        ),
    }
