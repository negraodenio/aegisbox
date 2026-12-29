"""Content-free support diagnostic bundle & consented temporary support sessions (Phase 9.4).

Sovereignty guarantees:
- Diagnostic bundles NEVER include client documents, conversations, questions, or filenames.
- Aggressive redaction + recursive deep-scrub remove emails, tokens, paths, document filenames,
  Portuguese NIFs/IBANs, hex digests, and any explicit forbidden terms from logs and errors.
- Remote support sessions require an admin-generated short-lived temporary code (stored only as SHA-256 hash),
  are visibly indicated while active, can be cut immediately by the admin, and are fully audited.
- NO permanent VPN, NO pre-created vendor account, NO silent access.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import threading
from typing import Any, Callable
import uuid

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_BEARER_RE = re.compile(r"(?i)\b(?:Bearer\s+[A-Za-z0-9._\-+=/]+|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,})")
_WIN_PATH_RE = re.compile(r"\b[A-Za-z]:\\[^\s\"'<>|]+")
_UNIX_PATH_RE = re.compile(r"(?<![A-Za-z0-9:])/(?:[A-Za-z0-9._-]+/){2,}[A-Za-z0-9._-]+")
_DOC_FILE_RE = re.compile(r"\b[^\s/\\:\"']+\.(?:pdf|docx?|txt|md|xlsx?|csv|html?|pptx?|odt|eml)\b", re.I)
_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}(?:\s?[A-Z0-9]{1,3})?\b")
_NIF_RE = re.compile(r"\b[12356789]\d{8}\b")
_LONG_HEX_RE = re.compile(r"\b[a-fA-F0-9]{32,}\b")


class SupportSessionError(PermissionError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def redact_support_text(raw: str, *, forbidden_terms: set[str] | None = None) -> str:
    """Redact credentials, paths, emails, document filenames, PT NIF/IBAN, and explicit forbidden terms."""
    text = str(raw or "")
    if not text:
        return ""
    if forbidden_terms:
        # Longest first to avoid leaving partial suffixes behind
        for term in sorted((t for t in forbidden_terms if t and len(t) >= 3), key=len, reverse=True):
            text = re.sub(re.escape(term), "[REDIGIDO]", text, flags=re.I)
    text = _BEARER_RE.sub("[TOKEN_REDIGIDO]", text)
    text = _EMAIL_RE.sub("[EMAIL_REDIGIDO]", text)
    text = _WIN_PATH_RE.sub("[CAMINHO_REDIGIDO]", text)
    text = _UNIX_PATH_RE.sub("[CAMINHO_REDIGIDO]", text)
    text = _DOC_FILE_RE.sub("[FICHEIRO_REDIGIDO]", text)
    text = _IBAN_RE.sub("[IBAN_REDIGIDO]", text)
    text = _NIF_RE.sub("[NIF_REDIGIDO]", text)
    text = _LONG_HEX_RE.sub("[HASH_REDIGIDO]", text)
    return text[:400]


def _deep_scrub(obj: Any, forbidden_terms: set[str]) -> Any:
    if isinstance(obj, str):
        out = obj
        for term in sorted((t for t in forbidden_terms if t and len(t) >= 3), key=len, reverse=True):
            out = re.sub(re.escape(term), "[REDIGIDO]", out, flags=re.I)
        return out
    if isinstance(obj, list):
        return [_deep_scrub(x, forbidden_terms) for x in obj]
    if isinstance(obj, dict):
        return {k: _deep_scrub(v, forbidden_terms) for k, v in obj.items()}
    return obj


def read_host_health_metrics(data_dir: Path) -> dict[str, Any]:
    """Read honest host health metrics (disk, RAM, CPU, temperature if exposed by Linux sysfs)."""
    disk = None
    try:
        usage = shutil.disk_usage(data_dir if data_dir.exists() else Path("."))
        used_pct = round((usage.used / usage.total) * 100.0, 1) if usage.total > 0 else 0.0
        disk = {
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
            "used_pct": used_pct,
        }
    except OSError:
        disk = None

    ram = None
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        try:
            vals: dict[str, int] = {}
            for line in meminfo.read_text(encoding="utf-8").splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[0].endswith(":"):
                    vals[parts[0][:-1]] = int(parts[1])
            tot = vals.get("MemTotal")
            avail = vals.get("MemAvailable")
            if tot and avail is not None:
                ram = {
                    "total_mb": round(tot / 1024.0, 1),
                    "available_mb": round(avail / 1024.0, 1),
                    "used_pct": round(((tot - avail) / tot) * 100.0, 1),
                }
        except (OSError, ValueError):
            ram = None

    temp_c = None
    thermal_root = Path("/sys/class/thermal")
    if thermal_root.is_dir():
        readings: list[float] = []
        for zone in sorted(thermal_root.glob("thermal_zone*/temp")):
            try:
                raw_t = int(zone.read_text(encoding="utf-8").strip())
                if 0 < raw_t < 150000:
                    readings.append(round(raw_t / 1000.0, 1))
            except (OSError, ValueError):
                continue
        if readings:
            temp_c = max(readings)

    return {
        "cpu_count": os.cpu_count(),
        "disk": disk,
        "ram": ram,
        "temperature_celsius": temp_c,
    }


def _collect_forbidden_terms(catalog: Any, tenant_id: str) -> tuple[set[str], list[dict[str, Any]]]:
    forbidden: set[str] = set()
    rows: list[dict[str, Any]] = []
    if catalog is None:
        return forbidden, rows
    try:
        rows = list(catalog.list(tenant_id=tenant_id))
    except Exception:
        rows = []
    for r in rows:
        name = str(r.get("name") or "")
        doc_id = str(r.get("id") or "")
        if name:
            forbidden.add(name)
            stem = Path(name).stem
            if len(stem) >= 3:
                forbidden.add(stem)
        if doc_id and len(doc_id) >= 6:
            forbidden.add(doc_id)
    return forbidden, rows


def _classify_ingestion_error(raw: str) -> str:
    """Map arbitrary parser/worker error text to a safe categorical code without leaking content."""
    low = (raw or "").lower()
    if "ocr" in low or "sem texto" in low or "no extractable text" in low:
        return "document_no_extractable_text"
    if "timeout" in low or "timed out" in low or "tempo limite" in low:
        return "ingestion_timeout"
    if "formato" in low or "extensão" in low or "unsupported" in low:
        return "unsupported_format"
    if "demasiado grande" in low or "size" in low or "limite" in low:
        return "file_size_limit"
    if "rag" in low or "vetor" in low or "embed" in low:
        return "rag_indexing_error"
    return "ingestion_error"


def build_content_free_diagnostic_bundle(
    *,
    settings: Any,
    catalog: Any,
    repo: Any,
    update_manager: Any,
    support_manager: "SupportSessionManager | None",
    tenant_id: str,
    extra_logs: list[str] | None = None,
) -> dict[str, Any]:
    """Generate a strictly content-free diagnostic JSON bundle for admin review before sharing."""
    forbidden, docs = _collect_forbidden_terms(catalog, tenant_id)

    status_counts: dict[str, int] = {}
    total_bytes = 0
    recent_errors: list[dict[str, Any]] = []
    for r in docs:
        st = str(r.get("status") or "unknown")
        status_counts[st] = status_counts.get(st, 0) + 1
        total_bytes += int(r.get("size") or 0)
        if st == "error" and r.get("error"):
            recent_errors.append({
                "source": "ingestion",
                "timestamp": r.get("updated_at"),
                "code": _classify_ingestion_error(str(r["error"])),
                "message": "Erro de processamento (detalhe bruto omitido para proteger conteúdo do cliente).",
            })

    upd_status = update_manager.get_status() if update_manager is not None else {}
    hist = upd_status.get("history") or []
    for h in hist[:10]:
        if h.get("status") in {"rolled_back", "rejected"}:
            recent_errors.append({
                "source": "updates",
                "timestamp": h.get("timestamp"),
                "code": h.get("error_code") or h.get("status"),
                "message": redact_support_text(str(h.get("error") or h.get("status")), forbidden_terms=forbidden),
            })

    logs_redacted = [redact_support_text(line, forbidden_terms=forbidden) for line in (extra_logs or [])[-100:]]
    # Include redacted recent audit error metadata (never raw payloads or document names)
    if repo is not None and hasattr(repo, "list_audit_events"):
        try:
            events, _ = repo.list_audit_events(limit=30, offset=0, tenant_id=tenant_id)
            for ev in events:
                if str(ev.get("result") or "").lower() in {"error", "failure", "warning"}:
                    logs_redacted.append(
                        redact_support_text(
                            f"{ev.get('timestamp')} [{ev.get('source')}] {ev.get('action')} result={ev.get('result')}",
                            forbidden_terms=forbidden,
                        )
                    )
        except Exception:
            pass

    snapshots = upd_status.get("snapshots") or []
    sup_status = support_manager.get_status() if support_manager is not None else {"active_session": None, "sessions": []}
    bundle = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "privacy_guarantee": (
            "Pacote de diagnóstico sem conteúdo do cliente: não inclui documentos, conversas, "
            "perguntas nem nomes de ficheiros. Reveja antes de enviar ao suporte."
        ),
        "appliance": {
            "edition": getattr(settings, "edition", "pt"),
            "deployment_profile": getattr(settings, "deployment_profile", "unconfigured"),
            "tenancy_mode": getattr(settings, "tenancy_mode", "single-tenant"),
            "chat_model": getattr(settings, "chat_model", ""),
            "embedding_model": getattr(settings, "embedding_model", ""),
            "versions": upd_status.get("current_versions") or {},
            "channel": upd_status.get("channel") or "stable",
        },
        "health": read_host_health_metrics(getattr(settings, "data_dir", Path("."))),
        "backups": {
            "snapshots_count": len(snapshots),
            "latest_snapshot": snapshots[0] if snapshots else None,
            "last_update_at": upd_status.get("last_update_at"),
        },
        "updates": {
            "channel": upd_status.get("channel", "stable"),
            "approval_mode": upd_status.get("approval_mode", "manual"),
            "pending_count": len(upd_status.get("pending") or []),
            "rolled_back_count": sum(1 for h in hist if h.get("status") == "rolled_back"),
            "rejected_count": sum(1 for h in hist if h.get("status") == "rejected"),
            "active_key_count": len(upd_status.get("active_key_ids") or []),
        },
        "documents_summary": {
            "total_count": len(docs),
            "total_bytes": total_bytes,
            "by_status": status_counts,
        },
        "recent_errors_redacted": recent_errors[:25],
        "logs_redacted": logs_redacted[:80],
        "support_sessions": {
            "active": sup_status.get("active_session") is not None,
            "total_recorded": len(sup_status.get("sessions") or []),
        },
    }
    return _deep_scrub(bundle, forbidden)


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode("utf-8")).hexdigest()


def _generate_temp_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    p1 = "".join(secrets.choice(alphabet) for _ in range(4))
    p2 = "".join(secrets.choice(alphabet) for _ in range(4))
    return f"SUP-{p1}-{p2}"


class SupportSessionManager:
    """Manages short-lived, admin-consented temporary remote support sessions."""

    def __init__(
        self,
        support_dir: Path,
        *,
        audit_callback: Callable[[str, str, dict[str, Any]], None] | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ):
        self.support_dir = Path(support_dir)
        self.support_dir.mkdir(parents=True, exist_ok=True)
        self.sessions_path = self.support_dir / "sessions.json"
        self._lock = threading.RLock()
        self._audit_callback = audit_callback
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        if not self.sessions_path.exists():
            _atomic_write_json(self.sessions_path, {"schema_version": "1.0", "sessions": []})

    def _load(self) -> dict[str, Any]:
        return json.loads(self.sessions_path.read_text(encoding="utf-8"))

    def _save(self, data: dict[str, Any]) -> None:
        _atomic_write_json(self.sessions_path, data)

    def _audit(self, action: str, actor_id: str, metadata: dict[str, Any]) -> None:
        if self._audit_callback is None:
            return
        try:
            self._audit_callback(action, actor_id, metadata)
        except Exception:
            pass

    def _public_session(self, s: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in s.items() if k != "code_sha256"}

    def _expire_stale(self, data: dict[str, Any], now: datetime) -> bool:
        changed = False
        for s in data.get("sessions", []):
            if s.get("status") == "active":
                exp = datetime.fromisoformat(str(s["expires_at"]).replace("Z", "+00:00"))
                if now >= exp:
                    s["status"] = "expired"
                    s["ended_at"] = now.isoformat()
                    changed = True
                    self._audit("support_session_expired", "system", {"session_id": s["id"]})
        return changed

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            now = self._now_fn()
            data = self._load()
            if self._expire_stale(data, now):
                self._save(data)
            active = next((self._public_session(s) for s in data.get("sessions", []) if s.get("status") == "active"), None)
            return {
                "active_session": active,
                "sessions": [self._public_session(s) for s in data.get("sessions", [])[:30]],
            }

    def create_session(self, actor_id: str, *, ttl_minutes: int = 30, reason: str = "") -> dict[str, Any]:
        if isinstance(ttl_minutes, bool) or not 5 <= int(ttl_minutes) <= 60:
            raise ValueError("Duração da sessão de suporte deve estar entre 5 e 60 minutos.")
        ttl = int(ttl_minutes)
        with self._lock:
            now = self._now_fn()
            data = self._load()
            self._expire_stale(data, now)
            # Only one active session at a time: auto-revoke any prior active session
            for s in data.get("sessions", []):
                if s.get("status") == "active":
                    s["status"] = "revoked"
                    s["ended_at"] = now.isoformat()
                    s["revoked_by"] = actor_id
                    s["revoke_reason"] = "replaced_by_new_session"
                    self._audit("support_session_revoked", actor_id, {"session_id": s["id"], "reason": "replaced_by_new_session"})

            code = _generate_temp_code()
            session_id = "sup-" + uuid.uuid4().hex[:12]
            entry = {
                "id": session_id,
                "status": "active",
                "code_sha256": _hash_code(code),
                "code_prefix": code[:8] + "-****",
                "created_by": actor_id,
                "reason": str(reason or "").strip()[:160] or "Sessão de suporte consentida",
                "created_at": now.isoformat(),
                "expires_at": (now + timedelta(minutes=ttl)).isoformat(),
                "ended_at": None,
                "revoked_by": None,
                "access_count": 0,
            }
            data.setdefault("sessions", []).insert(0, entry)
            data["sessions"] = data["sessions"][:50]
            self._save(data)
            self._audit("support_session_created", actor_id, {
                "session_id": session_id,
                "ttl_minutes": ttl,
                "expires_at": entry["expires_at"],
            })
            return {"session": self._public_session(entry), "temporary_code": code}

    def get_active_code_sha256(self, session_id: str) -> str | None:
        """Return only the SHA-256 hash of an active session for rendezvous broker pairing (internal use)."""
        with self._lock:
            now = self._now_fn()
            data = self._load()
            if self._expire_stale(data, now):
                self._save(data)
            target = next(
                (s for s in data.get("sessions", []) if s.get("id") == session_id and s.get("status") == "active"),
                None,
            )
            return str(target["code_sha256"]) if target and target.get("code_sha256") else None

    def revoke_session(self, session_id: str, *, actor_id: str, reason: str = "admin_cut") -> dict[str, Any]:
        with self._lock:
            now = self._now_fn()
            data = self._load()
            self._expire_stale(data, now)
            target = next((s for s in data.get("sessions", []) if s.get("id") == session_id), None)
            if not target:
                raise KeyError("Sessão de suporte não encontrada.")
            if target.get("status") == "active":
                target["status"] = "revoked"
                target["ended_at"] = now.isoformat()
                target["revoked_by"] = actor_id
                target["revoke_reason"] = reason
                self._save(data)
                self._audit("support_session_revoked", actor_id, {"session_id": session_id, "reason": reason})
            return self._public_session(target)

    def verify_access_code(self, code: str, *, accessor: str = "support-session") -> dict[str, Any]:
        clean = str(code or "").strip().upper()
        if not clean:
            self._audit("support_session_access_denied", accessor, {"code": "INVALID_SUPPORT_CODE"})
            raise SupportSessionError("INVALID_SUPPORT_CODE", "Código temporário de suporte obrigatório.")
        candidate_hash = _hash_code(clean)
        with self._lock:
            now = self._now_fn()
            data = self._load()
            changed = self._expire_stale(data, now)
            matched = next(
                (s for s in data.get("sessions", []) if hmac.compare_digest(str(s.get("code_sha256") or ""), candidate_hash)),
                None,
            )
            if matched is None:
                if changed:
                    self._save(data)
                self._audit("support_session_access_denied", accessor, {"code": "INVALID_SUPPORT_CODE"})
                raise SupportSessionError("INVALID_SUPPORT_CODE", "Código temporário inválido.")
            if matched.get("status") == "expired":
                if changed:
                    self._save(data)
                self._audit("support_session_access_denied", accessor, {"session_id": matched["id"], "code": "SESSION_EXPIRED"})
                raise SupportSessionError("SESSION_EXPIRED", "Sessão de suporte expirada.")
            if matched.get("status") != "active":
                if changed:
                    self._save(data)
                self._audit("support_session_access_denied", accessor, {"session_id": matched["id"], "code": "SESSION_REVOKED"})
                raise SupportSessionError("SESSION_REVOKED", "Sessão de suporte cortada pelo administrador.")
            matched["access_count"] = int(matched.get("access_count") or 0) + 1
            matched["last_access_at"] = now.isoformat()
            self._save(data)
            self._audit("support_session_access_granted", accessor, {"session_id": matched["id"], "access_count": matched["access_count"]})
            return self._public_session(matched)
