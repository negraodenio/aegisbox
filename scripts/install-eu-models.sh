#!/usr/bin/env bash
# ==============================================================================
# AegisBox Europe — Edition-Scoped Sovereign Model Installer (Apache 2.0)
#
# Edition PT (default):
#   - Embeddings: bge-m3:567m
#   - Chat LLM:   amalia-9b ONLY (Q5_K_M default on 32 GB, Q4_K_M 16 GB, Q8_0 64 GB)
#   - Optional:   EuroLLM-1.7B ONLY with --with-eurollm (or AEGISBOX_ENABLE_EUROLLM=true)
#   - Zero Mistral/Ministral/Teuken/non-EU pulls in edition PT.
#   - In --production mode (or AEGISBOX_PRODUCTION_MODE=true), AMALIA_GGUF_SHA256
#     is MANDATORY and missing digest fails immediately.
#
# Edition FR (reserved future edition):
#   - Mistral AI (mistral:7b / ministral-3:3b) isolated from PT.
# ==============================================================================
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
COMPOSE_PROJECT="${COMPOSE_PROJECT:-aegisbox}"
OLLAMA_CONTAINER="${OLLAMA_CONTAINER:-${COMPOSE_PROJECT}-ollama-1}"
EDITION="${AEGISBOX_EDITION:-pt}"
PROFILE="${AEGISBOX_DEPLOYMENT_PROFILE:-mid_32gb}"
WITH_EUROLLM=0
if [ "${AEGISBOX_ENABLE_EUROLLM:-false}" = "true" ]; then
  WITH_EUROLLM=1
fi
PRODUCTION_MODE=0
if [ "${AEGISBOX_PRODUCTION_MODE:-false}" = "true" ]; then
  PRODUCTION_MODE=1
fi
AMALIA_QUANT_OVERRIDE="${AMALIA_QUANT:-}"

for arg in "$@"; do
  case "$arg" in
    --edition=*) EDITION="${arg#*=}" ;;
    --profile=*) PROFILE="${arg#*=}" ;;
    --quant=*) AMALIA_QUANT_OVERRIDE="${arg#*=}" ;;
    --with-eurollm) WITH_EUROLLM=1 ;;
    --production) PRODUCTION_MODE=1 ;;
    *)
      echo "Uso: $0 [--edition=pt|fr|es|de|pl] [--profile=entry_16gb|mid_32gb|enterprise_64gb] [--quant=Q4_K_M|Q5_K_M|Q8_0] [--with-eurollm] [--production]" >&2
      exit 2
      ;;
  esac
done

EDITION="$(echo "${EDITION}" | tr '[:upper:]' '[:lower:]')"
PROFILE="${PROFILE//-/_}"

case "${EDITION}" in
  pt|fr|es|de|pl) ;;
  *)
    echo "ERRO: AEGISBOX_EDITION inválido ('${EDITION}'). Use: pt | fr | es | de | pl" >&2
    exit 2
    ;;
esac

if [ -n "${AMALIA_QUANT_OVERRIDE}" ]; then
  AMALIA_QUANT_SEL="${AMALIA_QUANT_OVERRIDE}"
elif [ "${PROFILE}" = "enterprise_64gb" ]; then
  AMALIA_QUANT_SEL="Q8_0"
elif [ "${PROFILE}" = "entry_16gb" ]; then
  AMALIA_QUANT_SEL="Q4_K_M"
else
  AMALIA_QUANT_SEL="Q5_K_M"
fi

echo "[AegisBox ${EDITION^^}] A instalar embeddings bge-m3:567m (${PROFILE})..."
docker exec "${OLLAMA_CONTAINER}" ollama pull bge-m3:567m

AMALIA_HF="none"
ACTUAL_DIGEST=""

if [ "${EDITION}" = "pt" ]; then
  if [ "${PRODUCTION_MODE}" -eq 1 ] && [ -z "${AMALIA_GGUF_SHA256:-}" ]; then
    echo "ERRO: Modo produção na edição PT exige AMALIA_GGUF_SHA256 definido (verificação de proveniência obrigatória)." >&2
    exit 1
  fi

  AMALIA_HF="${AMALIA_HF_REPO:-hf.co/duarteocarmo/AMALIA-9B-0626-DPO-GGUF:${AMALIA_QUANT_SEL}}"
  echo "[AegisBox PT] A importar AMALIA-9B-0626-DPO (${AMALIA_QUANT_SEL} · Apache 2.0 · pt-PT)..."
  docker exec "${OLLAMA_CONTAINER}" ollama pull "${AMALIA_HF}"

  MODELFILE_CONTENT=$(cat <<EOF
FROM ${AMALIA_HF}
TEMPLATE """{{- range .Messages }}<|im_start|>{{ .Role }}
{{ .Content }}<|im_end|>
{{ end }}<|im_start|>assistant
"""
SYSTEM """És o AMALIA, assistente soberano da plataforma AegisBox Europe (Edição Portugal). Respondes sempre em português europeu (pt-PT), com rigor técnico e jurídico, citando apenas factos e artigos presentes nos documentos fornecidos."""
PARAMETER stop <|im_end|>
EOF
)
  if ! printf '%s\n' "${MODELFILE_CONTENT}" | docker exec -i "${OLLAMA_CONTAINER}" ollama create amalia-9b -f /dev/stdin; then
    docker exec "${OLLAMA_CONTAINER}" ollama cp "${AMALIA_HF}" amalia-9b || true
  fi

  ACTUAL_DIGEST="$(docker exec "${OLLAMA_CONTAINER}" ollama list | awk '/amalia-9b/{print $2; exit}')"
  if [ -n "${AMALIA_GGUF_SHA256:-}" ]; then
    echo "[AegisBox PT] A verificar SHA-256 esperado do modelo AMALIA..."
    if [ -z "${ACTUAL_DIGEST}" ] || ! echo "${AMALIA_GGUF_SHA256}" | grep -qi "^${ACTUAL_DIGEST}"; then
      echo "ERRO: Digest do AMALIA (${ACTUAL_DIGEST:-vazio}) não corresponde a AMALIA_GGUF_SHA256 (${AMALIA_GGUF_SHA256})." >&2
      exit 1
    fi
  fi

  if [ "${WITH_EUROLLM}" -eq 1 ]; then
    EUROLLM_HF="${EUROLLM_HF_REPO:-hf.co/utter-project/EuroLLM-1.7B-Instruct}"
    echo "[AegisBox PT] A importar modelo leve opcional EuroLLM-1.7B (Apache 2.0)..."
    docker exec "${OLLAMA_CONTAINER}" ollama pull "${EUROLLM_HF}"
    docker exec "${OLLAMA_CONTAINER}" ollama cp "${EUROLLM_HF}" eurollm-1.7b || true
  fi

elif [ "${EDITION}" = "fr" ]; then
  echo "[AegisBox FR] Edição França reservada — a instalar família Mistral AI (Apache 2.0)..."
  if [ "${PROFILE}" = "entry_16gb" ]; then
    docker exec "${OLLAMA_CONTAINER}" ollama pull ministral-3:3b
  else
    docker exec "${OLLAMA_CONTAINER}" ollama pull mistral:7b
  fi
else
  echo "[AegisBox ${EDITION^^}] Edição placeholder — Teuken-7B Commercial v0.4 (Apache 2.0)..."
  TEUKEN_HF="${TEUKEN_HF_REPO:-hf.co/openGPT-X/Teuken-7B-instruct-commercial-v0.4}"
  if echo "${TEUKEN_HF}" | grep -qiE '0\.6|cc-by-nc'; then
    echo "ERRO: Variante Teuken não comercial bloqueada pela política Apache 2.0." >&2
    exit 1
  fi
  docker exec "${OLLAMA_CONTAINER}" ollama pull "${TEUKEN_HF}"
  docker exec "${OLLAMA_CONTAINER}" ollama cp "${TEUKEN_HF}" teuken-7b-commercial || true
fi

# Archive Apache 2.0 license notice + provenance metadata
mkdir -p "${ROOT_DIR}/licenses"
if [ -f "${ROOT_DIR}/licenses/AMALIA-9B-APACHE-2.0.txt" ]; then
  LIC_SHA="$(sha256sum "${ROOT_DIR}/licenses/AMALIA-9B-APACHE-2.0.txt" | awk '{print $1}')"
else
  LIC_SHA="not_archived"
fi

PROVENANCE_FILE="${ROOT_DIR}/.models-provenance.json"
MODELS_LIST="$(docker exec "${OLLAMA_CONTAINER}" ollama list | tail -n +2 | awk '{printf "{\"name\":\"%s\",\"id\":\"%s\"},", $1, $2}' | sed 's/,$//')"
cat > "${PROVENANCE_FILE}" <<EOF
{
  "recorded_at_utc": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "edition": "${EDITION}",
  "profile": "${PROFILE}",
  "production_mode": ${PRODUCTION_MODE},
  "amalia_source": "${AMALIA_HF}",
  "amalia_quant": "${AMALIA_QUANT_SEL}",
  "amalia_digest": "${ACTUAL_DIGEST}",
  "amalia_expected_sha256": "${AMALIA_GGUF_SHA256:-}",
  "license_file": "licenses/AMALIA-9B-APACHE-2.0.txt",
  "license_file_sha256": "${LIC_SHA}",
  "eurollm_enabled": ${WITH_EUROLLM},
  "installed": [${MODELS_LIST}]
}
EOF
chmod 0644 "${PROVENANCE_FILE}"

echo "[AegisBox ${EDITION^^}] Modelos instalados e proveniência gravada em .models-provenance.json:"
docker exec "${OLLAMA_CONTAINER}" ollama list
echo "[AegisBox ${EDITION^^}] Estado de execução / offload (confirme que não está 100% CPU quando iGPU estiver ativo):"
docker exec "${OLLAMA_CONTAINER}" ollama ps || true
