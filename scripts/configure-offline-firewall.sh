#!/usr/bin/env bash
# ==============================================================================
# AegisBox Europe — Offline Egress Firewall (DOCKER-USER iptables chain)
# Blocks outbound internet egress from the aegisbox_edge Docker bridge after
# initial provisioning while preserving loopback and private RFC1918 LAN access.
# Requires root on Debian 12/13 Minimal with Docker Engine and iptables.
# ==============================================================================
set -euo pipefail

MODE="${1:---apply}"
FROM_SYSTEMD="${2:-}"
BRIDGE_NET="${AEGISBOX_EDGE_NETWORK:-aegisbox_aegisbox_edge}"
COMMENT="AEGISBOX_OFFLINE_GUARD"
FW_UNIT="/etc/systemd/system/aegisbox-firewall.service"

require_iptables() {
  if ! command -v iptables >/dev/null 2>&1; then
    echo "ERROR: 'iptables' não encontrado. No Debian 13 Minimal, instale com: sudo apt-get install -y iptables" >&2
    exit 1
  fi
}

get_bridge_iface() {
  local net_id
  net_id="$(docker network inspect "${BRIDGE_NET}" -f '{{.Id}}' 2>/dev/null || true)"
  if [[ -z "${net_id}" ]]; then
    echo "ERROR: Rede Docker '${BRIDGE_NET}' não encontrada." >&2
    exit 1
  fi
  echo "br-${net_id:0:12}"
}

case "${MODE}" in
  --status)
    require_iptables
    iptables -L DOCKER-USER -n -v | grep -E "${COMMENT}|Chain DOCKER-USER" || echo "Sem regras ${COMMENT} ativas."
    ;;
  --undo)
    require_iptables
    while iptables -D DOCKER-USER -m comment --comment "${COMMENT}" 2>/dev/null; do :; done
    while iptables -S DOCKER-USER | grep "${COMMENT}" | sed 's/^-A /-D /' | head -n 1 | xargs -r iptables 2>/dev/null; do
      break
    done
    iptables-save | grep -v "${COMMENT}" | iptables-restore
    if [[ "${FROM_SYSTEMD}" != "--from-systemd" ]] && command -v systemctl >/dev/null 2>&1 && [[ -f "${FW_UNIT}" ]]; then
      systemctl disable aegisbox-firewall.service >/dev/null 2>&1 || true
    fi
    echo "Regras ${COMMENT} removidas."
    ;;
  --apply)
    if [[ "$(id -u)" -ne 0 ]]; then
      echo "ERROR: Execute como root (sudo)." >&2
      exit 1
    fi
    require_iptables
    IFACE="$(get_bridge_iface)"
    iptables-save | grep -v "${COMMENT}" | iptables-restore
    iptables -I DOCKER-USER 1 -i "${IFACE}" -m conntrack --ctstate ESTABLISHED,RELATED -m comment --comment "${COMMENT}" -j RETURN
    iptables -I DOCKER-USER 2 -i "${IFACE}" -d 10.0.0.0/8 -m comment --comment "${COMMENT}" -j RETURN
    iptables -I DOCKER-USER 3 -i "${IFACE}" -d 172.16.0.0/12 -m comment --comment "${COMMENT}" -j RETURN
    iptables -I DOCKER-USER 4 -i "${IFACE}" -d 192.168.0.0/16 -m comment --comment "${COMMENT}" -j RETURN
    iptables -I DOCKER-USER 5 -i "${IFACE}" -d 127.0.0.0/8 -m comment --comment "${COMMENT}" -j RETURN
    iptables -I DOCKER-USER 6 -i "${IFACE}" -m comment --comment "${COMMENT}" -j DROP
    if [[ "${FROM_SYSTEMD}" != "--from-systemd" ]] && command -v systemctl >/dev/null 2>&1 && [[ -f "${FW_UNIT}" ]]; then
      systemctl enable aegisbox-firewall.service >/dev/null 2>&1 || true
      echo "OFFLINE_FIREWALL_PERSISTED unit=aegisbox-firewall.service"
    fi
    echo "OFFLINE_FIREWALL_APPLIED iface=${IFACE} (egress externo bloqueado; LAN/loopback preservados)"
    ;;
  *)
    echo "Uso: $0 [--apply|--status|--undo]" >&2
    exit 2
    ;;
esac
