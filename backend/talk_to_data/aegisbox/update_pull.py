"""Outbound-only HTTPS pull updater for AegisBox Europe (Phase 9.8).

Golden network rule:
- The appliance ALWAYS dials OUT over HTTPS; it never accepts inbound connections.
- Even if the update VPS is completely compromised, the attacker CANNOT install
  anything without the operator's offline Ed25519 private key: the manifest
  envelope signature is verified BEFORE downloading a single artifact byte.
- If the VPS is unreachable, the appliance keeps running normally.
- Empty `update_server_url` keeps the appliance in strict offline/USB mode.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import tempfile
from typing import Any
from urllib.parse import urlparse

import httpx

from .update_manifest import (
    MANIFEST_FILENAME,
    MAX_MANIFEST_BYTES,
    UpdateVerificationError,
    verify_manifest_envelope,
)
from .update_manager import UpdateManager

DEFAULT_MAX_ARTIFACT_BYTES = 100 * 1024 * 1024


def _validate_pull_server_url(raw: str, *, allow_insecure_http: bool = False) -> str:
    clean = str(raw or "").strip()
    if not clean:
        return ""
    parsed = urlparse(clean)
    allowed_schemes = ("https", "http") if allow_insecure_http else ("https",)
    if parsed.scheme not in allowed_schemes or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError(
            "O servidor de atualizações deve usar HTTPS sem credenciais no URL."
            if not allow_insecure_http
            else "URL do servidor de atualizações inválido."
        )
    return clean.rstrip("/")


def _validate_safe_rel_path(raw: str) -> str:
    clean = str(raw or "").replace("\\", "/")
    if not clean or clean.startswith("/") or "\x00" in clean or ":" in clean:
        raise UpdateVerificationError("PATH_TRAVERSAL", f"Caminho de artefacto inválido: '{raw}'.")
    parts = PurePosixPath(clean).parts
    if not parts or any(p in ("", ".", "..") for p in parts):
        raise UpdateVerificationError("PATH_TRAVERSAL", f"Path traversal detetado no manifesto: '{raw}'.")
    return "/".join(parts)


def pull_channel_update(
    update_manager: UpdateManager,
    *,
    server_url: str | None = None,
    http_client: httpx.Client | None = None,
    timeout_seconds: float = 15.0,
    max_artifact_bytes: int = DEFAULT_MAX_ARTIFACT_BYTES,
    actor_id: str = "pull-updater",
    allow_insecure_http: bool = False,
) -> dict[str, Any]:
    """Pull signed manifest for the box channel, verify Ed25519 BEFORE artifacts, then stage."""
    status = update_manager.get_status()
    raw_url = server_url if server_url is not None else str(status.get("update_server_url") or "")
    base_url = _validate_pull_server_url(raw_url, allow_insecure_http=allow_insecure_http)
    if not base_url:
        return {
            "status": "offline_mode",
            "detail": "Servidor de atualizações não configurado (modo offline / Pen USB).",
        }

    channel = str(status.get("channel") or "stable").strip().lower()
    manifest_url = f"{base_url}/channels/{channel}/latest/{MANIFEST_FILENAME}"

    owns_client = http_client is None
    client = http_client or httpx.Client(timeout=timeout_seconds, follow_redirects=False)
    try:
        try:
            resp = client.get(manifest_url, headers={"Accept": "application/json"})
        except (httpx.RequestError, OSError) as exc:
            return {
                "status": "vps_unreachable",
                "channel": channel,
                "detail": f"Servidor de atualizações indisponível ({type(exc).__name__}). A caixa continua a funcionar normalmente.",
            }

        if resp.status_code == 404:
            return {"status": "no_updates", "channel": channel}
        if resp.status_code >= 500 or resp.status_code in (429, 408):
            return {
                "status": "vps_unreachable",
                "channel": channel,
                "http_status": resp.status_code,
                "detail": f"Servidor de atualizações devolveu HTTP {resp.status_code}. A caixa continua a funcionar normalmente.",
            }
        if resp.status_code != 200:
            return {
                "status": "vps_unreachable",
                "channel": channel,
                "http_status": resp.status_code,
                "detail": f"Resposta inesperada do servidor (HTTP {resp.status_code}).",
            }
        if len(resp.content) > MAX_MANIFEST_BYTES:
            exc = UpdateVerificationError("INVALID_SCHEMA", "Manifesto remoto excede o tamanho máximo permitido.")
            with update_manager._lock:
                st = update_manager._load_state()
                update_manager._record_rejection(st, source="online", error_code=exc.code, error_msg=exc.message, actor_id=actor_id)
            raise exc

        try:
            envelope = resp.json()
        except ValueError:
            exc = UpdateVerificationError("INVALID_SCHEMA", "Manifesto remoto não é JSON válido.")
            with update_manager._lock:
                st = update_manager._load_state()
                update_manager._record_rejection(st, source="online", error_code=exc.code, error_msg=exc.message, actor_id=actor_id)
            raise exc from None

        # CRITICAL: verify Ed25519 signature + schema + channel + version BEFORE downloading ANY artifact!
        try:
            meta = verify_manifest_envelope(
                envelope,
                keyring=update_manager.keyring,
                box_channel=channel,
                current_versions=status.get("current_versions") or {},
            )
        except UpdateVerificationError as exc:
            if exc.code == "ALREADY_INSTALLED":
                ver = ((envelope.get("manifest") or {}) if isinstance(envelope, dict) else {}).get("version")
                return {"status": "up_to_date", "channel": channel, "version": ver}
            with update_manager._lock:
                st = update_manager._load_state()
                update_manager._record_rejection(st, source="online", error_code=exc.code, error_msg=exc.message, actor_id=actor_id)
            raise

        manifest = meta["manifest"]
        pkg_id = meta["package_id"]
        with tempfile.TemporaryDirectory(prefix="aegisbox_pull_") as tmp:
            bundle_dir = Path(tmp)
            (bundle_dir / MANIFEST_FILENAME).write_text(
                json.dumps(envelope, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            for art in manifest.get("artifacts") or []:
                rel = _validate_safe_rel_path(art["relative_path"])
                art_url = f"{base_url}/channels/{channel}/packages/{pkg_id}/{rel}"
                try:
                    art_resp = client.get(art_url)
                except (httpx.RequestError, OSError) as exc:
                    return {
                        "status": "vps_unreachable",
                        "channel": channel,
                        "detail": f"Falha ao descarregar artefacto ({type(exc).__name__}). Nada foi instalado.",
                    }
                if art_resp.status_code != 200:
                    raise UpdateVerificationError(
                        "ARTIFACT_MISSING",
                        f"Não foi possível descarregar '{rel}' (HTTP {art_resp.status_code}).",
                    )
                if len(art_resp.content) > max_artifact_bytes:
                    raise UpdateVerificationError(
                        "ARTIFACT_SIZE_MISMATCH",
                        f"Artefacto '{rel}' excede o limite de {max_artifact_bytes} bytes.",
                    )
                target = bundle_dir / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(art_resp.content)
                # Immediate hash sanity check (also re-verified by stage_bundle below)
                actual_sha = hashlib.sha256(art_resp.content).hexdigest()
                if actual_sha.lower() != str(art["sha256"]).lower():
                    exc = UpdateVerificationError(
                        "ARTIFACT_HASH_MISMATCH",
                        f"Hash SHA-256 inválido para artefacto remoto '{rel}'.",
                    )
                    with update_manager._lock:
                        st = update_manager._load_state()
                        update_manager._record_rejection(st, source="online", error_code=exc.code, error_msg=exc.message, actor_id=actor_id)
                    raise exc

            staged = update_manager.stage_bundle(bundle_dir, source="online", actor_id=actor_id)
            return {"status": "staged", "channel": channel, "staged": staged}
    finally:
        if owns_client:
            client.close()
