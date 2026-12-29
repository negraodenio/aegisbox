#!/usr/bin/env python3
"""Offline Ed25519 update-signing CLI for AegisBox Europe (Phase 9.1).

Run ONLY on the operator's signing machine (never place private keys inside the Git repo).
Subcommands:
  keygen      Generate an Ed25519 private key + public keyring JSON file.
  sign        Compute artifact SHA-256/sizes and write manifest.signed.json.
  verify      Verify a bundle directory against a public keyring JSON file.
  rotate-key  Create a signed `key_rotation` package signed by the old active key.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

# Allow running directly from repo root or scripts/
HERE = Path(__file__).resolve()
for cand in (HERE.parents[1] / "backend", HERE.parents[2] / "talk-to-data-integrado" / "talk-to-data-integrado" / "backend"):
    if cand.is_dir() and str(cand) not in sys.path:
        sys.path.insert(0, str(cand))

from talk_to_data.aegisbox.update_manifest import (  # noqa: E402
    MANIFEST_FILENAME,
    SCHEMA_VERSION,
    TrustedKeyRing,
    UpdateVerificationError,
    compute_file_sha256,
    generate_ed25519_keypair,
    sign_manifest,
    verify_update_bundle,
)


def _cmd_keygen(args: argparse.Namespace) -> int:
    priv_b64, pub_b64 = generate_ed25519_keypair()
    priv_path = Path(args.private_key)
    priv_path.parent.mkdir(parents=True, exist_ok=True)
    priv_path.write_text(priv_b64 + "\n", encoding="utf-8")
    try:
        priv_path.chmod(0o600)
    except OSError:
        pass
    keyring = TrustedKeyRing.from_public_key(args.key_id, pub_b64)
    keyring_path = Path(args.keyring)
    keyring.to_file(keyring_path)
    print(json.dumps({
        "key_id": args.key_id,
        "private_key": str(priv_path),
        "keyring": str(keyring_path),
        "warning": "Guarde a chave privada fora do repositório e fora das caixas dos clientes.",
    }, ensure_ascii=False, indent=2))
    return 0


def _parse_artifact_spec(bundle_dir: Path, spec: str) -> dict[str, Any]:
    """Parse kind:relative_path[:digest] into a verified artifact entry."""
    parts = spec.split(":", 2)
    if len(parts) < 2:
        raise ValueError(f"Especificação de artefacto inválida: '{spec}' (use kind:rel_path[:sha256:...]).")
    kind, rel_path = parts[0].strip(), parts[1].strip()
    digest = parts[2].strip() if len(parts) == 3 else ""
    fpath = bundle_dir / rel_path
    if not fpath.is_file():
        raise FileNotFoundError(f"Artefacto não encontrado: '{fpath}'.")
    sha256_hex, size_b = compute_file_sha256(fpath)
    entry: dict[str, Any] = {
        "name": fpath.name,
        "relative_path": rel_path.replace("\\", "/"),
        "kind": kind,
        "sha256": sha256_hex,
        "size_bytes": size_b,
    }
    if digest:
        entry["digest"] = digest
    return entry


def _cmd_sign(args: argparse.Namespace) -> int:
    bundle_dir = Path(args.bundle_dir)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    priv_b64 = Path(args.private_key).read_text(encoding="utf-8").strip()
    artifacts = [_parse_artifact_spec(bundle_dir, spec) for spec in (args.artifact or [])]
    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "package_id": args.package_id,
        "package_type": args.package_type,
        "version": args.version,
        "channel": args.channel,
        "released_at": datetime.now(timezone.utc).isoformat(),
        "min_source_version": args.min_source_version,
        "reboot_required": bool(args.reboot_required),
        "security_critical": bool(args.security_critical),
        "changelog_pt": args.changelog_pt,
        "artifacts": artifacts,
    }
    envelope = sign_manifest(manifest, private_key_b64=priv_b64, key_id=args.key_id)
    out = bundle_dir / MANIFEST_FILENAME
    out.write_text(json.dumps(envelope, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"signed_manifest": str(out), "package_id": args.package_id, "version": args.version}, indent=2))
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    keyring = TrustedKeyRing.from_file(Path(args.keyring))
    current = json.loads(args.current_versions) if args.current_versions else {}
    res = verify_update_bundle(
        Path(args.bundle_dir),
        keyring=keyring,
        box_channel=args.channel,
        current_versions=current,
        allow_internal_rollback=bool(args.allow_internal_rollback),
        source=args.source,
    )
    print(json.dumps({
        "verified": res["verified"],
        "package_id": res["package_id"],
        "package_type": res["package_type"],
        "version": res["version"],
        "channel": res["channel"],
        "key_id": res["key_id"],
        "source": res["source"],
        "artifacts_verified": len(res["artifacts"]),
    }, ensure_ascii=False, indent=2))
    return 0


def _cmd_rotate(args: argparse.Namespace) -> int:
    bundle_dir = Path(args.bundle_dir)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    old_priv_b64 = Path(args.old_private_key).read_text(encoding="utf-8").strip()
    new_keyring = TrustedKeyRing.from_file(Path(args.new_keyring))
    if args.new_key_id not in new_keyring.keys:
        raise ValueError(f"new_key_id '{args.new_key_id}' não encontrado em '{args.new_keyring}'.")
    new_pub_b64 = new_keyring.keys[args.new_key_id]["public_key_b64"]
    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "package_id": f"key-rotation-{args.new_key_id}",
        "package_type": "key_rotation",
        "version": args.version,
        "channel": args.channel,
        "released_at": datetime.now(timezone.utc).isoformat(),
        "min_source_version": args.min_source_version,
        "reboot_required": False,
        "security_critical": True,
        "changelog_pt": f"Rotação oficial da chave de assinatura de atualizações ({args.old_key_id} -> {args.new_key_id}).",
        "artifacts": [],
        "key_rotation": {
            "old_key_id": args.old_key_id,
            "new_key_id": args.new_key_id,
            "new_public_key_b64": new_pub_b64,
            "retire_old_key": not args.keep_old_key,
        },
    }
    envelope = sign_manifest(manifest, private_key_b64=old_priv_b64, key_id=args.old_key_id)
    out = bundle_dir / MANIFEST_FILENAME
    out.write_text(json.dumps(envelope, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"rotation_manifest": str(out), "old_key_id": args.old_key_id, "new_key_id": args.new_key_id}, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="AegisBox offline Ed25519 update-signing tool.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_gen = sub.add_parser("keygen")
    p_gen.add_argument("--key-id", required=True)
    p_gen.add_argument("--private-key", required=True)
    p_gen.add_argument("--keyring", required=True)
    p_gen.set_defaults(func=_cmd_keygen)

    p_sign = sub.add_parser("sign")
    p_sign.add_argument("--bundle-dir", required=True)
    p_sign.add_argument("--key-id", required=True)
    p_sign.add_argument("--private-key", required=True)
    p_sign.add_argument("--package-id", required=True)
    p_sign.add_argument("--package-type", choices=("stack", "models", "content"), required=True)
    p_sign.add_argument("--version", required=True)
    p_sign.add_argument("--channel", choices=("stable", "beta"), default="stable")
    p_sign.add_argument("--min-source-version", default="2.2.0")
    p_sign.add_argument("--changelog-pt", required=True)
    p_sign.add_argument("--reboot-required", action="store_true")
    p_sign.add_argument("--security-critical", action="store_true")
    p_sign.add_argument("--artifact", action="append", default=[], help="kind:rel_path[:sha256:...]")
    p_sign.set_defaults(func=_cmd_sign)

    p_ver = sub.add_parser("verify")
    p_ver.add_argument("--bundle-dir", required=True)
    p_ver.add_argument("--keyring", required=True)
    p_ver.add_argument("--channel", choices=("stable", "beta"), default="stable")
    p_ver.add_argument("--current-versions", default="{}")
    p_ver.add_argument("--source", choices=("online", "usb"), default="online")
    p_ver.add_argument("--allow-internal-rollback", action="store_true")
    p_ver.set_defaults(func=_cmd_verify)

    p_rot = sub.add_parser("rotate-key")
    p_rot.add_argument("--bundle-dir", required=True)
    p_rot.add_argument("--old-key-id", required=True)
    p_rot.add_argument("--old-private-key", required=True)
    p_rot.add_argument("--new-key-id", required=True)
    p_rot.add_argument("--new-keyring", required=True)
    p_rot.add_argument("--version", default="2.2.1")
    p_rot.add_argument("--channel", choices=("stable", "beta"), default="stable")
    p_rot.add_argument("--min-source-version", default="2.2.0")
    p_rot.add_argument("--keep-old-key", action="store_true")
    p_rot.set_defaults(func=_cmd_rotate)

    args = parser.parse_args()
    try:
        return args.func(args)
    except UpdateVerificationError as exc:
        print(json.dumps({"verified": False, "code": exc.code, "error": exc.message}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
