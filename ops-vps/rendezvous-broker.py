#!/usr/bin/env python3
"""Minimal in-memory 1-click WireGuard rendezvous broker for the operator EU VPS (Phase 9.10).

Sovereignty guarantees:
- Strictly listens on 127.0.0.1:8787 behind Caddy (`suporte.aegisbox.pt/api/rendezvous/*`).
- ZERO disk persistence, ZERO client names/documents/conversations, ZERO plaintext session codes.
- Indexes ephemeral sessions strictly by `code_sha256`.
- Operator claims require BOTH constant-time `operator_token` AND knowledge of the short-lived
  temporary code issued by the client administrator (`SUP-XXXX-XXXX`).
- Automatically prunes expired peers and calls `remove` on revocation/expiry.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import subprocess
import threading
from typing import Any, Callable

_SHA256_HEX_RE = re.compile(r"^[a-fA-F0-9]{64}$")
_MAX_BODY_BYTES = 16 * 1024


class BrokerError(ValueError):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def _validate_wg_pubkey(raw: Any) -> str:
    clean = str(raw or "").strip()
    try:
        decoded = base64.b64decode(clean, validate=True)
    except Exception as exc:
        raise BrokerError(400, "INVALID_PUBKEY", "Chave pública WireGuard inválida.") from exc
    if len(decoded) != 32:
        raise BrokerError(400, "INVALID_PUBKEY", "Chave pública WireGuard deve ter 32 bytes (base64).")
    return clean


def _validate_sha256_hex(raw: Any) -> str:
    clean = str(raw or "").strip().lower()
    if not _SHA256_HEX_RE.fullmatch(clean):
        raise BrokerError(400, "INVALID_CODE_HASH", "code_sha256 inválido (esperado 64 hex).")
    return clean


def _hash_code(code: str) -> str:
    return hashlib.sha256(str(code or "").strip().upper().encode("utf-8")).hexdigest()


def _default_peer_runner(action: str, pubkey: str, ip_cidr: str, ttl_minutes: int) -> None:
    script = os.environ.get("AEGISBOX_WG_SERVER_SCRIPT", "/opt/aegisbox-vps/rendezvous-wg-server.sh")
    if action == "add":
        subprocess.run([script, "add-peer", pubkey, ip_cidr, str(ttl_minutes)], check=True, timeout=15)
    elif action == "remove":
        subprocess.run([script, "remove-peer", pubkey], check=False, timeout=15)


class RendezvousBrokerState:
    """Thread-safe ephemeral in-memory rendezvous pairing state (zero disk persistence)."""

    def __init__(
        self,
        *,
        rendezvous_pubkey: str,
        rendezvous_endpoint: str,
        operator_token: str,
        peer_runner: Callable[[str, str, str, int], None] | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ):
        self.rendezvous_pubkey = _validate_wg_pubkey(rendezvous_pubkey)
        self.rendezvous_endpoint = str(rendezvous_endpoint or "").strip()
        if not self.rendezvous_endpoint or ":" not in self.rendezvous_endpoint:
            raise ValueError("rendezvous_endpoint inválido (esperado host:porta).")
        self.operator_token = str(operator_token or "").strip()
        if len(self.operator_token) < 16:
            raise ValueError("operator_token deve ter pelo menos 16 caracteres.")
        self._peer_runner = peer_runner
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self._lock = threading.RLock()
        self._sessions: dict[str, dict[str, Any]] = {}
        self._used_octets: set[int] = set()

    def _alloc_ip_locked(self) -> tuple[int, str]:
        for octet in range(10, 250):
            if octet not in self._used_octets:
                self._used_octets.add(octet)
                return octet, f"10.209.0.{octet}/32"
        raise BrokerError(503, "POOL_EXHAUSTED", "Sem endereços efémeros livres no momento.")

    def _release_session_locked(self, code_hash: str) -> None:
        entry = self._sessions.pop(code_hash, None)
        if not entry:
            return
        for role in ("client", "operator"):
            pub = entry.get(f"{role}_pubkey")
            octet = entry.get(f"{role}_octet")
            if pub and self._peer_runner is not None:
                try:
                    self._peer_runner("remove", pub, entry.get(f"{role}_ip", ""), 0)
                except Exception:
                    pass
            if isinstance(octet, int):
                self._used_octets.discard(octet)

    def prune_expired(self) -> int:
        with self._lock:
            now = self._now_fn()
            expired = [k for k, v in self._sessions.items() if now >= v["expires_at"]]
            for k in expired:
                self._release_session_locked(k)
            return len(expired)

    def register_client(
        self,
        *,
        code_sha256: str,
        client_wg_pubkey: str,
        ttl_minutes: int = 30,
    ) -> dict[str, Any]:
        h = _validate_sha256_hex(code_sha256)
        pub = _validate_wg_pubkey(client_wg_pubkey)
        if isinstance(ttl_minutes, bool) or not isinstance(ttl_minutes, int) or not 5 <= ttl_minutes <= 60:
            raise BrokerError(400, "INVALID_TTL", "ttl_minutes deve estar entre 5 e 60.")
        with self._lock:
            self.prune_expired()
            if h in self._sessions:
                self._release_session_locked(h)
            now = self._now_fn()
            exp = now + timedelta(minutes=ttl_minutes)
            octet, ip_cidr = self._alloc_ip_locked()
            try:
                if self._peer_runner is not None:
                    self._peer_runner("add", pub, ip_cidr, ttl_minutes)
            except Exception as exc:
                self._used_octets.discard(octet)
                raise BrokerError(502, "PEER_ERROR", f"Falha ao adicionar peer efémero: {type(exc).__name__}.") from exc
            self._sessions[h] = {
                "client_pubkey": pub,
                "client_octet": octet,
                "client_ip": ip_cidr,
                "operator_pubkey": None,
                "operator_octet": None,
                "operator_ip": None,
                "expires_at": exp,
            }
            return {
                "rendezvous_pubkey": self.rendezvous_pubkey,
                "rendezvous_endpoint": self.rendezvous_endpoint,
                "client_tunnel_ip": ip_cidr,
                "peer_allowed_ip": "10.209.0.1/32",
                "expires_at": exp.isoformat(),
            }

    def claim_operator(
        self,
        *,
        code: str,
        operator_wg_pubkey: str,
        operator_token: str,
    ) -> dict[str, Any]:
        if not operator_token or not hmac.compare_digest(str(operator_token), self.operator_token):
            raise BrokerError(403, "INVALID_OPERATOR_TOKEN", "Token de operador inválido.")
        clean_code = str(code or "").strip().upper()
        if not clean_code:
            raise BrokerError(400, "INVALID_CODE", "Código temporário obrigatório.")
        op_pub = _validate_wg_pubkey(operator_wg_pubkey)
        code_hash = _hash_code(clean_code)
        with self._lock:
            self.prune_expired()
            entry = self._sessions.get(code_hash)
            if not entry:
                raise BrokerError(404, "SESSION_NOT_FOUND", "Sessão efémera não encontrada ou expirada.")
            now = self._now_fn()
            rem_ttl = max(1, int((entry["expires_at"] - now).total_seconds() // 60) + 1)
            if entry.get("operator_pubkey"):
                if self._peer_runner is not None:
                    try:
                        self._peer_runner("remove", entry["operator_pubkey"], entry.get("operator_ip", ""), 0)
                    except Exception:
                        pass
                if isinstance(entry.get("operator_octet"), int):
                    self._used_octets.discard(entry["operator_octet"])
            octet, op_ip = self._alloc_ip_locked()
            try:
                if self._peer_runner is not None:
                    self._peer_runner("add", op_pub, op_ip, rem_ttl)
            except Exception as exc:
                self._used_octets.discard(octet)
                raise BrokerError(502, "PEER_ERROR", f"Falha ao adicionar peer do operador: {type(exc).__name__}.") from exc
            entry["operator_pubkey"] = op_pub
            entry["operator_octet"] = octet
            entry["operator_ip"] = op_ip
            return {
                "client_tunnel_ip": entry["client_ip"],
                "operator_tunnel_ip": op_ip,
                "rendezvous_pubkey": self.rendezvous_pubkey,
                "rendezvous_endpoint": self.rendezvous_endpoint,
                "expires_at": entry["expires_at"].isoformat(),
            }

    def revoke_session(self, *, code_sha256: str, client_wg_pubkey: str) -> dict[str, Any]:
        h = _validate_sha256_hex(code_sha256)
        pub = _validate_wg_pubkey(client_wg_pubkey)
        with self._lock:
            self.prune_expired()
            entry = self._sessions.get(h)
            if not entry:
                return {"revoked": False, "reason": "not_found"}
            if not hmac.compare_digest(str(entry.get("client_pubkey") or ""), pub):
                raise BrokerError(403, "PUBKEY_MISMATCH", "Chave pública não corresponde à sessão registada.")
            self._release_session_locked(h)
            return {"revoked": True}

    def stats(self) -> dict[str, Any]:
        with self._lock:
            self.prune_expired()
            return {"active_sessions": len(self._sessions), "persistence": "in_memory_only"}


def make_http_handler(state: RendezvousBrokerState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _fmt: str, *_args: object) -> None:
            return

        def _send_json(self, status: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > _MAX_BODY_BYTES:
                raise BrokerError(400, "INVALID_BODY", "Corpo JSON inválido ou demasiado grande.")
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
            except ValueError as exc:
                raise BrokerError(400, "INVALID_JSON", "JSON inválido.") from exc
            if not isinstance(data, dict):
                raise BrokerError(400, "INVALID_JSON", "Esperado objeto JSON.")
            return data

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                self._send_json(200, {"ok": True, **state.stats()})
                return
            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            try:
                data = self._read_json()
                if self.path == "/api/rendezvous/register":
                    res = state.register_client(
                        code_sha256=data.get("code_sha256", ""),
                        client_wg_pubkey=data.get("client_wg_pubkey", ""),
                        ttl_minutes=data.get("ttl_minutes", 30),
                    )
                    self._send_json(200, res)
                    return
                if self.path == "/api/rendezvous/claim":
                    tok = str(data.get("operator_token") or self.headers.get("X-Operator-Token") or "")
                    res = state.claim_operator(
                        code=data.get("code", ""),
                        operator_wg_pubkey=data.get("operator_wg_pubkey", ""),
                        operator_token=tok,
                    )
                    self._send_json(200, res)
                    return
                if self.path == "/api/rendezvous/revoke":
                    res = state.revoke_session(
                        code_sha256=data.get("code_sha256", ""),
                        client_wg_pubkey=data.get("client_wg_pubkey", ""),
                    )
                    self._send_json(200, res)
                    return
                self._send_json(404, {"error": "not_found"})
            except BrokerError as exc:
                self._send_json(exc.status_code, {"code": exc.code, "error": exc.message})

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AegisBox ephemeral WireGuard rendezvous broker (127.0.0.1 only)")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--endpoint", default=os.environ.get("AEGISBOX_RENDEZVOUS_ENDPOINT", "suporte.aegisbox.pt:51820"))
    parser.add_argument("--pubkey", default=os.environ.get("AEGISBOX_RENDEZVOUS_PUBKEY", ""))
    parser.add_argument("--operator-token", default=os.environ.get("AEGISBOX_OPERATOR_TOKEN", ""))
    args = parser.parse_args(argv)

    state = RendezvousBrokerState(
        rendezvous_pubkey=args.pubkey,
        rendezvous_endpoint=args.endpoint,
        operator_token=args.operator_token,
        peer_runner=_default_peer_runner,
    )
    server = ThreadingHTTPServer((args.bind, args.port), make_http_handler(state))
    print(f"AegisBox rendezvous broker ativo em {args.bind}:{args.port} (apenas em memória).", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
