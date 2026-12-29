"""LibreChat is the identity authority. Its access tokens live only in RAM."""
from collections import OrderedDict, deque
from dataclasses import dataclass
import hmac
import re
import secrets
import time
import jwt
import httpx
from fastapi import HTTPException, Request

COOKIE = "ttd_session"
USER_ID = re.compile(r"^[a-fA-F0-9]{24}$")
ACCESS_TOKEN = re.compile(r"^Bearer ([A-Za-z0-9._~+/-]+=*)$", re.IGNORECASE)


@dataclass
class Session:
    token: str
    user_id: str
    expires: float


class Auth:
    def __init__(self, settings, client):
        self.settings = settings
        self.client = client
        self.sessions = {}
        self.attempts = OrderedDict()

    def prune(self):
        stamp = time.time()
        for sid in [k for k,v in self.sessions.items() if v.expires <= stamp]:
            self.sessions.pop(sid, None)

    def rate_limit(self, ip, email):
        stamp = time.monotonic()
        # Bound attacker-controlled keys; existing active buckets are not evicted.
        for key in list(self.attempts):
            q = self.attempts[key]
            while q and q[0] <= stamp - 60:
                q.popleft()
            if not q:
                del self.attempts[key]
        keys = [("pair", ip, email.lower()), ("ip", ip)]
        if any(key not in self.attempts for key in keys) and len(self.attempts) >= 4096:
            raise HTTPException(429, "Muitas tentativas. Aguarde um minuto.")
        for key, limit in zip(keys, (5, 25)):
            q = self.attempts.setdefault(key, deque())
            if len(q) >= limit:
                raise HTTPException(429, "Muitas tentativas. Aguarde um minuto.")
        for key in keys:
            self.attempts[key].append(stamp)

    def user(self, data):
        if not isinstance(data, dict):
            raise HTTPException(502, "Resposta de autenticação inválida.")
        data = data.get("user", data)
        if not isinstance(data, dict):
            raise HTTPException(502, "Resposta de autenticação inválida.")
        if data.get("suspended") is True:
            raise HTTPException(401, "Esta conta foi suspensa. Contacte o administrador.")
        identifier = data.get("_id", data.get("id"))
        if not isinstance(identifier, str) or not USER_ID.fullmatch(identifier):
            raise HTTPException(502, "Identificador de utilizador inválido.")
        user_obj = {"id": identifier, "name": str(data.get("name") or data.get("username") or "Utilizador")[:200],
                "email": str(data.get("email") or "")[:320], "role": str(data.get("role") or "USER")[:40]}
        if "twoFactorEnabled" in data:
            user_obj["two_factor_enabled"] = bool(data["twoFactorEnabled"])
        return user_obj

    async def verify_token(self, token):
        try:
            response = await self.client.get(self.settings.librechat_url + "/api/user", headers={"Authorization": "Bearer " + token}, timeout=15)
        except httpx.HTTPError:
            raise HTTPException(502, "Não foi possível validar a sessão no LibreChat.") from None
        if response.status_code in (401, 403):
            raise HTTPException(401, "Sessão expirada. Inicie sessão novamente.")
        if response.status_code != 200:
            raise HTTPException(502, "LibreChat indisponível para validar a sessão.")
        try:
            return self.user(response.json())
        except ValueError:
            raise HTTPException(502, "Resposta de autenticação inválida.") from None

    async def login(self, email, password, ip):
        self.rate_limit(ip, email)
        try:
            response = await self.client.post(self.settings.librechat_url + "/api/auth/login", json={"email": email, "password": password}, timeout=20)
        except httpx.HTTPError:
            raise HTTPException(502, "LibreChat indisponível para iniciar sessão.") from None
        try:
            data = response.json()
        except ValueError:
            raise HTTPException(502, "Resposta de autenticação inválida.") from None
        if isinstance(data, dict) and any(data.get(k) for k in ("twoFactorRequired", "requires2FA", "requiresTwoFactor", "twoFactorPending", "tempToken")):
            raise HTTPException(401, "A autenticação de dois fatores está pendente. Esta biblioteca não suporta concluir 2FA; não foi iniciada sessão.")
        if response.status_code in (400, 401, 403):
            raise HTTPException(401, "Email ou palavra-passe inválidos, ou autenticação adicional necessária.")
        if response.status_code != 200 or not isinstance(data, dict):
            raise HTTPException(502, "Não foi possível iniciar sessão no LibreChat.")
        token = data.get("token")
        if not isinstance(token, str) or not token or len(token) > 16000:
            raise HTTPException(401, "Autenticação incompleta; verifique se a conta requer dois fatores.")
        user = await self.verify_token(token)
        expiry = time.time() + self.settings.session_seconds
        try:
            claims = jwt.decode(token, options={"verify_signature": False})
            exp = claims.get("exp")
            if isinstance(exp, (int, float)):
                expiry = min(expiry, exp)
        except jwt.PyJWTError:
            pass  # Authority verified opaque tokens; still apply local one-hour cap.
        if expiry <= time.time():
            raise HTTPException(401, "Sessão LibreChat expirada.")
        self.prune()
        if len(self.sessions) >= 2000:
            raise HTTPException(503, "Limite de sessões atingido. Tente mais tarde.")
        sid = secrets.token_urlsafe(32)
        self.sessions[sid] = Session(token, user["id"], expiry)
        cookie = jwt.encode({"sid": sid, "exp": int(expiry), "iat": int(time.time()), "aud": "ttd-library"}, self.settings.service_key, algorithm="HS256")
        return user, cookie, max(1, int(expiry - time.time()))

    def sid(self, request):
        try:
            return jwt.decode(request.cookies.get(COOKIE, ""), self.settings.service_key, algorithms=["HS256"], audience="ttd-library", options={"require": ["exp", "sid"]})["sid"]
        except (jwt.PyJWTError, KeyError):
            raise HTTPException(401, "Inicie sessão para aceder à biblioteca.") from None

    async def authenticate(self, request: Request):
        # Native LibreChat clients supply their current access token on EVERY request.
        # Never cache this identity/role or decode an unsigned JWT as authorization:
        # /api/user remains the authority, including revocation and role changes.
        # Presence of any Authorization header takes precedence over a legacy cookie,
        # even if empty/malformed/expired, so a stale cookie cannot rescue a bad token.
        headers = request.headers.getlist("authorization")
        if headers:
            match = ACCESS_TOKEN.fullmatch(headers[0]) if len(headers) == 1 and len(headers[0]) <= 16007 else None
            if not match:
                raise HTTPException(401, "Token de acesso LibreChat inválido.")
            return await self.verify_token(match.group(1))
        if not self.settings.legacy_auth_enabled:
            raise HTTPException(401, "Inicie sessão no LibreChat para aceder à biblioteca.")
        self.prune()
        sid = self.sid(request)
        session = self.sessions.get(sid)
        if not session or session.expires <= time.time():
            raise HTTPException(401, "Sessão expirada. Inicie sessão novamente.")
        user = await self.verify_token(session.token)  # No stale authorization cache.
        if user["id"] != session.user_id:
            self.sessions.pop(sid, None)
            raise HTTPException(401, "Sessão inválida.")
        return user

    def can_manage(self, user):
        return user["role"].upper() == "ADMIN" or user["id"] in self.settings.admin_ids

    async def admin(self, request, detail: str = "Só administradores podem gerir documentos."):
        user = await self.authenticate(request)
        if not self.can_manage(user):
            raise HTTPException(403, detail)
        return user

    def gateway(self, request, require_user=True):
        authorization = request.headers.get("Authorization", "")
        if not authorization.startswith("Bearer ") or not hmac.compare_digest(authorization[7:].encode(), self.settings.service_key.encode()):
            raise HTTPException(403, "Chave de serviço inválida.")
        user_id = request.headers.get("X-TTD-User-ID", "")
        if require_user and not USER_ID.fullmatch(user_id):
            raise HTTPException(403, "É obrigatório o identificador enviado pelo servidor LibreChat.")
        return {"id": user_id, "role": "USER"} if require_user else None
