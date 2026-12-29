"""Privacy-preserving aggregated usage reporting by group/department and period.

Never exposes individual user identifiers, emails, filenames, questions, or
per-employee activity scores — strictly group/period totals.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

_UNASSIGNED_GROUP_ID = "__unassigned__"
_UNASSIGNED_GROUP_NAME = "Sem grupo atribuído"


def _parse_iso(ts: Any) -> datetime | None:
    if not isinstance(ts, str) or not ts.strip():
        return None
    raw = ts.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(raw)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _empty_bucket(group_id: str, group_name: str, member_count: int) -> dict[str, Any]:
    return {
        "group_id": group_id,
        "group_name": group_name,
        "member_count": int(member_count),
        "documents_uploaded": 0,
        "rag_queries": 0,
        "validations": 0,
        "drafts_generated": 0,
        "corrections_applied": 0,
        "total_actions": 0,
    }


def _classify_action(action: str) -> str | None:
    low = (action or "").strip().lower()
    if low in ("document_uploaded",):
        return "documents_uploaded"
    if low in ("rag_question_asked", "graphrag_executed"):
        return "rag_queries"
    if low in ("document_analyzed", "adhoc_document_analyzed", "document_validated"):
        return "validations"
    if low in ("document_draft_generated",):
        return "drafts_generated"
    if low in ("document_corrections_applied",):
        return "corrections_applied"
    return None


def build_aggregated_usage_report(
    repo: Any,
    catalog: Any,
    tenant_id: str,
    *,
    days: int = 30,
) -> dict[str, Any]:
    """Return strictly aggregated usage metrics by group and time window."""
    if not isinstance(days, int) or isinstance(days, bool) or days < 1 or days > 365:
        raise ValueError("O período deve estar entre 1 e 365 dias.")

    now_dt = datetime.now(timezone.utc)
    since_dt = now_dt - timedelta(days=days)

    groups = catalog.list_groups(tenant_id=tenant_id) if hasattr(catalog, "list_groups") else []
    buckets: dict[str, dict[str, Any]] = {}
    user_to_groups: dict[str, list[str]] = {}
    for g in groups:
        gid = str(g["id"])
        members = list(g.get("member_user_ids") or [])
        buckets[gid] = _empty_bucket(gid, str(g["name"]), len(members))
        for uid in members:
            user_to_groups.setdefault(str(uid), []).append(gid)

    unassigned = _empty_bucket(_UNASSIGNED_GROUP_ID, _UNASSIGNED_GROUP_NAME, 0)
    totals = {
        "documents_uploaded": 0,
        "rag_queries": 0,
        "validations": 0,
        "drafts_generated": 0,
        "corrections_applied": 0,
        "total_actions": 0,
    }

    events, _ = repo.list_audit_events(tenant_id=tenant_id, limit=5000)
    for ev in events:
        if not isinstance(ev, dict):
            continue
        ev_ts = _parse_iso(ev.get("timestamp") or ev.get("created_at"))
        if ev_ts is not None and ev_ts < since_dt:
            continue
        metric_key = _classify_action(str(ev.get("action") or ""))
        if not metric_key:
            continue
        actor = str(ev.get("actor_id") or "")
        target_gids = user_to_groups.get(actor) or []
        totals[metric_key] += 1
        totals["total_actions"] += 1
        if target_gids:
            for gid in target_gids:
                buckets[gid][metric_key] += 1
                buckets[gid]["total_actions"] += 1
        else:
            unassigned[metric_key] += 1
            unassigned["total_actions"] += 1

    group_rows = sorted(buckets.values(), key=lambda r: r["group_name"].lower())
    if unassigned["total_actions"] > 0 or not group_rows:
        group_rows.append(unassigned)

    return {
        "period_days": days,
        "period_start": since_dt.isoformat(),
        "period_end": now_dt.isoformat(),
        "privacy_guarantee": (
            "Relatório estritamente agregado por grupo e período. Não inclui perguntas individuais, "
            "nomes de ficheiros, conteúdo documental, identificadores de utilizador nem pontuação de colaboradores."
        ),
        "totals": totals,
        "groups": group_rows,
    }
