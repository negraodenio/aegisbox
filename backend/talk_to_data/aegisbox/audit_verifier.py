"""Independent SHA-256 hash-chain verifier for AegisBox per-tenant audit logs.

Note on immutability limits:
  Verification of a PostgreSQL/SQLite hash chain proves internal tamper-evidence
  (modification, deletion of intermediate entries, reordering, or cross-tenant mixing).
  Without an external WORM anchor or off-host witness, silent truncation of the tail
  or rewriting an entire chain from genesis by a database superuser cannot be prevented
  solely by local hash chaining.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from .db import SecurityRepository, build_postgres_dsn
from ..tenancy import validate_tenant_id


def _created_iso(val: Any) -> str:
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val or "")


def _metadata_json_str(row: dict[str, Any]) -> str:
    if "metadata_json" in row and isinstance(row["metadata_json"], str):
        return row["metadata_json"]
    if "metadata" in row:
        return json.dumps(row["metadata"] or {}, ensure_ascii=False)
    return "{}"


def compute_v2_event_hash(row: dict[str, Any], prev_hash: str, chain_seq: int) -> str:
    tid = str(row.get("tenant_id") or "")
    source = str(row.get("source") or "")
    category = str(row.get("category") or "")
    action = str(row.get("action") or "")
    resource = str(row.get("resource") or "")
    actor_id = str(row.get("actor_id") or "")
    result = str(row.get("result") or "")
    correlation_id = str(row.get("correlation_id") or "")
    meta_str = _metadata_json_str(row)
    created_at = _created_iso(row.get("created_at"))
    payload = "|".join(
        [
            prev_hash,
            str(chain_seq),
            tid,
            source,
            category,
            action,
            resource,
            actor_id,
            result,
            correlation_id,
            meta_str,
            created_at,
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_v1_legacy_event_hash(row: dict[str, Any], prev_hash: str) -> str:
    tid = str(row.get("tenant_id") or "")
    source = str(row.get("source") or "")
    category = str(row.get("category") or "")
    action = str(row.get("action") or "")
    resource = str(row.get("resource") or "")
    actor_id = str(row.get("actor_id") or "")
    result = str(row.get("result") or "")
    correlation_id = str(row.get("correlation_id") or "")
    meta_str = _metadata_json_str(row)
    created_at = _created_iso(row.get("created_at"))
    payload = "|".join(
        [
            prev_hash,
            tid,
            source,
            category,
            action,
            resource,
            actor_id,
            result,
            correlation_id,
            meta_str,
            created_at,
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def verify_audit_chain_rows(
    rows: list[dict[str, Any]],
    *,
    expected_tenant_id: str | None = None,
    allow_legacy_v1: bool = False,
) -> dict[str, Any]:
    """Verify monotonic sequence, prev_hash continuity, tenant isolation, and SHA-256 digests."""
    clean_expected = validate_tenant_id(expected_tenant_id) if expected_tenant_id is not None else None
    anomalies: list[dict[str, Any]] = []
    expected_prev = "GENESIS"
    expected_seq = 1
    legacy_count = 0

    for idx, row in enumerate(rows):
        event_id = str(row.get("event_id") or f"row-{idx}")
        row_tid = row.get("tenant_id")
        if clean_expected is not None and row_tid != clean_expected:
            anomalies.append(
                {
                    "index": idx,
                    "event_id": event_id,
                    "reason": "cross_tenant_contamination",
                    "expected_tenant_id": clean_expected,
                    "actual_tenant_id": row_tid,
                }
            )

        raw_seq = row.get("chain_seq")
        if raw_seq is None:
            anomalies.append(
                {
                    "index": idx,
                    "event_id": event_id,
                    "reason": "missing_chain_seq",
                }
            )
            seq_val = expected_seq
        else:
            seq_val = int(raw_seq)
            if seq_val != expected_seq:
                anomalies.append(
                    {
                        "index": idx,
                        "event_id": event_id,
                        "reason": "non_monotonic_or_gap_chain_seq",
                        "expected_seq": expected_seq,
                        "actual_seq": seq_val,
                    }
                )

        actual_prev = row.get("prev_hash")
        if actual_prev != expected_prev:
            anomalies.append(
                {
                    "index": idx,
                    "event_id": event_id,
                    "reason": "prev_hash_mismatch",
                    "expected_prev_hash": expected_prev,
                    "actual_prev_hash": actual_prev,
                }
            )

        stored_hash = row.get("event_hash")
        v2_hash = compute_v2_event_hash(row, expected_prev, seq_val)
        if stored_hash != v2_hash:
            if allow_legacy_v1 and stored_hash == compute_v1_legacy_event_hash(row, expected_prev):
                legacy_count += 1
            else:
                anomalies.append(
                    {
                        "index": idx,
                        "event_id": event_id,
                        "reason": "event_hash_mismatch",
                        "expected_event_hash": v2_hash,
                        "actual_event_hash": stored_hash,
                    }
                )

        expected_prev = str(stored_hash or v2_hash)
        expected_seq += 1

    return {
        "valid": len(anomalies) == 0,
        "tenant_id": clean_expected,
        "events_checked": len(rows),
        "legacy_v1_events": legacy_count,
        "head_hash": expected_prev if rows else "GENESIS",
        "head_seq": (expected_seq - 1) if rows else 0,
        "anomalies": anomalies,
    }


def verify_repository_audit_chain(
    repo: SecurityRepository,
    tenant_id: str,
    *,
    allow_legacy_v1: bool = True,
) -> dict[str, Any]:
    """Fetch raw audit rows for `tenant_id` in chain order and verify integrity."""
    tid = validate_tenant_id(tenant_id)
    p = repo._p()
    with repo._cursor(tid) as cur:
        cur.execute(
            f"SELECT event_id, tenant_id, source, category, action, resource, actor_id, result, "
            f"correlation_id, metadata_json, prev_hash, event_hash, chain_seq, created_at "
            f"FROM {repo._tbl('audit_events')} WHERE tenant_id = {p} "
            f"ORDER BY COALESCE(chain_seq, 0) ASC, created_at ASC, event_id ASC",
            (tid,),
        )
        rows = repo._fetchall(cur)
    return verify_audit_chain_rows(rows, expected_tenant_id=tid, allow_legacy_v1=allow_legacy_v1)


def main() -> int:
    parser = argparse.ArgumentParser(description="Independent AegisBox SHA-256 audit hash-chain verifier")
    parser.add_argument("--tenant", required=True, help="Tenant identifier to verify")
    parser.add_argument("--dsn", default="", help="Optional PostgreSQL DSN (defaults to configured runtime DSN)")
    parser.add_argument("--sqlite", default="", help="Optional SQLite path when PostgreSQL is not used")
    parser.add_argument("--strict-v2", action="store_true", help="Disallow legacy pre-006 v1 events")
    args = parser.parse_args()

    dsn = args.dsn.strip() or (None if args.sqlite.strip() else build_postgres_dsn())
    sqlite_path = Path(args.sqlite.strip()) if args.sqlite.strip() else None
    repo = SecurityRepository(
        dsn=dsn,
        sqlite_path=sqlite_path,
        default_tenant_id=args.tenant,
        read_only=bool(dsn),
    )
    try:
        report = verify_repository_audit_chain(
            repo,
            args.tenant,
            allow_legacy_v1=not args.strict_v2,
        )
    finally:
        repo.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
