"""Signed update manifest & Ed25519 + SHA-256 verifier for AegisBox Europe (Phase 9.1).

Sovereignty invariant:
- Clients pull; AegisBox never pushes silently.
- Verification is identical for `source="online"` and `source="usb"` (zero bypass).
- Only embedded/trusted Ed25519 public keys live on the box; private keys NEVER leave the operator machine.
- Key rotation is supported ONLY via a `key_rotation` package signed by an active trusted key.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

SCHEMA_VERSION = "1.0"
MANIFEST_FILENAME = "manifest.signed.json"
MAX_MANIFEST_BYTES = 1024 * 1024  # 1 MiB safety cap
VALID_PACKAGE_TYPES = frozenset({"stack", "models", "content", "key_rotation"})
VALID_CHANNELS = frozenset({"stable", "beta"})
VALID_ARTIFACT_KINDS = frozenset({"docker_image", "model_gguf", "content_bundle", "config_template", "script"})
VALID_SOURCES = frozenset({"online", "usb"})

_SHA256_RE = re.compile(r"^[a-fA-F0-9]{64}$")
_DOCKER_DIGEST_RE = re.compile(r"^sha256:[a-f0-9]{64}$")
_KEY_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{2,63}$")
_PACKAGE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{2,95}$")
_SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-(alpha|beta|rc)\.(0|[1-9]\d*))?$")
_PRE_RANK = {"alpha": 0, "beta": 1, "rc": 2}


class UpdateVerificationError(ValueError):
    """Fail-closed verification error carrying a stable machine-readable code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def parse_semver(raw: str) -> tuple[int, int, int, int, int]:
    """Parse X.Y.Z or X.Y.Z-(alpha|beta|rc).N into a sortable 5-tuple (pre-release < final)."""
    if not isinstance(raw, str):
        raise UpdateVerificationError("INVALID_SCHEMA", "Versão SemVer deve ser uma string.")
    m = _SEMVER_RE.fullmatch(raw.strip())
    if not m:
        raise UpdateVerificationError("INVALID_SCHEMA", f"Versão SemVer inválida: '{raw}'.")
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
    pre_tag, pre_num = m.group(4), m.group(5)
    if pre_tag is None:
        return (major, minor, patch, 3, 0)
    return (major, minor, patch, _PRE_RANK[pre_tag], int(pre_num))


def generate_ed25519_keypair() -> tuple[str, str]:
    """Return (private_key_b64, public_key_b64) using raw 32-byte Ed25519 encoding."""
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    priv_raw = priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    pub_raw = pub.public_bytes(Encoding.Raw, PublicFormat.Raw)
    return (
        base64.b64encode(priv_raw).decode("ascii"),
        base64.b64encode(pub_raw).decode("ascii"),
    )


def _load_public_key(public_key_b64: str) -> Ed25519PublicKey:
    try:
        raw = base64.b64decode(public_key_b64, validate=True)
    except Exception:
        raise UpdateVerificationError("INVALID_KEY_ROTATION", "Chave pública base64 inválida.") from None
    if len(raw) != 32:
        raise UpdateVerificationError("INVALID_KEY_ROTATION", "Chave pública Ed25519 deve ter exatamente 32 bytes.")
    return Ed25519PublicKey.from_public_bytes(raw)


def _load_private_key(private_key_b64: str) -> Ed25519PrivateKey:
    try:
        raw = base64.b64decode(private_key_b64, validate=True)
    except Exception:
        raise UpdateVerificationError("INVALID_SIGNATURE", "Chave privada base64 inválida.") from None
    if len(raw) != 32:
        raise UpdateVerificationError("INVALID_SIGNATURE", "Chave privada Ed25519 deve ter exatamente 32 bytes.")
    return Ed25519PrivateKey.from_private_bytes(raw)


def canonical_manifest_bytes(manifest: dict[str, Any]) -> bytes:
    """Deterministic JSON serialization signed/verified by Ed25519."""
    return json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def compute_file_sha256(path: Path) -> tuple[str, int]:
    """Compute (lowercase_sha256_hex, size_bytes) streaming in 64 KiB chunks."""
    h = hashlib.sha256()
    total = 0
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
            total += len(chunk)
    return h.hexdigest(), total


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


@dataclass
class TrustedKeyRing:
    """Embedded Ed25519 public keyring supporting signed key rotation and retirement."""

    keys: dict[str, dict[str, Any]]

    def __init__(self, keys: dict[str, dict[str, Any]] | None = None):
        self.keys = dict(keys or {})

    @classmethod
    def from_public_key(cls, key_id: str, public_key_b64: str) -> "TrustedKeyRing":
        if not _KEY_ID_RE.fullmatch(key_id):
            raise UpdateVerificationError("INVALID_SCHEMA", f"key_id inválido: '{key_id}'.")
        _load_public_key(public_key_b64)
        return cls({
            key_id: {
                "public_key_b64": public_key_b64,
                "status": "active",
                "added_at": datetime.now(timezone.utc).isoformat(),
            }
        })

    @classmethod
    def from_file(cls, path: Path) -> "TrustedKeyRing":
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or not isinstance(raw.get("keys"), dict):
            raise UpdateVerificationError("INVALID_SCHEMA", "Ficheiro de keyring inválido.")
        for kid, entry in raw["keys"].items():
            if not _KEY_ID_RE.fullmatch(str(kid)):
                raise UpdateVerificationError("INVALID_SCHEMA", f"key_id inválido no keyring: '{kid}'.")
            if not isinstance(entry, dict) or entry.get("status") not in {"active", "retired"}:
                raise UpdateVerificationError("INVALID_SCHEMA", f"Entrada de chave inválida no keyring: '{kid}'.")
            _load_public_key(str(entry.get("public_key_b64") or ""))
        return cls(raw["keys"])

    def to_file(self, path: Path) -> None:
        _atomic_write_json(path, {"schema_version": "1.0", "keys": self.keys})

    def active_key_ids(self) -> list[str]:
        return sorted(kid for kid, meta in self.keys.items() if meta.get("status") == "active")

    def verify_signature(self, payload_bytes: bytes, signature_b64: str, key_id: str) -> None:
        if not isinstance(key_id, str) or key_id not in self.keys:
            raise UpdateVerificationError("UNKNOWN_KEY", f"Chave de assinatura desconhecida: '{key_id}'.")
        entry = self.keys[key_id]
        if entry.get("status") != "active":
            raise UpdateVerificationError("RETIRED_KEY", f"Chave de assinatura retirada/revogada: '{key_id}'.")
        if not isinstance(signature_b64, str) or not signature_b64.strip():
            raise UpdateVerificationError("INVALID_SIGNATURE", "Assinatura Ed25519 ausente.")
        try:
            sig_bytes = base64.b64decode(signature_b64, validate=True)
        except Exception:
            raise UpdateVerificationError("INVALID_SIGNATURE", "Assinatura Ed25519 em base64 inválido.") from None
        pub = _load_public_key(str(entry["public_key_b64"]))
        try:
            pub.verify(sig_bytes, payload_bytes)
        except InvalidSignature:
            raise UpdateVerificationError("INVALID_SIGNATURE", "Assinatura Ed25519 inválida para o manifesto.") from None

    def apply_key_rotation(self, verified_bundle: dict[str, Any]) -> dict[str, Any]:
        """Apply a previously verified `key_rotation` package signed by an active trusted key."""
        if not verified_bundle.get("verified") is True:
            raise UpdateVerificationError("INVALID_KEY_ROTATION", "Pacote de rotação não passou verificação.")
        manifest = verified_bundle.get("manifest") or {}
        if manifest.get("package_type") != "key_rotation":
            raise UpdateVerificationError("INVALID_KEY_ROTATION", "Tipo de pacote não é 'key_rotation'.")
        rot = manifest.get("key_rotation") or {}
        signer_key_id = str(verified_bundle.get("key_id") or "")
        old_key_id = str(rot.get("old_key_id") or "")
        new_key_id = str(rot.get("new_key_id") or "")
        new_pub_b64 = str(rot.get("new_public_key_b64") or "")
        retire_old = bool(rot.get("retire_old_key", True))

        if signer_key_id != old_key_id or old_key_id not in self.keys:
            raise UpdateVerificationError(
                "INVALID_KEY_ROTATION",
                "Rotação deve ser assinada pela própria chave ativa indicada em 'old_key_id'.",
            )
        if self.keys[old_key_id].get("status") != "active":
            raise UpdateVerificationError("RETIRED_KEY", f"Chave antiga já não está ativa: '{old_key_id}'.")
        if new_key_id == old_key_id or not _KEY_ID_RE.fullmatch(new_key_id):
            raise UpdateVerificationError("INVALID_KEY_ROTATION", f"new_key_id inválido: '{new_key_id}'.")
        if new_key_id in self.keys:
            raise UpdateVerificationError("INVALID_KEY_ROTATION", f"new_key_id já existe no keyring: '{new_key_id}'.")
        _load_public_key(new_pub_b64)

        now_iso = datetime.now(timezone.utc).isoformat()
        self.keys[new_key_id] = {
            "public_key_b64": new_pub_b64,
            "status": "active",
            "added_at": now_iso,
            "rotated_from": old_key_id,
        }
        if retire_old:
            self.keys[old_key_id]["status"] = "retired"
            self.keys[old_key_id]["retired_at"] = now_iso
        return {
            "rotated_from": old_key_id,
            "new_key_id": new_key_id,
            "retired_old_key": retire_old,
            "active_key_ids": self.active_key_ids(),
        }


def _resolve_artifact_path(bundle_dir: Path, relative_path: str) -> Path:
    if not isinstance(relative_path, str) or not relative_path or "\x00" in relative_path:
        raise UpdateVerificationError("PATH_TRAVERSAL", "Caminho de artefacto inválido.")
    if "\\" in relative_path or relative_path.startswith("/"):
        raise UpdateVerificationError("PATH_TRAVERSAL", f"Caminho relativo inseguro: '{relative_path}'.")
    posix = PurePosixPath(relative_path)
    if posix.is_absolute() or any(part in ("", ".", "..") for part in posix.parts):
        raise UpdateVerificationError("PATH_TRAVERSAL", f"Path traversal detetado em artefacto: '{relative_path}'.")
    if re.match(r"^[a-zA-Z]:", posix.parts[0]):
        raise UpdateVerificationError("PATH_TRAVERSAL", f"Caminho com unidade de disco proibido: '{relative_path}'.")

    root_resolved = bundle_dir.resolve()
    cursor = bundle_dir
    for part in posix.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise UpdateVerificationError("PATH_TRAVERSAL", f"Symlink não permitido no pacote: '{relative_path}'.")
    resolved = cursor.resolve()
    try:
        resolved.relative_to(root_resolved)
    except ValueError:
        raise UpdateVerificationError("PATH_TRAVERSAL", f"Artefacto escapa do diretório do pacote: '{relative_path}'.") from None
    return resolved


def validate_manifest_schema(manifest: dict[str, Any]) -> None:
    if not isinstance(manifest, dict):
        raise UpdateVerificationError("INVALID_SCHEMA", "Manifesto deve ser um objeto JSON.")
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise UpdateVerificationError("INVALID_SCHEMA", f"schema_version inválido (esperado '{SCHEMA_VERSION}').")
    pkg_id = manifest.get("package_id")
    if not isinstance(pkg_id, str) or not _PACKAGE_ID_RE.fullmatch(pkg_id):
        raise UpdateVerificationError("INVALID_SCHEMA", "package_id inválido.")
    pkg_type = manifest.get("package_type")
    if pkg_type not in VALID_PACKAGE_TYPES:
        raise UpdateVerificationError("INVALID_SCHEMA", f"package_type inválido: '{pkg_type}'.")
    parse_semver(manifest.get("version"))
    parse_semver(manifest.get("min_source_version"))
    if manifest.get("channel") not in VALID_CHANNELS:
        raise UpdateVerificationError("INVALID_SCHEMA", f"Canal inválido: '{manifest.get('channel')}'.")
    released_at = manifest.get("released_at")
    if not isinstance(released_at, str) or not released_at.strip():
        raise UpdateVerificationError("INVALID_SCHEMA", "released_at obrigatório (ISO-8601).")
    try:
        datetime.fromisoformat(released_at.replace("Z", "+00:00"))
    except ValueError:
        raise UpdateVerificationError("INVALID_SCHEMA", f"released_at inválido: '{released_at}'.") from None
    if not isinstance(manifest.get("reboot_required"), bool):
        raise UpdateVerificationError("INVALID_SCHEMA", "reboot_required deve ser booleano.")
    if not isinstance(manifest.get("security_critical"), bool):
        raise UpdateVerificationError("INVALID_SCHEMA", "security_critical deve ser booleano.")
    changelog = manifest.get("changelog_pt")
    if not isinstance(changelog, str) or not changelog.strip():
        raise UpdateVerificationError("INVALID_SCHEMA", "changelog_pt obrigatório em linguagem simples.")

    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list):
        raise UpdateVerificationError("INVALID_SCHEMA", "artifacts deve ser uma lista.")
    if pkg_type != "key_rotation" and len(artifacts) == 0:
        raise UpdateVerificationError("INVALID_SCHEMA", f"Pacote '{pkg_type}' deve incluir pelo menos um artefacto.")

    seen_paths: set[str] = set()
    for idx, art in enumerate(artifacts):
        if not isinstance(art, dict):
            raise UpdateVerificationError("INVALID_SCHEMA", f"artifacts[{idx}] deve ser um objeto.")
        for req in ("name", "relative_path", "kind", "sha256", "size_bytes"):
            if req not in art:
                raise UpdateVerificationError("INVALID_SCHEMA", f"artifacts[{idx}] sem campo '{req}'.")
        if not isinstance(art["name"], str) or not art["name"].strip():
            raise UpdateVerificationError("INVALID_SCHEMA", f"artifacts[{idx}].name inválido.")
        rel = art["relative_path"]
        if not isinstance(rel, str) or rel in seen_paths:
            raise UpdateVerificationError("INVALID_SCHEMA", f"artifacts[{idx}].relative_path inválido ou duplicado.")
        seen_paths.add(rel)
        if art["kind"] not in VALID_ARTIFACT_KINDS:
            raise UpdateVerificationError("INVALID_SCHEMA", f"artifacts[{idx}].kind inválido: '{art['kind']}'.")
        if not isinstance(art["sha256"], str) or not _SHA256_RE.fullmatch(art["sha256"]):
            raise UpdateVerificationError("INVALID_SCHEMA", f"artifacts[{idx}].sha256 inválido.")
        size_b = art["size_bytes"]
        if isinstance(size_b, bool) or not isinstance(size_b, int) or size_b < 0:
            raise UpdateVerificationError("INVALID_SCHEMA", f"artifacts[{idx}].size_bytes inválido.")
        if art["kind"] == "docker_image":
            digest = art.get("digest")
            if not isinstance(digest, str) or not _DOCKER_DIGEST_RE.fullmatch(digest):
                raise UpdateVerificationError(
                    "INVALID_SCHEMA",
                    f"artifacts[{idx}] (docker_image) exige digest SHA-256 pinado ('sha256:<64 hex>').",
                )

    if pkg_type == "key_rotation":
        rot = manifest.get("key_rotation")
        if not isinstance(rot, dict):
            raise UpdateVerificationError("INVALID_KEY_ROTATION", "Bloco 'key_rotation' obrigatório.")
        for req in ("old_key_id", "new_key_id", "new_public_key_b64", "retire_old_key"):
            if req not in rot:
                raise UpdateVerificationError("INVALID_KEY_ROTATION", f"key_rotation.{req} obrigatório.")
        if not _KEY_ID_RE.fullmatch(str(rot["old_key_id"])) or not _KEY_ID_RE.fullmatch(str(rot["new_key_id"])):
            raise UpdateVerificationError("INVALID_KEY_ROTATION", "Identificador de chave inválido em key_rotation.")
        if not isinstance(rot["retire_old_key"], bool):
            raise UpdateVerificationError("INVALID_KEY_ROTATION", "key_rotation.retire_old_key deve ser booleano.")
        _load_public_key(str(rot["new_public_key_b64"]))


def sign_manifest(manifest: dict[str, Any], *, private_key_b64: str, key_id: str) -> dict[str, Any]:
    """Validate and wrap a manifest dict in a signed Ed25519 envelope."""
    if not _KEY_ID_RE.fullmatch(key_id):
        raise UpdateVerificationError("INVALID_SCHEMA", f"key_id inválido: '{key_id}'.")
    validate_manifest_schema(manifest)
    priv = _load_private_key(private_key_b64)
    payload = canonical_manifest_bytes(manifest)
    sig_b64 = base64.b64encode(priv.sign(payload)).decode("ascii")
    return {
        "algorithm": "Ed25519",
        "key_id": key_id,
        "manifest": manifest,
        "signature": sig_b64,
    }


def verify_manifest_envelope(
    envelope: Any,
    *,
    keyring: TrustedKeyRing,
    box_channel: str = "stable",
    current_versions: dict[str, str] | None = None,
    allow_internal_rollback: bool = False,
) -> dict[str, Any]:
    """Verify Ed25519 signature, schema, channel, and version policy on a manifest envelope ONLY.

    Used by the outbound pull updater BEFORE downloading any artifact bytes, and reused by
    `verify_update_bundle()` for both online and offline USB bundles.
    """
    if box_channel not in VALID_CHANNELS:
        raise UpdateVerificationError("CHANNEL_MISMATCH", f"Canal da caixa inválido: '{box_channel}'.")
    if not isinstance(envelope, dict) or envelope.get("algorithm") != "Ed25519":
        raise UpdateVerificationError("INVALID_SIGNATURE", "Envelope deve usar algoritmo 'Ed25519'.")
    key_id = envelope.get("key_id")
    signature_b64 = envelope.get("signature")
    manifest = envelope.get("manifest")
    if not isinstance(manifest, dict):
        raise UpdateVerificationError("INVALID_SCHEMA", "Campo 'manifest' ausente ou inválido.")

    # 1. Verify Ed25519 signature FIRST, before trusting any manifest field.
    payload_bytes = canonical_manifest_bytes(manifest)
    keyring.verify_signature(payload_bytes, str(signature_b64 or ""), str(key_id or ""))

    # 2. Validate full schema.
    validate_manifest_schema(manifest)

    # 3. Verify channel strictly matches box configuration.
    if manifest["channel"] != box_channel:
        raise UpdateVerificationError(
            "CHANNEL_MISMATCH",
            f"Pacote pertence ao canal '{manifest['channel']}', mas a caixa está configurada para '{box_channel}'.",
        )

    # 4. Verify minimum source stack version & downgrade policy.
    versions = current_versions or {}
    stack_ver = parse_semver(versions.get("stack", "0.0.0"))
    min_src = parse_semver(manifest["min_source_version"])
    if stack_ver < min_src:
        raise UpdateVerificationError(
            "MIN_SOURCE_VERSION_UNMET",
            f"Versão mínima exigida é {manifest['min_source_version']}, mas a caixa está em {versions.get('stack', '0.0.0')}.",
        )

    pkg_type = manifest["package_type"]
    target_ver = parse_semver(manifest["version"])
    if pkg_type != "key_rotation" and not allow_internal_rollback:
        curr_raw = versions.get(pkg_type, "0.0.0")
        curr_ver = parse_semver(curr_raw)
        if target_ver < curr_ver:
            raise UpdateVerificationError(
                "DOWNGRADE_REJECTED",
                f"Downgrade recusado para '{pkg_type}': {manifest['version']} < {curr_raw}.",
            )
        if target_ver == curr_ver:
            raise UpdateVerificationError(
                "ALREADY_INSTALLED",
                f"Versão '{manifest['version']}' já instalada para '{pkg_type}'.",
            )

    return {
        "key_id": key_id,
        "manifest_sha256": hashlib.sha256(payload_bytes).hexdigest(),
        "package_id": manifest["package_id"],
        "package_type": pkg_type,
        "version": manifest["version"],
        "channel": manifest["channel"],
        "reboot_required": manifest["reboot_required"],
        "security_critical": manifest["security_critical"],
        "manifest": manifest,
    }


def verify_update_bundle(
    bundle_dir: Path,
    *,
    keyring: TrustedKeyRing,
    box_channel: str = "stable",
    current_versions: dict[str, str] | None = None,
    allow_internal_rollback: bool = False,
    source: str = "online",
) -> dict[str, Any]:
    """Verify Ed25519 signature, schema, channel, version monotonicity, and every artifact SHA-256.

    Used identically for online pulls and offline USB imports — there is NO unsigned path.
    """
    if source not in VALID_SOURCES:
        raise UpdateVerificationError("BUNDLE_ERROR", f"Origem inválida: '{source}'.")
    if box_channel not in VALID_CHANNELS:
        raise UpdateVerificationError("CHANNEL_MISMATCH", f"Canal da caixa inválido: '{box_channel}'.")
    if not bundle_dir.is_dir():
        raise UpdateVerificationError("BUNDLE_ERROR", "Diretório do pacote de atualização não encontrado.")

    manifest_path = bundle_dir / MANIFEST_FILENAME
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise UpdateVerificationError("BUNDLE_ERROR", f"Ficheiro '{MANIFEST_FILENAME}' ausente ou inválido no pacote.")
    if manifest_path.stat().st_size > MAX_MANIFEST_BYTES:
        raise UpdateVerificationError("BUNDLE_ERROR", f"'{MANIFEST_FILENAME}' excede o limite de {MAX_MANIFEST_BYTES} bytes.")

    try:
        envelope = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise UpdateVerificationError("INVALID_SCHEMA", f"'{MANIFEST_FILENAME}' não é JSON válido.") from None

    meta = verify_manifest_envelope(
        envelope,
        keyring=keyring,
        box_channel=box_channel,
        current_versions=current_versions,
        allow_internal_rollback=allow_internal_rollback,
    )
    manifest = meta["manifest"]

    # 5. Verify EVERY declared artifact path (no traversal/symlink), size, and SHA-256.
    verified_artifacts: list[dict[str, Any]] = []
    for art in manifest["artifacts"]:
        resolved = _resolve_artifact_path(bundle_dir, art["relative_path"])
        if not resolved.is_file():
            raise UpdateVerificationError("ARTIFACT_MISSING", f"Artefacto ausente: '{art['relative_path']}'.")
        actual_sha, actual_size = compute_file_sha256(resolved)
        if actual_size != art["size_bytes"]:
            raise UpdateVerificationError(
                "ARTIFACT_SIZE_MISMATCH",
                f"Tamanho inválido para '{art['relative_path']}': esperado {art['size_bytes']}, obtido {actual_size}.",
            )
        if actual_sha.lower() != art["sha256"].lower():
            raise UpdateVerificationError(
                "ARTIFACT_HASH_MISMATCH",
                f"SHA-256 inválido para '{art['relative_path']}' (possível adulteração ou corrupção).",
            )
        verified_artifacts.append({
            **art,
            "resolved_path": str(resolved),
            "verified_sha256": actual_sha,
        })

    return {
        "verified": True,
        "source": source,
        **meta,
        "allow_internal_rollback": bool(allow_internal_rollback),
        "artifacts": verified_artifacts,
    }
