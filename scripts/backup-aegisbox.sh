#!/usr/bin/env bash
set -euo pipefail

# Consistent Linux Backup for all AegisBox volumes + databases + optional AES-256 encryption + rotation
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BACKUP_BASE="/var/backups/aegisbox"
ENCRYPT=0
KEEP_COUNT="${BACKUP_KEEP_COUNT:-7}"

for arg in "$@"; do
  case "$arg" in
    --encrypt) ENCRYPT=1 ;;
    --keep=*) KEEP_COUNT="${arg#*=}" ;;
    --*) echo "Opção desconhecida: $arg" >&2; exit 2 ;;
    *) BACKUP_BASE="$arg" ;;
  esac
done

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DEST="${BACKUP_BASE}/${STAMP}"

report_backup_status() {
  local ok_val="$1"
  local ts
  ts="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" exec -T talk_data python -c "
import json, os
from pathlib import Path
p = Path('/data/support/host_health.json')
p.parent.mkdir(parents=True, exist_ok=True)
data = {}
if p.is_file():
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
    except Exception:
        data = {}
data['last_backup_ok'] = (${ok_val} == 1)
data['last_backup_at'] = '${ts}'
tmp = p.with_suffix('.tmp')
tmp.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
os.replace(tmp, p)
" >/dev/null 2>&1 || true
}

trap 'report_backup_status 0' ERR

mkdir -p "${DEST}/volumes" "${DEST}/db"
chmod 0700 "${BACKUP_BASE}" "${DEST}"

set -a
# shellcheck disable=SC1091
source "${ROOT_DIR}/.env"
set +a

echo "[1/5] MongoDB mongodump..."
docker exec -e MONGO_PWD="${MONGO_PASSWORD}" aegisbox-mongodb-1 sh -c 'mongodump --username iaowner --password "$MONGO_PWD" --authenticationDatabase admin --archive --gzip' > "${DEST}/db/mongodb.archive.gz" 2>"${DEST}/db/mongodb.log" || \
  docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" exec -T -e MONGO_PWD="${MONGO_PASSWORD}" mongodb sh -c 'mongodump --username iaowner --password "$MONGO_PWD" --authenticationDatabase admin --archive --gzip' > "${DEST}/db/mongodb.archive.gz"

echo "[2/5] PostgreSQL pg_dump..."
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" exec -T -e PGPASSWORD="${POSTGRES_PASSWORD}" vectordb pg_dump -U librechat -d librechat_rag -Fc > "${DEST}/db/vectordb.dump"

echo "[3/5] SQLite Online Backup API (catalog.sqlite3)..."
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" exec -T talk_data python -c "
import sqlite3
src = sqlite3.connect('/data/catalog.sqlite3')
dst = sqlite3.connect('/tmp/catalog.backup.sqlite3')
src.backup(dst)
dst.close(); src.close()
"
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" cp talk_data:/tmp/catalog.backup.sqlite3 "${DEST}/db/catalog.sqlite3"

echo "[4/5] Archiving persistent volumes & generating SHA-256..."
for vol in $(docker volume ls -q --filter "label=com.docker.compose.project=aegisbox"); do
  docker run --rm -v "${vol}:/source:ro" debian:bookworm-slim tar -czf - -C /source . > "${DEST}/volumes/${vol}.tar.gz"
done

(cd "${DEST}" && find . -type f ! -name 'SHA256SUMS' -print0 | xargs -0 sha256sum > "${DEST}/SHA256SUMS")
(cd "${DEST}" && sha256sum -c SHA256SUMS)

PASS_FILE="${AEGISBOX_BACKUP_PASSPHRASE_FILE:-}"
if [[ "${ENCRYPT}" -eq 1 || -n "${PASS_FILE}" ]]; then
  if [[ -z "${PASS_FILE}" || ! -f "${PASS_FILE}" ]]; then
    echo "ERROR: Defina AEGISBOX_BACKUP_PASSPHRASE_FILE apontando para um ficheiro de palavra-passe (chmod 0400)." >&2
    exit 1
  fi
  echo "[5/5] Cifrando backup com AES-256-CBC (PBKDF2)..."
  ENC_FILE="${BACKUP_BASE}/${STAMP}.tar.gz.enc"
  tar -czf - -C "${BACKUP_BASE}" "${STAMP}" | openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass "file:${PASS_FILE}" -out "${ENC_FILE}"
  sha256sum "${ENC_FILE}" > "${ENC_FILE}.sha256"
  chmod 0600 "${ENC_FILE}" "${ENC_FILE}.sha256"
  rm -rf "${DEST}"
  echo "BACKUP_COMPLETE_ENCRYPTED ${ENC_FILE}"
else
  echo "[5/5] Sem cifragem explícita (--encrypt / AEGISBOX_BACKUP_PASSPHRASE_FILE)."
  echo "BACKUP_COMPLETE ${DEST}"
fi

# Rotation: keep only the newest BACKUP_KEEP_COUNT snapshots (directories or .tar.gz.enc)
if [[ "${KEEP_COUNT}" =~ ^[0-9]+$ ]] && [[ "${KEEP_COUNT}" -ge 1 ]]; then
  mapfile -t OLD_ITEMS < <(find "${BACKUP_BASE}" -mindepth 1 -maxdepth 1 \( -type d -o -name '*.tar.gz.enc' \) | sort -r | tail -n +"$((KEEP_COUNT + 1))")
  for item in "${OLD_ITEMS[@]}"; do
    rm -rf "${item}" "${item}.sha256"
    echo "[retention] Removido backup antigo: ${item}"
  done
fi

trap - ERR
report_backup_status 1
