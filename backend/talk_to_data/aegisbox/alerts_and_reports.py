"""Opt-in health alerts & local 1-page monthly report (Phase 9.5).

Sovereignty guarantees:
- Health alerts are DISABLED by default (strict opt-in, audited on every change).
- Alerts carry ONLY health metadata (backup status, disk %, cert expiry days,
  stale pending updates, failed healthcheck) — NEVER documents, conversations,
  questions, emails, or filenames.
- Monthly 1-page reports (JSON / Markdown / PDF) are generated 100% locally.
  Sending a report to support is strictly the client administrator's decision.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import secrets
import threading
from typing import Any, Callable
import uuid

from ..knowledge.doc_studio import markdown_to_pdf_bytes
from .support import (
    _atomic_write_json,
    _collect_forbidden_terms,
    _deep_scrub,
    read_host_health_metrics,
)
from .usage_report import build_aggregated_usage_report

DEFAULT_ALERT_RULES: dict[str, bool] = {
    "backup_failed": True,
    "disk_high": True,
    "cert_expiring": True,
    "update_pending_stale": True,
    "healthcheck_failed": True,
}

_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _parse_iso(ts: Any) -> datetime | None:
    if not isinstance(ts, str) or not ts.strip():
        return None
    raw = ts.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(raw)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def read_host_health_signals(support_dir: Path) -> dict[str, Any]:
    """Read host-written backup/TLS/healthcheck signals from `<support_dir>/host_health.json`."""
    empty: dict[str, Any] = {
        "last_backup_ok": None,
        "last_backup_at": None,
        "cert_days_remaining": None,
        "cert_checked_at": None,
        "last_healthcheck_ok": None,
        "last_healthcheck_at": None,
    }
    path = Path(support_dir) / "host_health.json"
    if not path.is_file():
        return empty
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return empty
    except (OSError, ValueError):
        return empty

    def _opt_bool(v: Any) -> bool | None:
        return v if isinstance(v, bool) else None

    def _opt_int(v: Any) -> int | None:
        return int(v) if isinstance(v, int) and not isinstance(v, bool) else None

    def _opt_str(v: Any) -> str | None:
        return v.strip() if isinstance(v, str) and v.strip() else None

    return {
        "last_backup_ok": _opt_bool(raw.get("last_backup_ok")),
        "last_backup_at": _opt_str(raw.get("last_backup_at")),
        "cert_days_remaining": _opt_int(raw.get("cert_days_remaining")),
        "cert_checked_at": _opt_str(raw.get("cert_checked_at")),
        "last_healthcheck_ok": _opt_bool(raw.get("last_healthcheck_ok")),
        "last_healthcheck_at": _opt_str(raw.get("last_healthcheck_at")),
    }


def _read_or_create_fingerprint(alerts_dir: Path) -> str:
    alerts_dir.mkdir(parents=True, exist_ok=True)
    fp_path = alerts_dir / "appliance_id.txt"
    if fp_path.is_file():
        val = fp_path.read_text(encoding="utf-8").strip()
        if re.fullmatch(r"abx-[a-f0-9]{12}", val):
            return val
    new_fp = "abx-" + secrets.token_hex(6)
    tmp = fp_path.with_suffix(".tmp")
    tmp.write_text(new_fp + "\n", encoding="utf-8")
    tmp.replace(fp_path)
    return new_fp


class AlertsConfigManager:
    """Persists opt-in health alert policy with full audit trail."""

    def __init__(
        self,
        alerts_dir: Path,
        *,
        audit_callback: Callable[[str, str, dict[str, Any]], None] | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ):
        self.alerts_dir = Path(alerts_dir)
        self.alerts_dir.mkdir(parents=True, exist_ok=True)
        self.policy_path = self.alerts_dir / "alerts_policy.json"
        self._lock = threading.RLock()
        self._audit_callback = audit_callback
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        if not self.policy_path.exists():
            _atomic_write_json(
                self.policy_path,
                {
                    "schema_version": "1.0",
                    "enabled": False,
                    "disk_threshold_pct": 85,
                    "cert_warn_days": 30,
                    "update_stale_days": 30,
                    "rules": dict(DEFAULT_ALERT_RULES),
                    "updated_at": None,
                    "updated_by": None,
                },
            )

    def _audit(self, action: str, actor_id: str, metadata: dict[str, Any]) -> None:
        if self._audit_callback is None:
            return
        try:
            self._audit_callback(action, actor_id, metadata)
        except Exception:
            pass

    def get_fingerprint(self) -> str:
        with self._lock:
            return _read_or_create_fingerprint(self.alerts_dir)

    def get_policy(self) -> dict[str, Any]:
        with self._lock:
            data = json.loads(self.policy_path.read_text(encoding="utf-8"))
            rules = dict(DEFAULT_ALERT_RULES)
            for k, v in (data.get("rules") or {}).items():
                if k in rules and isinstance(v, bool):
                    rules[k] = v
            return {
                "enabled": bool(data.get("enabled", False)),
                "disk_threshold_pct": int(data.get("disk_threshold_pct", 85)),
                "cert_warn_days": int(data.get("cert_warn_days", 30)),
                "update_stale_days": int(data.get("update_stale_days", 30)),
                "rules": rules,
                "updated_at": data.get("updated_at"),
                "updated_by": data.get("updated_by"),
            }

    def set_policy(
        self,
        actor_id: str,
        *,
        enabled: bool | None = None,
        disk_threshold_pct: int | None = None,
        cert_warn_days: int | None = None,
        update_stale_days: int | None = None,
        rules: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            current = self.get_policy()
            previous_enabled = current["enabled"]

            if enabled is not None:
                if not isinstance(enabled, bool):
                    raise ValueError("O campo 'enabled' deve ser booleano.")
                current["enabled"] = enabled

            if disk_threshold_pct is not None:
                if isinstance(disk_threshold_pct, bool) or not isinstance(disk_threshold_pct, int) or not 50 <= disk_threshold_pct <= 99:
                    raise ValueError("O limiar de disco deve estar entre 50 e 99%.")
                current["disk_threshold_pct"] = disk_threshold_pct

            if cert_warn_days is not None:
                if isinstance(cert_warn_days, bool) or not isinstance(cert_warn_days, int) or not 7 <= cert_warn_days <= 120:
                    raise ValueError("Os dias de aviso de certificado devem estar entre 7 e 120.")
                current["cert_warn_days"] = cert_warn_days

            if update_stale_days is not None:
                if isinstance(update_stale_days, bool) or not isinstance(update_stale_days, int) or not 7 <= update_stale_days <= 180:
                    raise ValueError("Os dias para atualização pendente devem estar entre 7 e 180.")
                current["update_stale_days"] = update_stale_days

            if rules is not None:
                if not isinstance(rules, dict):
                    raise ValueError("O campo 'rules' deve ser um objeto.")
                merged = dict(current["rules"])
                for k, v in rules.items():
                    if k not in DEFAULT_ALERT_RULES:
                        raise ValueError(f"Regra de alerta desconhecida: {k}.")
                    if not isinstance(v, bool):
                        raise ValueError(f"Valor inválido para a regra '{k}': use booleano.")
                    merged[k] = v
                current["rules"] = merged

            now_iso = self._now_fn().isoformat()
            payload = {
                "schema_version": "1.0",
                **current,
                "updated_at": now_iso,
                "updated_by": actor_id,
            }
            _atomic_write_json(self.policy_path, payload)
            self._audit(
                "alerts_policy_updated",
                actor_id,
                {
                    "previous_enabled": previous_enabled,
                    "enabled": current["enabled"],
                    "disk_threshold_pct": current["disk_threshold_pct"],
                    "cert_warn_days": current["cert_warn_days"],
                    "update_stale_days": current["update_stale_days"],
                    "rules": current["rules"],
                },
            )
            return self.get_policy()


def evaluate_health_alerts(
    *,
    policy: dict[str, Any],
    health: dict[str, Any],
    update_status: dict[str, Any] | None = None,
    last_backup_ok: bool | None = None,
    cert_days_remaining: int | None = None,
    last_healthcheck_ok: bool | None = None,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Evaluate strictly metadata-only health alerts against the configured policy."""
    now = now_dt or datetime.now(timezone.utc)
    upd = update_status or {}
    rules = {**DEFAULT_ALERT_RULES, **(policy.get("rules") or {})}
    enabled = bool(policy.get("enabled", False))
    disk_threshold = int(policy.get("disk_threshold_pct", 85))
    cert_warn_days = int(policy.get("cert_warn_days", 30))
    update_stale_days = int(policy.get("update_stale_days", 30))

    alerts: list[dict[str, Any]] = []

    # 1. backup_failed
    if rules.get("backup_failed"):
        notices = upd.get("admin_notices") or []
        backup_notice_failed = any(
            not n.get("acknowledged") and "backup" in str(n.get("title") or "").lower() and n.get("severity") in {"critical", "warning"}
            for n in notices
        )
        if last_backup_ok is False or backup_notice_failed:
            alerts.append({
                "rule": "backup_failed",
                "severity": "critical",
                "title": "Backup falhado",
                "detail": "O último ciclo de backup registou falha. Verifique o armazenamento de cópias de segurança.",
                "metric": {"last_backup_ok": False},
                "detected_at": now.isoformat(),
            })

    # 2. disk_high (>85% default)
    if rules.get("disk_high"):
        disk = (health or {}).get("disk") or {}
        used_pct = disk.get("used_pct")
        if isinstance(used_pct, (int, float)) and used_pct > disk_threshold:
            alerts.append({
                "rule": "disk_high",
                "severity": "critical" if used_pct >= 95 else "warning",
                "title": f"Espaço em disco elevado ({used_pct}%)",
                "detail": f"Utilização de disco acima do limiar configurado ({disk_threshold}%).",
                "metric": {"used_pct": float(used_pct), "threshold_pct": disk_threshold},
                "detected_at": now.isoformat(),
            })

    # 3. cert_expiring (<=30d default)
    if rules.get("cert_expiring") and cert_days_remaining is not None and cert_days_remaining <= cert_warn_days:
        alerts.append({
            "rule": "cert_expiring",
            "severity": "critical" if cert_days_remaining <= 7 else "warning",
            "title": f"Certificado a expirar em {cert_days_remaining} dia(s)",
            "detail": f"Renove o certificado TLS antes do vencimento (aviso ativo para <= {cert_warn_days} dias).",
            "metric": {"days_remaining": int(cert_days_remaining), "warn_days": cert_warn_days},
            "detected_at": now.isoformat(),
        })

    # 4. update_pending_stale (>30d default)
    if rules.get("update_pending_stale"):
        pending = upd.get("pending") or []
        max_age_days = -1
        for pkg in pending:
            staged_dt = _parse_iso(pkg.get("staged_at"))
            if staged_dt is not None:
                age_days = (now - staged_dt).days
                if age_days > max_age_days:
                    max_age_days = age_days
        if max_age_days > update_stale_days:
            alerts.append({
                "rule": "update_pending_stale",
                "severity": "warning",
                "title": f"Atualização pendente há {max_age_days} dia(s)",
                "detail": f"Existe pelo menos uma atualização assinada por aprovar há mais de {update_stale_days} dias.",
                "metric": {"oldest_pending_days": int(max_age_days), "stale_days": update_stale_days},
                "detected_at": now.isoformat(),
            })

    # 5. healthcheck_failed
    if rules.get("healthcheck_failed"):
        notices = upd.get("admin_notices") or []
        hc_notice_failed = any(
            not n.get("acknowledged")
            and n.get("severity") == "critical"
            and any(kw in str(n.get("title") or "").lower() for kw in ("healthcheck", "rollback"))
            for n in notices
        )
        if last_healthcheck_ok is False or (last_healthcheck_ok is None and hc_notice_failed):
            alerts.append({
                "rule": "healthcheck_failed",
                "severity": "critical",
                "title": "Verificação de saúde falhada",
                "detail": "Um healthcheck pós-atualização ou do serviço falhou. Consulte o histórico de atualizações.",
                "metric": {"last_healthcheck_ok": False},
                "detected_at": now.isoformat(),
            })

    return {
        "opt_in_enabled": enabled,
        "dispatch_allowed": enabled,
        "triggered_count": len(alerts),
        "alerts": alerts,
        "policy": policy,
        "privacy_guarantee": (
            "Alertas opt-in contendo apenas metadados de saúde (backup, disco, certificado, "
            "atualizações e healthcheck). Sem documentos, conversas, perguntas ou nomes de ficheiros."
        ),
    }


def _normalize_month(raw_month: str | None, now: datetime) -> str:
    if raw_month and _MONTH_RE.match(raw_month.strip()):
        return raw_month.strip()
    if raw_month and raw_month.strip():
        raise ValueError("Formato de mês inválido. Use AAAA-MM.")
    return now.strftime("%Y-%m")


def _in_month(ts: Any, month: str) -> bool:
    dt = _parse_iso(ts)
    if dt is None:
        return False
    return dt.strftime("%Y-%m") == month


def build_monthly_report_data(
    *,
    settings: Any,
    catalog: Any,
    repo: Any,
    update_manager: Any,
    alerts_manager: AlertsConfigManager,
    tenant_id: str,
    month: str | None = None,
    started_at_ts: float | None = None,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Generate a strictly content-free 1-page monthly report dictionary."""
    now = now_dt or datetime.now(timezone.utc)
    target_month = _normalize_month(month, now)
    forbidden, docs = _collect_forbidden_terms(catalog, tenant_id)

    corp_docs = [d for d in docs if (d.get("scope") or "corporate") == "corporate"]
    corp_bytes = sum(int(d.get("size") or 0) for d in corp_docs)

    upd_status = update_manager.get_status() if update_manager is not None else {}
    hist = upd_status.get("history") or []
    month_hist = [h for h in hist if _in_month(h.get("timestamp"), target_month)]
    updates_applied = sum(1 for h in month_hist if h.get("status") in {"applied", "key_rotated"})
    rollbacks_count = sum(1 for h in month_hist if h.get("status") == "rolled_back")
    rejected_count = sum(1 for h in month_hist if h.get("status") == "rejected")
    snapshots = upd_status.get("snapshots") or []

    health = read_host_health_metrics(getattr(settings, "data_dir", Path(".")))
    signals = read_host_health_signals(alerts_manager.alerts_dir)
    policy = alerts_manager.get_policy()
    alerts_eval = evaluate_health_alerts(
        policy=policy,
        health=health,
        update_status=upd_status,
        last_backup_ok=signals["last_backup_ok"],
        cert_days_remaining=signals["cert_days_remaining"],
        last_healthcheck_ok=signals["last_healthcheck_ok"],
        now_dt=now,
    )

    try:
        agg_usage = build_aggregated_usage_report(repo, catalog, tenant_id, days=30)
    except Exception:
        agg_usage = {
            "period_days": 30,
            "totals": {
                "documents_uploaded": 0,
                "rag_queries": 0,
                "validations": 0,
                "drafts_generated": 0,
                "corrections_applied": 0,
                "total_actions": 0,
            },
            "groups": [],
        }

    uptime_hours = 0.0
    if started_at_ts is not None:
        uptime_hours = round(max(0.0, now.timestamp() - float(started_at_ts)) / 3600.0, 2)

    audit_errors = 0
    if repo is not None and hasattr(repo, "list_audit_events"):
        try:
            events, _ = repo.list_audit_events(limit=500, offset=0, tenant_id=tenant_id)
            audit_errors = sum(
                1
                for ev in events
                if _in_month(ev.get("timestamp") or ev.get("created_at"), target_month)
                and str(ev.get("result") or "").lower() in {"error", "failure"}
            )
        except Exception:
            audit_errors = 0

    report = {
        "report_id": f"rep-{target_month}-{uuid.uuid4().hex[:8]}",
        "schema_version": "1.0",
        "month": target_month,
        "generated_at": now.isoformat(),
        "appliance_fingerprint": alerts_manager.get_fingerprint(),
        "edition": getattr(settings, "edition", "pt"),
        "deployment_profile": getattr(settings, "deployment_profile", "unconfigured"),
        "versions": upd_status.get("current_versions") or {},
        "channel": upd_status.get("channel") or "stable",
        "uptime_hours": uptime_hours,
        "backups": {
            "snapshots_count": len(snapshots),
            "latest_snapshot": snapshots[0] if snapshots else None,
            "last_update_at": upd_status.get("last_update_at"),
        },
        "updates_applied_count": updates_applied,
        "rollbacks_count": rollbacks_count,
        "updates_rejected_count": rejected_count,
        "corporate_memory": {
            "documents_count": len(corp_docs),
            "total_bytes": corp_bytes,
        },
        "aggregated_usage": {
            "period_days": agg_usage.get("period_days", 30),
            "totals": agg_usage.get("totals") or {},
        },
        "incidents": {
            "active_alerts_count": alerts_eval["triggered_count"],
            "active_alert_rules": [a["rule"] for a in alerts_eval["alerts"]],
            "rollbacks_in_month": rollbacks_count,
            "rejected_updates_in_month": rejected_count,
            "audit_error_events": audit_errors,
        },
        "alerts_opt_in_enabled": bool(policy.get("enabled", False)),
        "privacy_guarantee": (
            "Relatório mensal de 1 página gerado localmente. Não contém documentos, nomes de ficheiros, "
            "conversas, perguntas nem atividade individual. O envio ao suporte é decisão exclusiva do cliente."
        ),
    }
    return _deep_scrub(report, forbidden)


def render_monthly_report_markdown(report: dict[str, Any]) -> str:
    """Render a compact 1-page PT-PT Markdown monthly report."""
    versions = report.get("versions") or {}
    backups = report.get("backups") or {}
    corp = report.get("corporate_memory") or {}
    usage_totals = (report.get("aggregated_usage") or {}).get("totals") or {}
    incidents = report.get("incidents") or {}
    corp_mb = round(float(corp.get("total_bytes") or 0) / (1024 * 1024), 2)
    rules_txt = ", ".join(incidents.get("active_alert_rules") or []) or "nenhum"

    lines = [
        f"# Relatório Mensal AegisBox — {report.get('month', '')}",
        "",
        f"**ID:** `{report.get('report_id', '')}`  ",
        f"**Identificador da caixa:** `{report.get('appliance_fingerprint', '')}`  ",
        f"**Edição / Perfil:** `{report.get('edition', 'pt')}` / `{report.get('deployment_profile', 'unconfigured')}`  ",
        f"**Canal de atualizações:** `{report.get('channel', 'stable')}`  ",
        f"**Alertas opt-in:** {'Ativos' if report.get('alerts_opt_in_enabled') else 'Desativados (por omissão)'}",
        "",
        "## 1. Versões e Disponibilidade",
        "| Indicador | Valor |",
        "| --- | --- |",
        f"| Stack | `{versions.get('stack', 'n/d')}` |",
        f"| Modelos | `{versions.get('models', 'n/d')}` |",
        f"| Conteúdo (cláusulas/templates) | `{versions.get('content', 'n/d')}` |",
        f"| Tempo ativo do serviço (sessão atual) | {report.get('uptime_hours', 0)} h |",
        "",
        "## 2. Backups e Atualizações",
        "| Indicador | Valor |",
        "| --- | --- |",
        f"| Snapshots preservados | {backups.get('snapshots_count', 0)} |",
        f"| Último snapshot | `{backups.get('latest_snapshot') or 'nenhum'}` |",
        f"| Atualizações aplicadas no mês | {report.get('updates_applied_count', 0)} |",
        f"| Rollbacks no mês | {report.get('rollbacks_count', 0)} |",
        f"| Pacotes recusados no mês | {report.get('updates_rejected_count', 0)} |",
        "",
        "## 3. Memória Corporativa e Utilização Agregada (30 dias)",
        "| Indicador | Valor |",
        "| --- | --- |",
        f"| Documentos corporativos | {corp.get('documents_count', 0)} |",
        f"| Tamanho da memória corporativa | {corp_mb} MB |",
        f"| Documentos carregados (total agregado) | {usage_totals.get('documents_uploaded', 0)} |",
        f"| Consultas RAG (total agregado) | {usage_totals.get('rag_queries', 0)} |",
        f"| Validações documentais | {usage_totals.get('validations', 0)} |",
        f"| Minutas geradas | {usage_totals.get('drafts_generated', 0)} |",
        f"| Total de ações agregadas | {usage_totals.get('total_actions', 0)} |",
        "",
        "## 4. Incidentes e Alertas",
        "| Indicador | Valor |",
        "| --- | --- |",
        f"| Alertas de saúde ativos | {incidents.get('active_alerts_count', 0)} ({rules_txt}) |",
        f"| Rollbacks registados | {incidents.get('rollbacks_in_month', 0)} |",
        f"| Eventos de erro na auditoria | {incidents.get('audit_error_events', 0)} |",
        "",
        "---",
        f"*{report.get('privacy_guarantee', '')}*",
    ]
    return "\n".join(lines) + "\n"


def render_monthly_report_pdf(report: dict[str, Any]) -> bytes:
    """Render a local 1-page A4 PDF monthly report."""
    md = render_monthly_report_markdown(report)
    return markdown_to_pdf_bytes(
        f"Relatório Mensal AegisBox — {report.get('month', '')}",
        md,
        subtitle=f"Caixa {report.get('appliance_fingerprint', '')} · Canal {report.get('channel', 'stable')} · Sem conteúdo do cliente",
    )


def _previous_month_str(now: datetime) -> str:
    if now.month == 1:
        return f"{now.year - 1:04d}-12"
    return f"{now.year:04d}-{now.month - 1:02d}"


def ensure_scheduled_monthly_report(
    *,
    settings: Any,
    catalog: Any,
    repo: Any,
    update_manager: Any,
    alerts_manager: AlertsConfigManager,
    tenant_id: str,
    output_dir: Path,
    now_dt: datetime | None = None,
    started_at_ts: float | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Generate the previous month's content-free report (JSON/MD/PDF) locally on day 1."""
    now = now_dt or datetime.now(timezone.utc)
    if not force and now.day != 1:
        return {"generated": False, "reason": "not_report_day", "day": now.day}

    prev_month = _previous_month_str(now)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / f"aegisbox-relatorio-{prev_month}.json"
    md_path = out / f"aegisbox-relatorio-{prev_month}.md"
    pdf_path = out / f"aegisbox-relatorio-{prev_month}.pdf"

    if json_path.is_file() and not force:
        return {
            "generated": False,
            "already_exists": True,
            "month": prev_month,
            "files": {"json": str(json_path), "markdown": str(md_path), "pdf": str(pdf_path)},
        }

    report = build_monthly_report_data(
        settings=settings,
        catalog=catalog,
        repo=repo,
        update_manager=update_manager,
        alerts_manager=alerts_manager,
        tenant_id=tenant_id,
        month=prev_month,
        started_at_ts=started_at_ts,
        now_dt=now,
    )
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_monthly_report_markdown(report), encoding="utf-8")
    pdf_path.write_bytes(render_monthly_report_pdf(report))

    if repo is not None and hasattr(repo, "append_audit"):
        try:
            repo.append_audit(
                source="support",
                category="monthly_report",
                action="monthly_report_auto_generated",
                resource=prev_month,
                actor_id="scheduler",
                result="success",
                correlation_id="repauto-" + uuid.uuid4().hex[:12],
                metadata={"report_id": report["report_id"], "month": prev_month},
                tenant_id=tenant_id,
            )
        except Exception:
            pass

    return {
        "generated": True,
        "month": prev_month,
        "report_id": report["report_id"],
        "files": {"json": str(json_path), "markdown": str(md_path), "pdf": str(pdf_path)},
    }
