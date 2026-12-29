#!/usr/bin/env bash
set -euo pipefail

# AegisBox Europe — Environment Validation Script
ROOT_DIR="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
ENV_FILE="${ROOT_DIR}/.env"

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "ERROR: ${ENV_FILE} não encontrado." >&2
  exit 1
fi

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

required_vars=(
  MONGO_PASSWORD
  POSTGRES_PASSWORD
  AEGISBOX_APP_DB_PASSWORD
  AEGISBOX_SCANNER_DB_PASSWORD
  AEGISBOX_RAG_DB_PASSWORD
  CREDS_KEY
  CREDS_IV
  JWT_SECRET
  JWT_REFRESH_SECRET
  TTD_SERVICE_KEY
  TTD_ORG_ID
)

for var_name in "${required_vars[@]}"; do
  val="${!var_name:-}"
  if [[ -z "${val}" || "${val}" == __GENERATE_* ]]; then
    echo "ERROR: Variável obrigatória em falta ou por gerar: ${var_name}" >&2
    exit 1
  fi
done

if [[ ! "${TTD_SERVICE_KEY}" =~ ^[0-9a-fA-F]{32,128}$ ]]; then
  echo "ERROR: TTD_SERVICE_KEY deve ter entre 32 e 128 caracteres hexadecimais." >&2
  exit 1
fi

if [[ ! "${TTD_ORG_ID}" =~ ^[0-9a-fA-F]{32,128}$ ]]; then
  echo "ERROR: TTD_ORG_ID deve ter entre 32 e 128 caracteres hexadecimais." >&2
  exit 1
fi

endpoints_val="${ENDPOINTS:-}"
if [[ -z "${endpoints_val}" ]]; then
  echo "ERROR: ENDPOINTS deve estar explicitamente definido (ex.: ENDPOINTS=custom) para impedir exposição cloud." >&2
  exit 1
fi

if printf '%s' "${endpoints_val}" | grep -Eiq '(^|,)[[:space:]]*(openAI|anthropic|google|azureOpenAI|assistants|azureAssistants|bedrock)[[:space:]]*(,|$)'; then
  echo "ERROR: ENDPOINTS contém provedor cloud não autorizado (${endpoints_val}). Use ENDPOINTS=custom." >&2
  exit 1
fi

if [[ "${ALLOW_REGISTRATION:-false}" == "true" ]]; then
  echo "WARN: ALLOW_REGISTRATION=true está ativo. Feche o registo após criar o administrador inicial: scripts/close-registration.sh" >&2
fi

edition_val="$(printf '%s' "${AEGISBOX_EDITION:-pt}" | tr '[:upper:]' '[:lower:]')"
case "${edition_val}" in
  pt|fr|es|de|pl) ;;
  *)
    echo "ERROR: AEGISBOX_EDITION inválido (${edition_val}). Use: pt | fr | es | de | pl." >&2
    exit 1
    ;;
esac

if [[ "${edition_val}" == "pt" && -n "${CHAT_MODEL:-}" ]]; then
  chat_low="$(printf '%s' "${CHAT_MODEL}" | tr '[:upper:]' '[:lower:]')"
  if [[ "${chat_low}" != amalia* ]]; then
    if [[ "${AEGISBOX_ENABLE_EUROLLM:-false}" == "true" && "${chat_low}" == eurollm* ]]; then
      :
    else
      echo "ERROR: Na edição PT (AEGISBOX_EDITION=pt), CHAT_MODEL deve ser AMALIA (atual: ${CHAT_MODEL}). Mistral/Ministral/Teuken não são permitidos na edição PT." >&2
      exit 1
    fi
  fi
fi

perms="$(stat -c '%a' "${ENV_FILE}" 2>/dev/null || echo '600')"
if [[ "${perms}" != "600" && "${perms}" != "400" ]]; then
  echo "WARN: Recomenda-se chmod 600 em ${ENV_FILE} (atual: ${perms})." >&2
fi

echo "AEGISBOX_ENV_VALID edition=${edition_val} profile=${AEGISBOX_DEPLOYMENT_PROFILE:-unconfigured} endpoints=${endpoints_val} allow_registration=${ALLOW_REGISTRATION:-unset}"
