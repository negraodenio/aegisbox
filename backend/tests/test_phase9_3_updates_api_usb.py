"""Phase 9.3 tests — Admin updates API, RBAC, USB .zip verification/import, schedule/approve, rollback & notices."""
from __future__ import annotations

from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
import zipfile

from fastapi.testclient import TestClient
import httpx

from catalog_support import provision_test_catalog
from test_backend import MUTATION
from talk_to_data.aegisbox.update_manifest import (
    MANIFEST_FILENAME,
    SCHEMA_VERSION,
    TrustedKeyRing,
    compute_file_sha256,
    generate_ed25519_keypair,
    sign_manifest,
)
from talk_to_data.aegisbox.update_manager import UpdateManager, run_healthchecks
from talk_to_data.app import create_app
from talk_to_data.config import Settings

ADMIN_ID = "6750000000000000000000e1"
USER_ID = "6750000000000000000000e2"


def _h(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}", **MUTATION}


def _make_signed_zip(
    tmp_path: Path,
    *,
    priv_b64: str,
    key_id: str,
    version: str = "2.2.1",
    channel: str = "stable",
    rel_path: str = "clauses/rgpd.json",
    payload: bytes = b'{"clauses":["rgpd-v2.2.1"]}',
    tamper_after_sign: bool = False,
    unsigned: bool = False,
) -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        art_tmp = tmp_path / "tmp_art"
        art_tmp.write_bytes(payload)
        sha, size = compute_file_sha256(art_tmp)
        zf.writestr(rel_path, b"TAMPERED!" if tamper_after_sign else payload)
        if not unsigned:
            manifest = {
                "schema_version": SCHEMA_VERSION,
                "package_id": f"usb-content-{version}",
                "package_type": "content",
                "version": version,
                "channel": channel,
                "released_at": "2026-12-29T10:00:00Z",
                "min_source_version": "2.2.0",
                "reboot_required": False,
                "security_critical": False,
                "changelog_pt": f"Atualização de cláusulas para v{version} via USB.",
                "artifacts": [{
                    "name": Path(rel_path).name,
                    "relative_path": rel_path,
                    "kind": "content_bundle",
                    "sha256": sha,
                    "size_bytes": size,
                }],
            }
            env = sign_manifest(manifest, private_key_b64=priv_b64, key_id=key_id)
            zf.writestr(MANIFEST_FILENAME, json.dumps(env, ensure_ascii=False))
    return buf.getvalue()


def test_updates_api_rbac_policy_usb_schedule_approve_and_rollback(tmp_path: Path, monkeypatch):
    priv, pub = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("root-2026", pub)
    kr_path = tmp_path / "keyring.json"
    kr.to_file(kr_path)
    monkeypatch.setenv("AEGISBOX_UPDATE_KEYRING_PATH", str(kr_path))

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
        # 1. USER is strictly forbidden
        assert client.get("/api/updates/status", headers=_h("tok-user")).status_code == 403
        assert client.patch("/api/updates/policy", headers=_h("tok-user"), json={"channel": "beta"}).status_code == 403
        assert client.post(
            "/api/updates/import-usb",
            headers=_h("tok-user"),
            files={"file": ("pkg.zip", b"not-a-zip", "application/zip")},
        ).status_code == 403

        # 2. ADMIN updates policy (channel beta, window mode)
        p_resp = client.patch(
            "/api/updates/policy",
            headers=_h("tok-admin"),
            json={"channel": "beta", "approval_mode": "window", "maintenance_window": "Domingo 03:00"},
        )
        assert p_resp.status_code == 200, p_resp.text
        assert p_resp.json()["channel"] == "beta"
        assert p_resp.json()["maintenance_window"] == "Domingo 03:00"

        # 3. Unsigned & tampered USB zips are rejected
        unsigned_zip = _make_signed_zip(tmp_path, priv_b64=priv, key_id="root-2026", channel="beta", unsigned=True)
        r_uns = client.post("/api/updates/import-usb", headers=_h("tok-admin"), files={"file": ("u.zip", unsigned_zip, "application/zip")})
        assert r_uns.status_code == 400

        tampered_zip = _make_signed_zip(tmp_path, priv_b64=priv, key_id="root-2026", channel="beta", tamper_after_sign=True)
        r_tmp = client.post("/api/updates/import-usb", headers=_h("tok-admin"), files={"file": ("t.zip", tampered_zip, "application/zip")})
        assert r_tmp.status_code == 400

        # Zip path traversal rejected
        bad_buf = BytesIO()
        with zipfile.ZipFile(bad_buf, "w") as zf:
            zf.writestr("../evil.txt", b"BOOM")
        r_trav = client.post("/api/updates/import-usb", headers=_h("tok-admin"), files={"file": ("x.zip", bad_buf.getvalue(), "application/zip")})
        assert r_trav.status_code == 400

        # Wrong channel (stable package on beta box) rejected
        wrong_ch = _make_signed_zip(tmp_path, priv_b64=priv, key_id="root-2026", channel="stable", version="2.2.1")
        r_ch = client.post("/api/updates/import-usb", headers=_h("tok-admin"), files={"file": ("s.zip", wrong_ch, "application/zip")})
        assert r_ch.status_code == 400 and "CHANNEL_MISMATCH" in r_ch.text

        # 4. Valid USB zip -> staged -> scheduled -> approved & applied
        good_zip = _make_signed_zip(tmp_path, priv_b64=priv, key_id="root-2026", channel="beta", version="2.2.1")
        r_ok = client.post("/api/updates/import-usb", headers=_h("tok-admin"), files={"file": ("good.zip", good_zip, "application/zip")})
        assert r_ok.status_code == 200, r_ok.text
        pkg_id = r_ok.json()["staged"]["package_id"]
        assert r_ok.json()["staged"]["source"] == "usb"
        assert "cláusulas" in r_ok.json()["staged"]["changelog_pt"]

        r_sch = client.post(
            f"/api/updates/pending/{pkg_id}/schedule",
            headers=_h("tok-admin"),
            json={"scheduled_for": "Domingo 04:00"},
        )
        assert r_sch.status_code == 200 and r_sch.json()["pending"]["scheduled_for"] == "Domingo 04:00"

        r_app = client.post(f"/api/updates/pending/{pkg_id}/approve", headers=_h("tok-admin"), json={})
        assert r_app.status_code == 200, r_app.text
        assert r_app.json()["status"] == "applied"
        assert r_app.json()["current_version"] == "2.2.1"

        # 5. Simulate broken healthcheck on v2.2.2 -> rolled_back + admin notice + ack
        broken_zip = _make_signed_zip(tmp_path, priv_b64=priv, key_id="root-2026", channel="beta", version="2.2.2")
        r_b = client.post("/api/updates/import-usb", headers=_h("tok-admin"), files={"file": ("b.zip", broken_zip, "application/zip")})
        assert r_b.status_code == 200
        pkg_b = r_b.json()["staged"]["package_id"]
        orig_hc = app.state.update_manager._healthcheck_runner
        app.state.update_manager._healthcheck_runner = lambda: run_healthchecks({
            "api_ok": lambda: (True, "ok"),
            "login_ok": lambda: (True, "ok"),
            "rag_smoke_ok": lambda: (False, "rag failed"),
            "backups_intact": lambda: (True, "ok"),
        })
        try:
            r_rb = client.post(f"/api/updates/pending/{pkg_b}/approve", headers=_h("tok-admin"), json={})
            assert r_rb.status_code == 200
            assert r_rb.json()["status"] == "rolled_back"
            assert r_rb.json()["current_version"] == "2.2.1"
            notice_id = r_rb.json()["notice"]["id"]
        finally:
            app.state.update_manager._healthcheck_runner = orig_hc

        r_ack = client.post(f"/api/updates/notices/{notice_id}/ack", headers=_h("tok-admin"), json={})
        assert r_ack.status_code == 200
        assert all(n["acknowledged"] for n in r_ack.json()["admin_notices"])
