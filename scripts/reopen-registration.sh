#!/usr/bin/env bash
set -euo pipefail

# AegisBox Europe — Audited Administrative Recovery for Temporarily Reopening Registration
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${ROOT_DIR}/.env"
COMPOSE_FILE="${ROOT_DIR}/compose.linux.yaml"
PROJECT_NAME="${COMPOSE_PROJECT_NAME:-aegisbox}"
CHECK_URL="http://127.0.0.1:3080"
CONFIRM=0
REASON=""
DO_RESTART=1
SKIP_HTTP=0
WAIT_TIMEOUT=90

usage() {
  cat <<'EOF'
Uso: reopen-registration.sh --confirm --reason "<motivo>" [opções]
  --confirm              Obrigatório: confirma autorização explícita do operador
  --reason "<texto>"     Obrigatório: motivo registado no log de auditoria local
  --env-file <path>      Caminho do .env (predefinição: <root>/.env)
  --compose-file <path>  Manifesto Docker Compose (predefinição: <root>/compose.linux.yaml)
  --project <name>       Nome do projeto Docker Compose (predefinição: aegisbox)
  --url <http_url>       URL base do LibreChat para verificação HTTP (predefinição: http://127.0.0.1:3080)
  --no-restart           Atualiza apenas .env sem invocar docker compose
  --skip-http-check      Não executa verificação HTTP /api/config
  --timeout <segundos>   Tempo máximo de espera pela resposta HTTP (predefinição: 90)
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --confirm) CONFIRM=1; shift ;;
    --reason) REASON="${2:-}"; shift 2 ;;
    --env-file) ENV_FILE="$2"; shift 2 ;;
    --compose-file) COMPOSE_FILE="$2"; shift 2 ;;
    --project) PROJECT_NAME="$2"; shift 2 ;;
    --url) CHECK_URL="$2"; shift 2 ;;
    --no-restart) DO_RESTART=0; shift ;;
    --skip-http-check) SKIP_HTTP=1; shift ;;
    --timeout) WAIT_TIMEOUT="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Opção desconhecida: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ "${CONFIRM}" -ne 1 ]]; then
  echo "ABORTADO: Reabertura de registo requer --confirm explícito." >&2
  exit 1
fi

REASON_TRIMMED="$(printf '%s' "${REASON}" | tr '\r\n' ' ' | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
if [[ -z "${REASON_TRIMMED}" || "${#REASON_TRIMMED}" -lt 5 ]]; then
  echo "ABORTADO: Indique um motivo administrativo válido com --reason \"<motivo>\" (mínimo 5 caracteres)." >&2
  exit 1
fi

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "ERROR: Ficheiro .env não encontrado em ${ENV_FILE}." >&2
  exit 1
fi

umask 0177
tmp_file="$(mktemp "${ENV_FILE}.tmp.XXXXXX")"
if grep -q '^ALLOW_REGISTRATION=' "${ENV_FILE}"; then
  awk '
    BEGIN { done = 0 }
    /^ALLOW_REGISTRATION=/ && !done { print "ALLOW_REGISTRATION=true"; done = 1; next }
    { print }
  ' "${ENV_FILE}" > "${tmp_file}"
else
  cat "${ENV_FILE}" > "${tmp_file}"
  printf '\nALLOW_REGISTRATION=true\n' >> "${tmp_file}"
fi
mv "${tmp_file}" "${ENV_FILE}"
chmod 0600 "${ENV_FILE}"

if [[ "${DO_RESTART}" -eq 1 ]]; then
  docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" up -d --force-recreate --no-deps api
fi

HTTP_VERIFIED="skipped"
if [[ "${SKIP_HTTP}" -eq 0 ]]; then
  deadline=$(( $(date +%s) + WAIT_TIMEOUT ))
  verified=0
  last_body=""
  while [[ $(date +%s) -le ${deadline} ]]; do
    if body="$(curl -fsS --max-time 5 "${CHECK_URL%/}/api/config" 2>/dev/null || true)"; then
      last_body="${body}"
      if printf '%s' "${body}" | grep -Eq '"registrationEnabled"[[:space:]]*:[[:space:]]*true'; then
        verified=1
        break
      fi
    fi
    sleep 2
  done
  if [[ "${verified}" -ne 1 ]]; then
    echo "ERROR: Não foi possível confirmar registrationEnabled=true em ${CHECK_URL%/}/api/config (última resposta: ${last_body})." >&2
    exit 1
  fi
  HTTP_VERIFIED="verified_true"
fi

AUDIT_LOG="$(dirname "${ENV_FILE}")/.registration-audit.log"
touch "${AUDIT_LOG}"
chmod 0600 "${AUDIT_LOG}"
printf '%s | REOPEN_REGISTRATION | actor=%s | reason=%s | http=%s\n' \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${USER:-root}" "${REASON_TRIMMED}" "${HTTP_VERIFIED}" >> "${AUDIT_LOG}"

echo "REGISTRATION_REOPENED ALLOW_REGISTRATION=true http=${HTTP_VERIFIED}"
echo "IMPORTANTE: Assim que concluir o registo autorizado, execute imediatamente: $(dirname "$0")/close-registration.sh"
