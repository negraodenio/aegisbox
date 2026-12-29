"""Phase 9.2 tests — UpdateManager apply by type, pre-update snapshots, healthchecks & automatic rollback."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from talk_to_data.aegisbox.update_manifest import (
    MANIFEST_FILENAME,
    SCHEMA_VERSION,
    TrustedKeyRing,
    UpdateVerificationError,
    compute_file_sha256,
    generate_ed25519_keypair,
    sign_manifest,
)
from talk_to_data.aegisbox.update_manager import UpdateManager, run_healthchecks


def _make_bundle(
    bundle_dir: Path,
    *,
    priv_b64: str,
    key_id: str,
    package_type: str,
    version: str,
    channel: str = "stable",
    security_critical: bool = False,
    rel_path: str,
    payload: bytes,
    artifact_kind: str,
    digest: str | None = None,
) -> Path:
    bundle_dir.mkdir(parents=True, exist_ok=True)
    art_p = bundle_dir / rel_path
    art_p.parent.mkdir(parents=True, exist_ok=True)
    art_p.write_bytes(payload)
    sha, size = compute_file_sha256(art_p)
    entry = {
        "name": art_p.name,
        "relative_path": rel_path,
        "kind": artifact_kind,
        "sha256": sha,
        "size_bytes": size,
    }
    if digest:
        entry["digest"] = digest
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "package_id": f"pkg-{package_type}-{version}",
        "package_type": package_type,
        "version": version,
        "channel": channel,
        "released_at": "2026-12-29T10:00:00Z",
        "min_source_version": "2.2.0",
        "reboot_required": package_type == "stack",
        "security_critical": security_critical,
        "changelog_pt": f"Atualização {package_type} para {version}.",
        "artifacts": [entry],
    }
    env = sign_manifest(manifest, private_key_b64=priv_b64, key_id=key_id)
    (bundle_dir / MANIFEST_FILENAME).write_text(json.dumps(env, ensure_ascii=False, indent=2), encoding="utf-8")
    return bundle_dir


def _healthy_checks():
    return run_healthchecks({
        "api_ok": lambda: (True, "HTTP 200"),
        "login_ok": lambda: (True, "auth ok"),
        "rag_smoke_ok": lambda: (True, "citation ok"),
        "backups_intact": lambda: (True, "sha256 ok"),
    })


def test_separate_apply_content_models_and_stack_with_snapshots_and_audit(tmp_path: Path):
    priv, pub = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("root-2026", pub)
    audits: list[tuple[str, str, dict]] = []
    mgr = UpdateManager(
        tmp_path / "updates",
        keyring=kr,
        healthcheck_runner=_healthy_checks,
        audit_callback=lambda action, actor, meta: audits.append((action, actor, meta)),
    )

    # 1. Content update does NOT touch models/ or stack/
    cb = _make_bundle(
        tmp_path / "b_content", priv_b64=priv, key_id="root-2026",
        package_type="content", version="2.2.1",
        rel_path="clauses/rgpd.json", payload=b'{"v":"2.2.1"}', artifact_kind="content_bundle",
    )
    r1 = mgr.apply_bundle(cb, source="usb", actor_id="admin-1")
    assert r1["status"] == "applied"
    assert r1["current_version"] == "2.2.1"
    assert (mgr.active_dirs["content"] / "clauses" / "rgpd.json").read_bytes() == b'{"v":"2.2.1"}'
    assert not list(mgr.active_dirs["models"].iterdir())
    assert not list(mgr.active_dirs["stack"].iterdir())

    # 2. Models update does NOT touch content/ or stack/
    mb = _make_bundle(
        tmp_path / "b_models", priv_b64=priv, key_id="root-2026",
        package_type="models", version="2.3.0",
        rel_path="amalia.gguf.manifest", payload=b"MODEL-V23", artifact_kind="model_gguf",
    )
    r2 = mgr.apply_bundle(mb, source="online", actor_id="admin-1")
    assert r2["status"] == "applied"
    assert (mgr.active_dirs["models"] / "models.lock.json").is_file()
    assert mgr.get_status()["current_versions"] == {"stack": "2.2.0", "models": "2.3.0", "content": "2.2.1"}

    # 3. Stack update writes pinned Docker digests lockfile
    digest = "sha256:" + "d" * 64
    sb = _make_bundle(
        tmp_path / "b_stack", priv_b64=priv, key_id="root-2026",
        package_type="stack", version="2.4.0",
        rel_path="compose/stack.tar", payload=b"IMG-LAYER", artifact_kind="docker_image", digest=digest,
    )
    r3 = mgr.apply_bundle(sb, source="online", actor_id="admin-1")
    assert r3["status"] == "applied"
    lock = json.loads((mgr.active_dirs["stack"] / "images.lock.json").read_text(encoding="utf-8"))
    assert lock["artifacts"][0]["digest"] == digest
    assert len(mgr.get_status()["snapshots"]) == 3
    assert [a[0] for a in audits] == ["update_applied", "update_applied", "update_applied"]


def test_failed_healthcheck_triggers_automatic_rollback_notice_and_audit(tmp_path: Path):
    priv, pub = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("root-2026", pub)
    audits: list[tuple[str, str, dict]] = []
    rag_healthy = {"ok": True}

    def hc_runner():
        return run_healthchecks({
            "api_ok": lambda: (True, "ok"),
            "login_ok": lambda: (True, "ok"),
            "rag_smoke_ok": lambda: (rag_healthy["ok"], "ok" if rag_healthy["ok"] else "rag timeout"),
            "backups_intact": lambda: (True, "ok"),
        })

    def stack_applier(_verified, _target_dir):
        # Simulate a broken update that breaks the RAG smoke test
        rag_healthy["ok"] = False

    def rollback_hook(_snap_dir, _pkg_type):
        rag_healthy["ok"] = True

    mgr = UpdateManager(
        tmp_path / "updates",
        keyring=kr,
        healthcheck_runner=hc_runner,
        stack_applier=stack_applier,
        rollback_hook=rollback_hook,
        audit_callback=lambda action, actor, meta: audits.append((action, actor, meta)),
    )

    # Seed baseline v2.2.1 content that must survive broken stack update
    ok_c = _make_bundle(
        tmp_path / "c1", priv_b64=priv, key_id="root-2026",
        package_type="content", version="2.2.1",
        rel_path="clauses/base.json", payload=b'{"v":"good"}', artifact_kind="content_bundle",
    )
    assert mgr.apply_bundle(ok_c, actor_id="admin-1")["status"] == "applied"

    # Attempt broken stack v2.5.0 -> RAG fails -> auto rollback to 2.2.0!
    bad_s = _make_bundle(
        tmp_path / "s_bad", priv_b64=priv, key_id="root-2026",
        package_type="stack", version="2.5.0",
        rel_path="compose/bad.tar", payload=b"BROKEN-IMG", artifact_kind="docker_image",
        digest="sha256:" + "e" * 64,
    )
    res = mgr.apply_bundle(bad_s, source="usb", actor_id="admin-1")
    assert res["status"] == "rolled_back"
    assert res["current_version"] == "2.2.0"
    assert "rag_smoke_ok" in res["error"]

    status = mgr.get_status()
    assert status["current_versions"]["stack"] == "2.2.0"
    assert status["current_versions"]["content"] == "2.2.1"
    assert (mgr.active_dirs["content"] / "clauses" / "base.json").read_bytes() == b'{"v":"good"}'
    assert not (mgr.active_dirs["stack"] / "images.lock.json").exists()
    assert len(status["admin_notices"]) == 1
    assert "Rollback automático" in status["admin_notices"][0]["title"]
    assert status["history"][0]["status"] == "rolled_back"
    assert status["history"][0]["post_rollback_health"]["all_passed"] is True
    assert audits[-1][0] == "update_rolled_back"


def test_applier_exception_rolls_back_without_partial_state(tmp_path: Path):
    priv, pub = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("root-2026", pub)

    def crashing_applier(_verified, target_dir: Path):
        (target_dir / "partial.tmp").write_bytes(b"HALF-WRITTEN")
        raise RuntimeError("Disk write failure mid-update")

    mgr = UpdateManager(
        tmp_path / "updates",
        keyring=kr,
        healthcheck_runner=_healthy_checks,
        content_applier=crashing_applier,
    )
    b = _make_bundle(
        tmp_path / "c_crash", priv_b64=priv, key_id="root-2026",
        package_type="content", version="2.2.2",
        rel_path="clauses/new.json", payload=b'{"v":"new"}', artifact_kind="content_bundle",
    )
    res = mgr.apply_bundle(b, actor_id="admin-1")
    assert res["status"] == "rolled_back"
    assert mgr.get_status()["current_versions"]["content"] == "2.2.0"
    assert not (mgr.active_dirs["content"] / "partial.tmp").exists()
    assert not (mgr.active_dirs["content"] / "clauses" / "new.json").exists()


def test_tampered_bundle_rejected_without_touching_state_and_logged(tmp_path: Path):
    priv, pub = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("root-2026", pub)
    audits: list[str] = []
    mgr = UpdateManager(
        tmp_path / "updates",
        keyring=kr,
        healthcheck_runner=_healthy_checks,
        audit_callback=lambda action, _actor, _meta: audits.append(action),
    )
    b = _make_bundle(
        tmp_path / "b_bad", priv_b64=priv, key_id="root-2026",
        package_type="content", version="2.2.1",
        rel_path="clauses/x.json", payload=b"GOOD", artifact_kind="content_bundle",
    )
    (b / "clauses" / "x.json").write_bytes(b"EVIL")
    with pytest.raises(UpdateVerificationError) as exc:
        mgr.apply_bundle(b, source="usb", actor_id="admin-1")
    assert exc.value.code == "ARTIFACT_HASH_MISMATCH"
    assert mgr.get_status()["current_versions"]["content"] == "2.2.0"
    assert mgr.get_status()["history"][0]["status"] == "rejected"
    assert audits == ["update_rejected"]


def test_security_critical_still_respects_manual_approval_and_window(tmp_path: Path):
    priv, pub = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("root-2026", pub)
    mgr = UpdateManager(tmp_path / "updates", keyring=kr, healthcheck_runner=_healthy_checks)
    mgr.set_policy(approval_mode="window", maintenance_window="Sun 03:00", actor_id="admin-1")

    crit = _make_bundle(
        tmp_path / "crit", priv_b64=priv, key_id="root-2026",
        package_type="content", version="2.2.1", security_critical=True,
        rel_path="clauses/sec.json", payload=b'{"sec":true}', artifact_kind="content_bundle",
    )
    staged = mgr.stage_bundle(crit, source="online", actor_id="scheduler")
    assert staged["status"] == "pending_window"
    assert staged["scheduled_for"] == "Sun 03:00"
    # NOT auto-installed without approval!
    assert mgr.get_status()["current_versions"]["content"] == "2.2.0"

    mgr.schedule_pending(staged["package_id"], "Sun 04:00", actor_id="admin-1")
    applied = mgr.approve_and_apply(staged["package_id"], actor_id="admin-1")
    assert applied["status"] == "applied"
    assert mgr.get_status()["current_versions"]["content"] == "2.2.1"
    assert mgr.get_status()["pending"] == []


def test_key_rotation_through_update_manager_persists_new_keyring(tmp_path: Path):
    old_priv, old_pub = generate_ed25519_keypair()
    new_priv, new_pub = generate_ed25519_keypair()
    kr = TrustedKeyRing.from_public_key("key-2026", old_pub)
    mgr = UpdateManager(tmp_path / "updates", keyring=kr, healthcheck_runner=_healthy_checks)

    rot_dir = tmp_path / "rot"
    rot_dir.mkdir()
    rot_manifest = {
        "schema_version": SCHEMA_VERSION,
        "package_id": "rot-2027",
        "package_type": "key_rotation",
        "version": "2.2.1",
        "channel": "stable",
        "released_at": "2026-12-29T10:00:00Z",
        "min_source_version": "2.2.0",
        "reboot_required": False,
        "security_critical": True,
        "changelog_pt": "Rotação de chave.",
        "artifacts": [],
        "key_rotation": {
            "old_key_id": "key-2026",
            "new_key_id": "key-2027",
            "new_public_key_b64": new_pub,
            "retire_old_key": True,
        },
    }
    (rot_dir / MANIFEST_FILENAME).write_text(
        json.dumps(sign_manifest(rot_manifest, private_key_b64=old_priv, key_id="key-2026")),
        encoding="utf-8",
    )
    res = mgr.apply_bundle(rot_dir, actor_id="admin-1")
    assert res["status"] == "key_rotated"

    # Reload manager from disk -> new keyring persisted
    mgr2 = UpdateManager(tmp_path / "updates", healthcheck_runner=_healthy_checks)
    assert mgr2.keyring.active_key_ids() == ["key-2027"]
    b_new = _make_bundle(
        tmp_path / "b_new", priv_b64=new_priv, key_id="key-2027",
        package_type="content", version="2.2.2",
        rel_path="clauses/ok.json", payload=b'{"ok":true}', artifact_kind="content_bundle",
    )
    assert mgr2.apply_bundle(b_new, actor_id="admin-1")["status"] == "applied"
