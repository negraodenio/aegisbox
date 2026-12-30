#!/usr/bin/env bash
set -euo pipefail

# AegisBox Europe — Debian 12/13 Minimal Installer (Reversible, No Overwrite, No LUKS required)
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PROFILE="${1:-mid-32gb}"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Execute como root (sudo) para instalar dependências de sistema e systemd." >&2
  exit 1
fi

echo "[1/7] Validando perfil e sistema operativo..."
if [[ -f /etc/os-release ]]; then
  # shellcheck disable=SC1091
  source /etc/os-release
  echo "Sistema detetado: ${PRETTY_NAME:-Linux}"
fi

command -v docker >/dev/null 2>&1 || {
  echo "ERROR: Docker Engine não encontrado. Instale o Docker CE oficial antes de continuar." >&2
  exit 1
}

docker compose version >/dev/null 2>&1 || {
  echo "ERROR: Docker Compose v2 plugin não encontrado." >&2
  exit 1
}

mkdir -p "${ROOT_DIR}/scan-targets" /var/backups/aegisbox
chmod 0700 /var/backups/aegisbox
chmod +x "${ROOT_DIR}/scripts/"*.sh

if [[ ! -f "${ROOT_DIR}/.env" ]]; then
  echo "[2/7] Configurando primeiro arranque (${PROFILE})..."
  "${ROOT_DIR}/scripts/first-boot-setup.sh" "${PROFILE}"
else
  echo "[2/7] .env existente preservado; validando integridade..."
  "${ROOT_DIR}/scripts/validate-env.sh" "${ROOT_DIR}"
fi

if [[ ! -f "${ROOT_DIR}/Caddyfile" && -f "${ROOT_DIR}/Caddyfile.template" ]]; then
  cp "${ROOT_DIR}/Caddyfile.template" "${ROOT_DIR}/Caddyfile"
  chmod 0644 "${ROOT_DIR}/Caddyfile"
fi

if [[ -d "${ROOT_DIR}/backend" && -d "${ROOT_DIR}/librechat-integration" ]]; then
  export AEGISBOX_BACKEND_CONTEXT="${ROOT_DIR}/backend"
  export AEGISBOX_INTEGRATION_CONTEXT="${ROOT_DIR}/librechat-integration"
elif [[ -d "${ROOT_DIR}/../talk-to-data-integrado/talk-to-data-integrado/backend" ]]; then
  export AEGISBOX_BACKEND_CONTEXT="${ROOT_DIR}/../talk-to-data-integrado/talk-to-data-integrado/backend"
  export AEGISBOX_INTEGRATION_CONTEXT="${ROOT_DIR}/../talk-to-data-integrado/talk-to-data-integrado/librechat-integration"
fi

echo "[3/7] Validando manifesto Compose..."
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" config >/dev/null

echo "[4/7] Construindo imagens AegisBox e pré-carregando auxiliar de backup offline..."
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" build
docker pull debian:bookworm-slim || echo "AVISO: não foi possível pré-carregar debian:bookworm-slim; faça 'docker pull debian:bookworm-slim' antes de ativar o firewall offline." >&2

echo "[5/7] Aplicando migrations PostgreSQL (002-006), papéis runtime e catálogo SQLite..."
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" up -d vectordb
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" --profile migrations run --rm migrations
docker compose -p aegisbox -f "${ROOT_DIR}/compose.linux.yaml" run --rm --no-deps --entrypoint python talk_data -m talk_to_data.catalog_provisioning

echo "[6/7] Configurando arranque automático (systemd + watchdog + timers)..."
SYSTEMD_READY=0
if command -v systemctl >/dev/null 2>&1 && [[ -d /run/systemd/system ]]; then
  SYSTEMD_READY=1
  DOCKER_BIN="$(command -v docker)"
  systemctl enable docker.service >/dev/null 2>&1 || true
  if systemctl list-unit-files containerd.service >/dev/null 2>&1; then
    systemctl enable containerd.service >/dev/null 2>&1 || true
  fi
  for unit in aegisbox.service aegisbox-firewall.service aegisbox-watchdog.service aegisbox-backup.service aegisbox-security-scan.service aegisbox-update-pull.service aegisbox-monthly-report.service; do
    sed -e "s|/opt/aegisbox/linux-edition|${ROOT_DIR}|g" \
        -e "s|/usr/bin/docker|${DOCKER_BIN}|g" \
        "${ROOT_DIR}/systemd/${unit}" > "/etc/systemd/system/${unit}"
    chmod 0644 "/etc/systemd/system/${unit}"
  done
  for timer in aegisbox-watchdog.timer aegisbox-backup.timer aegisbox-security-scan.timer aegisbox-update-pull.timer aegisbox-monthly-report.timer; do
    cp "${ROOT_DIR}/systemd/${timer}" "/etc/systemd/system/${timer}"
    chmod 0644 "/etc/systemd/system/${timer}"
  done
  systemctl daemon-reload
  systemctl enable aegisbox.service
  systemctl enable --now aegisbox-watchdog.timer aegisbox-backup.timer aegisbox-security-scan.timer aegisbox-update-pull.timer aegisbox-monthly-report.timer
else
  echo "AVISO: systemd não detetado; arranque automático por boot depende de 'restart: unless-stopped' no Docker." >&2
fi

echo "[7/7] Iniciando stack AegisBox e verificando saúde..."
if [[ "${SYSTEMD_READY}" -eq 1 ]]; then
  systemctl start aegisbox.service
else
  "${ROOT_DIR}/scripts/boot-aegisbox.sh" "${ROOT_DIR}"
fi
echo "Instalação Linux v2.2.0 concluída com proxy HTTPS (Caddy) integrado na porta 443, timers Fase 9 e arranque automático ativado."
echo "NOTA HARDWARE: Na BIOS/UEFI do servidor/Micro-PC, ative 'Restore on AC Power Loss -> Power On' para religar automaticamente após falta de energia."
echo "Para expor na rede local por hostname/IP, ajuste AEGISBOX_SITE_ADDRESS, DOMAIN_CLIENT, DOMAIN_SERVER e TTD_ALLOWED_ORIGINS em ${ROOT_DIR}/.env."
echo "Para instalar os modelos locais da edição PT (amalia-9b padrão Q5_K_M em 32 GB e bge-m3:567m), execute: ${ROOT_DIR}/scripts/install-eu-models.sh --edition=pt --profile=${PROFILE}"
