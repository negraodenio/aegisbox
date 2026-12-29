#!/usr/bin/env bash
# ==============================================================================
# AegisBox Europe v2.2.0 — Importação Offline de AMALIA-9B GGUF para o Ollama
# Valida SHA-256 oficial antes de criar o modelo `amalia-9b` no contentor.
# ==============================================================================
set -euo pipefail

BUNDLE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
MODELS_DIR="${BUNDLE_DIR}/models"
OLLAMA_CONTAINER="${OLLAMA_CONTAINER:-aegisbox-ollama-1}"

Q5_FILE="AMALIA-9B-0626-DPO-Q5_K_M.gguf"
Q5_SHA256="6a31fb0b1f631da4df693405d07f9f3c3244485d8c7961fe006f5c7acc5db308"

Q4_FILE="AMALIA-9B-0626-DPO-Q4_K_M.gguf"
Q4_SHA256="86b8e576153638b3bb638dd1e774f64750226deab6f86ddc4307e95c0236bcad"

QUANT=""
for arg in "$@"; do
  case "$arg" in
    --quant=Q5_K_M) QUANT="Q5_K_M" ;;
    --quant=Q4_K_M) QUANT="Q4_K_M" ;;
    *)
      echo "Uso: $0 [--quant=Q5_K_M|Q4_K_M]" >&2
      exit 2
      ;;
  esac
done

if [[ -z "${QUANT}" ]]; then
  if [[ -f "${MODELS_DIR}/${Q5_FILE}" ]]; then
    QUANT="Q5_K_M"
  elif [[ -f "${MODELS_DIR}/${Q4_FILE}" ]]; then
    QUANT="Q4_K_M"
  else
    echo "ERRO: Nenhum ficheiro AMALIA GGUF encontrado em ${MODELS_DIR}/." >&2
    exit 1
  fi
fi

if [[ "${QUANT}" == "Q4_K_M" ]]; then
  GGUF_FILE="${Q4_FILE}"
  EXPECTED_SHA="${Q4_SHA256}"
else
  GGUF_FILE="${Q5_FILE}"
  EXPECTED_SHA="${Q5_SHA256}"
fi

GGUF_PATH="${MODELS_DIR}/${GGUF_FILE}"
if [[ ! -f "${GGUF_PATH}" ]]; then
  echo "ERRO: Ficheiro não encontrado: ${GGUF_PATH}" >&2
  exit 1
fi

echo "[1/4] A verificar SHA-256 obrigatório de ${GGUF_FILE}..."
ACTUAL_SHA="$(sha256sum "${GGUF_PATH}" | awk '{print $1}')"
if [[ "${ACTUAL_SHA,,}" != "${EXPECTED_SHA,,}" ]]; then
  echo "ERRO: SHA-256 não confere! Importação bloqueada." >&2
  echo "  Esperado: ${EXPECTED_SHA}" >&2
  echo "  Obtido:   ${ACTUAL_SHA}" >&2
  exit 1
fi
echo "[OK] SHA-256 verificado (${ACTUAL_SHA:0:16}...)."

echo "[2/4] A copiar GGUF para o contentor ${OLLAMA_CONTAINER}..."
docker cp "${GGUF_PATH}" "${OLLAMA_CONTAINER}:/tmp/${GGUF_FILE}"

echo "[3/4] A criar modelo 'amalia-9b' (Apache 2.0 · pt-PT) no Ollama..."
MODELFILE="$(cat <<EOF
FROM /tmp/${GGUF_FILE}
TEMPLATE """{{- range .Messages }}<|im_start|>{{ .Role }}
{{ .Content }}<|im_end|>
{{ end }}<|im_start|>assistant
"""
SYSTEM """És o AMALIA, assistente soberano da plataforma AegisBox Europe (Edição Portugal). Respondes sempre em português europeu (pt-PT), com rigor técnico e jurídico, citando apenas factos e artigos presentes nos documentos fornecidos."""
PARAMETER stop <|im_end|>
EOF
)"
printf '%s\n' "${MODELFILE}" | docker exec -i "${OLLAMA_CONTAINER}" ollama create amalia-9b -f /dev/stdin
docker exec "${OLLAMA_CONTAINER}" rm -f "/tmp/${GGUF_FILE}"

echo "[4/4] A gravar .models-provenance.json..."
LIC_SHA="missing"
if [[ -f "${BUNDLE_DIR}/licenses/AMALIA-9B-APACHE-2.0.txt" ]]; then
  LIC_SHA="$(sha256sum "${BUNDLE_DIR}/licenses/AMALIA-9B-APACHE-2.0.txt" | awk '{print $1}')"
fi
cat > "${BUNDLE_DIR}/.models-provenance.json" <<EOF
{
  "recorded_at_utc": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "edition": "pt",
  "model": "amalia-9b",
  "quant": "${QUANT}",
  "gguf_file": "${GGUF_FILE}",
  "gguf_sha256": "${ACTUAL_SHA}",
  "license_file": "licenses/AMALIA-9B-APACHE-2.0.txt",
  "license_file_sha256": "${LIC_SHA}",
  "import_mode": "offline_local_gguf"
}
EOF
chmod 0644 "${BUNDLE_DIR}/.models-provenance.json"

echo "[OK] Modelos atuais no Ollama:"
docker exec "${OLLAMA_CONTAINER}" ollama list
docker exec "${OLLAMA_CONTAINER}" ollama ps || true
