#!/usr/bin/env bash
set -euo pipefail

# AegisBox Operator VPS — Ephemeral WireGuard Rendezvous Peer Manager (Phase 9.9)
# Direct WireGuard UDP 51820 meeting point between client box and operator laptop.
# No permanent peer access, no client data stored, no third-party VPN/cloud.

IFACE="wg-rendezvous"

usage() {
  echo "Uso: $0 add-peer <client_pubkey_b64> <client_ip/32> <ttl_minutes> | remove-peer <client_pubkey_b64> | status" >&2
  exit 2
}

cmd="${1:-}"
case "${cmd}" in
  add-peer)
    PUB="${2:-}"
    IP_CIDR="${3:-}"
    TTL_MIN="${4:-30}"
    [[ -n "${PUB}" && -n "${IP_CIDR}" ]] || usage
    [[ "${IP_CIDR}" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+/32$ ]] || { echo "IP do peer deve ser /32 estrito." >&2; exit 1; }
    [[ "${TTL_MIN}" =~ ^[0-9]+$ && "${TTL_MIN}" -ge 1 && "${TTL_MIN}" -le 60 ]] || { echo "TTL inválido (1-60 min)." >&2; exit 1; }
    wg set "${IFACE}" peer "${PUB}" allowed-ips "${IP_CIDR}"
    if command -v systemd-run >/dev/null 2>&1; then
      UNIT="wg-peer-expire-$(echo -n "${PUB}" | sha256sum | cut -c1-12)"
      systemd-run --unit="${UNIT}" --on-active="${TTL_MIN}m" /usr/bin/wg set "${IFACE}" peer "${PUB}" remove
    fi
    echo "Peer efémero adicionado a ${IFACE} (${IP_CIDR}) com expiração em ${TTL_MIN} min."
    ;;
  remove-peer)
    PUB="${2:-}"
    [[ -n "${PUB}" ]] || usage
    wg set "${IFACE}" peer "${PUB}" remove
    echo "Peer removido de ${IFACE}."
    ;;
  status)
    wg show "${IFACE}" 2>/dev/null | sed -E 's/preshared key:.*/preshared key: [REDACTED]/I'
    ;;
  *)
    usage
    ;;
esac
