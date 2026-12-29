#!/usr/bin/env python3
"""Offline Ed25519 signing key ceremony with passphrase-encrypted PKCS8 PEM (Phase 9.9).

Run ONLY on the operator's dedicated offline signing machine.
Private key is encrypted at rest with BestAvailableEncryption and NEVER enters Git
or any client appliance. Keep two offline physical backups (encrypted USB + vault).
"""
from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
from pathlib import Path
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    BestAvailableEncryption,
    Encoding,
    PrivateFormat,
    PublicFormat,
    load_pem_private_key,
)

HERE = Path(__file__).resolve()
for cand in (HERE.parents[1] / "backend", HERE.parents[2] / "talk-to-data-integrado" / "talk-to-data-integrado" / "backend"):
    if cand.is_dir() and str(cand) not in sys.path:
        sys.path.insert(0, str(cand))

from talk_to_data.aegisbox.update_manifest import TrustedKeyRing  # noqa: E402

MIN_PASSPHRASE_LEN = 12


def _validate_passphrase(passphrase: str) -> bytes:
    if not isinstance(passphrase, str) or len(passphrase) < MIN_PASSPHRASE_LEN:
        raise ValueError(f"Passphrase fraca: mínimo obrigatório de {MIN_PASSPHRASE_LEN} caracteres.")
    return passphrase.encode("utf-8")


def generate_encrypted_keypair(passphrase: str) -> tuple[bytes, str]:
    """Generate an Ed25519 keypair returning (encrypted_pkcs8_pem_bytes, public_key_b64)."""
    pw = _validate_passphrase(passphrase)
    priv = Ed25519PrivateKey.generate()
    enc_pem = priv.private_bytes(
        encoding=Encoding.PEM,
        format=PrivateFormat.PKCS8,
        encryption_algorithm=BestAvailableEncryption(pw),
    )
    pub_raw = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return enc_pem, base64.b64encode(pub_raw).decode("ascii")


def load_encrypted_private_key_b64(pem_path: Path, passphrase: str) -> str:
    """Decrypt encrypted PKCS8 Ed25519 PEM in memory and return raw 32-byte base64."""
    if not passphrase:
        raise ValueError("Passphrase obrigatória para decifrar a chave privada.")
    key_obj = load_pem_private_key(Path(pem_path).read_bytes(), password=passphrase.encode("utf-8"))
    if not isinstance(key_obj, Ed25519PrivateKey):
        raise ValueError("A chave carregada não é Ed25519.")
    from cryptography.hazmat.primitives.serialization import NoEncryption
    raw = key_obj.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    return base64.b64encode(raw).decode("ascii")


def _read_passphrase(*, confirm: bool = False) -> str:
    env_pw = os.environ.get("AEGISBOX_SIGNING_PASSPHRASE")
    if env_pw is not None:
        return env_pw
    pw = getpass.getpass("Passphrase da chave privada Ed25519 (mín. 12 chars): ")
    if confirm:
        pw2 = getpass.getpass("Confirme a passphrase: ")
        if pw != pw2:
            raise ValueError("As passphrases não coincidem.")
    return pw


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AegisBox offline Ed25519 key ceremony")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("keygen", help="Gerar par Ed25519 com chave privada cifrada por passphrase")
    p.add_argument("--key-id", required=True)
    p.add_argument("--private-key", required=True, help="Caminho para .pem.enc (nunca dentro do Git)")
    p.add_argument("--keyring", required=True, help="Caminho para keyring público JSON")
    args = parser.parse_args(argv)

    pw = _read_passphrase(confirm=True)
    enc_pem, pub_b64 = generate_encrypted_keypair(pw)

    priv_path = Path(args.private_key)
    priv_path.parent.mkdir(parents=True, exist_ok=True)
    priv_path.write_bytes(enc_pem)
    try:
        os.chmod(priv_path, 0o600)
    except OSError:
        pass

    kr = TrustedKeyRing.from_public_key(args.key_id, pub_b64)
    kr.to_file(Path(args.keyring))

    print(json.dumps({
        "key_id": args.key_id,
        "encrypted_private_key": str(priv_path),
        "public_keyring": str(args.keyring),
        "checklist_offline": [
            "1. Confirmar que o ficheiro .pem.enc NÃO está dentro de nenhum repositório Git.",
            "2. Guardar cópia física #1 em pen USB cifrada offline.",
            "3. Guardar cópia física #2 em cofre separado (outro local físico).",
            "4. Embutir apenas o keyring público JSON nas caixas AegisBox.",
        ],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
