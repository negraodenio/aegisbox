#!/usr/bin/env bash
set -euo pipefail

# Consistent Linux Backup for all AegisBox volumes + databases + SHA-256 verification
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BACKUP_BASE="${1:-/var/backups/aegisbox}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DEST="${BACKUP_BASE}/${STAMP}"

mkdir -p "${DEST}/volumes" "${DEST}/db"
chmod 0700 "${BACKUP_BASE}" "${DEST}"

set -a
# shellcheck disable=SC1091
source "${ROOT_DIR}/.env"
set +a

echo "[1/4] MongoDB mongodump..."
docker exec -e MONGO_PWD="${MONGO_PASSWORD}" aegisbox-mongodb-1 sh -c 'mongodump --username iaowner --password "$MONGO_PWD" --authenticationDatabase admin --archive --gzip' > "${DEST}/db/mongodb.archive.gz" 2>"${DEST}/db/mongodb.log" || \
  docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" exec -T -e MONGO_PWD="${MONGO_PASSWORD}" mongodb sh -c 'mongodump --username iaowner --password "$MONGO_PWD" --authenticationDatabase admin --archive --gzip' > "${DEST}/db/mongodb.archive.gz"

echo "[2/4] PostgreSQL pg_dump..."
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" exec -T -e PGPASSWORD="${POSTGRES_PASSWORD}" vectordb pg_dump -U librechat -d librechat_rag -Fc > "${DEST}/db/vectordb.dump"

echo "[3/4] SQLite Online Backup API (catalog.sqlite3)..."
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" exec -T talk_data python -c "
import sqlite3
src = sqlite3.connect('/data/catalog.sqlite3')
dst = sqlite3.connect('/tmp/catalog.backup.sqlite3')
src.backup(dst)
dst.close(); src.close()
"
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" cp talk_data:/tmp/catalog.backup.sqlite3 "${DEST}/db/catalog.sqlite3"

echo "[4/4] Archiving persistent volumes (excluding globals) & generating SHA-256..."
for vol in $(docker volume ls -q --filter "label=com.docker.compose.project=aegisbox"); do
  docker run --rm -v "${vol}:/source:ro" debian:bookworm-slim tar -czf - -C /source . > "${DEST}/volumes/${vol}.tar.gz"
done

(cd "${DEST}" && find . -type f ! -name 'SHA256SUMS' -print0 | xargs -0 sha256sum > "${DEST}/SHA256SUMS")
(cd "${DEST}" && sha256sum -c SHA256SUMS)
echo "BACKUP_COMPLETE ${DEST}"
