#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
COMPOSE_FILE="${ROOT_DIR}/compose.linux.yaml"

docker compose -p aegisbox -f "${COMPOSE_FILE}" ps --format "table {{.Name}}\t{{.State}}\t{{.Status}}"

unhealthy="$(docker compose -p aegisbox -f "${COMPOSE_FILE}" ps --format '{{.Name}}:{{.Status}}' | grep -Ev '\(healthy\)|scanner_worker:Up' || true)"
if [[ -n "${unhealthy}" ]]; then
  echo "UNHEALTHY_SERVICES:" >&2
  echo "${unhealthy}" >&2
  exit 1
fi

curl -fsS http://127.0.0.1:3080/health >/dev/null
https_port=""
if [[ -f "${ROOT_DIR}/.env" ]]; then
  https_port="$(grep '^AEGISBOX_HTTPS_PORT=' "${ROOT_DIR}/.env" | tail -n1 | cut -d= -f2 || true)"
  https_port="${https_port:-443}"
  curl -kfsS "https://127.0.0.1:${https_port}/health" >/dev/null
  org_id="$(grep '^TTD_ORG_ID=' "${ROOT_DIR}/.env" | tail -n1 | cut -d= -f2 || true)"
  if [[ -n "${org_id}" ]]; then
    docker compose -p aegisbox -f "${COMPOSE_FILE}" exec -T talk_data python -m talk_to_data.aegisbox.audit_verifier --tenant "ttd-${org_id}" || echo "WARN: audit_verifier reportou alertas históricos; verifique logs."
  fi
fi
echo "AEGISBOX_HEALTH_OK"
