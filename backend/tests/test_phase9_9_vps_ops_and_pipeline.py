"""Phase 9.9 tests — Operator EU VPS ops kit, passphrase Ed25519 key ceremony, beta->stable pipeline."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys

import httpx
import pytest

from talk_to_data.aegisbox.update_manifest import (
    SCHEMA_VERSION,
    TrustedKeyRing,
    compute_file_sha256,
    sign_manifest,
)
from talk_to_data.aegisbox.update_manager import UpdateManager, run_healthchecks
from talk_to_data.aegisbox.update_pull import pull_channel_update


def _load_ops_module(filename: str, mod_name: str):
    here = Path(__file__).resolve()
    candidates = [
        here.parents[3] / "ops-vps" / filename,
        here.parents[2] / "ops-vps" / filename,
        here.parents[4] / "ops-vps" / filename,
    ]
    target = next((p for p in candidates if p.is_file()), None)
    assert target is not None, f"{filename} não encontrado em {candidates}"
    spec = importlib.util.spec_from_file_location(mod_name, target)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod, target.parent


def _build_bundle(bundle_dir: Path, priv_b64: str, key_id: str, *, version: str, channel: str, pkg_id: str) -> Path:
    bundle_dir.mkdir(parents=True, exist_ok=True)
    art = bundle_dir / "clauses.json"
    art.write_text(json.dumps({"v": version, "ch": channel}), encoding="utf-8")
    sha, sz = compute_file_sha256(art)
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
        "changelog_pt": f"Release {version} ({channel})",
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


def test_passphrase_key_ceremony_encrypts_and_signs(tmp_path: Path):
    kc, _ = _load_ops_module("key-ceremony.py", "aegisbox_key_ceremony")
    with pytest.raises(ValueError):
        kc.generate_encrypted_keypair("curta")

    passphrase = "Frase-Forte-Offline-2026!"
    enc_pem, pub_b64 = kc.generate_encrypted_keypair(passphrase)
    assert b"ENCRYPTED PRIVATE KEY" in enc_pem

    pem_path = tmp_path / "op.pem.enc"
    pem_path.write_bytes(enc_pem)

    # Wrong passphrase fails decryption
    with pytest.raises(Exception):
        kc.load_encrypted_private_key_b64(pem_path, "passphrase-errada-1234")

    # Right passphrase decrypts and signs validly
    priv_b64 = kc.load_encrypted_private_key_b64(pem_path, passphrase)
    kr = TrustedKeyRing.from_public_key("op-ceremony-1", pub_b64)
    b = _build_bundle(tmp_path / "b1", priv_b64, "op-ceremony-1", version="2.3.0", channel="beta", pkg_id="beta-2.3.0")
    assert (b / "manifest.signed.json").is_file()
    env = json.loads((b / "manifest.signed.json").read_text(encoding="utf-8"))
    from talk_to_data.aegisbox.update_manifest import canonical_manifest_bytes
    kr.verify_signature(canonical_manifest_bytes(env["manifest"]), env["signature"], env["key_id"])


def test_beta_to_stable_pipeline_and_retention(tmp_path: Path):
    kc, _ = _load_ops_module("key-ceremony.py", "aegisbox_key_ceremony")
    pub_mod, _ = _load_ops_module("publish-release.py", "aegisbox_publish_release")
    enc_pem, pub_b64 = kc.generate_encrypted_keypair("Frase-Pipeline-Seguro-2026!")
    pem_path = tmp_path / "k.pem.enc"
    pem_path.write_bytes(enc_pem)
    priv_b64 = kc.load_encrypted_private_key_b64(pem_path, "Frase-Pipeline-Seguro-2026!")
    kr = TrustedKeyRing.from_public_key("op-1", pub_b64)
    repo_root = tmp_path / "vps_repo"

    b_230 = _build_bundle(tmp_path / "b230", priv_b64, "op-1", version="2.3.0", channel="beta", pkg_id="beta-content-2.3.0")
    s_230 = _build_bundle(tmp_path / "s230", priv_b64, "op-1", version="2.3.0", channel="stable", pkg_id="stable-content-2.3.0")
    s_999 = _build_bundle(tmp_path / "s999", priv_b64, "op-1", version="2.9.9", channel="stable", pkg_id="stable-content-2.9.9")

    # Tests not passed -> blocked
    with pytest.raises(pub_mod.ReleasePipelineError) as exc1:
        pub_mod.publish_to_beta(repo_root, b_230, keyring=kr, tests_passed=False, keep_last=2)
    assert exc1.value.code == "TESTS_REQUIRED"

    # Promote straight to stable without beta -> blocked (BETA_REQUIRED)
    with pytest.raises(pub_mod.ReleasePipelineError) as exc2:
        pub_mod.promote_beta_to_stable(repo_root, s_999, keyring=kr, keep_last=2)
    assert exc2.value.code == "BETA_REQUIRED"

    # Publish 2.3.0 to beta -> promote 2.3.0 to stable -> pull_channel_update works end-to-end
    r_b = pub_mod.publish_to_beta(repo_root, b_230, keyring=kr, tests_passed=True, keep_last=2)
    assert r_b["status"] == "published_beta"
    r_s = pub_mod.promote_beta_to_stable(repo_root, s_230, keyring=kr, keep_last=2)
    assert r_s["status"] == "promoted_stable"

    # Verify pull_channel_update consumes the exact directory layout served by Caddyfile.vps
    def vps_handler(req: httpx.Request) -> httpx.Response:
        rel = req.url.path.lstrip("/")
        fp = repo_root / rel
        if fp.is_file():
            return httpx.Response(200, content=fp.read_bytes())
        return httpx.Response(404)

    mgr = UpdateManager(
        tmp_path / "client_updates",
        keyring=kr,
        healthcheck_runner=lambda: run_healthchecks({k: (lambda: (True, "ok")) for k in ("api_ok", "login_ok", "rag_smoke_ok", "backups_intact")}),
    )
    with httpx.Client(transport=httpx.MockTransport(vps_handler)) as client:
        pulled = pull_channel_update(mgr, server_url="https://updates.aegisbox.pt", http_client=client)
    assert pulled["status"] == "staged"
    assert pulled["staged"]["version"] == "2.3.0"

    # Retention keep_last=2 on beta (publish 2.3.1 and 2.3.2 -> oldest 2.3.0 removed on disk, kept in ledger)
    b_231 = _build_bundle(tmp_path / "b231", priv_b64, "op-1", version="2.3.1", channel="beta", pkg_id="beta-content-2.3.1")
    b_232 = _build_bundle(tmp_path / "b232", priv_b64, "op-1", version="2.3.2", channel="beta", pkg_id="beta-content-2.3.2")
    pub_mod.publish_to_beta(repo_root, b_231, keyring=kr, tests_passed=True, keep_last=2)
    r_b2 = pub_mod.publish_to_beta(repo_root, b_232, keyring=kr, tests_passed=True, keep_last=2)
    assert "beta-content-2.3.0" in r_b2["pruned"]
    assert not (repo_root / "channels" / "beta" / "packages" / "beta-content-2.3.0").exists()
    ledger = json.loads((repo_root / "release_ledger.json").read_text(encoding="utf-8"))
    assert any(e["package_id"] == "beta-content-2.3.0" for e in ledger["releases"])


def test_vps_monitor_and_isolation_guarantees():
    mon, ops_dir = _load_ops_module("vps-monitor.py", "aegisbox_vps_monitor")
    clean = mon.evaluate_vps_health(disk_used_pct=42.0, uptime_seconds=86400, tls_days_remaining=60, endpoint_ok=True)
    assert clean["ok"] is True and clean["alerts"] == []

    bad = mon.evaluate_vps_health(disk_used_pct=91.0, uptime_seconds=3600, tls_days_remaining=10, endpoint_ok=False)
    assert bad["ok"] is False
    assert {a["rule"] for a in bad["alerts"]} == {"vps_disk_high", "vps_tls_expiring", "vps_endpoint_down"}

    # Isolation checks
    harden_txt = (ops_dir / "harden-vps.sh").read_text(encoding="utf-8")
    assert "PasswordAuthentication no" in harden_txt
    assert "51820/udp" in harden_txt
    for f in ops_dir.iterdir():
        if f.is_file() and f.name != "README.md":
            assert "tailscale" not in f.read_text(encoding="utf-8").lower()

    here = Path(__file__).resolve()
    compose_candidates = [
        here.parents[3] / "linux-edition" / "compose.linux.yaml",
        here.parents[2] / "compose.linux.yaml",
        here.parents[4] / "linux-edition" / "compose.linux.yaml",
    ]
    compose_path = next((p for p in compose_candidates if p.is_file()), None)
    assert compose_path is not None
    assert "ops-vps" not in compose_path.read_text(encoding="utf-8").lower()
