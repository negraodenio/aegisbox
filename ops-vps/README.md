# AegisBox Operator EU VPS — Guia Mínimo de Infraestrutura (Fase 9.9)

> **Isolamento estrito:** estes artefactos vivem **fora das caixas dos clientes** (nunca incluídos em `compose.linux.yaml`). O VPS não guarda dados de clientes nem tem acesso permanente a nenhuma caixa.

## 1. Infraestrutura Mínima
- **VPS pequeno na UE:** 2 vCPU / 4 GB RAM / 40 GB disco (~5–10 €/mês), Debian 12/13, IP fixo.
- **DNS:**
  - `updates.aegisbox.pt` → serve pacotes assinados estáticos (TLS automático Let's Encrypt via [Caddyfile.vps](Caddyfile.vps)).
  - `suporte.aegisbox.pt` → ponto de encontro WireGuard UDP `51820` efémero ([rendezvous-wg-server.sh](rendezvous-wg-server.sh)), sem Tailscale nem cloud de terceiros.
- **Se o VPS cair:** todas as caixas dos clientes continuam a operar normalmente; apenas pausam atualizações online e suporte remoto.

## 2. Hardening Inicial
```bash
sudo bash harden-vps.sh
```
Ativa SSH apenas por chave (`PasswordAuthentication no`), firewall UFW fechada (apenas `22/tcp`, `80/tcp`, `443/tcp`, `51820/udp`), `unattended-upgrades` e backup diário cifrado das configs do próprio VPS.

## 3. Cerimónia da Chave Privada Ed25519 (Offline)
```bash
python3 key-ceremony.py keygen \
  --key-id aegisbox-op-2026 \
  --private-key ~/cofre-offline/aegisbox-op-2026.pem.enc \
  --keyring ./keyring-public.json
```
- Passphrase mínima de 12 caracteres (cifragem PKCS8 `BestAvailableEncryption`).
- Guardar cópia física offline em **2 locais separados** (pen cifrada + cofre).
- Nunca colocar `.pem.enc` no Git nem nas caixas dos clientes.

## 4. Pipeline `beta → stable` e Retenção
```bash
# Dia 25: publicar em beta (apenas com testes aprovados)
python3 publish-release.py --repo-root /srv/aegisbox-updates beta \
  --bundle-dir ./dist/beta-2.3.0 --keyring ./keyring-public.json --tests-passed --keep-last 5

# Dia 30 (ou último dia de Fev): promover a stable (recusa se não tiver vivido em beta)
python3 publish-release.py --repo-root /srv/aegisbox-updates promote-stable \
  --bundle-dir ./dist/stable-2.3.0 --keyring ./keyring-public.json --keep-last 5
```

## 5. Monitorização do VPS (sem dados de clientes)
```bash
python3 vps-monitor.py --hostname updates.aegisbox.pt --health-url https://suporte.aegisbox.pt/health
```
Verifica apenas uptime, disco (>85%), expiração TLS (≤21 dias) e disponibilidade HTTPS.
