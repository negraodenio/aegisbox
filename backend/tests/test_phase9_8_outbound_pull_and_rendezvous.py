"""Phase 9.8 tests — Outbound HTTPS pull updater & ephemeral WireGuard rendezvous tunnel."""
from __future__ import annotations

import base64
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from catalog_support import provision_test_catalog
from test_backend import MUTATION
from talk_to_data.aegisbox.support import SupportSessionManager
from talk_to_data.aegisbox.support_tunnel import EphemeralWireGuardManager
from talk_to_data.aegisbox.update_manifest import (
    SCHEMA_VERSION,
    TrustedKeyRing,
    UpdateVerificationError,
    compute_file_sha256,
    generate_ed25519_keypair,
    sign_manifest,
)
from talk_to_data.aegisbox.update_manager import UpdateManager, run_healthchecks
from talk_to_data.aegisbox.update_pull import pull_channel_update
from talk_to_data.app import create_app
from talk_to_data.config import Settings

ADMIN_ID = "6750000000000000000000c1"
USER_ID = "6750000000000000000000c2"


def _h(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}", **MUTATION}


def _signed_remote_pkg(priv_b64: str, key_id: str, *, version: str = "2.3.0", channel: str = "stable", payload: bytes = b'{"ok":true}'):
    import hashlib
    sha = hashlib.sha256(payload).hexdigest()
    pkg_id = f"content-{version}"
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "package_id": pkg_id,
        "package_type": "content",
        "version": version,
        "channel": channel,
        "released_at": "2026-12-25T21:00:00Z",
        "min_source_version": "2.2.0",
        "reboot_required": False,
        "security_critical": False,
        "changelog_pt": f"Pacote remoto {version}",
        "artifacts": [
            {
                "name": "clauses.json",
                "relative_path": "clauses.json",
                "kind": "content_bundle",
                "sha256": sha,
                "size_bytes": len(payload),
            }
        ],
    }
    envelope = sign_manifest(manifest, private_key_b64=priv_b64, key_id=key_id)
    return pkg_id, envelope, payload


def _healthy():
    return run_healthchecks({k: (lambda: (True, "ok")) for k in ("api_ok", "login_ok", "rag_smoke_ok", "backups_intact")})


def test_pull_rejects_bad_signature_before_downloading_any_artifact(tmp_path: Path):
    good_priv, good_pub = generate_ed25519_keypair()
    evil_priv, _ = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("op-1", good_pub)
    mgr = UpdateManager(tmp_path / "updates", keyring=kr, healthcheck_runner=_healthy)
    _, evil_env, payload = _signed_remote_pkg(evil_priv, "op-1", version="2.4.0")

    requested_paths: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        requested_paths.append(req.url.path)
        if req.url.path.endswith("manifest.signed.json"):
            return httpx.Response(200, json=evil_env)
        return httpx.Response(200, content=payload)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(UpdateVerificationError) as exc:
            pull_channel_update(mgr, server_url="https://updates.aegisbox.pt", http_client=client)
    assert exc.value.code == "INVALID_SIGNATURE"
    # Compromised server could NOT cause ANY artifact download request
    assert requested_paths == ["/channels/stable/latest/manifest.signed.json"]
    assert mgr.get_status()["pending"] == []


def test_pull_stages_valid_rejects_tampered_artifact_handles_offline_and_vps_down(tmp_path: Path):
    priv, pub = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("op-1", pub)
    mgr = UpdateManager(tmp_path / "updates", keyring=kr, healthcheck_runner=_healthy)

    # Empty URL -> offline_mode
    assert pull_channel_update(mgr, server_url="")["status"] == "offline_mode"

    # Insecure http:// rejected by default
    with pytest.raises(ValueError):
        pull_channel_update(mgr, server_url="http://updates.aegisbox.pt")

    # VPS down (503) -> graceful vps_unreachable
    with httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(503))) as c_down:
        res_down = pull_channel_update(mgr, server_url="https://updates.aegisbox.pt", http_client=c_down)
        assert res_down["status"] == "vps_unreachable"

    # Valid manifest + valid artifact -> staged (online)
    pkg_id, env, payload = _signed_remote_pkg(priv, "op-1", version="2.3.0")

    def ok_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("manifest.signed.json"):
            return httpx.Response(200, json=env)
        if req.url.path.endswith(f"/packages/{pkg_id}/clauses.json"):
            return httpx.Response(200, content=payload)
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(ok_handler)) as c_ok:
        res_ok = pull_channel_update(mgr, server_url="https://updates.aegisbox.pt", http_client=c_ok)
    assert res_ok["status"] == "staged"
    assert res_ok["staged"]["source"] == "online"
    assert res_ok["staged"]["package_id"] == pkg_id

    # Tampered artifact bytes on server -> rejected, nothing installed
    _, env2, _ = _signed_remote_pkg(priv, "op-1", version="2.3.1", payload=b"ORIGINAL")

    def tamper_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("manifest.signed.json"):
            return httpx.Response(200, json=env2)
        return httpx.Response(200, content=b"TAMPERED_BYTES")

    with httpx.Client(transport=httpx.MockTransport(tamper_handler)) as c_bad:
        with pytest.raises(UpdateVerificationError) as exc:
            pull_channel_update(mgr, server_url="https://updates.aegisbox.pt", http_client=c_bad)
    assert exc.value.code == "ARTIFACT_HASH_MISMATCH"
    assert mgr.get_status()["current_versions"]["content"] == "2.2.0"


def test_ephemeral_wireguard_tunnel_outbound_only_shred_and_api_revoke(tmp_path: Path):
    clock = {"now": datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)}
    audits: list[tuple[str, dict]] = []
    cmds: list[str] = []
    peer_pub_b64 = base64.b64encode(b"\x11" * 32).decode("ascii")

    sup_mgr = SupportSessionManager(tmp_path / "support", now_fn=lambda: clock["now"])
    tun_mgr = EphemeralWireGuardManager(
        tmp_path / "support" / "tunnel",
        rendezvous_endpoint="suporte.aegisbox.pt:51820",
        rendezvous_pubkey=peer_pub_b64,
        command_runner=lambda op, _ctx: cmds.append(op),
        audit_callback=lambda act, _actor, meta: audits.append((act, meta)),
        now_fn=lambda: clock["now"],
    )

    # Cannot open tunnel for non-active session
    with pytest.raises(PermissionError):
        tun_mgr.open_tunnel({"id": "sup-000000000000", "status": "revoked", "expires_at": (clock["now"] + timedelta(minutes=30)).isoformat()})

    # Open tunnel for active consented session
    created = sup_mgr.create_session(ADMIN_ID, ttl_minutes=30, reason="Teste rendezvous")
    sess = created["session"]
    opened = tun_mgr.open_tunnel(sess, actor_id=ADMIN_ID)
    assert opened["outbound_only"] is True
    assert opened["allowed_ips"] == "10.209.0.1/32"
    assert cmds == ["open"]

    conf_text = tun_mgr.conf_path.read_text(encoding="utf-8")
    active_lines = "\n".join(ln for ln in conf_text.splitlines() if ln.strip() and not ln.strip().startswith("#"))
    assert "ListenPort" not in active_lines
    assert "0.0.0.0/0" not in active_lines
    assert "AllowedIPs = 10.209.0.1/32" in active_lines
    assert "PersistentKeepalive = 25" in active_lines
    assert "tailscale" not in conf_text.lower()

    # Private key must NEVER appear in status or audit metadata
    priv_line = [ln for ln in conf_text.splitlines() if ln.startswith("PrivateKey = ")][0]
    priv_val = priv_line.split("=", 1)[1].strip()
    assert priv_val not in json.dumps(tun_mgr.get_status())
    assert priv_val not in json.dumps(audits)

    # Unique keypair per session
    created2 = sup_mgr.create_session(ADMIN_ID, ttl_minutes=30, reason="Segunda sessao")
    opened2 = tun_mgr.open_tunnel(created2["session"], actor_id=ADMIN_ID)
    assert opened2["client_public_key"] != opened["client_public_key"]

    # Expiry shreds private key config file automatically
    clock["now"] += timedelta(minutes=31)
    assert tun_mgr.get_status()["active"] is False
    assert not tun_mgr.conf_path.exists()
    assert any(a == "support_tunnel_expired" for a, _ in audits)

    # API test: revoking session via /api/support/sessions/{id}/revoke closes tunnel
    users = {
        "Bearer tok-admin": {"_id": ADMIN_ID, "role": "ADMIN", "name": "Admin", "email": "admin@ex.pt"},
        "Bearer tok-user": {"_id": USER_ID, "role": "USER", "name": "User", "email": "user@ex.pt"},
    }

    def auth_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(200, json=users[request.headers["authorization"]])
        return httpx.Response(200, json={})

    s = replace(
        Settings.from_env(),
        data_dir=tmp_path / "app_data",
        org_id="aaaabbbbccccddddeeeeffff33334444",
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
    app = create_app(s, transport=httpx.MockTransport(auth_handler), start_worker=False)
    with TestClient(app) as client:
        assert client.get("/api/support/tunnel", headers=_h("tok-user")).status_code == 403
        assert client.post("/api/updates/check-now", headers=_h("tok-user")).status_code == 403
        assert client.post("/api/updates/check-now", headers=_h("tok-admin"), json={}).json()["status"] == "offline_mode"

        cs = client.post("/api/support/sessions", headers=_h("tok-admin"), json={"ttl_minutes": 15, "reason": "API test"})
        sid = cs.json()["session"]["id"]
        app.state.support_tunnel.open_tunnel(
            cs.json()["session"],
            rendezvous_endpoint="suporte.aegisbox.pt:51820",
            rendezvous_pubkey=peer_pub_b64,
            actor_id=ADMIN_ID,
        )
        assert client.get("/api/support/tunnel", headers=_h("tok-admin")).json()["active"] is True

        rev = client.post(f"/api/support/sessions/{sid}/revoke", headers=_h("tok-admin"))
        assert rev.status_code == 200
        assert rev.json()["tunnel"]["closed"] is True
        assert client.get("/api/support/tunnel", headers=_h("tok-admin")).json()["active"] is False
