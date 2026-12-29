"""Transactional signed-update applier, healthchecks & automatic rollback (Phase 9.2).

Guarantees:
- Every online AND USB bundle MUST pass Ed25519 + SHA-256 verification before any file changes.
- Separate appliers for `content`, `models`, `stack` (pinned Docker digests), and `key_rotation`.
- Full pre-update snapshot before mutating anything.
- 4 mandatory post-update healthchecks: `api_ok`, `login_ok`, `rag_smoke_ok`, `backups_intact`.
- On applier error OR any failed healthcheck: automatic rollback to pre-update snapshot, admin notice,
  history entry, and audit event. Never leaves the appliance half-updated.
- Maintenance window / manual approval policy respected even when `security_critical=True`.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import threading
from typing import Any, Callable
import uuid

from .update_manifest import (
    TrustedKeyRing,
    UpdateVerificationError,
    VALID_CHANNELS,
    verify_update_bundle,
)

DEFAULT_VERSIONS = {"stack": "2.2.0", "models": "2.2.0", "content": "2.2.0"}
REQUIRED_HEALTHCHECKS = ("api_ok", "login_ok", "rag_smoke_ok", "backups_intact")


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _replace_dir_contents(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        shutil.rmtree(dst)
    if src.exists():
        shutil.copytree(src, dst)
    else:
        dst.mkdir(parents=True, exist_ok=True)


def run_healthchecks(
    checks_map: dict[str, Callable[[], tuple[bool, str] | bool]] | None = None,
) -> dict[str, Any]:
    """Run all 4 mandatory post-update healthchecks (`api_ok`, `login_ok`, `rag_smoke_ok`, `backups_intact`)."""
    results: dict[str, dict[str, Any]] = {}
    failed: list[str] = []
    for name in REQUIRED_HEALTHCHECKS:
        fn = (checks_map or {}).get(name)
        if fn is None:
            results[name] = {"ok": False, "detail": "Healthcheck não configurado (fail-closed)."}
            failed.append(name)
            continue
        try:
            outcome = fn()
            if isinstance(outcome, tuple):
                ok, detail = bool(outcome[0]), str(outcome[1])
            else:
                ok, detail = bool(outcome), "OK" if outcome else "Falhou"
        except Exception as exc:
            ok, detail = False, f"{type(exc).__name__}: {str(exc)[:180]}"
        results[name] = {"ok": ok, "detail": detail}
        if not ok:
            failed.append(name)
    return {"all_passed": len(failed) == 0, "checks": results, "failed": failed}


class UpdateManager:
    """Thread-safe local update orchestrator storing state under `<updates_dir>`."""

    def __init__(
        self,
        updates_dir: Path,
        *,
        keyring: TrustedKeyRing | None = None,
        initial_versions: dict[str, str] | None = None,
        healthcheck_runner: Callable[[], dict[str, Any]] | None = None,
        backup_hook: Callable[[Path], None] | None = None,
        content_applier: Callable[[dict[str, Any], Path], None] | None = None,
        model_applier: Callable[[dict[str, Any], Path], None] | None = None,
        stack_applier: Callable[[dict[str, Any], Path], None] | None = None,
        rollback_hook: Callable[[Path, str], None] | None = None,
        audit_callback: Callable[[str, str, dict[str, Any]], None] | None = None,
    ):
        self.updates_dir = Path(updates_dir)
        self.updates_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.updates_dir / "state.json"
        self.keyring_path = self.updates_dir / "keyring.json"
        self.snapshots_dir = self.updates_dir / "snapshots"
        self.staged_dir = self.updates_dir / "staged"
        self.active_dirs = {
            "content": self.updates_dir / "content" / "active",
            "models": self.updates_dir / "models" / "active",
            "stack": self.updates_dir / "stack" / "active",
        }
        for d in (*self.active_dirs.values(), self.snapshots_dir, self.staged_dir):
            d.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self._healthcheck_runner = healthcheck_runner or (lambda: run_healthchecks(None))
        self._backup_hook = backup_hook
        self._content_applier = content_applier
        self._model_applier = model_applier
        self._stack_applier = stack_applier
        self._rollback_hook = rollback_hook
        self._audit_callback = audit_callback

        if keyring is not None:
            self.keyring = keyring
            if not self.keyring_path.exists():
                self.keyring.to_file(self.keyring_path)
        elif self.keyring_path.exists():
            self.keyring = TrustedKeyRing.from_file(self.keyring_path)
        else:
            self.keyring = TrustedKeyRing({})

        if not self.state_path.exists():
            self._save_state({
                "schema_version": "1.0",
                "channel": "stable",
                "approval_mode": "manual",
                "maintenance_window": "Sun 03:00",
                "current_versions": dict(initial_versions or DEFAULT_VERSIONS),
                "pending": [],
                "history": [],
                "admin_notices": [],
                "last_check_at": None,
                "last_update_at": None,
            })

    def _load_state(self) -> dict[str, Any]:
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def _save_state(self, state: dict[str, Any]) -> None:
        _atomic_write_json(self.state_path, state)

    def _audit(self, action: str, actor_id: str, metadata: dict[str, Any]) -> None:
        if self._audit_callback is None:
            return
        try:
            self._audit_callback(action, actor_id, metadata)
        except Exception:
            pass

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            state = self._load_state()
            snapshots = sorted(
                [p.name for p in self.snapshots_dir.iterdir() if p.is_dir()],
                reverse=True,
            )
            return {
                **state,
                "active_key_ids": self.keyring.active_key_ids(),
                "snapshots": snapshots[:20],
            }

    def set_policy(
        self,
        *,
        channel: str | None = None,
        approval_mode: str | None = None,
        maintenance_window: str | None = None,
        actor_id: str = "system",
    ) -> dict[str, Any]:
        with self._lock:
            state = self._load_state()
            if channel is not None:
                ch = channel.strip().lower()
                if ch not in VALID_CHANNELS:
                    raise ValueError(f"Canal inválido: '{channel}'.")
                state["channel"] = ch
            if approval_mode is not None:
                am = approval_mode.strip().lower()
                if am not in {"manual", "window"}:
                    raise ValueError(f"Modo de aprovação inválido: '{approval_mode}'.")
                state["approval_mode"] = am
            if maintenance_window is not None:
                mw = maintenance_window.strip()
                if not mw or len(mw) > 64:
                    raise ValueError("Janela de manutenção inválida.")
                state["maintenance_window"] = mw
            self._save_state(state)
            self._audit("update_policy_updated", actor_id, {
                "channel": state["channel"],
                "approval_mode": state["approval_mode"],
                "maintenance_window": state["maintenance_window"],
            })
            return state

    def acknowledge_notice(self, notice_id: str, *, actor_id: str = "system") -> dict[str, Any]:
        with self._lock:
            state = self._load_state()
            found = False
            for n in state.get("admin_notices", []):
                if n.get("id") == notice_id:
                    n["acknowledged"] = True
                    n["acknowledged_by"] = actor_id
                    n["acknowledged_at"] = _utcnow()
                    found = True
            if not found:
                raise KeyError("Aviso não encontrado.")
            self._save_state(state)
            return state

    def _add_notice(self, state: dict[str, Any], *, severity: str, title: str, message: str) -> dict[str, Any]:
        notice = {
            "id": "ntc-" + uuid.uuid4().hex[:10],
            "severity": severity,
            "title": title,
            "message": message,
            "created_at": _utcnow(),
            "acknowledged": False,
        }
        state.setdefault("admin_notices", []).insert(0, notice)
        state["admin_notices"] = state["admin_notices"][:50]
        return notice

    def _create_snapshot(self, state: dict[str, Any], *, reason: str) -> str:
        snap_id = f"snap-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"
        snap_dir = self.snapshots_dir / snap_id
        snap_dir.mkdir(parents=True, exist_ok=True)
        meta = {
            "snapshot_id": snap_id,
            "created_at": _utcnow(),
            "reason": reason,
            "versions": dict(state["current_versions"]),
        }
        _atomic_write_json(snap_dir / "meta.json", meta)
        if self.keyring_path.exists():
            shutil.copy2(self.keyring_path, snap_dir / "keyring.json")
        for pkg_type, active_dir in self.active_dirs.items():
            if active_dir.exists():
                shutil.copytree(active_dir, snap_dir / pkg_type)
        if self._backup_hook is not None:
            self._backup_hook(snap_dir)
        return snap_id

    def _restore_snapshot(self, snap_id: str, state: dict[str, Any], *, package_type: str | None = None) -> None:
        snap_dir = self.snapshots_dir / snap_id
        if not snap_dir.is_dir():
            raise FileNotFoundError(f"Snapshot '{snap_id}' não encontrado.")
        meta = json.loads((snap_dir / "meta.json").read_text(encoding="utf-8"))
        state["current_versions"] = dict(meta["versions"])
        snap_kr = snap_dir / "keyring.json"
        if snap_kr.exists():
            shutil.copy2(snap_kr, self.keyring_path)
            self.keyring = TrustedKeyRing.from_file(self.keyring_path)
        for ptype, active_dir in self.active_dirs.items():
            _replace_dir_contents(snap_dir / ptype, active_dir)
        if self._rollback_hook is not None:
            self._rollback_hook(snap_dir, package_type or "all")

    def stage_bundle(self, bundle_dir: Path, *, source: str = "online", actor_id: str = "system") -> dict[str, Any]:
        """Verify and stage a signed bundle awaiting admin approval or maintenance window."""
        with self._lock:
            state = self._load_state()
            try:
                verified = verify_update_bundle(
                    Path(bundle_dir),
                    keyring=self.keyring,
                    box_channel=state["channel"],
                    current_versions=state["current_versions"],
                    source=source,
                )
            except UpdateVerificationError as exc:
                self._record_rejection(state, source=source, error_code=exc.code, error_msg=exc.message, actor_id=actor_id)
                raise

            pkg_id = verified["package_id"]
            staged_path = self.staged_dir / pkg_id
            _replace_dir_contents(Path(bundle_dir), staged_path)
            entry = {
                "package_id": pkg_id,
                "package_type": verified["package_type"],
                "version": verified["version"],
                "channel": verified["channel"],
                "changelog_pt": verified["manifest"]["changelog_pt"],
                "security_critical": verified["security_critical"],
                "reboot_required": verified["reboot_required"],
                "min_source_version": verified["manifest"]["min_source_version"],
                "source": source,
                "bundle_dir": str(staged_path),
                "manifest_sha256": verified["manifest_sha256"],
                "key_id": verified["key_id"],
                "artifacts_count": len(verified["artifacts"]),
                "staged_at": _utcnow(),
                "scheduled_for": state["maintenance_window"] if state["approval_mode"] == "window" else None,
                "approved_by": None,
                "approved_at": None,
                "status": "pending_window" if state["approval_mode"] == "window" else "pending_approval",
            }
            state["pending"] = [p for p in state["pending"] if p["package_id"] != pkg_id]
            state["pending"].insert(0, entry)
            state["last_check_at"] = _utcnow()
            self._save_state(state)
            self._audit("update_staged", actor_id, {
                "package_id": pkg_id,
                "package_type": entry["package_type"],
                "version": entry["version"],
                "source": source,
                "security_critical": entry["security_critical"],
            })
            return entry

    def schedule_pending(self, package_id: str, scheduled_for: str, *, actor_id: str = "system") -> dict[str, Any]:
        with self._lock:
            state = self._load_state()
            target = next((p for p in state["pending"] if p["package_id"] == package_id), None)
            if not target:
                raise KeyError("Atualização pendente não encontrada.")
            target["scheduled_for"] = scheduled_for.strip()
            target["status"] = "scheduled"
            target["scheduled_by"] = actor_id
            target["scheduled_at"] = _utcnow()
            self._save_state(state)
            self._audit("update_scheduled", actor_id, {"package_id": package_id, "scheduled_for": target["scheduled_for"]})
            return target

    def approve_and_apply(self, package_id: str, *, actor_id: str = "system") -> dict[str, Any]:
        with self._lock:
            state = self._load_state()
            target = next((p for p in state["pending"] if p["package_id"] == package_id), None)
            if not target:
                raise KeyError("Atualização pendente não encontrada.")
            target["approved_by"] = actor_id
            target["approved_at"] = _utcnow()
            bundle_path = Path(target["bundle_dir"])
            source = str(target.get("source") or "online")
            self._save_state(state)
        return self.apply_bundle(bundle_path, source=source, actor_id=actor_id)

    def _record_rejection(
        self,
        state: dict[str, Any],
        *,
        source: str,
        error_code: str,
        error_msg: str,
        actor_id: str,
    ) -> None:
        state["history"].insert(0, {
            "id": "upd-" + uuid.uuid4().hex[:10],
            "status": "rejected",
            "source": source,
            "error_code": error_code,
            "error": error_msg,
            "actor_id": actor_id,
            "timestamp": _utcnow(),
        })
        state["history"] = state["history"][:100]
        self._save_state(state)
        self._audit("update_rejected", actor_id, {"source": source, "code": error_code})

    def _apply_artifacts_by_type(self, verified: dict[str, Any]) -> None:
        pkg_type = verified["package_type"]
        if pkg_type == "key_rotation":
            self.keyring.apply_key_rotation(verified)
            self.keyring.to_file(self.keyring_path)
            return

        target_dir = self.active_dirs[pkg_type]
        target_dir.mkdir(parents=True, exist_ok=True)
        lock_entries = []
        for art in verified["artifacts"]:
            src = Path(art["resolved_path"])
            dest = target_dir / art["relative_path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            lock_entries.append({
                "name": art["name"],
                "relative_path": art["relative_path"],
                "kind": art["kind"],
                "sha256": art["verified_sha256"],
                "size_bytes": art["size_bytes"],
                **({"digest": art["digest"]} if art.get("digest") else {}),
            })

        if pkg_type == "content":
            _atomic_write_json(target_dir / "content.lock.json", {
                "version": verified["version"],
                "package_id": verified["package_id"],
                "artifacts": lock_entries,
            })
            if self._content_applier is not None:
                self._content_applier(verified, target_dir)
        elif pkg_type == "models":
            _atomic_write_json(target_dir / "models.lock.json", {
                "version": verified["version"],
                "package_id": verified["package_id"],
                "artifacts": lock_entries,
            })
            if self._model_applier is not None:
                self._model_applier(verified, target_dir)
        elif pkg_type == "stack":
            _atomic_write_json(target_dir / "images.lock.json", {
                "version": verified["version"],
                "package_id": verified["package_id"],
                "artifacts": lock_entries,
            })
            if self._stack_applier is not None:
                self._stack_applier(verified, target_dir)

    def apply_bundle(
        self,
        bundle_dir: Path,
        *,
        source: str = "online",
        actor_id: str = "system",
        allow_internal_rollback: bool = False,
    ) -> dict[str, Any]:
        """Verify -> snapshot -> apply -> healthchecks -> auto-rollback on ANY failure."""
        with self._lock:
            state = self._load_state()
            try:
                verified = verify_update_bundle(
                    Path(bundle_dir),
                    keyring=self.keyring,
                    box_channel=state["channel"],
                    current_versions=state["current_versions"],
                    allow_internal_rollback=allow_internal_rollback,
                    source=source,
                )
            except UpdateVerificationError as exc:
                self._record_rejection(state, source=source, error_code=exc.code, error_msg=exc.message, actor_id=actor_id)
                raise

            pkg_id = verified["package_id"]
            pkg_type = verified["package_type"]
            prev_ver = state["current_versions"].get(pkg_type, "0.0.0")
            new_ver = verified["version"]
            snap_id = self._create_snapshot(state, reason=f"pre-{pkg_type}-{new_ver}")

            try:
                self._apply_artifacts_by_type(verified)
                if pkg_type != "key_rotation":
                    state["current_versions"][pkg_type] = new_ver
                hc = self._healthcheck_runner()
                if not hc.get("all_passed", False):
                    failed = ", ".join(hc.get("failed") or ["unknown"])
                    raise RuntimeError(f"Healthcheck pós-atualização falhou: {failed}")
            except Exception as exc:
                err_msg = str(exc)[:300]
                self._restore_snapshot(snap_id, state, package_type=pkg_type)
                post_rb_hc = None
                try:
                    post_rb_hc = self._healthcheck_runner()
                except Exception:
                    post_rb_hc = {"all_passed": False, "failed": ["post_rollback_check_error"]}
                notice = self._add_notice(
                    state,
                    severity="critical",
                    title=f"Rollback automático aplicado ({pkg_type} {new_ver})",
                    message=(
                        f"A atualização '{pkg_id}' ({new_ver}) falhou e foi revertida automaticamente "
                        f"para a versão anterior ({prev_ver}). Motivo: {err_msg}"
                    ),
                )
                hist_entry = {
                    "id": "upd-" + uuid.uuid4().hex[:10],
                    "status": "rolled_back",
                    "package_id": pkg_id,
                    "package_type": pkg_type,
                    "from_version": prev_ver,
                    "attempted_version": new_ver,
                    "snapshot_id": snap_id,
                    "manifest_sha256": verified["manifest_sha256"],
                    "source": source,
                    "actor_id": actor_id,
                    "error": err_msg,
                    "post_rollback_health": post_rb_hc,
                    "notice_id": notice["id"],
                    "timestamp": _utcnow(),
                }
                state["history"].insert(0, hist_entry)
                state["history"] = state["history"][:100]
                state["pending"] = [p for p in state["pending"] if p["package_id"] != pkg_id]
                self._save_state(state)
                self._audit("update_rolled_back", actor_id, {
                    "package_id": pkg_id,
                    "package_type": pkg_type,
                    "from_version": prev_ver,
                    "attempted_version": new_ver,
                    "snapshot_id": snap_id,
                })
                return {
                    "status": "rolled_back",
                    "package_id": pkg_id,
                    "package_type": pkg_type,
                    "current_version": state["current_versions"].get(pkg_type, prev_ver),
                    "snapshot_id": snap_id,
                    "error": err_msg,
                    "notice": notice,
                    "history_entry": hist_entry,
                }

            hist_status = "key_rotated" if pkg_type == "key_rotation" else "applied"
            hist_entry = {
                "id": "upd-" + uuid.uuid4().hex[:10],
                "status": hist_status,
                "package_id": pkg_id,
                "package_type": pkg_type,
                "from_version": prev_ver,
                "version": new_ver,
                "snapshot_id": snap_id,
                "manifest_sha256": verified["manifest_sha256"],
                "source": source,
                "actor_id": actor_id,
                "healthchecks": hc,
                "reboot_required": verified["reboot_required"],
                "timestamp": _utcnow(),
            }
            state["history"].insert(0, hist_entry)
            state["history"] = state["history"][:100]
            state["pending"] = [p for p in state["pending"] if p["package_id"] != pkg_id]
            state["last_update_at"] = _utcnow()
            self._save_state(state)
            self._audit("update_applied" if pkg_type != "key_rotation" else "update_key_rotated", actor_id, {
                "package_id": pkg_id,
                "package_type": pkg_type,
                "version": new_ver,
                "snapshot_id": snap_id,
                "source": source,
            })
            return {
                "status": hist_status,
                "package_id": pkg_id,
                "package_type": pkg_type,
                "current_version": state["current_versions"].get(pkg_type, new_ver),
                "snapshot_id": snap_id,
                "healthchecks": hc,
                "history_entry": hist_entry,
            }

    def rollback_to_snapshot(self, snapshot_id: str, *, actor_id: str = "system") -> dict[str, Any]:
        with self._lock:
            state = self._load_state()
            before = dict(state["current_versions"])
            self._restore_snapshot(snapshot_id, state, package_type="manual")
            hist_entry = {
                "id": "upd-" + uuid.uuid4().hex[:10],
                "status": "rolled_back",
                "package_type": "manual_snapshot",
                "from_versions": before,
                "restored_versions": dict(state["current_versions"]),
                "snapshot_id": snapshot_id,
                "actor_id": actor_id,
                "timestamp": _utcnow(),
            }
            state["history"].insert(0, hist_entry)
            state["history"] = state["history"][:100]
            self._save_state(state)
            self._audit("update_manual_rollback", actor_id, {"snapshot_id": snapshot_id})
            return {"status": "rolled_back", "snapshot_id": snapshot_id, "current_versions": state["current_versions"]}
