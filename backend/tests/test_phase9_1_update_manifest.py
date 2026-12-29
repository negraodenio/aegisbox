"""Phase 9.1 tests — Signed update manifest, Ed25519 + SHA-256 verification, channels, downgrade & key rotation."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from talk_to_data.aegisbox.update_manifest import (
    MANIFEST_FILENAME,
    SCHEMA_VERSION,
    TrustedKeyRing,
    UpdateVerificationError,
    compute_file_sha256,
    generate_ed25519_keypair,
    sign_manifest,
    verify_update_bundle,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
SIGN_CLI = REPO_ROOT / "linux-edition" / "scripts" / "sign-update-package.py"


def _build_bundle(
    bundle_dir: Path,
    *,
    priv_b64: str,
    key_id: str,
    package_type: str = "content",
    version: str = "2.2.1",
    channel: str = "stable",
    min_source_version: str = "2.2.0",
    rel_path: str = "templates/clausulas_v2.json",
    payload: bytes = b'{"clauses":["rgpd-v2"]}',
    artifact_kind: str = "content_bundle",
    digest: str | None = None,
) -> Path:
    bundle_dir.mkdir(parents=True, exist_ok=True)
    art_path = bundle_dir / rel_path
    art_path.parent.mkdir(parents=True, exist_ok=True)
    art_path.write_bytes(payload)
    sha_hex, size_b = compute_file_sha256(art_path)
    art_entry = {
        "name": art_path.name,
        "relative_path": rel_path,
        "kind": artifact_kind,
        "sha256": sha_hex,
        "size_bytes": size_b,
    }
    if digest is not None:
        art_entry["digest"] = digest
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "package_id": f"aegisbox-{package_type}-{version}",
        "package_type": package_type,
        "version": version,
        "channel": channel,
        "released_at": "2026-12-29T10:00:00Z",
        "min_source_version": min_source_version,
        "reboot_required": package_type == "stack",
        "security_critical": False,
        "changelog_pt": "Atualização de cláusulas PT/UE verificada.",
        "artifacts": [art_entry],
    }
    env = sign_manifest(manifest, private_key_b64=priv_b64, key_id=key_id)
    (bundle_dir / MANIFEST_FILENAME).write_text(json.dumps(env, ensure_ascii=False, indent=2), encoding="utf-8")
    return bundle_dir


def test_valid_bundles_online_and_usb_for_all_package_types(tmp_path: Path):
    priv, pub = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("aegis-root-2026", pub)
    curr = {"stack": "2.2.0", "models": "2.2.0", "content": "2.2.0"}

    # Content bundle (online & usb)
    cb = _build_bundle(tmp_path / "content", priv_b64=priv, key_id="aegis-root-2026", package_type="content")
    res_on = verify_update_bundle(cb, keyring=kr, box_channel="stable", current_versions=curr, source="online")
    res_usb = verify_update_bundle(cb, keyring=kr, box_channel="stable", current_versions=curr, source="usb")
    assert res_on["verified"] is True and res_on["source"] == "online"
    assert res_usb["verified"] is True and res_usb["source"] == "usb"
    assert res_on["manifest_sha256"] == res_usb["manifest_sha256"]

    # Models bundle
    mb = _build_bundle(
        tmp_path / "models", priv_b64=priv, key_id="aegis-root-2026",
        package_type="models", version="2.3.0-beta.1", channel="beta",
        rel_path="models/amalia-q5.gguf", artifact_kind="model_gguf", payload=b"GGUF-PLACEHOLDER",
    )
    res_m = verify_update_bundle(mb, keyring=kr, box_channel="beta", current_versions=curr, source="usb")
    assert res_m["verified"] is True and res_m["channel"] == "beta"

    # Stack bundle with pinned Docker digest
    sb = _build_bundle(
        tmp_path / "stack", priv_b64=priv, key_id="aegis-root-2026",
        package_type="stack", version="2.2.2", rel_path="images/api.tar",
        artifact_kind="docker_image", payload=b"OCI-IMAGE-LAYER",
        digest="sha256:" + "a" * 64,
    )
    res_s = verify_update_bundle(sb, keyring=kr, box_channel="stable", current_versions=curr)
    assert res_s["verified"] is True and res_s["reboot_required"] is True

    # Docker image WITHOUT pinned digest must be rejected
    with pytest.raises(UpdateVerificationError) as exc:
        _build_bundle(
            tmp_path / "stack_bad", priv_b64=priv, key_id="aegis-root-2026",
            package_type="stack", version="2.2.2", rel_path="images/api.tar",
            artifact_kind="docker_image", payload=b"OCI", digest=None,
        )
    assert exc.value.code == "INVALID_SCHEMA"


def test_invalid_signature_tampered_manifest_and_unknown_key_rejected(tmp_path: Path):
    priv, pub = generate_ed25519_keypair()
    other_priv, _ = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("aegis-root-2026", pub)
    curr = {"stack": "2.2.0", "content": "2.2.0"}

    # Wrong private key claiming trusted key_id
    b_bad = _build_bundle(tmp_path / "bad_sig", priv_b64=other_priv, key_id="aegis-root-2026")
    with pytest.raises(UpdateVerificationError) as exc:
        verify_update_bundle(b_bad, keyring=kr, box_channel="stable", current_versions=curr)
    assert exc.value.code == "INVALID_SIGNATURE"

    # Unknown key_id
    b_unk = _build_bundle(tmp_path / "unk_key", priv_b64=other_priv, key_id="attacker-key-1")
    with pytest.raises(UpdateVerificationError) as exc:
        verify_update_bundle(b_unk, keyring=kr, box_channel="stable", current_versions=curr)
    assert exc.value.code == "UNKNOWN_KEY"

    # Valid signature then manifest tampered on disk
    b_tamper = _build_bundle(tmp_path / "tamper_manifest", priv_b64=priv, key_id="aegis-root-2026")
    mp = b_tamper / MANIFEST_FILENAME
    env = json.loads(mp.read_text(encoding="utf-8"))
    env["manifest"]["changelog_pt"] = "Texto adulterado!"
    mp.write_text(json.dumps(env), encoding="utf-8")
    with pytest.raises(UpdateVerificationError) as exc:
        verify_update_bundle(b_tamper, keyring=kr, box_channel="stable", current_versions=curr)
    assert exc.value.code == "INVALID_SIGNATURE"


def test_tampered_missing_artifact_and_path_traversal_rejected(tmp_path: Path):
    priv, pub = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("aegis-root-2026", pub)
    curr = {"stack": "2.2.0", "content": "2.2.0"}

    # Tampered artifact bytes (same length -> hash mismatch; diff length -> size mismatch)
    b_hash = _build_bundle(tmp_path / "bad_hash", priv_b64=priv, key_id="aegis-root-2026", payload=b"AAAA")
    (b_hash / "templates" / "clausulas_v2.json").write_bytes(b"BBBB")
    with pytest.raises(UpdateVerificationError) as exc:
        verify_update_bundle(b_hash, keyring=kr, box_channel="stable", current_versions=curr, source="usb")
    assert exc.value.code == "ARTIFACT_HASH_MISMATCH"

    # Missing artifact
    b_miss = _build_bundle(tmp_path / "miss", priv_b64=priv, key_id="aegis-root-2026")
    (b_miss / "templates" / "clausulas_v2.json").unlink()
    with pytest.raises(UpdateVerificationError) as exc:
        verify_update_bundle(b_miss, keyring=kr, box_channel="stable", current_versions=curr)
    assert exc.value.code == "ARTIFACT_MISSING"

    # Path traversal in relative_path (signed to ensure verifier blocks even signed traversal)
    b_trav = tmp_path / "trav"
    b_trav.mkdir(parents=True)
    bad_manifest = {
        "schema_version": SCHEMA_VERSION,
        "package_id": "aegisbox-content-2.2.1",
        "package_type": "content",
        "version": "2.2.1",
        "channel": "stable",
        "released_at": "2026-12-29T10:00:00Z",
        "min_source_version": "2.2.0",
        "reboot_required": False,
        "security_critical": False,
        "changelog_pt": "Teste path traversal.",
        "artifacts": [{
            "name": "evil.txt",
            "relative_path": "../outside.txt",
            "kind": "content_bundle",
            "sha256": "0" * 64,
            "size_bytes": 1,
        }],
    }
    env = sign_manifest(bad_manifest, private_key_b64=priv, key_id="aegis-root-2026")
    (b_trav / MANIFEST_FILENAME).write_text(json.dumps(env), encoding="utf-8")
    with pytest.raises(UpdateVerificationError) as exc:
        verify_update_bundle(b_trav, keyring=kr, box_channel="stable", current_versions=curr)
    assert exc.value.code == "PATH_TRAVERSAL"

    # Optional symlink check (skipped only if OS disallows unprivileged symlinks on Windows)
    outside = tmp_path / "secret.txt"
    outside.write_bytes(b"DATA")
    b_sym = _build_bundle(tmp_path / "sym", priv_b64=priv, key_id="aegis-root-2026", payload=b"DATA")
    target = b_sym / "templates" / "clausulas_v2.json"
    target.unlink()
    try:
        os.symlink(outside, target)
    except OSError:
        pass
    else:
        with pytest.raises(UpdateVerificationError) as exc:
            verify_update_bundle(b_sym, keyring=kr, box_channel="stable", current_versions=curr)
        assert exc.value.code == "PATH_TRAVERSAL"


def test_channel_mismatch_min_source_and_downgrade_policy(tmp_path: Path):
    priv, pub = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("aegis-root-2026", pub)
    curr = {"stack": "2.2.0", "content": "2.2.5"}

    # Channel mismatch: beta package on stable box
    b_beta = _build_bundle(tmp_path / "beta", priv_b64=priv, key_id="aegis-root-2026", channel="beta", version="2.3.0")
    with pytest.raises(UpdateVerificationError) as exc:
        verify_update_bundle(b_beta, keyring=kr, box_channel="stable", current_versions=curr)
    assert exc.value.code == "CHANNEL_MISMATCH"

    # Min source version unmet
    b_min = _build_bundle(
        tmp_path / "minver", priv_b64=priv, key_id="aegis-root-2026",
        version="2.3.0", min_source_version="2.4.0",
    )
    with pytest.raises(UpdateVerificationError) as exc:
        verify_update_bundle(b_min, keyring=kr, box_channel="stable", current_versions=curr)
    assert exc.value.code == "MIN_SOURCE_VERSION_UNMET"

    # Downgrade rejected normally, allowed ONLY for internal rollback
    b_old = _build_bundle(tmp_path / "downgrade", priv_b64=priv, key_id="aegis-root-2026", version="2.2.1")
    with pytest.raises(UpdateVerificationError) as exc:
        verify_update_bundle(b_old, keyring=kr, box_channel="stable", current_versions=curr)
    assert exc.value.code == "DOWNGRADE_REJECTED"
    rb_ok = verify_update_bundle(
        b_old, keyring=kr, box_channel="stable", current_versions=curr, allow_internal_rollback=True,
    )
    assert rb_ok["verified"] is True and rb_ok["allow_internal_rollback"] is True

    # Already installed rejected
    b_same = _build_bundle(tmp_path / "same", priv_b64=priv, key_id="aegis-root-2026", version="2.2.5")
    with pytest.raises(UpdateVerificationError) as exc:
        verify_update_bundle(b_same, keyring=kr, box_channel="stable", current_versions=curr)
    assert exc.value.code == "ALREADY_INSTALLED"


def test_signed_key_rotation_retires_old_key_and_accepts_new_key(tmp_path: Path):
    old_priv, old_pub = generate_ed25519_keypair()
    new_priv, new_pub = generate_ed25519_keypair()
    rogue_priv, _ = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("key-2026", old_pub)
    curr = {"stack": "2.2.0", "content": "2.2.0"}

    rot_manifest = {
        "schema_version": SCHEMA_VERSION,
        "package_id": "key-rotation-2027",
        "package_type": "key_rotation",
        "version": "2.2.1",
        "channel": "stable",
        "released_at": "2026-12-29T10:00:00Z",
        "min_source_version": "2.2.0",
        "reboot_required": False,
        "security_critical": True,
        "changelog_pt": "Rotação de chave Ed25519.",
        "artifacts": [],
        "key_rotation": {
            "old_key_id": "key-2026",
            "new_key_id": "key-2027",
            "new_public_key_b64": new_pub,
            "retire_old_key": True,
        },
    }

    # Rogue signature on rotation rejected
    bad_rot = tmp_path / "bad_rot"
    bad_rot.mkdir()
    (bad_rot / MANIFEST_FILENAME).write_text(
        json.dumps(sign_manifest(rot_manifest, private_key_b64=rogue_priv, key_id="key-2026")),
        encoding="utf-8",
    )
    with pytest.raises(UpdateVerificationError) as exc:
        verify_update_bundle(bad_rot, keyring=kr, box_channel="stable", current_versions=curr)
    assert exc.value.code == "INVALID_SIGNATURE"

    # Legitimate rotation signed by old key accepted and retires old key
    ok_rot = tmp_path / "ok_rot"
    ok_rot.mkdir()
    (ok_rot / MANIFEST_FILENAME).write_text(
        json.dumps(sign_manifest(rot_manifest, private_key_b64=old_priv, key_id="key-2026")),
        encoding="utf-8",
    )
    ver_rot = verify_update_bundle(ok_rot, keyring=kr, box_channel="stable", current_versions=curr)
    rot_res = kr.apply_key_rotation(ver_rot)
    assert rot_res["active_key_ids"] == ["key-2027"]

    # Old key is now retired -> rejected
    b_old_k = _build_bundle(tmp_path / "old_k", priv_b64=old_priv, key_id="key-2026", version="2.2.2")
    with pytest.raises(UpdateVerificationError) as exc:
        verify_update_bundle(b_old_k, keyring=kr, box_channel="stable", current_versions=curr)
    assert exc.value.code == "RETIRED_KEY"

    # New key is trusted -> accepted
    b_new_k = _build_bundle(tmp_path / "new_k", priv_b64=new_priv, key_id="key-2027", version="2.2.2")
    assert verify_update_bundle(b_new_k, keyring=kr, box_channel="stable", current_versions=curr)["verified"] is True


def test_offline_signing_cli_keygen_sign_verify(tmp_path: Path):
    priv_path = tmp_path / "keys" / "dev.ed25519.key"
    kr_path = tmp_path / "keys" / "keyring.json"
    bundle = tmp_path / "pkg"
    (bundle / "templates").mkdir(parents=True)
    (bundle / "templates" / "dpa.md").write_text("# DPA v2\n", encoding="utf-8")

    r_gen = subprocess.run(
        [sys.executable, str(SIGN_CLI), "keygen", "--key-id", "cli-2026", "--private-key", str(priv_path), "--keyring", str(kr_path)],
        capture_output=True, text=True, check=False,
    )
    assert r_gen.returncode == 0, r_gen.stderr

    r_sign = subprocess.run(
        [
            sys.executable, str(SIGN_CLI), "sign",
            "--bundle-dir", str(bundle), "--key-id", "cli-2026", "--private-key", str(priv_path),
            "--package-id", "content-2.2.1", "--package-type", "content", "--version", "2.2.1",
            "--channel", "stable", "--changelog-pt", "Atualização de minuta DPA.",
            "--artifact", "content_bundle:templates/dpa.md",
        ],
        capture_output=True, text=True, check=False,
    )
    assert r_sign.returncode == 0, r_sign.stderr

    r_ver = subprocess.run(
        [
            sys.executable, str(SIGN_CLI), "verify",
            "--bundle-dir", str(bundle), "--keyring", str(kr_path),
            "--channel", "stable", "--source", "usb",
            "--current-versions", json.dumps({"stack": "2.2.0", "content": "2.2.0"}),
        ],
        capture_output=True, text=True, check=False,
    )
    assert r_ver.returncode == 0, r_ver.stderr
    assert json.loads(r_ver.stdout)["verified"] is True
