#!/usr/bin/env bash
set -euo pipefail

# Verified Linux Restore Script (supports plain directory or AES-256 .tar.gz.enc)
if [[ "${1:-}" == "" || "${2:-}" != "--confirm" ]]; then
  echo "Uso: $0 <caminho-do-backup-ou-.tar.gz.enc> --confirm" >&2
  echo "ATENÇÃO: Execução abortada por segurança sem --confirm." >&2
  exit 1
fi

INPUT_PATH="$1"
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TMP_EXTRACT=""
cleanup() {
  if [[ -n "${TMP_EXTRACT}" && -d "${TMP_EXTRACT}" ]]; then
    rm -rf "${TMP_EXTRACT}"
  fi
}
trap cleanup EXIT

if [[ -f "${INPUT_PATH}" && "${INPUT_PATH}" == *.enc ]]; then
  PASS_FILE="${AEGISBOX_BACKUP_PASSPHRASE_FILE:-}"
  if [[ -z "${PASS_FILE}" || ! -f "${PASS_FILE}" ]]; then
    echo "ERROR: Backup cifrado exige AEGISBOX_BACKUP_PASSPHRASE_FILE." >&2
    exit 1
  fi
  if [[ -f "${INPUT_PATH}.sha256" ]]; then
    sha256sum -c "${INPUT_PATH}.sha256"
  fi
  TMP_EXTRACT="$(mktemp -d)"
  chmod 0700 "${TMP_EXTRACT}"
  openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass "file:${PASS_FILE}" -in "${INPUT_PATH}" | tar -xzf - -C "${TMP_EXTRACT}"
  BACKUP_DIR="$(find "${TMP_EXTRACT}" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
else
  BACKUP_DIR="${INPUT_PATH}"
fi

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
