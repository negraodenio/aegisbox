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

from datetime import date, datetime, timedelta, timezone
import calendar
import json
import os
from pathlib import Path
import re
import shutil
import threading
from typing import Any, Callable
from urllib.parse import urlparse
import uuid

from .update_manifest import (
    TrustedKeyRing,
    UpdateVerificationError,
    VALID_CHANNELS,
    verify_update_bundle,
)

DEFAULT_VERSIONS = {"stack": "2.2.0", "models": "2.2.0", "content": "2.2.0"}
REQUIRED_HEALTHCHECKS = ("api_ok", "login_ok", "rag_smoke_ok", "backups_intact")
DEFAULT_MONTHLY_SCHEDULE: dict[str, Any] = {
    "beta_day": 25,
    "stable_day": 30,
    "window_start": "02:00",
    "window_end": "05:00",
    "max_retries": 3,
    "report_day": 1,
}
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_PINNABLE_TYPES = ("stack", "models", "content")


def compute_monthly_window_date(year: int, month: int, target_day: int) -> date:
    """Clamp target day to month length (handles February 28/29 for target_day=30)."""
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(max(1, int(target_day)), last_day))


def _parse_iso_dt(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _validate_https_server_url(raw: str) -> str:
    clean = str(raw or "").strip()
    if not clean:
        return ""
    parsed = urlparse(clean)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("O servidor de atualizações deve usar HTTPS sem credenciais no URL.")
    return clean.rstrip("/")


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
                "maintenance_window": "Dia 30 · 02:00-05:00",
                "auto_updates_enabled": True,
                "emergency_window_contract": False,
                "update_server_url": "",
                "monthly_schedule": dict(DEFAULT_MONTHLY_SCHEDULE),
                "pinned_versions": {},
                "risk_warnings": [],
                "current_versions": dict(initial_versions or DEFAULT_VERSIONS),
                "pending": [],
                "history": [],
                "admin_notices": [],
                "last_check_at": None,
                "last_update_at": None,
            })

    def _load_state(self) -> dict[str, Any]:
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        # Backward-compatible fill for pre-9.7 state.json files
        state.setdefault("auto_updates_enabled", True)
        state.setdefault("emergency_window_contract", False)
        state.setdefault("update_server_url", "")
        state.setdefault("pinned_versions", {})
        state.setdefault("risk_warnings", [])
        sched = dict(DEFAULT_MONTHLY_SCHEDULE)
        if isinstance(state.get("monthly_schedule"), dict):
            sched.update(state["monthly_schedule"])
        state["monthly_schedule"] = sched
        return state

    def _save_state(self, state: dict[str, Any]) -> None:
        _atomic_write_json(self.state_path, state)

    def _audit(self, action: str, actor_id: str, metadata: dict[str, Any]) -> None:
        if self._audit_callback is None:
            return
        try:
            self._audit_callback(action, actor_id, metadata)
        except Exception:
            pass

    def compute_next_window(
        self,
        now_dt: datetime | None = None,
        *,
        channel: str | None = None,
    ) -> dict[str, Any]:
        """Compute the next monthly maintenance window (day 25 beta / day 30 or Feb end stable)."""
        with self._lock:
            state = self._load_state()
            eff_channel = (channel or state["channel"] or "stable").strip().lower()
            sched = state["monthly_schedule"]
            target_day = int(sched["beta_day"] if eff_channel == "beta" else sched["stable_day"])
            now = now_dt or datetime.now(timezone.utc)
            win_date = compute_monthly_window_date(now.year, now.month, target_day)
            end_hour, end_min = map(int, str(sched["window_end"]).split(":"))
            win_end_dt = datetime(win_date.year, win_date.month, win_date.day, end_hour, end_min, tzinfo=timezone.utc)
            if now > win_end_dt:
                ny, nm = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
                win_date = compute_monthly_window_date(ny, nm, target_day)
            return {
                "channel": eff_channel,
                "target_day_configured": target_day,
                "date": win_date.isoformat(),
                "window_start": sched["window_start"],
                "window_end": sched["window_end"],
                "max_retries": int(sched["max_retries"]),
                "report_day": int(sched["report_day"]),
            }

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            state = self._load_state()
            snapshots = sorted(
                [p.name for p in self.snapshots_dir.iterdir() if p.is_dir()],
                reverse=True,
            )
            return {
                **state,
                "next_window": self.compute_next_window(),
                "active_key_ids": self.keyring.active_key_ids(),
                "snapshots": snapshots[:20],
            }

    def set_policy(
        self,
        *,
        channel: str | None = None,
        approval_mode: str | None = None,
        maintenance_window: str | None = None,
        auto_updates_enabled: bool | None = None,
        emergency_window_contract: bool | None = None,
        update_server_url: str | None = None,
        monthly_schedule: dict[str, Any] | None = None,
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
            if emergency_window_contract is not None:
                if not isinstance(emergency_window_contract, bool):
                    raise ValueError("emergency_window_contract deve ser booleano.")
                state["emergency_window_contract"] = emergency_window_contract
            if update_server_url is not None:
                state["update_server_url"] = _validate_https_server_url(update_server_url)
            if monthly_schedule is not None:
                if not isinstance(monthly_schedule, dict):
                    raise ValueError("monthly_schedule deve ser um objeto.")
                sched = dict(state["monthly_schedule"])
                if "beta_day" in monthly_schedule:
                    bd = monthly_schedule["beta_day"]
                    if isinstance(bd, bool) or not isinstance(bd, int) or not 1 <= bd <= 28:
                        raise ValueError("beta_day deve estar entre 1 e 28.")
                    sched["beta_day"] = bd
                if "stable_day" in monthly_schedule:
                    sd = monthly_schedule["stable_day"]
                    if isinstance(sd, bool) or not isinstance(sd, int) or not 1 <= sd <= 31:
                        raise ValueError("stable_day deve estar entre 1 e 31.")
                    sched["stable_day"] = sd
                if "max_retries" in monthly_schedule:
                    mr = monthly_schedule["max_retries"]
                    if isinstance(mr, bool) or not isinstance(mr, int) or not 1 <= mr <= 5:
                        raise ValueError("max_retries deve estar entre 1 e 5.")
                    sched["max_retries"] = mr
                for key in ("window_start", "window_end"):
                    if key in monthly_schedule:
                        val = str(monthly_schedule[key] or "").strip()
                        if not _HHMM_RE.match(val):
                            raise ValueError(f"{key} deve estar no formato HH:MM.")
                        sched[key] = val
                state["monthly_schedule"] = sched
            if auto_updates_enabled is not None:
                if not isinstance(auto_updates_enabled, bool):
                    raise ValueError("auto_updates_enabled deve ser booleano.")
                was_enabled = bool(state.get("auto_updates_enabled", True))
                state["auto_updates_enabled"] = auto_updates_enabled
                if was_enabled and not auto_updates_enabled:
                    msg = (
                        "O administrador desligou atualizações automáticas e assume o risco de segurança "
                        "enquanto permanecer sem aplicar correções."
                    )
                    state.setdefault("risk_warnings", []).insert(0, {
                        "type": "auto_updates_disabled",
                        "actor_id": actor_id,
                        "message": msg,
                        "timestamp": _utcnow(),
                    })
                    state["risk_warnings"] = state["risk_warnings"][:30]
                    self._add_notice(
                        state,
                        severity="warning",
                        title="Atualizações automáticas desligadas (risco assumido)",
                        message=msg,
                    )
                    self._audit("update_auto_disabled_risk_accepted", actor_id, {"reason": "admin_disabled_auto_updates"})
            self._save_state(state)
            self._audit("update_policy_updated", actor_id, {
                "channel": state["channel"],
                "approval_mode": state["approval_mode"],
                "maintenance_window": state["maintenance_window"],
                "auto_updates_enabled": state["auto_updates_enabled"],
                "emergency_window_contract": state["emergency_window_contract"],
            })
            return state

    def defer_pending(self, package_id: str, *, defer_until: str, actor_id: str = "system") -> dict[str, Any]:
        clean_until = str(defer_until or "").strip()
        if not clean_until or len(clean_until) > 64:
            raise ValueError("Indique uma data válida para adiamento.")
        with self._lock:
            state = self._load_state()
            target = next((p for p in state["pending"] if p["package_id"] == package_id), None)
            if not target:
                raise KeyError("Atualização pendente não encontrada.")
            target["deferred_until"] = clean_until
            target["status"] = "deferred"
            target["deferred_by"] = actor_id
            target["deferred_at"] = _utcnow()
            self._save_state(state)
            self._audit("update_deferred", actor_id, {"package_id": package_id, "deferred_until": clean_until})
            return target

    def pin_version(
        self,
        package_type: str,
        version: str | None,
        *,
        actor_id: str = "system",
    ) -> dict[str, Any]:
        ptype = str(package_type or "").strip().lower()
        if ptype not in _PINNABLE_TYPES:
            raise ValueError(f"Tipo inválido para fixar versão: '{package_type}'.")
        with self._lock:
            state = self._load_state()
            pins = dict(state.get("pinned_versions") or {})
            clean_ver = str(version or "").strip()
            if clean_ver:
                if len(clean_ver) > 32:
                    raise ValueError("Versão inválida para fixação.")
                pins[ptype] = clean_ver
                msg = (
                    f"Componente '{ptype}' fixado na versão {clean_ver}. Atualizações futuras deste componente "
                    "ficam bloqueadas até remover o pin (risco de segurança assumido pelo administrador)."
                )
                state.setdefault("risk_warnings", []).insert(0, {
                    "type": "version_pinned",
                    "package_type": ptype,
                    "version": clean_ver,
                    "actor_id": actor_id,
                    "message": msg,
                    "timestamp": _utcnow(),
                })
                state["risk_warnings"] = state["risk_warnings"][:30]
                self._audit("update_version_pinned", actor_id, {"package_type": ptype, "version": clean_ver})
            else:
                pins.pop(ptype, None)
                self._audit("update_version_unpinned", actor_id, {"package_type": ptype})
            state["pinned_versions"] = pins
            self._save_state(state)
            return {"pinned_versions": dict(pins)}

    def run_scheduled_window(
        self,
        *,
        now_dt: datetime | None = None,
        box_in_use: bool = False,
        window_failed: bool = False,
        actor_id: str = "scheduler",
    ) -> dict[str, Any]:
        """Evaluate pending updates against the monthly calendar, pins, defers, and 3-retry limit."""
        now = now_dt or datetime.now(timezone.utc)
        with self._lock:
            state = self._load_state()
            if not state.get("auto_updates_enabled", True):
                return {"action": "skipped", "reason": "auto_updates_disabled", "results": []}

            sched = state["monthly_schedule"]
            max_retries = int(sched.get("max_retries", 3))
            eff_channel = state["channel"]
            target_day = int(sched["beta_day"] if eff_channel == "beta" else sched["stable_day"])
            win_date = compute_monthly_window_date(now.year, now.month, target_day)
            in_monthly_window_day = now.date() == win_date
            pins = state.get("pinned_versions") or {}
            emergency_contract = bool(state.get("emergency_window_contract", False))

            candidates = list(state.get("pending") or [])
            results: list[dict[str, Any]] = []
            state_dirty = False

            for item in candidates:
                pkg_id = item["package_id"]
                ptype = item.get("package_type")
                cur = next((p for p in state["pending"] if p["package_id"] == pkg_id), None)
                if cur is None:
                    continue

                if ptype in pins:
                    results.append({"package_id": pkg_id, "action": "skipped_pinned", "pinned_version": pins[ptype]})
                    continue

                if cur.get("status") == "pending_manual_approval":
                    results.append({"package_id": pkg_id, "action": "awaiting_manual_approval"})
                    continue

                deferred_dt = _parse_iso_dt(cur.get("deferred_until"))
                if deferred_dt is not None and now < deferred_dt:
                    results.append({"package_id": pkg_id, "action": "skipped_deferred", "deferred_until": cur["deferred_until"]})
                    continue

                is_retry_due = cur.get("status") == "deferred_retry" and (deferred_dt is None or now >= deferred_dt)
                is_sec_crit = bool(cur.get("security_critical", False))

                if is_sec_crit and not in_monthly_window_day and not emergency_contract and not is_retry_due:
                    if not cur.get("critical_notice_sent"):
                        self._add_notice(
                            state,
                            severity="warning",
                            title=f"Atualização de segurança crítica disponível ({cur.get('version')})",
                            message=(
                                f"O pacote '{pkg_id}' é crítico de segurança e aguarda aprovação manual "
                                "ou a próxima janela mensal configurada."
                            ),
                        )
                        cur["critical_notice_sent"] = True
                        state_dirty = True
                    results.append({"package_id": pkg_id, "action": "awaiting_approval_or_window", "security_critical": True})
                    continue

                eligible = in_monthly_window_day or is_retry_due or (is_sec_crit and emergency_contract)
                if not eligible:
                    results.append({"package_id": pkg_id, "action": "outside_monthly_window", "next_window_date": win_date.isoformat()})
                    continue

                if box_in_use or window_failed:
                    retries = int(cur.get("retry_count") or 0) + 1
                    cur["retry_count"] = retries
                    reason = "box_in_use" if box_in_use else "window_failed"
                    state_dirty = True
                    if retries >= max_retries:
                        cur["status"] = "pending_manual_approval"
                        cur["deferred_until"] = None
                        self._add_notice(
                            state,
                            severity="warning",
                            title=f"Atualização pendente para aprovação manual ({cur.get('version')})",
                            message=(
                                f"A atualização '{pkg_id}' foi adiada {retries} vez(es) ({reason}). "
                                "Fica pendente para aprovação manual do administrador."
                            ),
                        )
                        self._audit("update_retries_exhausted", actor_id, {"package_id": pkg_id, "retries": retries, "reason": reason})
                        results.append({"package_id": pkg_id, "action": "pending_manual_approval", "retry_count": retries})
                    else:
                        next_try = (now + timedelta(days=1)).isoformat()
                        cur["status"] = "deferred_retry"
                        cur["deferred_until"] = next_try
                        self._audit("update_window_retry_deferred", actor_id, {"package_id": pkg_id, "retries": retries, "next_try": next_try, "reason": reason})
                        results.append({"package_id": pkg_id, "action": "deferred_retry", "retry_count": retries, "deferred_until": next_try})
                    continue

                # Eligible and box ready -> apply using transactional path
                bundle_dir = Path(cur["bundle_dir"])
                src = str(cur.get("source") or "online")
                if state_dirty:
                    self._save_state(state)
                    state_dirty = False
                apply_res = self.apply_bundle(bundle_dir, source=src, actor_id=actor_id)
                results.append({"package_id": pkg_id, "action": apply_res["status"], "version": apply_res.get("current_version")})
                state = self._load_state()

            if state_dirty:
                self._save_state(state)
            return {"action": "evaluated", "in_monthly_window_day": in_monthly_window_day, "results": results}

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
