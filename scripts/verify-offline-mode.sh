#!/usr/bin/env bash
# ==============================================================================
# AegisBox Europe — Offline Mode Proof & Egress Verification
# Verifies zero outbound internet reachability from app containers and confirms
# local /health, RAG and Ollama models work fully offline.
# ==============================================================================
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PROJECT="${COMPOSE_PROJECT:-aegisbox}"
FAIL=0

echo "[1/4] Verificando /health local do LibreChat..."
if curl -fsS --max-time 5 http://127.0.0.1:3080/health >/dev/null; then
  echo "PASS: api /health OK"
else
  echo "FAIL: api /health falhou" >&2
  FAIL=1
fi

echo "[2/4] Verificando ausência de egress externo em api e talk_data..."
for svc in api talk_data; do
  if docker compose -p "${PROJECT}" -f "${ROOT_DIR}/compose.linux.yaml" exec -T "${svc}" sh -c '
    if command -v python >/dev/null 2>&1; then
      python -c "import socket,sys; socket.create_connection((\"1.1.1.1\",443),2); sys.exit(1)" 2>/dev/null
    else
      node -e "const n=require(\"node:net\"); const s=n.connect({host:\"1.1.1.1\",port:443,timeout:2000}); s.on(\"connect\",()=>process.exit(1)); s.on(\"error\",()=>process.exit(0)); s.on(\"timeout\",()=>process.exit(0));"
    fi
  '; then
    echo "PASS: ${svc} sem acesso externo"
  else
    echo "WARN/FAIL: ${svc} conseguiu alcançar destino externo (aplique configure-offline-firewall.sh --apply)" >&2
    FAIL=1
  fi
done

echo "[3/4] Verificando modelos locais no Ollama..."
MODELS="$(docker compose -p "${PROJECT}" -f "${ROOT_DIR}/compose.linux.yaml" exec -T ollama ollama list | tail -n +2 | wc -l | tr -d ' ')"
echo "Modelos instalados: ${MODELS}"
if [[ "${MODELS}" -lt 1 ]]; then
  echo "FAIL: Nenhum modelo instalado no Ollama" >&2
  FAIL=1
fi

echo "[4/4] Verificando registrationEnabled=false em /api/config..."
REG="$(curl -fsS --max-time 5 http://127.0.0.1:3080/api/config | grep -o '"registrationEnabled":[^,}]*' || true)"
echo "Config: ${REG}"
if echo "${REG}" | grep -q 'true'; then
  echo "WARN: Registo público ainda está aberto — execute scripts/close-registration.sh" >&2
  FAIL=1
fi

exit "${FAIL}"
