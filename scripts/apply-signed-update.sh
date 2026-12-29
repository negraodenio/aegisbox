#!/usr/bin/env bash
set -euo pipefail

# AegisBox Europe — Verified Signed Update Wrapper (Phase 9.2)
# Refuses ANY bundle without valid Ed25519 signature + SHA-256 artifact hashes.
# Usage: ./scripts/apply-signed-update.sh --bundle <dir> [--source usb|online] [--updates-dir <dir>] [--keyring <path>]

BUNDLE=""
SOURCE="usb"
UPDATES_DIR="/var/lib/aegisbox/updates"
KEYRING="/opt/aegisbox/linux-edition/keys/keyring.json"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --bundle) BUNDLE="$2"; shift 2 ;;
    --source) SOURCE="$2"; shift 2 ;;
    --updates-dir) UPDATES_DIR="$2"; shift 2 ;;
    --keyring) KEYRING="$2"; shift 2 ;;
    *) echo "Argumento desconhecido: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "${BUNDLE}" ]]; then
  echo "Uso: $0 --bundle <diretorio> [--source usb|online] [--updates-dir <dir>] [--keyring <path>]" >&2
  exit 2
fi

if [[ "${SOURCE}" != "usb" && "${SOURCE}" != "online" ]]; then
  echo "ERROR: --source deve ser 'usb' ou 'online'." >&2
  exit 2
fi

if [[ ! -f "${KEYRING}" ]]; then
  echo "ERROR: Keyring público não encontrado: ${KEYRING}" >&2
  exit 1
fi

python3 - "${BUNDLE}" "${SOURCE}" "${UPDATES_DIR}" "${KEYRING}" <<'PY'
import json
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1] if "__file__" in globals() else Path.cwd()
for cand in (root / "backend", Path("/opt/aegisbox/linux-edition/backend")):
    if cand.is_dir() and str(cand) not in sys.path:
        sys.path.insert(0, str(cand))

from talk_to_data.aegisbox.update_manifest import TrustedKeyRing, UpdateVerificationError
from talk_to_data.aegisbox.update_manager import UpdateManager

bundle_dir, source, updates_dir, keyring_path = sys.argv[1:5]
kr = TrustedKeyRing.from_file(Path(keyring_path))
mgr = UpdateManager(Path(updates_dir), keyring=kr)
try:
    res = mgr.stage_bundle(Path(bundle_dir), source=source, actor_id="cli-operator")
except UpdateVerificationError as exc:
    print(json.dumps({"ok": False, "code": exc.code, "error": exc.message}, ensure_ascii=False), file=sys.stderr)
    sys.exit(2)
print(json.dumps({"ok": True, "staged": res}, ensure_ascii=False, indent=2))
PY
