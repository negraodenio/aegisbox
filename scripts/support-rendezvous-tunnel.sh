#!/usr/bin/env bash
set -euo pipefail

# AegisBox Europe — Ephemeral Outbound-Only WireGuard Rendezvous Tunnel (Phase 9.8)
# No inbound ports on client appliance, no fixed client IP, no third-party VPN/cloud.
# Auto-closes via systemd-run after TTL minutes so a forgotten session never stays open.

IFACE="wg-aegis-sup"
ACTIVE_CONF="/run/${IFACE}.conf"
TIMER_UNIT="aegisbox-support-tunnel-expire"

usage() {
  echo "Uso: $0 open <conf_path> <ttl_minutes> | close | status" >&2
  exit 2
}

shred_conf() {
  if [[ -f "${ACTIVE_CONF}" ]]; then
    shred -u "${ACTIVE_CONF}" 2>/dev/null || rm -f "${ACTIVE_CONF}"
  fi
}

cmd="${1:-}"
case "${cmd}" in
  open)
    CONF_SRC="${2:-}"
    TTL_MIN="${3:-30}"
    [[ -n "${CONF_SRC}" && -f "${CONF_SRC}" ]] || { echo "Ficheiro de configuração inválido." >&2; exit 1; }
    [[ "${TTL_MIN}" =~ ^[0-9]+$ && "${TTL_MIN}" -ge 1 && "${TTL_MIN}" -le 60 ]] || { echo "TTL inválido (1-60 min)." >&2; exit 1; }
    if grep -qiE '^\s*ListenPort\s*=' "${CONF_SRC}"; then
      echo "BLOQUEADO: ListenPort não é permitido (túnel outbound-only)." >&2
      exit 1
    fi
    if grep -qiE 'AllowedIPs\s*=\s*0\.0\.0\.0/0' "${CONF_SRC}"; then
      echo "BLOQUEADO: AllowedIPs amplo não é permitido." >&2
      exit 1
    fi
    install -m 0600 "${CONF_SRC}" "${ACTIVE_CONF}"
    wg-quick down "${ACTIVE_CONF}" >/dev/null 2>&1 || true
    wg-quick up "${ACTIVE_CONF}"
    if command -v systemd-run >/dev/null 2>&1; then
      systemctl stop "${TIMER_UNIT}.timer" >/dev/null 2>&1 || true
      systemd-run --unit="${TIMER_UNIT}" --on-active="${TTL_MIN}m" /bin/sh -c "wg-quick down ${ACTIVE_CONF} >/dev/null 2>&1 || true; shred -u ${ACTIVE_CONF} 2>/dev/null || rm -f ${ACTIVE_CONF}"
    fi
    echo "Túnel efémero ${IFACE} aberto (expiração automática em ${TTL_MIN} min)."
    ;;
  close)
    if command -v systemctl >/dev/null 2>&1; then
      systemctl stop "${TIMER_UNIT}.timer" >/dev/null 2>&1 || true
    fi
    wg-quick down "${ACTIVE_CONF}" >/dev/null 2>&1 || wg-quick down "${IFACE}" >/dev/null 2>&1 || true
    shred_conf
    echo "Túnel efémero ${IFACE} encerrado e chave privada eliminada."
    ;;
  status)
    if ip link show "${IFACE}" >/dev/null 2>&1; then
      echo "active"
      wg show "${IFACE}" 2>/dev/null | sed -E 's/preshared key:.*/preshared key: [REDACTED]/I'
    else
      echo "closed"
    fi
    ;;
  *)
    usage
    ;;
esac
