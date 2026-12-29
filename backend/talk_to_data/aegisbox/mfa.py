"""Zero-dependency RFC 6238 TOTP / MFA helpers and policy governance for AegisBox."""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import struct
import time
from typing import Any
from urllib.parse import quote

DEFAULT_TOTP_ISSUER = "AegisBox Europe"
_RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_totp_secret() -> str:
    """Generate a 160-bit Base32 TOTP secret without padding."""
    raw = secrets.token_bytes(20)
    return base64.b32encode(raw).decode("ascii").rstrip("=")


def _decode_base32_secret(secret: str) -> bytes:
    cleaned = re.sub(r"[\s\-]+", "", str(secret or "")).upper()
    if not cleaned:
        raise ValueError("Segredo TOTP vazio.")
    pad = "=" * ((8 - len(cleaned) % 8) % 8)
    return base64.b32decode(cleaned + pad, casefold=True)


def totp_code(
    secret: str,
    *,
    for_time: float | None = None,
    step: int = 30,
    digits: int = 6,
) -> str:
    """Compute an RFC 6238 TOTP code (HMAC-SHA1, 30s step, 6 digits)."""
    key = _decode_base32_secret(secret)
    ts = int(time.time() if for_time is None else for_time)
    counter = ts // step
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code_int % (10 ** digits)).zfill(digits)


def verify_totp_code(
    secret: str,
    code: str,
    *,
    window: int = 1,
    step: int = 30,
    digits: int = 6,
    for_time: float | None = None,
) -> bool:
    """Constant-time verification of a 6-digit TOTP code across +/- window steps."""
    clean_code = re.sub(r"\s+", "", str(code or ""))
    if not re.fullmatch(rf"[0-9]{{{digits}}}", clean_code):
        return False
    ts = float(time.time() if for_time is None else for_time)
    matched = False
    for delta in range(-window, window + 1):
        expected = totp_code(secret, for_time=ts + delta * step, step=step, digits=digits)
        if hmac.compare_digest(expected, clean_code):
            matched = True
    return matched


def build_otpauth_uri(
    secret: str,
    account_name: str,
    *,
    issuer: str = DEFAULT_TOTP_ISSUER,
) -> str:
    """Build standard otpauth:// URI compatible with FreeOTP, Aegis, Bitwarden, Google Auth."""
    safe_issuer = (issuer or DEFAULT_TOTP_ISSUER).strip() or DEFAULT_TOTP_ISSUER
    safe_account = (account_name or "utilizador").strip()
    label = quote(f"{safe_issuer}:{safe_account}", safe=":")
    return (
        f"otpauth://totp/{label}?secret={quote(secret)}"
        f"&issuer={quote(safe_issuer)}&algorithm=SHA1&digits=6&period=30"
    )


def hash_recovery_code(code: str) -> str:
    normalized = re.sub(r"[\s\-]+", "", str(code or "")).upper()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def generate_recovery_codes(count: int = 8) -> tuple[list[str], list[str]]:
    """Generate single-use recovery codes (plaintext returned once + SHA-256 hashes)."""
    codes: list[str] = []
    hashes: list[str] = []
    for _ in range(max(1, min(int(count), 16))):
        raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(10))
        formatted = f"{raw[:5]}-{raw[5:]}"
        codes.append(formatted)
        hashes.append(hash_recovery_code(formatted))
    return codes, hashes


def normalize_mfa_policy(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize MFA policy while unconditionally keeping admin_mfa_required = True."""
    data = raw if isinstance(raw, dict) else {}
    issuer = str(data.get("totp_issuer") or DEFAULT_TOTP_ISSUER).strip()[:64] or DEFAULT_TOTP_ISSUER
    return {
        "admin_mfa_required": True,
        "users_mfa_required": bool(data.get("users_mfa_required", False)),
        "totp_issuer": issuer,
    }


def validate_mfa_policy_update(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate policy updates; refuse any attempt to disable mandatory ADMIN MFA."""
    if not isinstance(payload, dict):
        raise ValueError("Payload de política MFA inválido.")
    if "admin_mfa_required" in payload and payload["admin_mfa_required"] is False:
        raise ValueError("MFA/TOTP é obrigatório para administradores e não pode ser desativado.")
    return normalize_mfa_policy(payload)
