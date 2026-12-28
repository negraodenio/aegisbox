#!/usr/bin/env bash
set -euo pipefail

# AegisBox Europe — Resilient Boot & Power-Loss Recovery Script
ROOT_DIR="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
COMPOSE_FILE="${ROOT_DIR}/compose.linux.yaml"

if [[ ! -f "${COMPOSE_FILE}" ]]; then
  echo "ERRO: Manifesto não encontrado: ${COMPOSE_FILE}" >&2
  exit 1
fi

echo "[aegisbox-boot] Aguardando Docker Engine operacional..."
docker_ready=0
for attempt in $(seq 1 30); do
  if docker info >/dev/null 2>&1; then
    docker_ready=1
    break
  fi
  echo "[aegisbox-boot] Docker ainda indisponível (tentativa ${attempt}/30); aguardando 2s..."
  sleep 2
done

if [[ "${docker_ready}" -ne 1 ]]; then
  echo "ERRO: Docker Engine não ficou operacional após 60s." >&2
  exit 1
fi

max_attempts=3
started=0
for attempt in $(seq 1 "${max_attempts}"); do
  echo "[aegisbox-boot] Subindo stack aegisbox (tentativa ${attempt}/${max_attempts})..."
  if docker compose -p aegisbox -f "${COMPOSE_FILE}" up -d --no-build --wait; then
    started=1
    break
  fi
  if [[ "${attempt}" -lt "${max_attempts}" ]]; then
    echo "[aegisbox-boot] Arranque parcial ou replay WAL/journal em curso; nova tentativa em 10s..." >&2
    sleep 10
  fi
done

if [[ "${started}" -ne 1 ]]; then
  echo "ERRO: Falha ao subir stack aegisbox após ${max_attempts} tentativas." >&2
  exit 1
fi

"${ROOT_DIR}/scripts/health-check.sh" "${ROOT_DIR}"
echo "[aegisbox-boot] Stack AegisBox operacional."
