#!/usr/bin/env bash
set -euo pipefail

# AegisBox Europe — Self-Healing Watchdog (Safe across power loss & crashes)
ROOT_DIR="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
COMPOSE_FILE="${ROOT_DIR}/compose.linux.yaml"

# Respeitar paragem manual intencional via systemd
if command -v systemctl >/dev/null 2>&1 && [[ -d /run/systemd/system ]]; then
  if ! systemctl is-active --quiet aegisbox.service; then
    exit 0
  fi
fi

if ! docker info >/dev/null 2>&1; then
  echo "[aegisbox-watchdog] ERRO: Docker daemon indisponível." >&2
  exit 1
fi

REQUIRED_SERVICES=(
  "mongodb:healthy"
  "vectordb:healthy"
  "ollama:healthy"
  "rag_api:healthy"
  "api:healthy"
  "talk_data:healthy"
  "scanner_worker:running"
  "caddy:healthy"
)

PS_STATUS="$(docker compose -p aegisbox -f "${COMPOSE_FILE}" ps -a --format '{{.Service}}|{{.State}}|{{.Health}}')"
degraded=()

for spec in "${REQUIRED_SERVICES[@]}"; do
  svc="${spec%%:*}"
  expected="${spec#*:}"
  line="$(printf '%s\n' "${PS_STATUS}" | grep "^${svc}|" | head -n1 || true)"
  if [[ -z "${line}" ]]; then
    degraded+=("${svc}=missing")
    continue
  fi
  IFS='|' read -r _svc state health <<< "${line}"
  if [[ "${state}" != "running" ]]; then
    degraded+=("${svc}=${state}")
  elif [[ "${expected}" == "healthy" && "${health}" == "unhealthy" ]]; then
    degraded+=("${svc}=${health}")
  elif [[ "${expected}" == "healthy" && "${health}" != "healthy" ]]; then
    degraded+=("${svc}=${health:-no-health}")
  fi
done

write_host_health() {
  local hc_ok="$1"
  local https_port="443"
  if [[ -f "${ROOT_DIR}/.env" ]]; then
    https_port="$(grep -E '^AEGISBOX_HTTPS_PORT=' "${ROOT_DIR}/.env" | tail -n1 | cut -d= -f2- | tr -d '\"' || true)"
    https_port="${https_port:-443}"
  fi
  docker compose -p aegisbox -f "${COMPOSE_FILE}" exec -T talk_data python -c "
import json, os, socket, ssl
from datetime import datetime, timezone
from pathlib import Path
now = datetime.now(timezone.utc)
cert_days = None
for host, port in (('caddy', 443), ('127.0.0.1', int('${https_port}'))):
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with socket.create_connection((host, port), timeout=3) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                der = ssock.getpeercert(binary_form=True)
        if der:
            from cryptography import x509
            c = x509.load_der_x509_certificate(der)
            exp = getattr(c, 'not_valid_after_utc', None) or c.not_valid_after.replace(tzinfo=timezone.utc)
            cert_days = (exp - now).days
            break
    except Exception:
        continue
p = Path('/data/support/host_health.json')
p.parent.mkdir(parents=True, exist_ok=True)
data = {}
if p.is_file():
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
    except Exception:
        data = {}
data['last_healthcheck_ok'] = (${hc_ok} == 1)
data['last_healthcheck_at'] = now.isoformat()
if cert_days is not None:
    data['cert_days_remaining'] = int(cert_days)
    data['cert_checked_at'] = now.isoformat()
tmp = p.with_suffix('.tmp')
tmp.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
os.replace(tmp, p)
" >/dev/null 2>&1 || true
}

if [[ "${#degraded[@]}" -eq 0 ]]; then
  write_host_health 1
  exit 0
fi

write_host_health 0
echo "[aegisbox-watchdog] Serviços degradados detetados: ${degraded[*]} — iniciando auto-recuperação..."
docker compose -p aegisbox -f "${COMPOSE_FILE}" up -d --no-build --wait
write_host_health 1
echo "[aegisbox-watchdog] Recuperação concluída com sucesso."
