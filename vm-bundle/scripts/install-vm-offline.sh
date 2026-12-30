#!/usr/bin/env bash
# ==============================================================================
# AegisBox Europe v2.2.0 — Instalador Offline Idempotente (Debian 13 Minimal)
# - Verifica SHA256SUMS.txt (aborta se qualquer ficheiro estiver adulterado)
# - Instala Docker Engine offline a partir de ./debs/*.deb (se ausente)
# - Carrega imagens via docker load (sem qualquer docker pull)
# - Gera .env com segredos criptográficos únicos (chmod 600, idempotente)
# - Executa migrations e sobe toda a stack com healthchecks
# - Importa AMALIA GGUF se já existir em ./models/
# ==============================================================================
set -euo pipefail

BUNDLE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PROJECT="aegisbox"
COMPOSE_FILE="${BUNDLE_DIR}/docker-compose.yml"
ENV_FILE="${BUNDLE_DIR}/.env"
ENV_EXAMPLE="${BUNDLE_DIR}/.env.example"
IMAGES_TAR="${BUNDLE_DIR}/images/aegisbox-images-v2.2.0.tar.gz"

REQUIRED_IMAGES=(
  "mongo:8.0.20"
  "pgvector/pgvector:0.8.0-pg15-trixie"
  "ollama/ollama:0.40.18"
  "registry.librechat.ai/librechat-ai/librechat-rag-api-dev-lite:aegisbox-2.2.0"
  "aegisbox-librechat:2.2.0"
  "aegisbox-talk-to-data:2.2.0"
  "aegisbox-scanner-worker:2.2.0"
  "aegisbox-migrations:2.2.0"
  "caddy:2.8.4-alpine"
)

if [[ "$(id -u)" -ne 0 ]]; then
  echo "ERRO: Execute como root (sudo bash scripts/install-vm-offline.sh)." >&2
  exit 1
fi

ARCH="$(uname -m)"
if [[ "${ARCH}" != "x86_64" ]]; then
  echo "ERRO: Arquitetura não suportada: ${ARCH} (esperado: x86_64)." >&2
  exit 1
fi

if [[ -f /etc/os-release ]]; then
  . /etc/os-release
  echo "[INFO] Sistema detetado: ${PRETTY_NAME:-Debian}"
  if [[ "${ID:-}" != "debian" || "${VERSION_ID:-}" != "13" ]]; then
    echo "[AVISO] Este bundle foi preparado para Debian 13 (Trixie) Minimal. Continuando com cautela..."
  fi
fi

MEM_GB="$(awk '/MemTotal/ {printf "%d", $2/1024/1024}' /proc/meminfo)"
DISK_GB="$(df -BG "${BUNDLE_DIR}" | awk 'NR==2 {gsub("G","",$4); print $4}')"
CPUS="$(nproc)"
echo "[INFO] Recursos da VM: ${MEM_GB} GB RAM | ${CPUS} vCPU | ${DISK_GB} GB livres no disco"
if [[ "${MEM_GB}" -lt 16 ]]; then
  echo "[AVISO] RAM inferior a 16 GB (${MEM_GB} GB). Para VM leve, ajuste AMALIA_QUANT=Q4_K_M e AEGISBOX_OLLAMA_MEM no .env."
fi
if [[ "${DISK_GB}" -lt 30 ]]; then
  echo "[AVISO] Espaço livre inferior a 30 GB (${DISK_GB} GB). Recomenda-se >= 45 GB para imagens + volumes + modelos."
fi

# 1. Integridade obrigatória (sem bypass)
echo "[1/7] A verificar integridade SHA-256 de todos os ficheiros do bundle..."
(cd "${BUNDLE_DIR}" && sha256sum -c SHA256SUMS.txt)
echo "[OK] Todos os artefactos conferem com SHA256SUMS.txt."

# 2. Instalar Docker Engine offline (se ainda não instalado)
echo "[2/7] A verificar Docker Engine..."
if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
  if compgen -G "${BUNDLE_DIR}/debs/*.deb" >/dev/null; then
    echo "[INFO] A instalar Docker Engine offline a partir de debs/*.deb..."
    dpkg -i "${BUNDLE_DIR}"/debs/*.deb || {
      echo "ERRO: dpkg -i falhou por falta de dependência base no Debian Minimal." >&2
      echo "Verifique se as dependências padrão do sistema estão instaladas (iptables, ca-certificates, curl, openssl)." >&2
      exit 1
    }
    systemctl enable --now docker
  else
    echo "ERRO: Docker não está instalado e a pasta debs/ está vazia." >&2
    exit 1
  fi
fi
systemctl is-active --quiet docker || systemctl enable --now docker
echo "[OK] Docker $(docker --version) | $(docker compose version)"

# 3. Carregar imagens offline (sem pulls)
echo "[3/7] A carregar imagens Docker offline (${IMAGES_TAR})..."
if [[ ! -f "${IMAGES_TAR}" ]]; then
  echo "ERRO: Ficheiro de imagens ausente: ${IMAGES_TAR}" >&2
  exit 1
fi
missing_imgs=0
for img in "${REQUIRED_IMAGES[@]}"; do
  if ! docker image inspect "${img}" >/dev/null 2>&1; then
    missing_imgs=1
    break
  fi
done
if [[ "${missing_imgs}" -eq 1 ]]; then
  gunzip -c "${IMAGES_TAR}" | docker load
else
  echo "[INFO] Todas as imagens v2.2.0 já existem localmente (execução idempotente)."
fi

for img in "${REQUIRED_IMAGES[@]}"; do
  docker image inspect "${img}" >/dev/null 2>&1 || {
    echo "ERRO: Imagem obrigatória em falta após docker load: ${img}" >&2
    exit 1
  }
done
echo "[OK] 9/9 tags de imagem confirmadas localmente."

# 4. Gerar .env com segredos criptográficos únicos (idempotente)
echo "[4/7] A preparar .env seguro (permissões 0600)..."
detect_ip() {
  local ip
  ip="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
  if [[ -z "${ip}" ]]; then
    ip="127.0.0.1"
  fi
  echo "${ip}"
}
VM_IP="$(detect_ip)"
SITE_ADDR="${VM_IP}"
if [[ "${VM_IP}" == "127.0.0.1" ]]; then
  SITE_ADDR="localhost"
fi

if [[ ! -f "${ENV_FILE}" ]]; then
  if ! command -v openssl >/dev/null 2>&1; then
    echo "ERRO: 'openssl' não encontrado. Instale o pacote openssl." >&2
    exit 1
  fi
  umask 0177
  sed \
    -e "s|__IP_DA_VM__|${VM_IP}|g" \
    -e "s|__SITE_ADDR__|${SITE_ADDR}|g" \
    -e "s|^MONGO_PASSWORD=.*|MONGO_PASSWORD=$(openssl rand -hex 24)|" \
    -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" \
    -e "s|^AEGISBOX_APP_DB_PASSWORD=.*|AEGISBOX_APP_DB_PASSWORD=$(openssl rand -hex 24)|" \
    -e "s|^AEGISBOX_SCANNER_DB_PASSWORD=.*|AEGISBOX_SCANNER_DB_PASSWORD=$(openssl rand -hex 24)|" \
    -e "s|^AEGISBOX_RAG_DB_PASSWORD=.*|AEGISBOX_RAG_DB_PASSWORD=$(openssl rand -hex 24)|" \
    -e "s|^CREDS_KEY=.*|CREDS_KEY=$(openssl rand -hex 32)|" \
    -e "s|^CREDS_IV=.*|CREDS_IV=$(openssl rand -hex 16)|" \
    -e "s|^MEILI_MASTER_KEY=.*|MEILI_MASTER_KEY=$(openssl rand -hex 24)|" \
    -e "s|^JWT_SECRET=.*|JWT_SECRET=$(openssl rand -hex 32)|" \
    -e "s|^JWT_REFRESH_SECRET=.*|JWT_REFRESH_SECRET=$(openssl rand -hex 32)|" \
    -e "s|^TTD_SERVICE_KEY=.*|TTD_SERVICE_KEY=$(openssl rand -hex 32)|" \
    -e "s|^TTD_ORG_ID=.*|TTD_ORG_ID=$(openssl rand -hex 16)|" \
    "${ENV_EXAMPLE}" > "${ENV_FILE}"
  chmod 0600 "${ENV_FILE}"
  echo "[OK] Novo .env gerado com segredos criptográficos únicos e DOMAIN=https://${VM_IP}."
else
  echo "[INFO] .env já existe — preservando segredos existentes (execução idempotente)."
fi

mkdir -p "${BUNDLE_DIR}/scan-targets" "${BUNDLE_DIR}/models"

# 5. Validar compose, subir vectordb e correr migrations
echo "[5/7] A validar docker-compose.yml e executar migrations..."
docker compose -p "${PROJECT}" -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" config >/dev/null
docker compose -p "${PROJECT}" -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" up -d --pull never --no-build vectordb

echo "[INFO] A aguardar vectordb saudável..."
for i in $(seq 1 40); do
  st="$(docker inspect -f '{{.State.Health.Status}}' "${PROJECT}-vectordb-1" 2>/dev/null || echo starting)"
  [[ "${st}" == "healthy" ]] && break
  sleep 3
done
docker compose -p "${PROJECT}" -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" --profile migrations run --rm migrations
echo "[OK] Migrations PostgreSQL aplicadas."

echo "[INFO] A provisionar catálogo SQLite (idempotente)..."
docker compose -p "${PROJECT}" -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" run --rm --no-deps --entrypoint python talk_data -m talk_to_data.catalog_provisioning
echo "[OK] Catálogo SQLite provisionado."

# 6. Subir stack completa (zero pulls, zero builds)
echo "[6/7] A iniciar toda a stack AegisBox v2.2.0..."
docker compose -p "${PROJECT}" -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" up -d --pull never --no-build

SERVICES=(mongodb vectordb ollama rag_api api talk_data scanner_worker caddy)
for svc in "${SERVICES[@]}"; do
  cname="${PROJECT}-${svc}-1"
  ok=0
  for i in $(seq 1 50); do
    state="$(docker inspect -f '{{.State.Status}}' "${cname}" 2>/dev/null || echo missing)"
    health="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "${cname}" 2>/dev/null || echo missing)"
    if [[ "${state}" == "running" && ( "${health}" == "healthy" || "${health}" == "none" ) ]]; then
      echo "  [OK] ${svc} (${state}/${health})"
      ok=1
      break
    fi
    sleep 3
  done
  if [[ "${ok}" -ne 1 ]]; then
    echo "  [ERRO] ${svc} não ficou saudável a tempo (${state}/${health}). Verifique: docker logs ${cname}" >&2
    exit 1
  fi
done

# 7. Importar modelo AMALIA se já existir GGUF em ./models/
echo "[7/7] A verificar modelos soberanos em ./models/..."
if compgen -G "${BUNDLE_DIR}/models/AMALIA-9B-0626-DPO-*.gguf" >/dev/null; then
  bash "${BUNDLE_DIR}/scripts/import-models-offline.sh"
else
  echo "[INFO] Nenhum ficheiro GGUF em ./models/ ainda."
  echo "       Quando tiver rede ou pen USB com os modelos:"
  echo "         - Descarregar: bash scripts/download-models.sh --quant=Q5_K_M --pull-bgem3"
  echo "         - Ou importar GGUF já copiado para ./models/: bash scripts/import-models-offline.sh"
fi

echo ""
echo "=============================================================================="
echo "  AegisBox Europe v2.2.0 (Edição PT · AMALIA-9B) — INSTALAÇÃO CONCLUÍDA"
echo "=============================================================================="
echo "  URL de acesso (LAN):    https://${VM_IP}"
echo "  (Certificado HTTPS interno — aceite o aviso do browser na 1.ª visita)"
echo ""
echo "  Admin inicial:"
echo "    1. Abra https://${VM_IP} no browser do Windows e crie a 1.ª conta."
echo "       O primeiro utilizador registado torna-se ADMIN automaticamente."
echo "    2. Ative imediatamente o MFA/TOTP (exigido para ADMIN)."
echo "    3. Feche o registo público no .env:"
echo "         sed -i 's/^ALLOW_REGISTRATION=true/ALLOW_REGISTRATION=false/' ${ENV_FILE}"
echo "         docker compose -p ${PROJECT} -f ${COMPOSE_FILE} --env-file ${ENV_FILE} up -d api"
echo ""
echo "  Próximos passos:"
echo "    - Modelos (se ainda não importados): bash scripts/download-models.sh --quant=Q5_K_M --pull-bgem3"
echo "      (alternativa leve VM: --quant=Q4_K_M)"
echo "    - Importação offline do GGUF:        bash scripts/import-models-offline.sh"
echo "    - Smoke test pós-instalação:         bash scripts/smoke-test-vm.sh"
echo ""
echo "  Lembrete de snapshot: tire agora um snapshot 'aegisbox-v2.2.0-saudavel'!"
echo "=============================================================================="
