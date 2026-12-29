#!/usr/bin/env bash
# ==============================================================================
# AegisBox Europe v2.2.0 — Download de Modelos Edição PT com Retoma + SHA-256
# Edição PT: EXCLUSIVAMENTE AMALIA-9B (Apache 2.0) + embeddings bge-m3:567m.
# ==============================================================================
set -euo pipefail

BUNDLE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
MODELS_DIR="${BUNDLE_DIR}/models"
mkdir -p "${MODELS_DIR}"

HF_BASE="https://huggingface.co/duarteocarmo/AMALIA-9B-0626-DPO-GGUF/resolve/main"

Q5_FILE="AMALIA-9B-0626-DPO-Q5_K_M.gguf"
Q5_SHA256="6a31fb0b1f631da4df693405d07f9f3c3244485d8c7961fe006f5c7acc5db308"

Q4_FILE="AMALIA-9B-0626-DPO-Q4_K_M.gguf"
Q4_SHA256="86b8e576153638b3bb638dd1e774f64750226deab6f86ddc4307e95c0236bcad"

QUANT="Q5_K_M"
WITH_BOTH=0
PULL_BGEM3=0
IMPORT_AFTER=0

for arg in "$@"; do
  case "$arg" in
    --quant=Q5_K_M) QUANT="Q5_K_M" ;;
    --quant=Q4_K_M) QUANT="Q4_K_M" ;;
    --both) WITH_BOTH=1 ;;
    --pull-bgem3) PULL_BGEM3=1 ;;
    --import) IMPORT_AFTER=1 ;;
    *)
      echo "Uso: $0 [--quant=Q5_K_M|Q4_K_M] [--both] [--pull-bgem3] [--import]" >&2
      exit 2
      ;;
  esac
done

download_and_verify() {
  local fname="$1"
  local expected="$2"
  local dest="${MODELS_DIR}/${fname}"
  local url="${HF_BASE}/${fname}?download=true"

  if [[ -f "${dest}" ]]; then
    echo "[INFO] ${fname} já existe — a verificar SHA-256..."
    local cur
    cur="$(sha256sum "${dest}" | awk '{print $1}')"
    if [[ "${cur,,}" == "${expected,,}" ]]; then
      echo "[OK] ${fname} já verificado (${cur:0:16}...)."
      return 0
    fi
    echo "[AVISO] Ficheiro parcial/diferente detetado — a retomar com curl -C -..."
  fi

  echo "[INFO] A descarregar ${fname} (com retoma automática)..."
  curl -fL -C - --retry 5 --retry-delay 5 -o "${dest}" "${url}"

  echo "[INFO] A verificar SHA-256 oficial..."
  local actual
  actual="$(sha256sum "${dest}" | awk '{print $1}')"
  if [[ "${actual,,}" != "${expected,,}" ]]; then
    echo "ERRO: SHA-256 inválido para ${fname}!" >&2
    echo "  Esperado: ${expected}" >&2
    echo "  Obtido:   ${actual}" >&2
    echo "  NÃO use este ficheiro. Apague ${dest} e repita o download." >&2
    exit 1
  fi
  echo "[OK] ${fname} verificado com SHA-256 oficial (${actual:0:16}...)."
}

if [[ "${WITH_BOTH}" -eq 1 ]]; then
  download_and_verify "${Q5_FILE}" "${Q5_SHA256}"
  download_and_verify "${Q4_FILE}" "${Q4_SHA256}"
elif [[ "${QUANT}" == "Q4_K_M" ]]; then
  download_and_verify "${Q4_FILE}" "${Q4_SHA256}"
else
  download_and_verify "${Q5_FILE}" "${Q5_SHA256}"
fi

if [[ "${PULL_BGEM3}" -eq 1 ]]; then
  echo "[INFO] A puxar embeddings bge-m3:567m no contentor aegisbox-ollama-1..."
  docker exec aegisbox-ollama-1 ollama pull bge-m3:567m
  echo "[OK] bge-m3:567m disponível no volume ollama_data."
fi

if [[ "${IMPORT_AFTER}" -eq 1 ]]; then
  bash "${BUNDLE_DIR}/scripts/import-models-offline.sh" "--quant=${QUANT}"
else
  echo "[PRÓXIMO PASSO] Importe offline para o Ollama com:"
  echo "  bash scripts/import-models-offline.sh --quant=${QUANT}"
fi
