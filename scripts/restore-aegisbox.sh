#!/usr/bin/env bash
set -euo pipefail

# Verified Linux Restore Script (requires explicit --confirm to protect active data)
if [[ "${1:-}" == "" || "${2:-}" != "--confirm" ]]; then
  echo "Uso: $0 <caminho-do-backup> --confirm" >&2
  echo "ATENÇÃO: Execução abortada por segurança sem --confirm." >&2
  exit 1
fi

BACKUP_DIR="$1"
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

if [[ ! -f "${BACKUP_DIR}/SHA256SUMS" ]]; then
  echo "ERROR: SHA256SUMS não encontrado em ${BACKUP_DIR}" >&2
  exit 1
fi

echo "[1/3] Validando integridade SHA-256..."
(cd "${BACKUP_DIR}" && sha256sum -c SHA256SUMS)

echo "[2/3] Parando serviços aplicacionais antes do restauro..."
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" stop api talk_data scanner_worker rag_api

set -a
# shellcheck disable=SC1091
source "${ROOT_DIR}/.env"
set +a

echo "[3/3] Restaurando volumes e bases de dados..."
for archive in "${BACKUP_DIR}"/volumes/*.tar.gz; do
  vol="$(basename "${archive}" .tar.gz)"
  docker volume create "${vol}" >/dev/null
  docker run --rm -i -v "${vol}:/target" debian:bookworm-slim sh -c "rm -rf /target/* && tar -xzf - -C /target" < "${archive}"
done

docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" up -d --wait mongodb vectordb ollama
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" exec -T -e MONGO_PWD="${MONGO_PASSWORD}" mongodb sh -c 'mongorestore --username iaowner --password "$MONGO_PWD" --authenticationDatabase admin --archive --gzip --drop' < "${BACKUP_DIR}/db/mongodb.archive.gz"
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" exec -T -e PGPASSWORD="${POSTGRES_PASSWORD}" vectordb pg_restore -U librechat -d librechat_rag --clean --if-exists < "${BACKUP_DIR}/db/vectordb.dump"

docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" up -d --wait
"${ROOT_DIR}/scripts/health-check.sh" "${ROOT_DIR}"
echo "RESTORE_COMPLETE"
