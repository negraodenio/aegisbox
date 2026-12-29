#!/usr/bin/env python3
"""Minimal health monitor for the operator EU VPS (Phase 9.9).

Checks ONLY VPS infrastructure metrics (uptime, disk, TLS expiry, HTTPS endpoint).
Contains ZERO client data, ZERO client identifiers, and ZERO telemetry from client boxes.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import socket
import ssl
from typing import Any
from urllib.request import urlopen


def evaluate_vps_health(
    *,
    disk_used_pct: float,
    uptime_seconds: float,
    tls_days_remaining: int | None,
    endpoint_ok: bool,
    disk_threshold_pct: float = 85.0,
    tls_warn_days: int = 21,
) -> dict[str, Any]:
    alerts: list[dict[str, Any]] = []
    if disk_used_pct > disk_threshold_pct:
        alerts.append({
            "rule": "vps_disk_high",
            "severity": "critical" if disk_used_pct >= 95.0 else "warning",
            "detail": f"Disco do VPS a {disk_used_pct:.1f}% (limiar {disk_threshold_pct:.0f}%).",
        })
    if tls_days_remaining is not None and tls_days_remaining <= tls_warn_days:
        alerts.append({
            "rule": "vps_tls_expiring",
            "severity": "critical" if tls_days_remaining <= 7 else "warning",
            "detail": f"Certificado TLS expira em {tls_days_remaining} dia(s).",
        })
    if not endpoint_ok:
        alerts.append({
            "rule": "vps_endpoint_down",
            "severity": "critical",
            "detail": "Endpoint HTTPS do VPS indisponível.",
        })
    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "ok": len(alerts) == 0,
        "uptime_hours": round(max(0.0, float(uptime_seconds)) / 3600.0, 2),
        "disk_used_pct": round(float(disk_used_pct), 1),
        "tls_days_remaining": tls_days_remaining,
        "endpoint_ok": bool(endpoint_ok),
        "alerts": alerts,
    }


def check_tls_expiry_days(hostname: str, port: int = 443, timeout: float = 5.0) -> int:
    ctx = ssl.create_default_context()
    with socket.create_connection((hostname, port), timeout=timeout) as sock:
        with ctx.wrap_socket(sock, server_hostname=hostname) as ssock:
            cert = ssock.getpeercert()
    not_after = cert["notAfter"]
    exp_dt = datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
    return (exp_dt - datetime.now(timezone.utc)).days


def _read_uptime_seconds() -> float:
    up = Path("/proc/uptime")
    if up.is_file():
        return float(up.read_text(encoding="utf-8").split()[0])
    return 0.0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AegisBox operator VPS monitor (no client data)")
    parser.add_argument("--hostname", default="updates.aegisbox.pt")
    parser.add_argument("--health-url", default="https://suporte.aegisbox.pt/health")
    parser.add_argument("--disk-path", default="/srv/aegisbox-updates")
    args = parser.parse_args(argv)

    target = Path(args.disk_path) if Path(args.disk_path).exists() else Path(".")
    usage = shutil.disk_usage(target)
    disk_pct = (usage.used / usage.total) * 100.0 if usage.total > 0 else 0.0

    tls_days: int | None = None
    try:
        tls_days = check_tls_expiry_days(args.hostname)
    except Exception:
        tls_days = None

    endpoint_ok = False
    try:
        with urlopen(args.health_url, timeout=5) as resp:  # noqa: S310
            endpoint_ok = resp.status == 200
    except Exception:
        endpoint_ok = False

    res = evaluate_vps_health(
        disk_used_pct=disk_pct,
        uptime_seconds=_read_uptime_seconds(),
        tls_days_remaining=tls_days,
        endpoint_ok=endpoint_ok,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
