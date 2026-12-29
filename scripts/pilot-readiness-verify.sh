#!/usr/bin/env bash
# ==============================================================================
# AegisBox Europe — Physical Debian 12 Mini-PC Pilot Acceptance Checklist
# ==============================================================================
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PROJECT="${COMPOSE_PROJECT:-aegisbox}"

echo "=== AEGISBOX v2.1.4 — PILOT READINESS CHECK ==="
echo "Data UTC: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "Host: $(uname -a)"
echo "RAM Total: $(free -h | awk '/Mem:/ {print $2}') | Livre: $(free -h | awk '/Mem:/ {print $4}')"
echo "Disco /: $(df -h / | awk 'NR==2 {print $4 " livre de " $2}')"

echo "--- Serviços Compose ---"
docker compose -p "${PROJECT}" -f "${ROOT_DIR}/compose.linux.yaml" ps

echo "--- Política de Ambiente ---"
grep -E '^(ENDPOINTS|ALLOW_REGISTRATION|AEGISBOX_DEPLOYMENT_PROFILE|CHAT_MODEL|EMBEDDINGS_MODEL|RAG_CONTEXT_CHARS|TTD_TRUE_STREAMING)=' "${ROOT_DIR}/.env" || true

echo "--- Verificação Offline & Registo ---"
"${ROOT_DIR}/scripts/verify-offline-mode.sh" || true

echo "--- Systemd Timers ---"
systemctl list-timers --no-pager 'aegisbox-*' 2>/dev/null || echo "systemd timers não disponíveis neste ambiente"

echo "--- Proveniência dos Modelos ---"
if [[ -f "${ROOT_DIR}/.models-provenance.json" ]]; then
  cat "${ROOT_DIR}/.models-provenance.json"
else
  echo "AVISO: .models-provenance.json ausente — execute install-eu-models.sh"
fi

echo "=== FIM DO CHECKLIST ==="
