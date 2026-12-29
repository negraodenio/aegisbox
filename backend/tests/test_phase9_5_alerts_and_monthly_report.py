"""Phase 9.5 tests — Opt-in health alerts (5 metadata-only rules) & local 1-page monthly report (JSON/MD/PDF)."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from catalog_support import provision_test_catalog
from test_backend import MUTATION
from talk_to_data.aegisbox.alerts_and_reports import (
    AlertsConfigManager,
    evaluate_health_alerts,
)
from talk_to_data.app import create_app
from talk_to_data.config import Settings

ADMIN_ID = "6750000000000000000000a1"
USER_ID = "6750000000000000000000a2"

MARKER_FILENAME = "MARCADOR_DOC_95_CONFIDENCIAL.txt"
MARKER_CONTENT = "MARCADOR_CONTEUDO_95_OMEGA_SECRETO"


def _h(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}", **MUTATION}


def test_alerts_policy_defaults_off_and_audits_opt_in_out(tmp_path: Path):
    audits: list[tuple[str, str, dict]] = []
    mgr = AlertsConfigManager(
        tmp_path / "support",
        audit_callback=lambda action, actor, meta: audits.append((action, actor, meta)),
    )

    pol = mgr.get_policy()
    assert pol["enabled"] is False
    assert all(v is True for v in pol["rules"].values())

    # Default evaluation has opt_in_enabled=False and dispatch_allowed=False even when alerts trigger
    res_off = evaluate_health_alerts(
        policy=pol,
        health={"disk": {"used_pct": 92.0}},
        last_backup_ok=False,
    )
    assert res_off["opt_in_enabled"] is False
    assert res_off["dispatch_allowed"] is False
    assert res_off["triggered_count"] == 2

    # Opt-in ON
    pol_on = mgr.set_policy(ADMIN_ID, enabled=True)
    assert pol_on["enabled"] is True
    assert audits[-1][0] == "alerts_policy_updated"
    assert audits[-1][1] == ADMIN_ID
    assert audits[-1][2]["previous_enabled"] is False
    assert audits[-1][2]["enabled"] is True

    # Opt-in OFF again
    pol_back = mgr.set_policy(ADMIN_ID, enabled=False)
    assert pol_back["enabled"] is False
    assert audits[-1][2]["previous_enabled"] is True
    assert audits[-1][2]["enabled"] is False

    # Validation guards
    with pytest.raises(ValueError):
        mgr.set_policy(ADMIN_ID, disk_threshold_pct=10)
    with pytest.raises(ValueError):
        mgr.set_policy(ADMIN_ID, rules={"unknown_rule": True})


def test_all_five_health_alert_rules_individually_and_combined(tmp_path: Path):
    now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
    mgr = AlertsConfigManager(tmp_path / "support")
    pol = mgr.set_policy(ADMIN_ID, enabled=True)

    # Clean state -> 0 alerts
    clean = evaluate_health_alerts(
        policy=pol,
        health={"disk": {"used_pct": 40.0}},
        update_status={"pending": [], "admin_notices": []},
        last_backup_ok=True,
        cert_days_remaining=90,
        last_healthcheck_ok=True,
        now_dt=now,
    )
    assert clean["triggered_count"] == 0
    assert clean["opt_in_enabled"] is True
    assert clean["dispatch_allowed"] is True

    # 1. backup_failed
    r1 = evaluate_health_alerts(policy=pol, health={}, last_backup_ok=False, now_dt=now)
    assert [a["rule"] for a in r1["alerts"]] == ["backup_failed"]

    # 2. disk_high (>85%)
    r2 = evaluate_health_alerts(policy=pol, health={"disk": {"used_pct": 86.5}}, now_dt=now)
    assert [a["rule"] for a in r2["alerts"]] == ["disk_high"]

    # 3. cert_expiring (<=30d)
    r3 = evaluate_health_alerts(policy=pol, health={}, cert_days_remaining=14, now_dt=now)
    assert [a["rule"] for a in r3["alerts"]] == ["cert_expiring"]

    # 4. update_pending_stale (>30d)
    old_staged = (now - timedelta(days=45)).isoformat()
    r4 = evaluate_health_alerts(
        policy=pol,
        health={},
        update_status={"pending": [{"package_id": "p1", "staged_at": old_staged}]},
        now_dt=now,
    )
    assert [a["rule"] for a in r4["alerts"]] == ["update_pending_stale"]

    # 5. healthcheck_failed
    r5 = evaluate_health_alerts(policy=pol, health={}, last_healthcheck_ok=False, now_dt=now)
    assert [a["rule"] for a in r5["alerts"]] == ["healthcheck_failed"]

    # Combined all 5
    combined = evaluate_health_alerts(
        policy=pol,
        health={"disk": {"used_pct": 96.0}},
        update_status={"pending": [{"package_id": "p1", "staged_at": old_staged}]},
        last_backup_ok=False,
        cert_days_remaining=3,
        last_healthcheck_ok=False,
        now_dt=now,
    )
    assert combined["triggered_count"] == 5
    assert {a["rule"] for a in combined["alerts"]} == {
        "backup_failed",
        "disk_high",
        "cert_expiring",
        "update_pending_stale",
        "healthcheck_failed",
    }

    # Disabling a rule suppresses it
    pol_no_disk = mgr.set_policy(ADMIN_ID, rules={"disk_high": False})
    suppressed = evaluate_health_alerts(policy=pol_no_disk, health={"disk": {"used_pct": 99.0}}, now_dt=now)
    assert suppressed["triggered_count"] == 0


def test_monthly_report_formats_rbac_and_marker_absent(tmp_path: Path):
    users = {
        "Bearer tok-admin": {"_id": ADMIN_ID, "role": "ADMIN", "name": "Admin", "email": "admin@ex.pt"},
        "Bearer tok-user": {"_id": USER_ID, "role": "USER", "name": "User", "email": "user@ex.pt"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(200, json=users[request.headers["authorization"]])
        return httpx.Response(200, json={})

    s = replace(
        Settings.from_env(),
        data_dir=tmp_path,
        org_id="aaaabbbbccccddddeeeeffff99990000",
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
        # Upload corporate marker doc
        up = client.post(
            "/api/documents",
            headers=_h("tok-admin"),
            data={"scope": "corporate"},
            files=[("files", (MARKER_FILENAME, MARKER_CONTENT.encode("utf-8"), "text/plain"))],
        )
        assert up.status_code == 200, up.text

        # USER is strictly forbidden on alerts and monthly reports
        assert client.get("/api/support/alerts", headers=_h("tok-user")).status_code == 403
        assert client.patch("/api/support/alerts/policy", headers=_h("tok-user"), json={"enabled": True}).status_code == 403
        assert client.get("/api/support/monthly-report?format=json", headers=_h("tok-user")).status_code == 403

        # ADMIN checks default alerts (opt-in OFF)
        a_default = client.get("/api/support/alerts", headers=_h("tok-admin"))
        assert a_default.status_code == 200
        assert a_default.json()["opt_in_enabled"] is False
        assert a_default.json()["dispatch_allowed"] is False
        a_text = json.dumps(a_default.json(), ensure_ascii=False)
        assert MARKER_FILENAME not in a_text
        assert MARKER_CONTENT not in a_text

        # ADMIN toggles opt-in ON
        a_on = client.patch("/api/support/alerts/policy", headers=_h("tok-admin"), json={"enabled": True})
        assert a_on.status_code == 200
        assert a_on.json()["opt_in_enabled"] is True
        assert a_on.json()["dispatch_allowed"] is True

        # JSON monthly report
        r_json = client.get("/api/support/monthly-report?format=json&month=2026-12", headers=_h("tok-admin"))
        assert r_json.status_code == 200, r_json.text
        rj = r_json.json()
        assert rj["month"] == "2026-12"
        assert rj["appliance_fingerprint"].startswith("abx-")
        assert rj["corporate_memory"]["documents_count"] == 1
        assert rj["corporate_memory"]["total_bytes"] == len(MARKER_CONTENT.encode("utf-8"))
        rj_raw = json.dumps(rj, ensure_ascii=False)
        assert MARKER_FILENAME not in rj_raw
        assert "MARCADOR_DOC_95_CONFIDENCIAL" not in rj_raw
        assert MARKER_CONTENT not in rj_raw

        # Markdown monthly report
        r_md = client.get("/api/support/monthly-report?format=markdown&month=2026-12", headers=_h("tok-admin"))
        assert r_md.status_code == 200
        assert "Relatório Mensal AegisBox — 2026-12" in r_md.text
        assert MARKER_FILENAME not in r_md.text
        assert MARKER_CONTENT not in r_md.text

        # PDF monthly report (%PDF-1.4)
        r_pdf = client.get("/api/support/monthly-report?format=pdf&month=2026-12", headers=_h("tok-admin"))
        assert r_pdf.status_code == 200
        assert r_pdf.headers["content-type"].startswith("application/pdf")
        assert r_pdf.content.startswith(b"%PDF-1.4")
        assert MARKER_FILENAME.encode("utf-8") not in r_pdf.content
        assert MARKER_CONTENT.encode("utf-8") not in r_pdf.content

        # Invalid month rejected
        assert client.get("/api/support/monthly-report?month=bad", headers=_h("tok-admin")).status_code == 400

        # Verify audit events recorded
        ev_rows, _ = app.state.repo.list_audit_events(tenant_id=s.namespace, limit=50)
        actions = {e.get("action") for e in ev_rows}
        assert "alerts_policy_updated" in actions
        assert "monthly_report_generated" in actions
