#!/usr/bin/env bash
set -euo pipefail

# AegisBox Europe — VM Linux Debian 12/13 End-to-End Smoke Verification (Phase 9.10)
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
COMPOSE_FILE="${ROOT_DIR}/compose.linux.yaml"

pass() { printf '[PASS] %s\n' "$1"; }
fail() { printf '[FAIL] %s\n' "$1" >&2; exit 1; }

echo "=== AegisBox VM Linux Smoke Test ==="

# 1. Compose config valid
docker compose -p aegisbox -f "${COMPOSE_FILE}" config >/dev/null && pass "compose.linux.yaml válido" || fail "compose.linux.yaml inválido"

# 2. Core services running
for svc in mongodb vectordb ollama rag_api api talk_data caddy; do
  st="$(docker compose -p aegisbox -f "${COMPOSE_FILE}" ps --format '{{.Service}}|{{.State}}' | grep "^${svc}|" | cut -d'|' -f2 || true)"
  [[ "${st}" == "running" ]] && pass "serviço ${svc} em execução" || fail "serviço ${svc} em estado: ${st:-missing}"
done

# 3. API & talk_data /health
curl -sf http://127.0.0.1:3080/health >/dev/null && pass "LibreChat api /health OK" || fail "LibreChat api /health falhou"
docker compose -p aegisbox -f "${COMPOSE_FILE}" exec -T talk_data python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5)" && pass "talk_data /health OK" || fail "talk_data /health falhou"

# 4. Caddy HTTPS listener
curl -skf https://127.0.0.1/health >/dev/null && pass "Caddy HTTPS (:443) responde" || echo "[WARN] Caddy HTTPS :443 não devolveu /health diretamente (verifique AEGISBOX_SITE_ADDRESS)"

# 5. Host health signals (backup/watchdog/TLS)
bash "${ROOT_DIR}/scripts/watchdog-aegisbox.sh" "${ROOT_DIR}"
docker compose -p aegisbox -f "${COMPOSE_FILE}" exec -T talk_data python -c "
import json
from pathlib import Path
p = Path('/data/support/host_health.json')
assert p.is_file(), 'host_health.json não criado'
d = json.loads(p.read_text(encoding='utf-8'))
assert 'last_healthcheck_ok' in d, 'last_healthcheck_ok em falta'
print('host_health.json:', d)
" && pass "sinais reais host_health.json ativos" || fail "host_health.json ausente ou inválido"

# 6. Local Day-1 monthly report generation (forced dry run in /tmp)
docker compose -p aegisbox -f "${COMPOSE_FILE}" exec -T talk_data python -c "
from pathlib import Path
from talk_to_data.config import Settings
from talk_to_data.catalog import Catalog
from talk_to_data.aegisbox.db import SecurityRepository
from talk_to_data.aegisbox.update_manager import UpdateManager
from talk_to_data.aegisbox.alerts_and_reports import AlertsConfigManager, ensure_scheduled_monthly_report
s = Settings.from_env()
c = Catalog(s.data_dir, s.namespace, multi_tenant=(s.tenancy_mode == 'multi-tenant'))
r = SecurityRepository(dsn=s.aegisbox_db_dsn, sqlite_path=(None if s.aegisbox_db_dsn else s.data_dir / 'aegisbox_security.sqlite3'), default_tenant_id=s.namespace)
u = UpdateManager(s.data_dir / 'updates')
a = AlertsConfigManager(s.data_dir / 'support')
res = ensure_scheduled_monthly_report(settings=s, catalog=c, repo=r, update_manager=u, alerts_manager=a, tenant_id=s.namespace, output_dir=Path('/tmp/vm_smoke_report'), force=True)
c.close()
assert res['generated'] is True
assert Path(res['files']['pdf']).read_bytes().startswith(b'%PDF-1.4')
print('report_id:', res['report_id'])
" && pass "relatório mensal local (JSON/MD/PDF) gerado" || fail "falha ao gerar relatório mensal"

# 7. Systemd timers check (if systemd is present)
if command -v systemctl >/dev/null 2>&1 && [[ -d /run/systemd/system ]]; then
  for t in aegisbox-watchdog.timer aegisbox-backup.timer aegisbox-security-scan.timer aegisbox-update-pull.timer aegisbox-monthly-report.timer; do
    systemctl is-enabled --quiet "${t}" && pass "timer ${t} ativo" || echo "[WARN] timer ${t} não está enabled"
  done
fi

echo "=== VM Smoke Test concluído ==="
