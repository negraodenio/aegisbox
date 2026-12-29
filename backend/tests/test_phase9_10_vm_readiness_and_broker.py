"""Phase 9.10 tests — Real host_health.json signals, 1-click WireGuard broker & Debian VM readiness."""
from __future__ import annotations

import base64
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import sys

from fastapi.testclient import TestClient
import httpx
import pytest

from catalog_support import provision_test_catalog
from test_backend import MUTATION
from talk_to_data.aegisbox.alerts_and_reports import (
    AlertsConfigManager,
    build_monthly_report_data,
    read_host_health_signals,
)
from talk_to_data.aegisbox.support import SupportSessionManager
from talk_to_data.aegisbox.support_tunnel import EphemeralWireGuardManager
from talk_to_data.app import create_app
from talk_to_data.config import Settings

ADMIN_ID = "6750000000000000000000d1"
USER_ID = "6750000000000000000000d2"


def _h(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}", **MUTATION}


def _find_root_file(*rel_parts: str) -> Path:
    here = Path(__file__).resolve()
    candidates = [
        here.parents[3].joinpath(*rel_parts),
        here.parents[2].joinpath(*rel_parts),
        here.parents[4].joinpath(*rel_parts),
    ]
    # Also handle aegisbox-repo layout where linux-edition/ contents live at repo root
    if rel_parts and rel_parts[0] == "linux-edition" and len(rel_parts) > 1:
        candidates.append(here.parents[2].joinpath(*rel_parts[1:]))
    target = next((p for p in candidates if p.is_file()), None)
    assert target is not None, f"{rel_parts} não encontrado em {candidates}"
    return target


def _load_broker_module():
    path = _find_root_file("ops-vps", "rendezvous-broker.py")
    spec = importlib.util.spec_from_file_location("aegisbox_rendezvous_broker", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["aegisbox_rendezvous_broker"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_real_host_health_json_drives_alerts_and_monthly_report(tmp_path: Path):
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
        org_id="aaaabbbbccccddddeeeeffff77776666",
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

    support_dir = tmp_path / "support"
    support_dir.mkdir(parents=True, exist_ok=True)
    # Missing file returns safe None defaults
    assert read_host_health_signals(support_dir)["last_backup_ok"] is None

    # Corrupted file returns safe None defaults
    hh_path = support_dir / "host_health.json"
    hh_path.write_text("{bad json", encoding="utf-8")
    assert read_host_health_signals(support_dir)["cert_days_remaining"] is None

    # Real failing signals from host scripts trigger all 3 host-sourced alert rules
    hh_path.write_text(
        json.dumps(
            {
                "last_backup_ok": False,
                "last_backup_at": "2026-12-29T03:00:00Z",
                "cert_days_remaining": 10,
                "cert_checked_at": "2026-12-29T12:00:00Z",
                "last_healthcheck_ok": False,
                "last_healthcheck_at": "2026-12-29T12:00:00Z",
            }
        ),
        encoding="utf-8",
    )

    with TestClient(app) as client:
        res = client.get("/api/support/alerts", headers=_h("tok-admin"))
        assert res.status_code == 200
        rules = {a["rule"] for a in res.json()["alerts"]}
        assert {"backup_failed", "cert_expiring", "healthcheck_failed"}.issubset(rules)

        report = build_monthly_report_data(
            settings=s,
            catalog=app.state.catalog,
            repo=app.state.repo,
            update_manager=app.state.update_manager,
            alerts_manager=app.state.alerts_manager,
            tenant_id=s.namespace,
            month="2026-12",
        )
        assert {"backup_failed", "cert_expiring", "healthcheck_failed"}.issubset(set(report["incidents"]["active_alert_rules"]))

        # Healthy signals clear those 3 alerts
        hh_path.write_text(
            json.dumps(
                {
                    "last_backup_ok": True,
                    "cert_days_remaining": 180,
                    "last_healthcheck_ok": True,
                }
            ),
            encoding="utf-8",
        )
        res_ok = client.get("/api/support/alerts", headers=_h("tok-admin"))
        rules_ok = {a["rule"] for a in res_ok.json()["alerts"]}
        assert not (rules_ok & {"backup_failed", "cert_expiring", "healthcheck_failed"})


def test_1click_rendezvous_broker_end_to_end_and_revoke(tmp_path: Path):
    broker_mod = _load_broker_module()
    clock = {"now": datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)}
    peer_events: list[tuple[str, str, str]] = []
    vps_pub = base64.b64encode(b"\x22" * 32).decode("ascii")
    op_pub = base64.b64encode(b"\x33" * 32).decode("ascii")
    op_token = "op-secret-token-phase-910-012345"

    state = broker_mod.RendezvousBrokerState(
        rendezvous_pubkey=vps_pub,
        rendezvous_endpoint="suporte.aegisbox.pt:51820",
        operator_token=op_token,
        peer_runner=lambda act, pub, ip, _ttl: peer_events.append((act, pub, ip)),
        now_fn=lambda: clock["now"],
    )

    def broker_transport(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        try:
            if req.url.path == "/api/rendezvous/register":
                return httpx.Response(200, json=state.register_client(**body))
            if req.url.path == "/api/rendezvous/claim":
                return httpx.Response(200, json=state.claim_operator(**body))
            if req.url.path == "/api/rendezvous/revoke":
                return httpx.Response(200, json=state.revoke_session(**body))
            return httpx.Response(404)
        except broker_mod.BrokerError as exc:
            return httpx.Response(exc.status_code, json={"code": exc.code, "error": exc.message})

    sup_mgr = SupportSessionManager(tmp_path / "support", now_fn=lambda: clock["now"])
    tun_mgr = EphemeralWireGuardManager(tmp_path / "support" / "tunnel", now_fn=lambda: clock["now"])

    created = sup_mgr.create_session(ADMIN_ID, ttl_minutes=30, reason="Suporte 1-clique VM")
    sess = created["session"]
    temp_code = created["temporary_code"]
    code_hash = sup_mgr.get_active_code_sha256(sess["id"])
    assert code_hash is not None and temp_code not in code_hash

    with httpx.Client(transport=httpx.MockTransport(broker_transport)) as client:
        # 1. Client box registers outbound with code_sha256 ONLY (never plaintext code!)
        opened = tun_mgr.open_consented_rendezvous(
            sess,
            code_sha256=code_hash,
            broker_url="https://suporte.aegisbox.pt",
            http_client=client,
            actor_id=ADMIN_ID,
        )
        assert opened["outbound_only"] is True
        assert opened["tunnel_address"].endswith("/32")
        assert opened["allowed_ips"] == "10.209.0.1/32"
        assert "code_sha256" not in tun_mgr.get_status()["tunnel"]
        assert temp_code not in json.dumps(state._sessions, default=str)

        # 2. Invalid operator token rejected
        with pytest.raises(broker_mod.BrokerError) as e_tok:
            state.claim_operator(code=temp_code, operator_wg_pubkey=op_pub, operator_token="wrong-token-123456")
        assert e_tok.value.status_code == 403

        # 3. Wrong temporary code rejected
        with pytest.raises(broker_mod.BrokerError) as e_code:
            state.claim_operator(code="SUP-0000-0000", operator_wg_pubkey=op_pub, operator_token=op_token)
        assert e_code.value.status_code == 404

        # 4. Valid operator claim pairs both peers
        paired = state.claim_operator(code=temp_code, operator_wg_pubkey=op_pub, operator_token=op_token)
        assert paired["client_tunnel_ip"] == opened["tunnel_address"]
        assert paired["operator_tunnel_ip"].endswith("/32")
        assert paired["operator_tunnel_ip"] != paired["client_tunnel_ip"]
        assert state.stats()["active_sessions"] == 1

        # 5. Closing tunnel on box shreds local .conf AND revokes BOTH peers on VPS broker
        closed = tun_mgr.close_tunnel(sess["id"], actor_id=ADMIN_ID, reason="admin_cut", http_client=client)
        assert closed["closed"] is True
        assert not tun_mgr.conf_path.exists()
        assert state.stats()["active_sessions"] == 0
        removed_pubs = [p for act, p, _ip in peer_events if act == "remove"]
        assert opened["client_public_key"] in removed_pubs
        assert op_pub in removed_pubs


def test_vm_linux_deployment_files_are_clone_ready():
    compose_txt = _find_root_file("linux-edition", "compose.linux.yaml").read_text(encoding="utf-8")
    assert "${AEGISBOX_INTEGRATION_CONTEXT:-./librechat-integration}" in compose_txt
    assert "${AEGISBOX_BACKEND_CONTEXT:-./backend}" in compose_txt
    assert "AEGISBOX_RENDEZVOUS_BROKER_URL" in compose_txt

    install_txt = _find_root_file("linux-edition", "scripts", "install-aegisbox-linux.sh").read_text(encoding="utf-8")
    assert "aegisbox-update-pull.service" in install_txt
    assert "aegisbox-monthly-report.service" in install_txt
    assert "aegisbox-update-pull.timer" in install_txt
    assert "aegisbox-monthly-report.timer" in install_txt

    for unit_name in ("aegisbox-monthly-report.service", "aegisbox-update-pull.service"):
        unit_txt = _find_root_file("linux-edition", "systemd", unit_name).read_text(encoding="utf-8")
        assert "WorkingDirectory=/opt/aegisbox/linux-edition" in unit_txt
        assert "docker compose -p aegisbox -f /opt/aegisbox/linux-edition/compose.linux.yaml exec -T talk_data" in unit_txt

    backup_txt = _find_root_file("linux-edition", "scripts", "backup-aegisbox.sh").read_text(encoding="utf-8")
    assert "host_health.json" in backup_txt
    assert "last_backup_ok" in backup_txt

    watchdog_txt = _find_root_file("linux-edition", "scripts", "watchdog-aegisbox.sh").read_text(encoding="utf-8")
    assert "host_health.json" in watchdog_txt
    assert "cert_days_remaining" in watchdog_txt

    vm_profile = _find_root_file("linux-edition", "profiles", "vm-test-8gb.env").read_text(encoding="utf-8")
    assert "OLLAMA_VULKAN=0" in vm_profile
    assert "AEGISBOX_OLLAMA_MEM=5g" in vm_profile

    assert _find_root_file("linux-edition", "scripts", "vm-smoke-test.sh").is_file()
    assert _find_root_file("linux-edition", "VM-TEST-GUIDE-PT.md").is_file()
