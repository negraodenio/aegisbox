#!/usr/bin/env bash
# ==============================================================================
# AegisBox Europe — Sovereign EU & Portugal LLM Installer (Commercial Apache 2.0)
# Installs:
#   - Embeddings: bge-m3:567m
#   - AMALIA 9B DPO GGUF (Portugal, pt-PT native — padrão; --skip-amalia para omitir) [Apache 2.0]
#   - Mistral AI: ministral-3:3b (16 GB+) / mistral:7b (32 GB+)    [Apache 2.0]
#   - Teuken-7B Commercial v0.4 (EU/Fraunhofer, --with-teuken)      [Apache 2.0]
# Explicitly excludes non-commercial Teuken v0.6 (CC-BY-NC-4.0) and non-EU LLMs.
# ==============================================================================
set -euo pipefail

COMPOSE_PROJECT="${COMPOSE_PROJECT:-aegisbox}"
OLLAMA_CONTAINER="${OLLAMA_CONTAINER:-${COMPOSE_PROJECT}-ollama-1}"
PROFILE="${AEGISBOX_DEPLOYMENT_PROFILE:-entry_16gb}"
WITH_AMALIA=1
WITH_TEUKEN=0
AMALIA_QUANT_OVERRIDE="${AMALIA_QUANT:-}"

for arg in "$@"; do
  case "$arg" in
    --profile=*) PROFILE="${arg#*=}" ;;
    --with-amalia) WITH_AMALIA=1 ;;
    --skip-amalia) WITH_AMALIA=0 ;;
    --with-teuken) WITH_TEUKEN=1 ;;
    --quant=*) AMALIA_QUANT_OVERRIDE="${arg#*=}" ;;
    *)
      echo "Uso: $0 [--profile=entry_16gb|mid_32gb|enterprise_64gb] [--skip-amalia] [--with-amalia] [--quant=Q4_K_M|Q8_0] [--with-teuken]" >&2
      exit 2
      ;;
  esac
done

PROFILE="${PROFILE//-/_}"

if [ -n "${AMALIA_QUANT_OVERRIDE}" ]; then
  AMALIA_QUANT_SEL="${AMALIA_QUANT_OVERRIDE}"
elif [ "${PROFILE}" = "enterprise_64gb" ]; then
  AMALIA_QUANT_SEL="Q8_0"
else
  AMALIA_QUANT_SEL="Q4_K_M"
fi

echo "[AegisBox EU] A instalar embeddings BGE-M3, AMALIA-9B (padrão pt-PT) e motor Mistral (${PROFILE})..."
docker exec "${OLLAMA_CONTAINER}" ollama pull bge-m3:567m
docker exec "${OLLAMA_CONTAINER}" ollama pull ministral-3:3b

if [ "${PROFILE}" = "mid_32gb" ] || [ "${PROFILE}" = "enterprise_64gb" ]; then
  docker exec "${OLLAMA_CONTAINER}" ollama pull mistral:7b
fi

if [ "${WITH_AMALIA}" -eq 1 ]; then
  AMALIA_HF="${AMALIA_HF_REPO:-hf.co/duarteocarmo/AMALIA-9B-0626-DPO-GGUF:${AMALIA_QUANT_SEL}}"
  echo "[AegisBox Portugal] A importar AMALIA-9B-0626-DPO (${AMALIA_QUANT_SEL} · Apache 2.0 · pt-PT)..."
  docker exec "${OLLAMA_CONTAINER}" ollama pull "${AMALIA_HF}"

  MODELFILE_CONTENT=$(cat <<EOF
FROM ${AMALIA_HF}
TEMPLATE """{{- range .Messages }}<|im_start|>{{ .Role }}
{{ .Content }}<|im_end|>
{{ end }}<|im_start|>assistant
"""
SYSTEM """És o AMALIA, assistente soberano da plataforma AegisBox Europe. Respondes sempre em português europeu (pt-PT), com rigor técnico e jurídico, citando apenas factos e artigos presentes nos documentos fornecidos."""
PARAMETER stop <|im_end|>
EOF
)
  if ! printf '%s\n' "${MODELFILE_CONTENT}" | docker exec -i "${OLLAMA_CONTAINER}" ollama create amalia-9b -f /dev/stdin; then
    docker exec "${OLLAMA_CONTAINER}" ollama cp "${AMALIA_HF}" amalia-9b || true
  fi
  if [ -n "${AMALIA_GGUF_SHA256:-}" ]; then
    echo "[AegisBox Portugal] A verificar SHA-256 esperado do modelo AMALIA..."
    ACTUAL_DIGEST="$(docker exec "${OLLAMA_CONTAINER}" ollama list | awk '/amalia-9b/{print $2; exit}')"
    if [ -n "${ACTUAL_DIGEST}" ] && ! echo "${AMALIA_GGUF_SHA256}" | grep -qi "^${ACTUAL_DIGEST}"; then
      echo "ERRO: Digest do AMALIA (${ACTUAL_DIGEST}) não corresponde a AMALIA_GGUF_SHA256 (${AMALIA_GGUF_SHA256})." >&2
      exit 1
    fi
  fi
fi

if [ "${WITH_TEUKEN}" -eq 1 ]; then
  echo "[AegisBox EU] A importar Teuken-7B-instruct-commercial-v0.4 (Apache 2.0; v0.6 CC-BY-NC excluída)..."
  TEUKEN_HF="${TEUKEN_HF_REPO:-hf.co/openGPT-X/Teuken-7B-instruct-commercial-v0.4}"
  if echo "${TEUKEN_HF}" | grep -qiE '0\.6|cc-by-nc'; then
    echo "ERRO: Variante Teuken não comercial bloqueada pela política Apache 2.0." >&2
    exit 1
  fi
  docker exec "${OLLAMA_CONTAINER}" ollama pull "${TEUKEN_HF}"
  docker exec "${OLLAMA_CONTAINER}" ollama cp "${TEUKEN_HF}" teuken-7b-commercial || true
fi

PROVENANCE_FILE="$(cd "$(dirname "$0")/.." && pwd)/.models-provenance.json"
MODELS_LIST="$(docker exec "${OLLAMA_CONTAINER}" ollama list | tail -n +2 | awk '{printf "{\"name\":\"%s\",\"id\":\"%s\"},", $1, $2}' | sed 's/,$//')"
cat > "${PROVENANCE_FILE}" <<EOF
{
  "recorded_at_utc": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "profile": "${PROFILE}",
  "amalia_source": "${AMALIA_HF:-skipped}",
  "amalia_quant": "${AMALIA_QUANT_SEL}",
  "amalia_license_note": "Apache 2.0 declared upstream; verify GGUF quant provenance before commercial redistribution.",
  "teuken_enabled": ${WITH_TEUKEN},
  "installed": [${MODELS_LIST}]
}
EOF
chmod 0644 "${PROVENANCE_FILE}"

echo "[AegisBox EU] Modelos locais disponíveis (proveniência registada em .models-provenance.json):"
docker exec "${OLLAMA_CONTAINER}" ollama list
