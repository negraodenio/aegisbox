#!/usr/bin/env bash
set -euo pipefail

# AegisBox Europe — Close Self-Registration & Persist Hardened State
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${ROOT_DIR}/.env"
COMPOSE_FILE="${ROOT_DIR}/compose.linux.yaml"
PROJECT_NAME="${COMPOSE_PROJECT_NAME:-aegisbox}"
CHECK_URL="http://127.0.0.1:3080"
DO_RESTART=1
SKIP_HTTP=0
WAIT_TIMEOUT=90

usage() {
  cat <<'EOF'
Uso: close-registration.sh [opções]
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

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "ERROR: Ficheiro .env não encontrado em ${ENV_FILE}. Execute first-boot-setup.sh primeiro." >&2
  exit 1
fi

update_env_var() {
  local file="$1" key="$2" val="$3"
  local tmp_file
  umask 0177
  tmp_file="$(mktemp "${file}.tmp.XXXXXX")"
  if grep -q "^${key}=" "${file}"; then
    awk -v k="${key}" -v v="${val}" '
      BEGIN { done = 0 }
      $0 ~ ("^" k "=") && !done { print k "=" v; done = 1; next }
      { print }
    ' "${file}" > "${tmp_file}"
  else
    cat "${file}" > "${tmp_file}"
    if [[ -s "${tmp_file}" ]] && [[ -n "$(tail -c1 "${tmp_file}")" ]]; then
      printf '\n' >> "${tmp_file}"
    fi
    printf '%s=%s\n' "${key}" "${val}" >> "${tmp_file}"
  fi
  mv "${tmp_file}" "${file}"
  chmod 0600 "${file}"
}

update_env_var "${ENV_FILE}" "ALLOW_REGISTRATION" "false"

if ! grep -qx 'ALLOW_REGISTRATION=false' "${ENV_FILE}"; then
  echo "ERROR: Falha ao confirmar ALLOW_REGISTRATION=false em ${ENV_FILE}." >&2
  exit 1
fi

if [[ "${DO_RESTART}" -eq 1 ]]; then
  command -v docker >/dev/null 2>&1 || {
    echo "ERROR: docker não encontrado para aplicar ALLOW_REGISTRATION=false ao serviço api." >&2
    exit 1
  }
  docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" up -d --force-recreate --no-deps api
fi

HTTP_VERIFIED="skipped"
if [[ "${SKIP_HTTP}" -eq 0 ]]; then
  command -v curl >/dev/null 2>&1 || {
    echo "ERROR: curl não encontrado para validar ${CHECK_URL}/api/config." >&2
    exit 1
  }
  deadline=$(( $(date +%s) + WAIT_TIMEOUT ))
  verified=0
  last_body=""
  while [[ $(date +%s) -le ${deadline} ]]; do
    if body="$(curl -fsS --max-time 5 "${CHECK_URL%/}/api/config" 2>/dev/null || true)"; then
      last_body="${body}"
      if printf '%s' "${body}" | grep -Eq '"registrationEnabled"[[:space:]]*:[[:space:]]*false'; then
        verified=1
        break
      fi
    fi
    sleep 2
  done
  if [[ "${verified}" -ne 1 ]]; then
    echo "ERROR: Não foi possível confirmar registrationEnabled=false em ${CHECK_URL%/}/api/config (última resposta: ${last_body})." >&2
    exit 1
  fi
  HTTP_VERIFIED="verified_false"
fi

AUDIT_LOG="$(dirname "${ENV_FILE}")/.registration-audit.log"
touch "${AUDIT_LOG}"
chmod 0600 "${AUDIT_LOG}"
printf '%s | CLOSE_REGISTRATION | env=%s | http=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${ENV_FILE}" "${HTTP_VERIFIED}" >> "${AUDIT_LOG}"

echo "REGISTRATION_CLOSED ALLOW_REGISTRATION=false http=${HTTP_VERIFIED} env=${ENV_FILE}"
