"""Phase 9.6 tests — Local operator fleet registry (outside client box, zero SaaS, content-free only)."""
from __future__ import annotations

from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import sys

import pytest

from catalog_support import provision_test_catalog
from talk_to_data.aegisbox.alerts_and_reports import AlertsConfigManager, build_monthly_report_data
from talk_to_data.aegisbox.support import build_content_free_diagnostic_bundle
from talk_to_data.aegisbox.update_manifest import TrustedKeyRing
from talk_to_data.aegisbox.update_manager import UpdateManager
from talk_to_data.catalog import Catalog
from talk_to_data.config import Settings


def _load_fleet_module():
    here = Path(__file__).resolve()
    candidates = [
        here.parents[3] / "fleet-manager" / "fleet_registry.py",
        here.parents[2] / "fleet-manager" / "fleet_registry.py",
        here.parents[4] / "fleet-manager" / "fleet_registry.py",
    ]
    target = next((p for p in candidates if p.is_file()), None)
    assert target is not None, f"fleet_registry.py não encontrado em {candidates}"
    spec = importlib.util.spec_from_file_location("fleet_registry", target)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["fleet_registry"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_register_filter_and_update_plan(tmp_path: Path):
    fm = _load_fleet_module()
    with fm.FleetRegistry(tmp_path / "fleet.sqlite3") as reg:
        b1 = reg.register_box("abx-111111111111", client_name="Cliente Alfa", plan="pilot")
        assert b1["plan"] == "pilot"
        reg.register_box("abx-222222222222", client_name="Cliente Beta", plan="enterprise")

        # Update plan
        b1_upd = reg.register_box("abx-111111111111", client_name="Cliente Alfa", plan="pro", notes="Upgrade anual")
        assert b1_upd["plan"] == "pro"
        assert b1_upd["notes"] == "Upgrade anual"

        assert len(reg.list_boxes(plan="pro")) == 1
        assert len(reg.list_boxes(plan="enterprise")) == 1
        assert len(reg.list_boxes(channel="stable")) == 2

        with pytest.raises(fm.FleetValidationError):
            reg.register_box("abx-333333333333", client_name="X", plan="invalid_plan")


def test_import_real_monthly_report_and_diagnostic_with_dedup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("JWT_SECRET", "0123456789abcdef0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("TTD_SERVICE_KEY", "fedcba9876543210fedcba9876543210fedcba9876543210")
    monkeypatch.setenv("TTD_ORG_ID", "aaaabbbbccccddddeeeeffff11112222")
    fm = _load_fleet_module()
    data_dir = tmp_path / "box_data"
    s = replace(
        Settings.from_env(),
        data_dir=data_dir,
        org_id="aaaabbbbccccddddeeeeffff11112222",
        edition="pt",
        deployment_profile="mid_32gb",
        chat_model="amalia-9b",
        tenancy_mode="single-tenant",
    )
    provision_test_catalog(s.data_dir, s.namespace, multi_tenant=False)
    catalog = Catalog(s.data_dir, s.namespace, multi_tenant=False)
    alerts_mgr = AlertsConfigManager(data_dir / "support")
    upd_mgr = UpdateManager(data_dir / "updates", keyring=TrustedKeyRing({}))

    try:
        report = build_monthly_report_data(
            settings=s,
            catalog=catalog,
            repo=None,
            update_manager=upd_mgr,
            alerts_manager=alerts_mgr,
            tenant_id=s.namespace,
            month="2026-12",
            started_at_ts=1000.0,
        )
        diag = build_content_free_diagnostic_bundle(
            settings=s,
            catalog=catalog,
            repo=None,
            update_manager=upd_mgr,
            support_manager=None,
            tenant_id=s.namespace,
        )
    finally:
        catalog.close()

    with fm.FleetRegistry(tmp_path / "fleet.sqlite3") as reg:
        r1 = reg.import_monthly_report(report, client_name="Advogados Costa", plan="standard")
        assert r1["status"] == "imported"
        r1_dup = reg.import_monthly_report(report, client_name="Advogados Costa", plan="standard")
        assert r1_dup["status"] == "duplicate"

        d1 = reg.import_diagnostic_bundle(diag, box_id=report["appliance_fingerprint"])
        assert d1["status"] == "imported"
        d1_dup = reg.import_diagnostic_bundle(diag, box_id=report["appliance_fingerprint"])
        assert d1_dup["status"] == "duplicate"

        box = reg.get_box(report["appliance_fingerprint"])
        assert box is not None
        assert box["client_name"] == "Advogados Costa"
        assert box["last_report_month"] == "2026-12"
        assert box["last_diagnostic_at"] is not None
        assert len(box["submissions"]) == 2

        sm = reg.summary()
        assert sm["total_boxes"] == 1
        assert sm["by_plan"]["standard"] == 1


@pytest.mark.parametrize("bad_key", ["documents", "conversations", "questions", "filenames", "content", "temporary_code", "private_key"])
def test_rejects_content_or_secret_bearing_payloads_and_bad_schema(tmp_path: Path, bad_key: str):
    fm = _load_fleet_module()
    base_report = {
        "schema_version": "1.0",
        "report_id": "rep-2026-12-abcd1234",
        "month": "2026-12",
        "appliance_fingerprint": "abx-deadbeef0001",
        "versions": {"stack": "2.2.0", "models": "1.0", "content": "2.1.0"},
        "channel": "stable",
        "backups": {"snapshots_count": 2},
        "corporate_memory": {"documents_count": 10, "total_bytes": 1024},
        "incidents": {"active_alerts_count": 0, "active_alert_rules": []},
    }
    with fm.FleetRegistry(tmp_path / "fleet.sqlite3") as reg:
        poisoned = {**base_report, bad_key: "NAO_DEVE_ENTRAR"}
        with pytest.raises(fm.FleetValidationError):
            reg.import_monthly_report(poisoned)

        bad_schema = {**base_report, "schema_version": "9.9"}
        with pytest.raises(fm.FleetValidationError):
            reg.import_monthly_report(bad_schema)


def test_offline_html_export_xss_safe_cli_and_not_in_compose(tmp_path: Path):
    fm = _load_fleet_module()
    db_path = tmp_path / "fleet.sqlite3"
    report_path = tmp_path / "relatorio.json"
    html_path = tmp_path / "painel.html"

    report_path.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "report_id": "rep-2026-12-00112233",
                "month": "2026-12",
                "appliance_fingerprint": "abx-abcdef123456",
                "versions": {"stack": "2.2.0", "models": "1.0.0", "content": "2.1.0"},
                "channel": "beta",
                "backups": {"snapshots_count": 3},
                "corporate_memory": {"documents_count": 5, "total_bytes": 2097152},
                "incidents": {"active_alerts_count": 1, "active_alert_rules": ["disk_high"]},
            }
        ),
        encoding="utf-8",
    )

    assert fm.main(["--db", str(db_path), "register", "--box-id", "abx-abcdef123456", "--client-name", "Firma <script>alert(1)</script>", "--plan", "pro"]) == 0
    assert fm.main(["--db", str(db_path), "import", str(report_path)]) == 0
    assert fm.main(["--db", str(db_path), "summary"]) == 0
    assert fm.main(["--db", str(db_path), "export-html", "--output", str(html_path)]) == 0

    rendered = html_path.read_text(encoding="utf-8")
    assert "http://" not in rendered
    assert "https://" not in rendered
    assert "<script>" not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert "2.2.0" in rendered
    assert "pro" in rendered
    assert "disk_high" in rendered

    # Confirm compose.linux.yaml does NOT include or mount fleet-manager
    here = Path(__file__).resolve()
    compose_candidates = [
        here.parents[3] / "linux-edition" / "compose.linux.yaml",
        here.parents[2] / "compose.linux.yaml",
        here.parents[4] / "linux-edition" / "compose.linux.yaml",
    ]
    compose_path = next((p for p in compose_candidates if p.is_file()), None)
    assert compose_path is not None
    assert "fleet-manager" not in compose_path.read_text(encoding="utf-8").lower()
    assert "fleet_registry" not in compose_path.read_text(encoding="utf-8").lower()
