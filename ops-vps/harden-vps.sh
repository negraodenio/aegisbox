#!/usr/bin/env bash
set -euo pipefail

# AegisBox Operator EU VPS Hardening (Debian 12/13, 2 vCPU / 4 GB / 40 GB)
# Strictly for the operator's rendezvous/update VPS — NEVER run on client appliances.

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Execute como root." >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends ufw unattended-upgrades wireguard-tools openssl curl ca-certificates

# 1. SSH key-only hardening
SSHD_DROPIN="/etc/ssh/sshd_config.d/99-aegisbox-hardening.conf"
cat > "${SSHD_DROPIN}" <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
ChallengeResponseAuthentication no
PermitRootLogin prohibit-password
PubkeyAuthentication yes
X11Forwarding no
MaxAuthTries 4
EOF
sshd -t
systemctl reload ssh || systemctl reload sshd

# 2. Firewall closed except SSH, HTTPS (+HTTP-01 for ACME), and WireGuard UDP 51820
ufw --force reset
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp comment 'SSH key-only'
ufw allow 80/tcp comment 'ACME HTTP-01'
ufw allow 443/tcp comment 'HTTPS signed updates'
ufw allow 51820/udp comment 'Ephemeral WireGuard rendezvous'
ufw --force enable

# 3. Automatic OS security updates
dpkg-reconfigure -f noninteractive unattended-upgrades

# 4. Daily encrypted backup of VPS configs only (zero client data lives on this VPS)
install -d -m 0700 /var/backups/aegisbox-vps
cat > /etc/cron.daily/aegisbox-vps-config-backup <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="/var/backups/aegisbox-vps/vps-config-${STAMP}.tar.gz"
tar -czf "${OUT}" /etc/caddy /etc/wireguard /srv/aegisbox-updates/release_ledger.json 2>/dev/null || true
if [[ -f /etc/aegisbox-vps/backup.key ]]; then
  openssl enc -aes-256-cbc -pbkdf2 -salt -in "${OUT}" -out "${OUT}.enc" -pass file:/etc/aegisbox-vps/backup.key
  rm -f "${OUT}"
fi
find /var/backups/aegisbox-vps -type f -mtime +14 -delete
EOF
chmod 0750 /etc/cron.daily/aegisbox-vps-config-backup

# 5. Directory for signed static update bundles (no client data)
install -d -m 0755 /srv/aegisbox-updates/channels/beta/latest /srv/aegisbox-updates/channels/beta/packages
install -d -m 0755 /srv/aegisbox-updates/channels/stable/latest /srv/aegisbox-updates/channels/stable/packages

echo "VPS hardening concluído (SSH só por chave, UFW 22/80/443/51820udp, unattended-upgrades, backup de configs)."
