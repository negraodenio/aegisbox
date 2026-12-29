"""Local operator fleet registry for AegisBox appliances (Phase 9.6).

Runs strictly on Denio's machine — OUTSIDE every client appliance:
- NO permanent connection, polling, or remote agent on client boxes.
- NO SaaS, NO cloud database, NO external telemetry.
- Imports ONLY content-free monthly reports (JSON) and content-free diagnostic
  bundles (JSON) voluntarily sent by the client administrator.
- Fail-closed validation rejects any payload containing forbidden client content
  or secret keys (documents, conversations, questions, filenames, temporary_code,
  private_key, etc.).
- Uses only Python standard library (sqlite3, json, html, argparse, hashlib).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

VALID_PLANS = ("pilot", "standard", "pro", "enterprise")
FORBIDDEN_KEYS = frozenset({
    "documents",
    "messages",
    "conversations",
    "questions",
    "filenames",
    "file_content",
    "content",
    "raw_text",
    "chunks",
    "embeddings",
    "temporary_code",
    "private_key",
})
_BOX_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$")


class FleetValidationError(ValueError):
    """Raised when an imported fleet payload violates schema or sovereignty rules."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical_sha256(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _scan_forbidden_keys(obj: Any, path: str = "$") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_low = str(k).strip().lower()
            # 'versions.content' / 'appliance.versions.content' is the content-pack version string,
            # NOT client document content. Reject 'content' everywhere else.
            is_content_version = (
                key_low == "content"
                and path in ("$.versions", "$.appliance.versions")
                and isinstance(v, str)
                and len(v) <= 64
            )
            if key_low in FORBIDDEN_KEYS and not is_content_version:
                raise FleetValidationError(
                    f"Payload rejeitado por conter chave proibida de conteúdo/segredo: '{k}' em {path}."
                )
            _scan_forbidden_keys(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _scan_forbidden_keys(item, f"{path}[{idx}]")


def _assert_metadata_only_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise FleetValidationError("Payload inválido: esperado objeto JSON.")
    if payload.get("schema_version") != "1.0":
        raise FleetValidationError(
            f"schema_version inválido ou ausente: {payload.get('schema_version')!r} (esperado '1.0')."
        )
    _scan_forbidden_keys(payload)
    return payload


def _validate_plan(plan: str) -> str:
    norm = str(plan or "").strip().lower()
    if norm not in VALID_PLANS:
        raise FleetValidationError(
            f"Plano inválido: {plan!r}. Valores aceites: {', '.join(VALID_PLANS)}."
        )
    return norm


def _validate_box_id(box_id: str) -> str:
    clean = str(box_id or "").strip()
    if not _BOX_ID_RE.match(clean):
        raise FleetValidationError(
            f"Identificador de caixa inválido: {box_id!r}."
        )
    return clean


class FleetRegistry:
    """SQLite-backed local registry of client appliances, versions, plans, and alerts."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._init_schema()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "FleetRegistry":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS boxes (
                box_id TEXT PRIMARY KEY,
                client_name TEXT NOT NULL,
                plan TEXT NOT NULL DEFAULT 'standard',
                edition TEXT NOT NULL DEFAULT 'pt',
                deployment_profile TEXT NOT NULL DEFAULT '',
                channel TEXT NOT NULL DEFAULT 'stable',
                stack_version TEXT NOT NULL DEFAULT '',
                models_version TEXT NOT NULL DEFAULT '',
                content_version TEXT NOT NULL DEFAULT '',
                snapshots_count INTEGER NOT NULL DEFAULT 0,
                active_alerts_count INTEGER NOT NULL DEFAULT 0,
                active_alert_rules TEXT NOT NULL DEFAULT '[]',
                corporate_docs_count INTEGER NOT NULL DEFAULT 0,
                corporate_bytes INTEGER NOT NULL DEFAULT 0,
                last_report_month TEXT,
                last_report_at TEXT,
                last_diagnostic_at TEXT,
                notes TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                box_id TEXT NOT NULL,
                submission_type TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL UNIQUE,
                reference_period TEXT,
                imported_at TEXT NOT NULL,
                summary_json TEXT NOT NULL,
                FOREIGN KEY (box_id) REFERENCES boxes(box_id) ON DELETE CASCADE
            );
            """
        )
        self._conn.commit()

    def register_box(
        self,
        box_id: str,
        *,
        client_name: str,
        plan: str = "standard",
        notes: str = "",
    ) -> dict[str, Any]:
        bid = _validate_box_id(box_id)
        cname = str(client_name or "").strip()
        if not cname:
            raise FleetValidationError("client_name é obrigatório.")
        norm_plan = _validate_plan(plan)
        now = _now_iso()
        existing = self._conn.execute("SELECT box_id FROM boxes WHERE box_id = ?", (bid,)).fetchone()
        if existing:
            self._conn.execute(
                "UPDATE boxes SET client_name = ?, plan = ?, notes = ?, updated_at = ? WHERE box_id = ?",
                (cname[:120], norm_plan, str(notes or "").strip()[:500], now, bid),
            )
        else:
            self._conn.execute(
                """
                INSERT INTO boxes (box_id, client_name, plan, notes, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (bid, cname[:120], norm_plan, str(notes or "").strip()[:500], now),
            )
        self._conn.commit()
        return self.get_box(bid)  # type: ignore[return-value]

    def _ensure_box(self, box_id: str, client_name: str | None, plan: str | None) -> dict[str, Any]:
        row = self._conn.execute("SELECT * FROM boxes WHERE box_id = ?", (box_id,)).fetchone()
        if row is None:
            cname = str(client_name or "").strip() or f"Cliente ({box_id})"
            norm_plan = _validate_plan(plan or "standard")
            self.register_box(box_id, client_name=cname, plan=norm_plan)
            row = self._conn.execute("SELECT * FROM boxes WHERE box_id = ?", (box_id,)).fetchone()
        elif client_name is not None or plan is not None:
            new_name = str(client_name).strip()[:120] if client_name else row["client_name"]
            new_plan = _validate_plan(plan) if plan else row["plan"]
            self._conn.execute(
                "UPDATE boxes SET client_name = ?, plan = ?, updated_at = ? WHERE box_id = ?",
                (new_name, new_plan, _now_iso(), box_id),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM boxes WHERE box_id = ?", (box_id,)).fetchone()
        return dict(row)

    def import_monthly_report(
        self,
        payload: dict[str, Any],
        *,
        client_name: str | None = None,
        plan: str | None = None,
    ) -> dict[str, Any]:
        data = _assert_metadata_only_payload(payload)
        required = ("report_id", "month", "appliance_fingerprint", "versions", "channel", "backups", "corporate_memory", "incidents")
        missing = [k for k in required if k not in data]
        if missing:
            raise FleetValidationError(f"Relatório mensal incompleto. Campos ausentes: {', '.join(missing)}.")
        bid = _validate_box_id(str(data["appliance_fingerprint"]))
        versions = data["versions"] if isinstance(data["versions"], dict) else {}
        backups = data["backups"] if isinstance(data["backups"], dict) else {}
        corp = data["corporate_memory"] if isinstance(data["corporate_memory"], dict) else {}
        incidents = data["incidents"] if isinstance(data["incidents"], dict) else {}
        alert_rules = [str(r) for r in (incidents.get("active_alert_rules") or [])]

        digest = _canonical_sha256(data)
        self._ensure_box(bid, client_name, plan)

        dup = self._conn.execute(
            "SELECT id, box_id FROM submissions WHERE payload_sha256 = ?",
            (digest,),
        ).fetchone()
        if dup:
            return {"status": "duplicate", "box_id": bid, "submission_type": "monthly_report", "payload_sha256": digest}

        now = _now_iso()
        summary = {
            "report_id": str(data["report_id"]),
            "month": str(data["month"]),
            "versions": versions,
            "channel": str(data["channel"]),
            "updates_applied_count": int(data.get("updates_applied_count") or 0),
            "rollbacks_count": int(data.get("rollbacks_count") or 0),
            "active_alerts_count": int(incidents.get("active_alerts_count") or 0),
            "active_alert_rules": alert_rules,
        }
        self._conn.execute(
            """
            INSERT INTO submissions (box_id, submission_type, payload_sha256, reference_period, imported_at, summary_json)
            VALUES (?, 'monthly_report', ?, ?, ?, ?)
            """,
            (bid, digest, str(data["month"]), now, json.dumps(summary, ensure_ascii=False)),
        )
        self._conn.execute(
            """
            UPDATE boxes SET
                edition = ?,
                deployment_profile = ?,
                channel = ?,
                stack_version = ?,
                models_version = ?,
                content_version = ?,
                snapshots_count = ?,
                active_alerts_count = ?,
                active_alert_rules = ?,
                corporate_docs_count = ?,
                corporate_bytes = ?,
                last_report_month = ?,
                last_report_at = ?,
                updated_at = ?
            WHERE box_id = ?
            """,
            (
                str(data.get("edition") or "pt"),
                str(data.get("deployment_profile") or ""),
                str(data["channel"]),
                str(versions.get("stack") or ""),
                str(versions.get("models") or ""),
                str(versions.get("content") or ""),
                int(backups.get("snapshots_count") or 0),
                int(incidents.get("active_alerts_count") or 0),
                json.dumps(alert_rules, ensure_ascii=False),
                int(corp.get("documents_count") or 0),
                int(corp.get("total_bytes") or 0),
                str(data["month"]),
                str(data.get("generated_at") or now),
                now,
                bid,
            ),
        )
        self._conn.commit()
        return {"status": "imported", "box_id": bid, "submission_type": "monthly_report", "payload_sha256": digest}

    def import_diagnostic_bundle(
        self,
        payload: dict[str, Any],
        *,
        box_id: str,
        client_name: str | None = None,
        plan: str | None = None,
    ) -> dict[str, Any]:
        data = _assert_metadata_only_payload(payload)
        required = ("appliance", "health", "backups", "updates", "documents_summary")
        missing = [k for k in required if k not in data]
        if missing:
            raise FleetValidationError(f"Diagnóstico incompleto. Campos ausentes: {', '.join(missing)}.")
        bid = _validate_box_id(box_id)
        appliance = data["appliance"] if isinstance(data["appliance"], dict) else {}
        versions = appliance.get("versions") if isinstance(appliance.get("versions"), dict) else {}
        backups = data["backups"] if isinstance(data["backups"], dict) else {}
        updates = data["updates"] if isinstance(data["updates"], dict) else {}
        health = data["health"] if isinstance(data["health"], dict) else {}

        digest = _canonical_sha256(data)
        self._ensure_box(bid, client_name, plan)

        dup = self._conn.execute(
            "SELECT id, box_id FROM submissions WHERE payload_sha256 = ?",
            (digest,),
        ).fetchone()
        if dup:
            return {"status": "duplicate", "box_id": bid, "submission_type": "diagnostic", "payload_sha256": digest}

        now = _now_iso()
        disk = health.get("disk") if isinstance(health.get("disk"), dict) else {}
        summary = {
            "versions": versions,
            "channel": str(appliance.get("channel") or updates.get("channel") or "stable"),
            "snapshots_count": int(backups.get("snapshots_count") or 0),
            "pending_updates": int(updates.get("pending_count") or 0),
            "rolled_back_count": int(updates.get("rolled_back_count") or 0),
            "disk_used_pct": disk.get("used_pct"),
            "temperature_celsius": health.get("temperature_celsius"),
        }
        self._conn.execute(
            """
            INSERT INTO submissions (box_id, submission_type, payload_sha256, reference_period, imported_at, summary_json)
            VALUES (?, 'diagnostic', ?, ?, ?, ?)
            """,
            (bid, digest, str(data.get("generated_at") or now)[:10], now, json.dumps(summary, ensure_ascii=False)),
        )
        self._conn.execute(
            """
            UPDATE boxes SET
                edition = ?,
                deployment_profile = ?,
                channel = ?,
                stack_version = ?,
                models_version = ?,
                content_version = ?,
                snapshots_count = ?,
                last_diagnostic_at = ?,
                updated_at = ?
            WHERE box_id = ?
            """,
            (
                str(appliance.get("edition") or "pt"),
                str(appliance.get("deployment_profile") or ""),
                summary["channel"],
                str(versions.get("stack") or ""),
                str(versions.get("models") or ""),
                str(versions.get("content") or ""),
                int(backups.get("snapshots_count") or 0),
                str(data.get("generated_at") or now),
                now,
                bid,
            ),
        )
        self._conn.commit()
        return {"status": "imported", "box_id": bid, "submission_type": "diagnostic", "payload_sha256": digest}

    def import_file(
        self,
        path: Path,
        *,
        box_id: str | None = None,
        client_name: str | None = None,
        plan: str | None = None,
    ) -> dict[str, Any]:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise FleetValidationError("Ficheiro JSON inválido.")
        if "report_id" in payload and "appliance_fingerprint" in payload:
            return self.import_monthly_report(payload, client_name=client_name, plan=plan)
        if "appliance" in payload and "documents_summary" in payload:
            if not box_id:
                raise FleetValidationError("Indique --box-id ao importar um pacote de diagnóstico.")
            return self.import_diagnostic_bundle(payload, box_id=box_id, client_name=client_name, plan=plan)
        raise FleetValidationError("Tipo de JSON não reconhecido (esperado relatório mensal ou diagnóstico sem conteúdo).")

    def _row_to_box(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        try:
            d["active_alert_rules"] = json.loads(d.get("active_alert_rules") or "[]")
        except json.JSONDecodeError:
            d["active_alert_rules"] = []
        return d

    def list_boxes(self, *, plan: str | None = None, channel: str | None = None) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if plan:
            clauses.append("plan = ?")
            params.append(_validate_plan(plan))
        if channel:
            clauses.append("channel = ?")
            params.append(str(channel).strip().lower())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(f"SELECT * FROM boxes {where} ORDER BY client_name, box_id", params).fetchall()
        return [self._row_to_box(r) for r in rows]

    def get_box(self, box_id: str) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM boxes WHERE box_id = ?", (box_id,)).fetchone()
        if row is None:
            return None
        box = self._row_to_box(row)
        subs = self._conn.execute(
            "SELECT id, submission_type, payload_sha256, reference_period, imported_at, summary_json "
            "FROM submissions WHERE box_id = ? ORDER BY id DESC LIMIT 20",
            (box_id,),
        ).fetchall()
        box["submissions"] = [
            {
                "id": s["id"],
                "submission_type": s["submission_type"],
                "payload_sha256": s["payload_sha256"],
                "reference_period": s["reference_period"],
                "imported_at": s["imported_at"],
                "summary": json.loads(s["summary_json"]),
            }
            for s in subs
        ]
        return box

    def summary(self) -> dict[str, Any]:
        boxes = self.list_boxes()
        by_plan: dict[str, int] = {}
        by_channel: dict[str, int] = {}
        by_stack: dict[str, int] = {}
        with_alerts = 0
        for b in boxes:
            by_plan[b["plan"]] = by_plan.get(b["plan"], 0) + 1
            ch = b.get("channel") or "stable"
            by_channel[ch] = by_channel.get(ch, 0) + 1
            sv = b.get("stack_version") or "desconhecida"
            by_stack[sv] = by_stack.get(sv, 0) + 1
            if int(b.get("active_alerts_count") or 0) > 0:
                with_alerts += 1
        return {
            "total_boxes": len(boxes),
            "boxes_with_active_alerts": with_alerts,
            "by_plan": by_plan,
            "by_channel": by_channel,
            "by_stack_version": by_stack,
        }

    def render_html_dashboard(self, output_path: Path | None = None) -> str:
        """Generate a 100% offline, XSS-safe static HTML fleet dashboard (zero external URLs)."""
        boxes = self.list_boxes()
        sm = self.summary()
        e = html.escape

        rows_html: list[str] = []
        for b in boxes:
            alerts_cnt = int(b.get("active_alerts_count") or 0)
            rules_txt = ", ".join(b.get("active_alert_rules") or [])
            badge = (
                f'<span class="badge warn">{alerts_cnt} alerta(s){" · " + e(rules_txt) if rules_txt else ""}</span>'
                if alerts_cnt > 0
                else '<span class="badge ok">OK</span>'
            )
            corp_mb = round(float(b.get("corporate_bytes") or 0) / (1024 * 1024), 2)
            rows_html.append(
                "<tr>"
                f"<td><strong>{e(str(b['client_name']))}</strong><br><code>{e(str(b['box_id']))}</code></td>"
                f"<td>{e(str(b['plan']))}</td>"
                f"<td>{e(str(b.get('channel') or 'stable'))}</td>"
                f"<td>stack: <code>{e(str(b.get('stack_version') or 'n/d'))}</code><br>"
                f"models: <code>{e(str(b.get('models_version') or 'n/d'))}</code><br>"
                f"content: <code>{e(str(b.get('content_version') or 'n/d'))}</code></td>"
                f"<td>{int(b.get('snapshots_count') or 0)}</td>"
                f"<td>{int(b.get('corporate_docs_count') or 0)} ({corp_mb} MB)</td>"
                f"<td>{e(str(b.get('last_report_month') or '—'))}</td>"
                f"<td>{badge}</td>"
                "</tr>"
            )
        body_rows = "\n".join(rows_html) or '<tr><td colspan="8" class="empty">Nenhuma caixa registada.</td></tr>'
        generated = e(_now_iso()[:19].replace("T", " ") + " UTC")

        doc = f"""<!doctype html>
<html lang="pt-PT">
<head>
<meta charset="utf-8">
<title>AegisBox — Painel Local de Frota</title>
<style>
  body {{ font-family: system-ui, sans-serif; margin: 24px; background: #f8fafc; color: #0f172a; }}
  h1 {{ font-size: 20px; margin: 0 0 4px; }}
  .sub {{ font-size: 12px; color: #475569; margin-bottom: 18px; }}
  .kpis {{ display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 20px; }}
  .kpi {{ background: #fff; border: 1px solid #cbd5e1; border-radius: 8px; padding: 12px 16px; min-width: 140px; }}
  .kpi .v {{ font-size: 22px; font-weight: 700; }}
  .kpi .l {{ font-size: 11px; color: #475569; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #cbd5e1; font-size: 12px; }}
  th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid #e2e8f0; vertical-align: top; }}
  th {{ background: #f1f5f9; font-weight: 600; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; }}
  .badge.ok {{ background: #dcfce7; color: #166534; }}
  .badge.warn {{ background: #fef3c7; color: #92400e; }}
  .empty {{ text-align: center; color: #64748b; padding: 20px; }}
  code {{ font-family: ui-monospace, monospace; font-size: 11px; }}
</style>
</head>
<body>
  <h1>AegisBox — Painel Local de Frota (Operador)</h1>
  <div class="sub">Gerado offline em {generated} · Sem ligação permanente às caixas · Apenas metadados enviados voluntariamente pelos clientes.</div>
  <div class="kpis">
    <div class="kpi"><div class="v">{sm['total_boxes']}</div><div class="l">Total de caixas</div></div>
    <div class="kpi"><div class="v">{sm['boxes_with_active_alerts']}</div><div class="l">Com alertas ativos</div></div>
    <div class="kpi"><div class="v">{sm['by_channel'].get('stable', 0)}</div><div class="l">Canal stable</div></div>
    <div class="kpi"><div class="v">{sm['by_channel'].get('beta', 0)}</div><div class="l">Canal beta</div></div>
  </div>
  <table>
    <thead>
      <tr>
        <th>Cliente / Caixa</th><th>Plano</th><th>Canal</th><th>Versões</th>
        <th>Snapshots</th><th>Memória Corp.</th><th>Últ. Relatório</th><th>Alertas</th>
      </tr>
    </thead>
    <tbody>
      {body_rows}
    </tbody>
  </table>
</body>
</html>
"""
        if output_path is not None:
            out = Path(output_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(doc, encoding="utf-8")
        return doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AegisBox Local Fleet Registry (fora da caixa do cliente)")
    parser.add_argument("--db", default="fleet_registry.sqlite3", help="Caminho para a base SQLite local")
    sub = parser.add_subparsers(dest="command", required=True)

    p_reg = sub.add_parser("register", help="Registar ou atualizar uma caixa de cliente")
    p_reg.add_argument("--box-id", required=True)
    p_reg.add_argument("--client-name", required=True)
    p_reg.add_argument("--plan", default="standard", choices=VALID_PLANS)
    p_reg.add_argument("--notes", default="")

    p_imp = sub.add_parser("import", help="Importar relatório mensal JSON ou diagnóstico sem conteúdo JSON")
    p_imp.add_argument("file")
    p_imp.add_argument("--box-id", default=None)
    p_imp.add_argument("--client-name", default=None)
    p_imp.add_argument("--plan", default=None, choices=VALID_PLANS)

    p_list = sub.add_parser("list", help="Listar caixas registadas")
    p_list.add_argument("--plan", default=None, choices=VALID_PLANS)
    p_list.add_argument("--channel", default=None)

    sub.add_parser("summary", help="Mostrar resumo agregado da frota")

    p_html = sub.add_parser("export-html", help="Exportar painel HTML offline estático")
    p_html.add_argument("--output", required=True)

    args = parser.parse_args(argv)
    with FleetRegistry(Path(args.db)) as reg:
        if args.command == "register":
            res = reg.register_box(args.box_id, client_name=args.client_name, plan=args.plan, notes=args.notes)
            print(json.dumps(res, ensure_ascii=False, indent=2))
        elif args.command == "import":
            res = reg.import_file(Path(args.file), box_id=args.box_id, client_name=args.client_name, plan=args.plan)
            print(json.dumps(res, ensure_ascii=False, indent=2))
        elif args.command == "list":
            print(json.dumps(reg.list_boxes(plan=args.plan, channel=args.channel), ensure_ascii=False, indent=2))
        elif args.command == "summary":
            print(json.dumps(reg.summary(), ensure_ascii=False, indent=2))
        elif args.command == "export-html":
            reg.render_html_dashboard(Path(args.output))
            print(json.dumps({"exported": str(args.output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
