#!/usr/bin/env bash
set -euo pipefail

# Controlled Upgrade Procedure (forces backup verification check first)
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BACKUP_DIR="${1:-/var/backups/aegisbox}"

echo "[1/4] Validando ambiente..."
"${ROOT_DIR}/scripts/validate-env.sh" "${ROOT_DIR}"

echo "[2/4] Executando backup pré-atualização obrigatório..."
"${ROOT_DIR}/scripts/backup-aegisbox.sh" "${BACKUP_DIR}"

echo "[3/4] Reconstruindo e aplicando atualização controlada (volumes preservados)..."
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" build
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" up -d --wait

echo "[4/4] Validando saúde pós-atualização..."
"${ROOT_DIR}/scripts/health-check.sh" "${ROOT_DIR}"
echo "UPDATE_COMPLETE"
