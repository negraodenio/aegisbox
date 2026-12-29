"""Phase 9.7 tests — Monthly update calendar, 3-retry limit, defer/pin/auto-off controls, Day-1 auto report."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from catalog_support import provision_test_catalog
from test_backend import MUTATION
from talk_to_data.aegisbox.alerts_and_reports import (
    AlertsConfigManager,
    ensure_scheduled_monthly_report,
)
from talk_to_data.aegisbox.update_manifest import (
    SCHEMA_VERSION,
    TrustedKeyRing,
    compute_file_sha256,
    generate_ed25519_keypair,
    sign_manifest,
)
from talk_to_data.aegisbox.update_manager import (
    UpdateManager,
    compute_monthly_window_date,
    run_healthchecks,
)
from talk_to_data.app import create_app
from talk_to_data.config import Settings

ADMIN_ID = "6750000000000000000000b1"
USER_ID = "6750000000000000000000b2"


def _h(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}", **MUTATION}


def _make_bundle(
    bundle_dir: Path,
    priv_b64: str,
    key_id: str,
    *,
    package_id: str = "content-2.3.0",
    package_type: str = "content",
    version: str = "2.3.0",
    channel: str = "stable",
    security_critical: bool = False,
) -> Path:
    bundle_dir.mkdir(parents=True, exist_ok=True)
    art = bundle_dir / "clauses.json"
    art.write_text(json.dumps({"version": version}), encoding="utf-8")
    sha, sz = compute_file_sha256(art)
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "package_id": package_id,
        "package_type": package_type,
        "version": version,
        "channel": channel,
        "released_at": "2026-12-25T21:00:00Z",
        "min_source_version": "2.2.0",
        "reboot_required": False,
        "security_critical": security_critical,
        "changelog_pt": f"Pacote de teste {package_id}.",
        "artifacts": [
            {
                "name": "clauses.json",
                "relative_path": "clauses.json",
                "kind": "content_bundle",
                "sha256": sha,
                "size_bytes": sz,
            }
        ],
    }
    env = sign_manifest(manifest, private_key_b64=priv_b64, key_id=key_id)
    (bundle_dir / "manifest.signed.json").write_text(json.dumps(env, indent=2), encoding="utf-8")
    return bundle_dir


def _healthy_checks():
    return run_healthchecks({
        "api_ok": lambda: (True, "ok"),
        "login_ok": lambda: (True, "ok"),
        "rag_smoke_ok": lambda: (True, "ok"),
        "backups_intact": lambda: (True, "ok"),
    })


def test_monthly_window_dates_beta_stable_and_february():
    assert compute_monthly_window_date(2026, 12, 25) == date(2026, 12, 25)
    assert compute_monthly_window_date(2026, 12, 30) == date(2026, 12, 30)
    # Non-leap February clamps day 30 -> 28
    assert compute_monthly_window_date(2026, 2, 30) == date(2026, 2, 28)
    # Leap February clamps day 30 -> 29
    assert compute_monthly_window_date(2028, 2, 30) == date(2028, 2, 29)


def test_retries_limit_3_then_pending_manual_approval(tmp_path: Path):
    priv, pub = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("op-1", pub)
    audits: list[str] = []
    mgr = UpdateManager(
        tmp_path / "updates",
        keyring=kr,
        healthcheck_runner=_healthy_checks,
        audit_callback=lambda action, _actor, _meta: audits.append(action),
    )
    bundle = _make_bundle(tmp_path / "b1", priv, "op-1", package_id="content-2.3.0", version="2.3.0")
    mgr.stage_bundle(bundle, source="online", actor_id="scheduler")

    win_day = datetime(2026, 12, 30, 2, 30, tzinfo=timezone.utc)
    # Attempt 1: box in use -> deferred_retry (count=1)
    r1 = mgr.run_scheduled_window(now_dt=win_day, box_in_use=True)
    assert r1["results"][0]["action"] == "deferred_retry"
    assert r1["results"][0]["retry_count"] == 1

    # Attempt 2 (next night): window failed -> deferred_retry (count=2)
    r2 = mgr.run_scheduled_window(now_dt=win_day + timedelta(days=1), window_failed=True)
    assert r2["results"][0]["action"] == "deferred_retry"
    assert r2["results"][0]["retry_count"] == 2

    # Attempt 3 (next night): exhausted -> pending_manual_approval + admin notice
    r3 = mgr.run_scheduled_window(now_dt=win_day + timedelta(days=2), box_in_use=True)
    assert r3["results"][0]["action"] == "pending_manual_approval"
    assert r3["results"][0]["retry_count"] == 3
    status = mgr.get_status()
    assert status["pending"][0]["status"] == "pending_manual_approval"
    assert any("aprovação manual" in n["title"] for n in status["admin_notices"])
    assert "update_retries_exhausted" in audits

    # Subsequent automatic run still waits for manual approval
    r4 = mgr.run_scheduled_window(now_dt=win_day + timedelta(days=3), box_in_use=False)
    assert r4["results"][0]["action"] == "awaiting_manual_approval"


def test_defer_pin_auto_off_risk_and_security_critical_contract(tmp_path: Path):
    priv, pub = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("op-1", pub)
    audits: list[str] = []
    mgr = UpdateManager(
        tmp_path / "updates",
        keyring=kr,
        healthcheck_runner=_healthy_checks,
        audit_callback=lambda action, _actor, _meta: audits.append(action),
    )

    # HTTPS validation on update_server_url
    with pytest.raises(ValueError):
        mgr.set_policy(update_server_url="http://insecure.example.pt")
    mgr.set_policy(update_server_url="https://updates.aegisbox.pt")

    # Stage a critical security update outside window day
    crit = _make_bundle(tmp_path / "bcrit", priv, "op-1", package_id="content-crit-2.3.1", version="2.3.1", security_critical=True)
    mgr.stage_bundle(crit, source="online", actor_id="scheduler")

    off_day = datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc)
    # Without emergency contract: respects approval/window and alerts admin
    res_wait = mgr.run_scheduled_window(now_dt=off_day)
    assert res_wait["results"][0]["action"] == "awaiting_approval_or_window"
    assert any("segurança crítica" in n["title"] for n in mgr.get_status()["admin_notices"])

    # Pin blocks even when emergency contract is enabled
    mgr.pin_version("content", "2.2.0", actor_id=ADMIN_ID)
    assert "update_version_pinned" in audits
    mgr.set_policy(emergency_window_contract=True, actor_id=ADMIN_ID)
    assert mgr.run_scheduled_window(now_dt=off_day)["results"][0]["action"] == "skipped_pinned"

    # Unpin + defer blocks until deferred_until passes
    mgr.pin_version("content", None, actor_id=ADMIN_ID)
    assert "update_version_unpinned" in audits
    mgr.defer_pending("content-crit-2.3.1", defer_until=(off_day + timedelta(days=5)).isoformat(), actor_id=ADMIN_ID)
    assert mgr.run_scheduled_window(now_dt=off_day)["results"][0]["action"] == "skipped_deferred"

    # Disable auto updates -> records risk accepted warning & blocks install
    mgr.set_policy(auto_updates_enabled=False, actor_id=ADMIN_ID)
    assert "update_auto_disabled_risk_accepted" in audits
    assert mgr.run_scheduled_window(now_dt=off_day + timedelta(days=10))["reason"] == "auto_updates_disabled"
    assert any("risco assumido" in n["title"] for n in mgr.get_status()["admin_notices"])

    # Re-enable + after deferred date + emergency contract -> applies cleanly
    mgr.set_policy(auto_updates_enabled=True, actor_id=ADMIN_ID)
    res_apply = mgr.run_scheduled_window(now_dt=off_day + timedelta(days=10))
    assert res_apply["results"][0]["action"] == "applied"
    assert mgr.get_status()["current_versions"]["content"] == "2.3.1"


def test_day1_auto_monthly_report_idempotent_and_api_controls(tmp_path: Path):
    users = {
        "Bearer tok-admin": {"_id": ADMIN_ID, "role": "ADMIN", "name": "Admin", "email": "admin@ex.pt"},
        "Bearer tok-user": {"_id": USER_ID, "role": "USER", "name": "User", "email": "user@ex.pt"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(200, json=users[request.headers["authorization"]])
        return httpx.Response(200, json={})

    priv, pub = generate_ed25519_keypair()
    kr_path = tmp_path / "keyring.json"
    TrustedKeyRing.from_public_key("op-1", pub).to_file(kr_path)

    s = replace(
        Settings.from_env(),
        data_dir=tmp_path,
        org_id="aaaabbbbccccddddeeeeffff55556666",
        public_url=MUTATION["Origin"],
        chat_model="amalia-9b",
        edition="pt",
        strict_edition_models=True,
        legacy_auth_enabled=False,
        auto_extract_knowledge=False,
        adaptive_ingestion_enabled=False,
        tenancy_mode="single-tenant",
        strict_tenant_membership=False,
        enforce_admin_mfa=False,
    )
    provision_test_catalog(s.data_dir, s.namespace, multi_tenant=False)
    app = create_app(s, transport=httpx.MockTransport(handler), start_worker=False)

    with TestClient(app) as client:
        # Day 2 -> does NOT generate
        r_skip = ensure_scheduled_monthly_report(
            settings=s,
            catalog=app.state.catalog,
            repo=app.state.repo,
            update_manager=app.state.update_manager,
            alerts_manager=app.state.alerts_manager,
            tenant_id=s.namespace,
            output_dir=tmp_path / "auto_reports",
            now_dt=datetime(2027, 1, 2, 6, 0, tzinfo=timezone.utc),
        )
        assert r_skip["generated"] is False

        # Day 1 -> generates JSON/MD/PDF for previous month (2026-12)
        r_gen = ensure_scheduled_monthly_report(
            settings=s,
            catalog=app.state.catalog,
            repo=app.state.repo,
            update_manager=app.state.update_manager,
            alerts_manager=app.state.alerts_manager,
            tenant_id=s.namespace,
            output_dir=tmp_path / "auto_reports",
            now_dt=datetime(2027, 1, 1, 6, 0, tzinfo=timezone.utc),
        )
        assert r_gen["generated"] is True
        assert r_gen["month"] == "2026-12"
        assert Path(r_gen["files"]["json"]).is_file()
        assert Path(r_gen["files"]["markdown"]).is_file()
        assert Path(r_gen["files"]["pdf"]).read_bytes().startswith(b"%PDF-1.4")

        # Second call same day -> idempotent
        r_dup = ensure_scheduled_monthly_report(
            settings=s,
            catalog=app.state.catalog,
            repo=app.state.repo,
            update_manager=app.state.update_manager,
            alerts_manager=app.state.alerts_manager,
            tenant_id=s.namespace,
            output_dir=tmp_path / "auto_reports",
            now_dt=datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc),
        )
        assert r_dup["generated"] is False
        assert r_dup["already_exists"] is True

        # API RBAC: USER forbidden
        assert client.post("/api/updates/pin", headers=_h("tok-user"), json={"package_type": "stack", "version": "2.2.0"}).status_code == 403
        assert client.post("/api/updates/pending/pkg-1/defer", headers=_h("tok-user"), json={"defer_until": "2027-01-10"}).status_code == 403

        # ADMIN pin / unpin / policy auto_updates_enabled=False
        p_res = client.post("/api/updates/pin", headers=_h("tok-admin"), json={"package_type": "models", "version": "2.2.0"})
        assert p_res.status_code == 200
        assert p_res.json()["pinned_versions"]["models"] == "2.2.0"

        pol_res = client.patch("/api/updates/policy", headers=_h("tok-admin"), json={"auto_updates_enabled": False})
        assert pol_res.status_code == 200
        assert pol_res.json()["auto_updates_enabled"] is False
