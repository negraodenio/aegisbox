"""Ephemeral outbound-only WireGuard rendezvous support tunnel (Phase 9.8).

Guarantees:
- Outbound-only: generated config NEVER sets `ListenPort` (no open ports on client appliance).
- Least privilege: `AllowedIPs` is strictly the `/32` rendezvous peer IP (never `0.0.0.0/0`).
- Zero third-party VPN/cloud: direct WireGuard X25519 tunnel to the operator's fixed EU VPS.
- Ephemeral keys: fresh X25519 keypair generated per consented session; private key is NEVER
  returned by API/status, NEVER written to audit logs, and overwritten + unlinked on close/expiry.
- Requires an active admin-consented support session (`status == "active"`).
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import threading
from typing import Any, Callable
from urllib.parse import urlparse

import httpx
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

from .support import _atomic_write_json

_ENDPOINT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,252}:([1-9][0-9]{0,4})$")


def _generate_x25519_keypair_b64() -> tuple[str, str]:
    priv = X25519PrivateKey.generate()
    priv_raw = priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    pub_raw = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(priv_raw).decode("ascii"), base64.b64encode(pub_raw).decode("ascii")


def _validate_wg_pubkey(raw: str) -> str:
    clean = str(raw or "").strip()
    try:
        decoded = base64.b64decode(clean, validate=True)
    except Exception as exc:
        raise ValueError("Chave pública WireGuard do ponto de encontro inválida.") from exc
    if len(decoded) != 32:
        raise ValueError("Chave pública WireGuard deve ter exatamente 32 bytes (base64).")
    return clean


def _validate_endpoint(raw: str) -> str:
    clean = str(raw or "").strip()
    m = _ENDPOINT_RE.match(clean)
    if not m:
        raise ValueError("Endpoint de rendezvous inválido (esperado host:porta).")
    port = int(m.group(1))
    if not 1 <= port <= 65535:
        raise ValueError("Porta do endpoint de rendezvous inválida (1–65535).")
    return clean


def _validate_strict_host_cidr(raw: str, label: str) -> str:
    clean = str(raw or "").strip()
    net = ipaddress.ip_network(clean, strict=False)
    if net.prefixlen != (32 if net.version == 4 else 128):
        raise ValueError(f"{label} deve ser estritamente um endereço host (/32 ou /128), nunca rede ampla.")
    return str(net)


def _shred_file(path: Path) -> None:
    if not path.exists():
        return
    try:
        size = path.stat().st_size
        if size > 0:
            path.write_bytes(b"\x00" * size)
    except OSError:
        pass
    try:
        path.unlink()
    except OSError:
        pass


class EphemeralWireGuardManager:
    """Manages a single ephemeral outbound-only WireGuard config tied to a consented session."""

    def __init__(
        self,
        tunnel_dir: Path,
        *,
        rendezvous_endpoint: str = "",
        rendezvous_pubkey: str = "",
        tunnel_subnet: str = "10.209.0.2/32",
        peer_allowed_ip: str = "10.209.0.1/32",
        command_runner: Callable[[str, dict[str, Any]], None] | None = None,
        audit_callback: Callable[[str, str, dict[str, Any]], None] | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ):
        self.tunnel_dir = Path(tunnel_dir)
        self.tunnel_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.tunnel_dir / "tunnel_state.json"
        self.conf_path = self.tunnel_dir / "wg-support.conf"
        self.rendezvous_endpoint = rendezvous_endpoint.strip()
        self.rendezvous_pubkey = rendezvous_pubkey.strip()
        self.tunnel_subnet = _validate_strict_host_cidr(tunnel_subnet, "tunnel_subnet")
        self.peer_allowed_ip = _validate_strict_host_cidr(peer_allowed_ip, "peer_allowed_ip")
        self._command_runner = command_runner
        self._audit_callback = audit_callback
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self._lock = threading.RLock()
        if not self.state_path.exists():
            _atomic_write_json(self.state_path, {"active": None})

    def _audit(self, action: str, actor_id: str, metadata: dict[str, Any]) -> None:
        if self._audit_callback is None:
            return
        try:
            self._audit_callback(action, actor_id, metadata)
        except Exception:
            pass

    def _load(self) -> dict[str, Any]:
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def _save(self, data: dict[str, Any]) -> None:
        _atomic_write_json(self.state_path, data)

    def _expire_if_needed(self, data: dict[str, Any]) -> bool:
        active = data.get("active")
        if not active:
            return False
        exp = datetime.fromisoformat(str(active["expires_at"]).replace("Z", "+00:00"))
        if self._now_fn() >= exp:
            sid = active["session_id"]
            if self._command_runner is not None:
                try:
                    self._command_runner("close", {"session_id": sid, "conf_path": str(self.conf_path)})
                except Exception:
                    pass
            _shred_file(self.conf_path)
            data["active"] = None
            self._save(data)
            self._audit("support_tunnel_expired", "system", {"session_id": sid})
            return True
        return False

    def open_consented_rendezvous(
        self,
        session: dict[str, Any],
        *,
        code_sha256: str,
        broker_url: str,
        http_client: httpx.Client | None = None,
        actor_id: str = "admin",
        allow_insecure_http: bool = False,
    ) -> dict[str, Any]:
        """1-click outbound pairing with the operator rendezvous broker (no inbound ports, no plaintext code)."""
        if not isinstance(session, dict) or session.get("status") != "active":
            raise PermissionError("Apenas sessões de suporte consentidas e ativas podem abrir túnel.")
        exp_raw = session.get("expires_at")
        if not exp_raw:
            raise ValueError("Sessão sem data de expiração.")
        exp_dt = datetime.fromisoformat(str(exp_raw).replace("Z", "+00:00"))
        now = self._now_fn()
        if now >= exp_dt:
            raise PermissionError("Sessão de suporte já expirada.")

        raw_broker = str(broker_url or "").strip()
        parsed = urlparse(raw_broker)
        allowed_schemes = ("https", "http") if allow_insecure_http else ("https",)
        if parsed.scheme not in allowed_schemes or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("O broker de rendezvous deve usar HTTPS sem credenciais no URL.")
        base_url = raw_broker.rstrip("/")

        if not re.fullmatch(r"[a-fA-F0-9]{64}", str(code_sha256 or "").strip()):
            raise ValueError("code_sha256 inválido para registo no broker.")

        priv_b64, pub_b64 = _generate_x25519_keypair_b64()
        ttl_min = max(5, min(60, int((exp_dt - now).total_seconds() // 60) + 1))

        owns_client = http_client is None
        client = http_client or httpx.Client(timeout=10.0, follow_redirects=False)
        try:
            resp = client.post(
                f"{base_url}/api/rendezvous/register",
                json={
                    "code_sha256": str(code_sha256).lower(),
                    "client_wg_pubkey": pub_b64,
                    "ttl_minutes": ttl_min,
                },
            )
            if resp.status_code != 200:
                raise RuntimeError(f"Broker de rendezvous recusou registo (HTTP {resp.status_code}).")
            reg = resp.json()
        finally:
            if owns_client:
                client.close()

        endpoint = _validate_endpoint(str(reg.get("rendezvous_endpoint") or ""))
        peer_pub = _validate_wg_pubkey(str(reg.get("rendezvous_pubkey") or ""))
        client_ip = _validate_strict_host_cidr(str(reg.get("client_tunnel_ip") or self.tunnel_subnet), "client_tunnel_ip")
        allowed_ip = _validate_strict_host_cidr(str(reg.get("peer_allowed_ip") or self.peer_allowed_ip), "peer_allowed_ip")

        sid = str(session["id"])
        conf_lines = [
            "# AegisBox Ephemeral Support Rendezvous (outbound-only)",
            "[Interface]",
            f"PrivateKey = {priv_b64}",
            f"Address = {client_ip}",
            "",
            "[Peer]",
            f"PublicKey = {peer_pub}",
            f"Endpoint = {endpoint}",
            f"AllowedIPs = {allowed_ip}",
            "PersistentKeepalive = 25",
            "",
        ]
        with self._lock:
            data = self._load()
            if data.get("active"):
                self.close_tunnel(data["active"]["session_id"], actor_id=actor_id, reason="replaced_by_new_tunnel")

            self.conf_path.write_text("\n".join(conf_lines), encoding="utf-8")
            try:
                os.chmod(self.conf_path, 0o600)
            except OSError:
                pass

            if self._command_runner is not None:
                try:
                    self._command_runner("open", {"session_id": sid, "conf_path": str(self.conf_path), "ttl_minutes": ttl_min})
                except Exception:
                    _shred_file(self.conf_path)
                    raise

            meta = {
                "session_id": sid,
                "client_public_key": pub_b64,
                "endpoint": endpoint,
                "tunnel_address": client_ip,
                "allowed_ips": allowed_ip,
                "outbound_only": True,
                "broker_url": base_url,
                "code_sha256": str(code_sha256).lower(),
                "opened_at": now.isoformat(),
                "expires_at": exp_dt.isoformat(),
                "config_present": self.conf_path.is_file(),
            }
            self._save({"active": meta})
            self._audit(
                "support_tunnel_opened",
                actor_id,
                {"session_id": sid, "endpoint": endpoint, "allowed_ips": allowed_ip, "via_broker": True, "expires_at": exp_dt.isoformat()},
            )
            return {k: v for k, v in meta.items() if k != "code_sha256"} | {"config_path": str(self.conf_path)}

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            data = self._load()
            self._expire_if_needed(data)
            active = data.get("active")
            safe_active = (
                {k: v for k, v in active.items() if k != "code_sha256"}
                if isinstance(active, dict)
                else None
            )
            return {
                "outbound_only": True,
                "active": safe_active is not None,
                "tunnel": safe_active,
            }

    def open_tunnel(
        self,
        session: dict[str, Any],
        *,
        rendezvous_endpoint: str | None = None,
        rendezvous_pubkey: str | None = None,
        actor_id: str = "admin",
    ) -> dict[str, Any]:
        if not isinstance(session, dict) or session.get("status") != "active":
            raise PermissionError("Apenas sessões de suporte consentidas e ativas podem abrir túnel.")
        exp_raw = session.get("expires_at")
        if not exp_raw:
            raise ValueError("Sessão sem data de expiração.")
        exp_dt = datetime.fromisoformat(str(exp_raw).replace("Z", "+00:00"))
        now = self._now_fn()
        if now >= exp_dt:
            raise PermissionError("Sessão de suporte já expirada.")

        endpoint = _validate_endpoint(rendezvous_endpoint if rendezvous_endpoint is not None else self.rendezvous_endpoint)
        peer_pub = _validate_wg_pubkey(rendezvous_pubkey if rendezvous_pubkey is not None else self.rendezvous_pubkey)
        priv_b64, pub_b64 = _generate_x25519_keypair_b64()
        sid = str(session["id"])

        conf_lines = [
            "# AegisBox Ephemeral Support Rendezvous (outbound-only, zero ListenPort)",
            "[Interface]",
            f"PrivateKey = {priv_b64}",
            f"Address = {self.tunnel_subnet}",
            "",
            "[Peer]",
            f"PublicKey = {peer_pub}",
            f"Endpoint = {endpoint}",
            f"AllowedIPs = {self.peer_allowed_ip}",
            "PersistentKeepalive = 25",
            "",
        ]
        with self._lock:
            data = self._load()
            if data.get("active"):
                old_sid = data["active"]["session_id"]
                self.close_tunnel(old_sid, actor_id=actor_id, reason="replaced_by_new_tunnel")

            self.conf_path.write_text("\n".join(conf_lines), encoding="utf-8")
            try:
                os.chmod(self.conf_path, 0o600)
            except OSError:
                pass

            ttl_min = max(1, int((exp_dt - now).total_seconds() // 60) + 1)
            if self._command_runner is not None:
                try:
                    self._command_runner("open", {"session_id": sid, "conf_path": str(self.conf_path), "ttl_minutes": ttl_min})
                except Exception:
                    _shred_file(self.conf_path)
                    raise

            meta = {
                "session_id": sid,
                "client_public_key": pub_b64,
                "endpoint": endpoint,
                "tunnel_address": self.tunnel_subnet,
                "allowed_ips": self.peer_allowed_ip,
                "outbound_only": True,
                "opened_at": now.isoformat(),
                "expires_at": exp_dt.isoformat(),
                "config_present": self.conf_path.is_file(),
            }
            self._save({"active": meta})
            self._audit(
                "support_tunnel_opened",
                actor_id,
                {"session_id": sid, "endpoint": endpoint, "allowed_ips": self.peer_allowed_ip, "expires_at": exp_dt.isoformat()},
            )
            return {**meta, "config_path": str(self.conf_path)}

    def close_tunnel(
        self,
        session_id: str | None = None,
        *,
        actor_id: str = "admin",
        reason: str = "session_revoked",
        http_client: httpx.Client | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            data = self._load()
            active = data.get("active")
            target_sid = active.get("session_id") if isinstance(active, dict) else session_id
            if isinstance(active, dict) and active.get("broker_url") and active.get("code_sha256") and active.get("client_public_key"):
                owns_client = http_client is None
                client = http_client or httpx.Client(timeout=5.0, follow_redirects=False)
                try:
                    client.post(
                        f"{str(active['broker_url']).rstrip('/')}/api/rendezvous/revoke",
                        json={
                            "code_sha256": active["code_sha256"],
                            "client_wg_pubkey": active["client_public_key"],
                        },
                    )
                except Exception:
                    pass
                finally:
                    if owns_client:
                        client.close()
            if self._command_runner is not None and active is not None:
                try:
                    self._command_runner("close", {"session_id": target_sid, "conf_path": str(self.conf_path)})
                except Exception:
                    pass
            _shred_file(self.conf_path)
            if active is not None and (session_id is None or active.get("session_id") == session_id):
                data["active"] = None
                self._save(data)
                self._audit("support_tunnel_closed", actor_id, {"session_id": target_sid, "reason": reason})
                return {"closed": True, "session_id": target_sid, "reason": reason}
            return {"closed": False, "session_id": session_id, "reason": "no_matching_active_tunnel"}
