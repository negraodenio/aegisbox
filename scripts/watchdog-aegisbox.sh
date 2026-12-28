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

if [[ "${#degraded[@]}" -eq 0 ]]; then
  exit 0
fi

echo "[aegisbox-watchdog] Serviços degradados detetados: ${degraded[*]} — iniciando auto-recuperação..."
docker compose -p aegisbox -f "${COMPOSE_FILE}" up -d --no-build --wait
echo "[aegisbox-watchdog] Recuperação concluída com sucesso."
