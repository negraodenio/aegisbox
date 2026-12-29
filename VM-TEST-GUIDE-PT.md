# Guia Rápido — Testar o AegisBox numa VM Linux (Debian 12/13, sem Mini-PC)

Use este guia para validar a instalação real, Docker Compose, Caddy HTTPS, timers `systemd`, backup/restore, alertas reais (`host_health.json`), relatório mensal e atualizações assinadas **sem gastar dinheiro em hardware**.

## 1. Requisitos da VM (VirtualBox / VMware / Hyper-V / Proxmox)
- **Sistema:** Debian 12 ("Bookworm") ou Debian 13 ("Trixie") Minimal x86_64
- **RAM:** 8–12 GB (perfil `vm-test-8gb`, CPU-only) ou 16 GB (perfil `entry-16gb`)
- **CPU:** 4 vCPU
- **Disco:** 40–60 GB (SSD)
- **Rede:** NAT ou Bridged (não precisa de abrir portas no router!)

## 2. Pré-requisitos na VM
```bash
sudo apt-get update
sudo apt-get install -y git curl ca-certificates iptables wireguard-tools
# Instalar Docker Engine oficial + plugin Compose v2
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"
newgrp docker
```

## 3. Clonar e Instalar (1 comando)
```bash
sudo git clone https://github.com/negraodenio/aegisbox.git /opt/aegisbox/linux-edition
cd /opt/aegisbox/linux-edition
sudo ./scripts/install-aegisbox-linux.sh vm-test-8gb
```
> O instalador deteta automaticamente o repositório clonado (`./backend` e `./librechat-integration`), cria `.env`, aplica as migrations PostgreSQL `002–006`, ativa `aegisbox.service` e os **5 timers `systemd`** (`watchdog`, `backup`, `security-scan`, `update-pull`, `monthly-report`).

## 4. Primeiro Acesso e Fecho de Registo
1. Abra `https://<IP-da-VM>` no browser do anfitrião (aceite o aviso da CA local temporária ou instale `aegisbox-lan-ca.crt`).
2. Crie a conta inicial **ADMIN** e configure o 2FA/TOTP.
3. Feche imediatamente o registo público:
```bash
sudo ./scripts/close-registration.sh
```

## 5. Teste de Modelos Leves em CPU-only (sem GPU)
Com 8 GB de RAM em CPU-only, pode validar o fluxo completo com o `EuroLLM-1.7B` (rápido na VM) ou `AMALIA-9B Q4_K_M` (se der ≥12 GB de RAM à VM):
```bash
docker compose -p aegisbox -f compose.linux.yaml exec ollama ollama pull bge-m3:567m
# Se quiser instalar o stack completo PT (AMALIA):
# AMALIA_GGUF_SHA256=<digest> ./scripts/install-eu-models.sh --profile=entry-16gb --production
```

## 6. Validar Tudo Automaticamente na VM
```bash
sudo ./scripts/vm-smoke-test.sh
```
Valida: `compose.linux.yaml`, todos os contentores, `/health` do LibreChat e `talk_data`, Caddy HTTPS, escrita real de `/data/support/host_health.json` (watchdog + expiração TLS), geração local do relatório mensal (JSON/MD/PDF `%PDF-1.4`) e os 5 timers `systemd`.

## 7. Testar Backup Real + Sinais de Alerta + Firewall Offline
```bash
# Backup real (atualiza automaticamente last_backup_ok em host_health.json)
sudo ./scripts/backup-aegisbox.sh /var/backups/aegisbox

# Opcional: testar firewall offline persistente (depois do pull das imagens!)
sudo ./scripts/configure-offline-firewall.sh --apply
./scripts/verify-offline-mode.sh
```

## 8. O que este teste na VM prova vs o que fica para o Mini-PC físico
- **Prova já (custo 0 €):** instalação Debian 12/13 do zero, Docker Compose, Caddy HTTPS, migrations PG/RLS, backups reais, `host_health.json`, timers `systemd`, importação USB de atualização assinada e rollback real de contentores.
- **Fica apenas para o Mini-PC físico:** velocidade real (`tok/s` e `p95`) com iGPU Vulkan/ROCm, sensores térmicos reais da motherboard e teste de corte físico de energia.
