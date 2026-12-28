#!/usr/bin/env bash
# ==============================================================================
# AegisBox Europe — Batch Legal & Sector Knowledge Base Ingestion (Linux POD)
# Reads AegisBox_Knowledge_Base_Completa strictly READ-ONLY (:ro) and ingests
# verified official PT/UE documents via AdaptiveIngestionEngine into PostgreSQL.
# ==============================================================================
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
COMPOSE_FILE="${ROOT_DIR}/compose.linux.yaml"
COMPOSE_PROJECT="${COMPOSE_PROJECT:-aegisbox}"

if [[ $# -lt 1 ]]; then
  echo "Uso: $0 <caminho-AegisBox_Knowledge_Base_Completa> [--pack=core_pt_eu|all|cyber_privacy|health|finance|energy|public_admin|agro|tourism] [--sectors=01_...,05_...] [--max-files=N] [--max-file-mb=15] [--dry-run]" >&2
  exit 2
fi

KB_DIR="$1"
shift

if [[ ! -d "${KB_DIR}" ]]; then
  echo "ERRO: Pasta da Base de Conhecimento não encontrada: ${KB_DIR}" >&2
  exit 1
fi
KB_DIR_ABS="$(cd "${KB_DIR}" && pwd)"

if [[ ! -f "${ROOT_DIR}/.env" ]]; then
  echo "ERRO: Ficheiro ${ROOT_DIR}/.env não encontrado. Execute primeiro scripts/install-aegisbox-linux.sh." >&2
  exit 1
fi

IS_DRY_RUN=0
for arg in "$@"; do
  if [[ "$arg" == "--dry-run" ]]; then
    IS_DRY_RUN=1
  fi
done

if [[ "${IS_DRY_RUN}" -eq 0 ]]; then
  echo "[AegisBox KB] A confirmar serviços vectordb e ollama..."
  docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" up -d --wait vectordb ollama
fi

echo "[AegisBox KB] A montar ${KB_DIR_ABS} em modo READ-ONLY (/kb_source:ro)..."
docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" run --rm --no-deps \
  -v "${KB_DIR_ABS}:/kb_source:ro" \
  talk_data \
  python -m talk_to_data.knowledge.kb_reference_importer --kb-root /kb_source "$@"
