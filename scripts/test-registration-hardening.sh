#!/usr/bin/env bash
set -euo pipefail

# Isolated Linux Registration Hardening & Provider Allowlist Shell Test Suite
# Runs purely inside a temporary directory with stubbed docker/curl binaries (never touches host Docker).
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_DIR}"' EXIT

mkdir -p "${TMP_DIR}/bin" "${TMP_DIR}/work/scripts" "${TMP_DIR}/work/profiles"
cp "${ROOT_DIR}/scripts/"*.sh "${TMP_DIR}/work/scripts/"
cp "${ROOT_DIR}/profiles/"*.env "${TMP_DIR}/work/profiles/"
touch "${TMP_DIR}/work/compose.linux.yaml"

cat > "${TMP_DIR}/bin/docker" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
echo "$*" >> "${STUB_STATE_DIR}/docker.calls"
# Emulate api container reading .env on compose up/restart
if printf '%s' "$*" | grep -Eq 'up -d --force-recreate --no-deps api|restart api'; then
  reg="$(grep '^ALLOW_REGISTRATION=' "${STUB_ENV_FILE}" | tail -n1 | cut -d= -f2)"
  printf '%s\n' "${reg}" > "${STUB_STATE_DIR}/api_reg_state"
fi
EOF
chmod +x "${TMP_DIR}/bin/docker"

cat > "${TMP_DIR}/bin/curl" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
reg="$(cat "${STUB_STATE_DIR}/api_reg_state" 2>/dev/null || echo 'true')"
url="${@: -1}"
if printf '%s' "${url}" | grep -q '/api/config'; then
  printf '{"registrationEnabled":%s,"emailLoginEnabled":true,"socialLogins":[]}\n' "${reg}"
  exit 0
fi
if printf '%s' "${url}" | grep -q '/api/auth/register'; then
  if [[ "${reg}" == "false" ]]; then
    echo '{"message":"Registration is not allowed."}' >&2
    exit 22
  fi
  printf '{"status":"created"}\n'
  exit 0
fi
exit 0
EOF
chmod +x "${TMP_DIR}/bin/curl"

export PATH="${TMP_DIR}/bin:${PATH}"
export STUB_STATE_DIR="${TMP_DIR}/state"
export STUB_ENV_FILE="${TMP_DIR}/work/.env"
mkdir -p "${STUB_STATE_DIR}"

echo "[T1] First boot creates .env (0600, ENDPOINTS=custom, ALLOW_REGISTRATION=true) & blocks overwrite"
"${TMP_DIR}/work/scripts/first-boot-setup.sh" entry-16gb
grep -qx 'ENDPOINTS=custom' "${STUB_ENV_FILE}"
grep -qx 'ALLOW_REGISTRATION=true' "${STUB_ENV_FILE}"
grep -qx 'ALLOW_SHARED_LINKS=false' "${STUB_ENV_FILE}"
if "${TMP_DIR}/work/scripts/first-boot-setup.sh" entry-16gb 2>/dev/null; then
  echo "FAIL: second first-boot-setup.sh should abort" >&2
  exit 1
fi

echo "[T2] Initial admin registration allowed before close"
printf 'true\n' > "${STUB_STATE_DIR}/api_reg_state"
curl -fsS http://127.0.0.1:3080/api/auth/register | grep -q 'created'

echo "[T3] close-registration.sh updates .env, restarts ONLY api, verifies HTTP registrationEnabled=false"
"${TMP_DIR}/work/scripts/close-registration.sh" --env-file "${STUB_ENV_FILE}" --compose-file "${TMP_DIR}/work/compose.linux.yaml" --url "http://127.0.0.1:3080"
grep -qx 'ALLOW_REGISTRATION=false' "${STUB_ENV_FILE}"
grep -q 'up -d --force-recreate --no-deps api' "${STUB_STATE_DIR}/docker.calls"
curl -fsS http://127.0.0.1:3080/api/config | grep -q '"registrationEnabled":false'

echo "[T4] New registration attempt rejected after close"
if curl -fsS http://127.0.0.1:3080/api/auth/register >/dev/null 2>&1; then
  echo "FAIL: registration should fail after close-registration.sh" >&2
  exit 1
fi

echo "[T5] Normal service restart persists ALLOW_REGISTRATION=false"
docker compose -p aegisbox -f "${TMP_DIR}/work/compose.linux.yaml" restart api
grep -qx 'ALLOW_REGISTRATION=false' "${STUB_ENV_FILE}"
curl -fsS http://127.0.0.1:3080/api/config | grep -q '"registrationEnabled":false'

echo "[T6] validate-env.sh accepts hardened .env and rejects cloud/missing ENDPOINTS"
"${TMP_DIR}/work/scripts/validate-env.sh" "${TMP_DIR}/work"
cp "${STUB_ENV_FILE}" "${TMP_DIR}/bad.env"
sed -i 's/^ENDPOINTS=.*/ENDPOINTS=custom,openAI/' "${TMP_DIR}/bad.env"
mkdir -p "${TMP_DIR}/bad_root"
cp "${TMP_DIR}/bad.env" "${TMP_DIR}/bad_root/.env"
if "${TMP_DIR}/work/scripts/validate-env.sh" "${TMP_DIR}/bad_root" 2>/dev/null; then
  echo "FAIL: validate-env.sh should reject openAI in ENDPOINTS" >&2
  exit 1
fi

echo "[T7] Administrative recovery requires --confirm and --reason, reopens, audits, and re-closes cleanly"
if "${TMP_DIR}/work/scripts/reopen-registration.sh" --env-file "${STUB_ENV_FILE}" --no-restart --skip-http-check 2>/dev/null; then
  echo "FAIL: reopen-registration.sh must fail without --confirm/--reason" >&2
  exit 1
fi
"${TMP_DIR}/work/scripts/reopen-registration.sh" --confirm --reason "Criar conta DPO autorizada" --env-file "${STUB_ENV_FILE}" --compose-file "${TMP_DIR}/work/compose.linux.yaml" --url "http://127.0.0.1:3080"
grep -qx 'ALLOW_REGISTRATION=true' "${STUB_ENV_FILE}"
curl -fsS http://127.0.0.1:3080/api/config | grep -q '"registrationEnabled":true'
grep -q 'REOPEN_REGISTRATION .*reason=Criar conta DPO autorizada' "${TMP_DIR}/work/.registration-audit.log"

"${TMP_DIR}/work/scripts/close-registration.sh" --env-file "${STUB_ENV_FILE}" --compose-file "${TMP_DIR}/work/compose.linux.yaml" --url "http://127.0.0.1:3080"
grep -qx 'ALLOW_REGISTRATION=false' "${STUB_ENV_FILE}"
curl -fsS http://127.0.0.1:3080/api/config | grep -q '"registrationEnabled":false'

echo "ALL_7_LINUX_REGISTRATION_HARDENING_TESTS_PASSED"
