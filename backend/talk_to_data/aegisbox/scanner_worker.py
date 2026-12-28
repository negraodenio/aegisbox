"""Standalone AegisBox background scanner worker (`python -m talk_to_data.aegisbox.scanner_worker`).

Executes outside the web API process with concurrency=1, enforcing tenant job context,
target authorization, isolated per-tenant artifact storage, and transactional cleanup.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import time

from ..tenancy import TenantIsolationError, TenantJobContext, validate_tenant_id
from .correlation import run_correlation
from .db import SecurityRepository, build_postgres_dsn
from .scanners import (
    SCANNER_CATALOG_META,
    detect_scanner_status,
    execute_scanner_job,
    load_target_registry,
)


def _configured_default_tenant(*, tenancy_mode: str = "single-tenant") -> str | None:
    org_id = os.environ.get("TTD_ORG_ID", "").strip()
    if org_id:
        return validate_tenant_id(f"ttd-{org_id}")
    explicit = os.environ.get("AEGISBOX_DEFAULT_TENANT_ID", "").strip()
    if explicit:
        return validate_tenant_id(explicit)
    if tenancy_mode == "multi-tenant":
        return None
    return "default"


def refresh_scanner_inventory(repo: SecurityRepository) -> list[dict]:
    if os.environ.get("AEGISBOX_READ_ONLY_MODE", "false").strip().lower() == "true":
        return []
    records = []
    for scanner_id in SCANNER_CATALOG_META:
        info = detect_scanner_status(scanner_id)
        repo.upsert_scanner(info)
        records.append(info)
    return records


def process_one_job(
    repo: SecurityRepository,
    artifacts_dir: Path,
    targets: dict,
    *,
    tenant_id: str | None = None,
) -> bool:
    if os.environ.get("AEGISBOX_READ_ONLY_MODE", "false").strip().lower() == "true":
        return False
    eff_tenant = validate_tenant_id(tenant_id or repo.default_tenant_id)
    job = repo.claim_next_scan_job(tenant_id=eff_tenant)
    if not job:
        return False
    scanner_id = job["scanner_id"]
    target_id = job["target_id"]
    started = time.perf_counter()
    info = detect_scanner_status(scanner_id)
    try:
        job_tid = validate_tenant_id(job.get("tenant_id"))
        job_ctx = TenantJobContext(
            tenant_id=job_tid,
            job_id=str(job["job_id"]),
            created_by=str(job.get("requested_by") or "system"),
            status=str(job.get("status") or "running"),
            provenance="aegisbox_security.scan_jobs",
            created_at=str(job.get("created_at") or ""),
            started_at=job.get("started_at"),
        )
        job_ctx.assert_ownership(eff_tenant, resource_label="scan_job")
        target = targets.get(target_id)
        if not target:
            raise RuntimeError(f"Alvo '{target_id}' não registado na lista de alvos fidedignos.")
        summary = execute_scanner_job(repo, job, artifacts_dir, target, tenant_id=job_ctx.tenant_id)
        fresh_job = repo.get_scan_job(job["job_id"], tenant_id=job_ctx.tenant_id)
        if not fresh_job:
            raise TenantIsolationError("Violação de isolamento: job de scan indisponível ou alterado durante a execução.")
        job_ctx.assert_ownership(fresh_job.get("tenant_id"), resource_label="scan_job_post_exec")
        elapsed_ms = max(1, round((time.perf_counter() - started) * 1000))
        repo.complete_scan_job(
            job["job_id"],
            status="completed",
            scanner_version=info.get("version"),
            duration_ms=elapsed_ms,
            findings_count=int(summary.get("findings_total", 0)),
            summary=summary,
            tenant_id=job_ctx.tenant_id,
        )
        run_correlation(repo, tenant_id=job_ctx.tenant_id)
        repo.append_audit(
            source="scanner_worker",
            category="security_scan",
            action=f"scan_completed:{scanner_id}",
            resource=target_id,
            actor_id=job.get("requested_by") or "scanner_worker",
            result="success",
            correlation_id=job["correlation_id"],
            metadata={"job_id": job["job_id"], "findings_count": int(summary.get("findings_total", 0)), "duration_ms": elapsed_ms},
            tenant_id=job_ctx.tenant_id,
        )
    except Exception as exc:
        elapsed_ms = max(1, round((time.perf_counter() - started) * 1000))
        err_msg = str(exc)[:400]
        audit_tid = eff_tenant
        try:
            audit_tid = validate_tenant_id(job.get("tenant_id") or eff_tenant)
        except TenantIsolationError:
            pass
        repo.complete_scan_job(
            job["job_id"],
            status="failed",
            scanner_version=info.get("version"),
            duration_ms=elapsed_ms,
            findings_count=0,
            summary={"scanner_id": scanner_id, "target_id": target_id},
            error=err_msg,
            tenant_id=audit_tid,
        )
        repo.append_audit(
            source="scanner_worker",
            category="tenant_isolation" if isinstance(exc, TenantIsolationError) else "security_scan",
            action="tenant_access_denied" if isinstance(exc, TenantIsolationError) else f"scan_failed:{scanner_id}",
            resource=target_id,
            actor_id=job.get("requested_by") or "scanner_worker",
            result="denied" if isinstance(exc, TenantIsolationError) else "failed",
            correlation_id=job["correlation_id"],
            metadata={"job_id": job["job_id"], "error": err_msg[:200]},
            tenant_id=audit_tid,
        )
    return True


def main():
    parser = argparse.ArgumentParser(description="AegisBox Security Scanner Worker")
    parser.add_argument("--once", action="store_true", help="Refresh inventory, process pending jobs once, and exit.")
    args = parser.parse_args()

    if os.environ.get("AEGISBOX_READ_ONLY_MODE", "false").strip().lower() == "true":
        print("scanner_worker idle: AEGISBOX_READ_ONLY_MODE is enabled.", flush=True)
        while True:
            time.sleep(3600)

    dsn = build_postgres_dsn()
    data_dir = Path(os.environ.get("DATA_DIR", "/data"))
    artifacts_dir = Path(os.environ.get("AEGISBOX_ARTIFACTS_DIR", str(data_dir / "security_artifacts")))
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    tenancy_mode = os.environ.get("AEGISBOX_TENANCY_MODE", "single-tenant").strip().lower()
    if tenancy_mode not in {"single-tenant", "multi-tenant"}:
        raise RuntimeError("AEGISBOX_TENANCY_MODE inválido.")
    default_tid = _configured_default_tenant(tenancy_mode=tenancy_mode)
    if tenancy_mode == "multi-tenant":
        tenant_ids = tuple(dict.fromkeys(validate_tenant_id(x.strip()) for x in os.environ.get("AEGISBOX_TENANT_IDS", "").split(",") if x.strip()))
        if not tenant_ids:
            raise RuntimeError("Scanner multi-tenant exige AEGISBOX_TENANT_IDS explícitos.")
    else:
        if default_tid is None:
            raise RuntimeError("Tenant por omissão inválido para scanner single-tenant.")
        tenant_ids = (default_tid,)
    repo = SecurityRepository(
        dsn=dsn,
        sqlite_path=None if dsn else (data_dir / "aegisbox_security.sqlite3"),
        default_tenant_id=default_tid,
        role_kind="scanner" if dsn else None,
    )

    targets = load_target_registry()
    for tenant_id in tenant_ids:
        for target in targets.values():
            if target.allows_tenant(tenant_id):
                repo.upsert_asset(target.target_id, target.name, target.asset_type, str(target.path), criticality=target.criticality, exposure=target.exposure, tenant_id=tenant_id)

    refresh_scanner_inventory(repo)
    last_refresh = time.monotonic()

    if args.once:
        while True:
            worked = False
            for tenant_id in tenant_ids:
                worked = process_one_job(repo, artifacts_dir, targets, tenant_id=tenant_id) or worked
            if not worked:
                break
        repo.close()
        return

    poll_seconds = float(os.environ.get("AEGISBOX_WORKER_POLL_SECONDS", "2.0"))
    while True:
        worked = False
        for tenant_id in tenant_ids:
            worked = process_one_job(repo, artifacts_dir, targets, tenant_id=tenant_id) or worked
        if time.monotonic() - last_refresh >= 60.0:
            refresh_scanner_inventory(repo)
            last_refresh = time.monotonic()
        if not worked:
            time.sleep(poll_seconds)


if __name__ == "__main__":
    main()
