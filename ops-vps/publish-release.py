#!/usr/bin/env python3
"""Deterministic beta -> stable signed release publisher with retention (Phase 9.9).

Guarantees:
- Nothing reaches `beta` without `tests_passed=True` AND valid Ed25519 + SHA-256 verification.
- Nothing reaches `stable` without having ALREADY been published & verified in `beta`
  for the same `(package_type, version)` (`BETA_REQUIRED`).
- Retains the last `keep_last` package directories per channel for rollback/audit while
  preserving the full immutable history in `release_ledger.json`.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
from typing import Any

HERE = Path(__file__).resolve()
for cand in (HERE.parents[1] / "backend", HERE.parents[2] / "talk-to-data-integrado" / "talk-to-data-integrado" / "backend"):
    if cand.is_dir() and str(cand) not in sys.path:
        sys.path.insert(0, str(cand))

from talk_to_data.aegisbox.update_manifest import (  # noqa: E402
    MANIFEST_FILENAME,
    TrustedKeyRing,
    verify_update_bundle,
)


class ReleasePipelineError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ledger_path(repo_root: Path) -> Path:
    return Path(repo_root) / "release_ledger.json"


def _load_ledger(repo_root: Path) -> dict[str, Any]:
    lp = _ledger_path(repo_root)
    if not lp.is_file():
        return {"schema_version": "1.0", "releases": []}
    return json.loads(lp.read_text(encoding="utf-8"))


def _save_ledger(repo_root: Path, ledger: dict[str, Any]) -> None:
    lp = _ledger_path(repo_root)
    lp.parent.mkdir(parents=True, exist_ok=True)
    tmp = lp.with_suffix(".tmp")
    tmp.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(lp)


def _prune_channel_packages(repo_root: Path, channel: str, ledger: dict[str, Any], keep_last: int) -> list[str]:
    if keep_last < 1:
        raise ValueError("keep_last deve ser >= 1.")
    ch_entries = [r for r in ledger.get("releases", []) if r.get("channel") == channel]
    keep_ids = {r["package_id"] for r in ch_entries[:keep_last]}
    pkg_root = Path(repo_root) / "channels" / channel / "packages"
    removed: list[str] = []
    if pkg_root.is_dir():
        for child in sorted(pkg_root.iterdir()):
            if child.is_dir() and child.name not in keep_ids:
                shutil.rmtree(child)
                removed.append(child.name)
    return removed


def _copy_verified_bundle(bundle_dir: Path, repo_root: Path, channel: str, pkg_id: str) -> Path:
    ch_dir = Path(repo_root) / "channels" / channel
    dest_pkg = ch_dir / "packages" / pkg_id
    latest_dir = ch_dir / "latest"
    latest_dir.mkdir(parents=True, exist_ok=True)
    if dest_pkg.exists():
        shutil.rmtree(dest_pkg)
    dest_pkg.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(Path(bundle_dir), dest_pkg)
    shutil.copy2(dest_pkg / MANIFEST_FILENAME, latest_dir / MANIFEST_FILENAME)
    return dest_pkg


def publish_to_beta(
    repo_root: Path,
    bundle_dir: Path,
    *,
    keyring: TrustedKeyRing,
    tests_passed: bool,
    keep_last: int = 5,
) -> dict[str, Any]:
    if not tests_passed:
        raise ReleasePipelineError("TESTS_REQUIRED", "Publicação em beta bloqueada: os testes têm de estar aprovados.")
    verified = verify_update_bundle(
        Path(bundle_dir),
        keyring=keyring,
        box_channel="beta",
        current_versions={"stack": "999.0.0"},
        allow_internal_rollback=True,
        source="online",
    )
    pkg_id = verified["package_id"]
    dest = _copy_verified_bundle(bundle_dir, repo_root, "beta", pkg_id)
    ledger = _load_ledger(repo_root)
    entry = {
        "channel": "beta",
        "package_id": pkg_id,
        "package_type": verified["package_type"],
        "version": verified["version"],
        "manifest_sha256": verified["manifest_sha256"],
        "key_id": verified["key_id"],
        "published_at": _utcnow(),
    }
    ledger["releases"].insert(0, entry)
    _save_ledger(repo_root, ledger)
    pruned = _prune_channel_packages(repo_root, "beta", ledger, keep_last)
    return {"status": "published_beta", "package_dir": str(dest), "entry": entry, "pruned": pruned}


def promote_beta_to_stable(
    repo_root: Path,
    stable_bundle_dir: Path,
    *,
    keyring: TrustedKeyRing,
    keep_last: int = 5,
) -> dict[str, Any]:
    verified = verify_update_bundle(
        Path(stable_bundle_dir),
        keyring=keyring,
        box_channel="stable",
        current_versions={"stack": "999.0.0"},
        allow_internal_rollback=True,
        source="online",
    )
    ledger = _load_ledger(repo_root)
    seen_in_beta = any(
        r.get("channel") == "beta"
        and r.get("package_type") == verified["package_type"]
        and r.get("version") == verified["version"]
        for r in ledger.get("releases", [])
    )
    if not seen_in_beta:
        raise ReleasePipelineError(
            "BETA_REQUIRED",
            f"Promoção bloqueada: '{verified['package_type']} {verified['version']}' nunca foi publicado/validado em beta.",
        )
    pkg_id = verified["package_id"]
    dest = _copy_verified_bundle(stable_bundle_dir, repo_root, "stable", pkg_id)
    entry = {
        "channel": "stable",
        "package_id": pkg_id,
        "package_type": verified["package_type"],
        "version": verified["version"],
        "manifest_sha256": verified["manifest_sha256"],
        "key_id": verified["key_id"],
        "promoted_from": "beta",
        "published_at": _utcnow(),
    }
    ledger["releases"].insert(0, entry)
    _save_ledger(repo_root, ledger)
    pruned = _prune_channel_packages(repo_root, "stable", ledger, keep_last)
    return {"status": "promoted_stable", "package_dir": str(dest), "entry": entry, "pruned": pruned}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AegisBox beta -> stable release pipeline")
    parser.add_argument("--repo-root", required=True)
    sub = parser.add_subparsers(dest="cmd", required=True)

    pb = sub.add_parser("beta")
    pb.add_argument("--bundle-dir", required=True)
    pb.add_argument("--keyring", required=True)
    pb.add_argument("--tests-passed", action="store_true")
    pb.add_argument("--keep-last", type=int, default=5)

    ps = sub.add_parser("promote-stable")
    ps.add_argument("--bundle-dir", required=True)
    ps.add_argument("--keyring", required=True)
    ps.add_argument("--keep-last", type=int, default=5)

    sub.add_parser("status")

    args = parser.parse_args(argv)
    root = Path(args.repo_root)
    if args.cmd == "beta":
        res = publish_to_beta(
            root,
            Path(args.bundle_dir),
            keyring=TrustedKeyRing.from_file(Path(args.keyring)),
            tests_passed=bool(args.tests_passed),
            keep_last=args.keep_last,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "promote-stable":
        res = promote_beta_to_stable(
            root,
            Path(args.bundle_dir),
            keyring=TrustedKeyRing.from_file(Path(args.keyring)),
            keep_last=args.keep_last,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "status":
        print(json.dumps(_load_ledger(root), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
