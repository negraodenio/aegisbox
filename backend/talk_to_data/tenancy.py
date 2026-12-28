"""Central multi-tenant context resolution, validation, path containment, and transactional DB binding."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

from fastapi import HTTPException, Request

_TENANT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{1,127}$")
_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


class TenantIsolationError(PermissionError):
    """Raised whenever tenant context is missing, invalid, forged, or crosses tenant boundaries."""


def validate_tenant_id(tenant_id: str | None) -> str:
    """Validate and normalize a tenant/organization identifier; fail closed on invalid input."""
    if not isinstance(tenant_id, str):
        raise TenantIsolationError("Contexto de tenant obrigatório ou inválido.")
    clean = tenant_id.strip()
    if (
        not clean
        or "\x00" in clean
        or ".." in clean
        or "/" in clean
        or "\\" in clean
        or not _TENANT_RE.fullmatch(clean)
    ):
        raise TenantIsolationError("Identificador de tenant inválido.")
    return clean


def safe_tenant_slug(tenant_id: str) -> str:
    """Return filesystem-safe canonical directory name for a validated tenant ID."""
    tid = validate_tenant_id(tenant_id)
    slug = re.sub(r"[^A-Za-z0-9_.-]", "_", tid)
    if not slug or slug in (".", ".."):
        raise TenantIsolationError("Identificador de tenant inválido para armazenamento.")
    return slug


def safe_tenant_path(base_dir: Path, tenant_id: str, *parts: str) -> Path:
    """Resolve a path strictly confined under `<base_dir>/tenants/<tenant_slug>/...` rejecting symlinks."""
    slug = safe_tenant_slug(tenant_id)
    base_resolved = Path(base_dir).resolve()
    tenants_dir = Path(base_dir) / "tenants"
    if tenants_dir.is_symlink():
        raise TenantIsolationError("Acesso a ligações simbólicas fora da política de isolamento do tenant.")
    tenant_dir = tenants_dir / slug
    if tenant_dir.is_symlink():
        raise TenantIsolationError("Acesso a ligações simbólicas fora da política de isolamento do tenant.")
    tenant_root = tenant_dir.resolve()
    try:
        tenant_root.relative_to(base_resolved)
    except ValueError as exc:
        raise TenantIsolationError("Tentativa de escape da raiz de armazenamento isolado.") from exc
    current = tenant_dir
    for part in parts:
        if not isinstance(part, str) or not part or "\x00" in part or ".." in part or "/" in part or "\\" in part:
            raise TenantIsolationError("Segmento de caminho inválido fora do espaço do tenant.")
        if not _SAFE_SEGMENT_RE.fullmatch(part):
            raise TenantIsolationError("Nome de ficheiro ou subpasta inválido para o tenant.")
        current = current / part
        if current.is_symlink():
            raise TenantIsolationError("Acesso a ligações simbólicas fora da política de isolamento do tenant.")
    resolved = current.resolve()
    if resolved.is_symlink():
        raise TenantIsolationError("Acesso a ligações simbólicas fora da política de isolamento do tenant.")
    try:
        resolved.relative_to(tenant_root)
    except ValueError as exc:
        raise TenantIsolationError("Tentativa de acesso fora da diretoria isolada do tenant.") from exc
    return resolved


@dataclass(frozen=True)
class TenantContext:
    tenant_id: str
    actor_id: str
    actor_role: str = "USER"
    source: str = "librechat_session"
    correlation_id: str = ""

    def __post_init__(self):
        validate_tenant_id(self.tenant_id)


@dataclass(frozen=True)
class TenantJobContext:
    tenant_id: str
    job_id: str
    created_by: str
    status: str = "queued"
    priority: int = 2
    provenance: str = "system"
    created_at: str = ""
    started_at: str | None = None
    finished_at: str | None = None

    def __post_init__(self):
        validate_tenant_id(self.tenant_id)
        if not self.job_id or not isinstance(self.job_id, str):
            raise TenantIsolationError("Identificador de job obrigatório.")

    def assert_ownership(self, resource_tenant_id: str | None, *, resource_label: str = "resource") -> None:
        clean_res = validate_tenant_id(resource_tenant_id)
        if clean_res != self.tenant_id:
            raise TenantIsolationError(
                f"Violação de isolamento multi-tenant: propriedade do recurso ({resource_label}) incompatível."
            )


class TenantResolver:
    """Authoritative server-side tenant resolution and anti-forgery verification."""

    @staticmethod
    def resolve_for_user(
        settings: Any,
        user: dict[str, Any],
        *,
        security_repo: Any | None = None,
        correlation_id: str = "",
    ) -> TenantContext:
        if not isinstance(user, dict) or not user.get("id"):
            raise HTTPException(401, "Utilizador não autenticado para resolução de tenant.")
        strict_mode = bool(getattr(settings, "strict_tenant_membership", False))
        membership = None
        if security_repo is not None and hasattr(security_repo, "get_tenant_membership"):
            membership = security_repo.get_tenant_membership(str(user["id"]))

        if membership is not None:
            if str(membership.get("status") or "").lower() != "active":
                raise HTTPException(403, "Associação organizacional do utilizador revogada ou inativa.")
            try:
                tid = validate_tenant_id(membership.get("tenant_id"))
            except TenantIsolationError as exc:
                raise HTTPException(403, str(exc)) from None
            return TenantContext(
                tenant_id=tid,
                actor_id=str(user["id"]),
                actor_role=str(membership.get("role") or user.get("role") or "USER").upper(),
                source="tenant_memberships",
                correlation_id=correlation_id,
            )

        if strict_mode:
            raise HTTPException(403, "Utilizador sem associação ativa a uma organização autorizada.")

        # Single-organization appliance binding when strict multi-org membership is not active.
        raw_tid = getattr(settings, "namespace", None) or (
            f"ttd-{getattr(settings, 'org_id', '')}" if getattr(settings, "org_id", "") else ""
        )
        try:
            tid = validate_tenant_id(raw_tid)
        except TenantIsolationError as exc:
            raise HTTPException(403, str(exc)) from None
        return TenantContext(
            tenant_id=tid,
            actor_id=str(user["id"]),
            actor_role=str(user.get("role") or "USER").upper(),
            source="librechat_auth",
            correlation_id=correlation_id,
        )

    @classmethod
    def verify_request_tenant(
        cls,
        request: Request | None,
        settings: Any,
        user: dict[str, Any],
        body: dict[str, Any] | None = None,
        *,
        security_repo: Any | None = None,
        correlation_id: str = "",
    ) -> TenantContext:
        ctx = cls.resolve_for_user(settings, user, security_repo=security_repo, correlation_id=correlation_id)
        candidates: list[tuple[str, str]] = []
        if request is not None:
            for qp_name in ("tenant_id",):
                val = request.query_params.get(qp_name)
                if val is not None and str(val).strip():
                    candidates.append((f"query:{qp_name}", str(val).strip()))
            for hdr_name in ("x-tenant-id", "x-aegisbox-tenant-id"):
                val = request.headers.get(hdr_name)
                if val is not None and str(val).strip():
                    candidates.append((f"header:{hdr_name}", str(val).strip()))
        if isinstance(body, dict):
            val = body.get("tenant_id")
            if val is not None and str(val).strip():
                candidates.append(("body:tenant_id", str(val).strip()))

        for origin_key, supplied in candidates:
            if supplied != ctx.tenant_id:
                if security_repo is not None:
                    try:
                        security_repo.append_audit(
                            source="security",
                            category="tenant_isolation",
                            action="tenant_access_denied",
                            resource=str(getattr(getattr(request, "url", None), "path", "api")),
                            actor_id=ctx.actor_id,
                            result="denied",
                            correlation_id=correlation_id or "tenant-guard",
                            metadata={"channel": origin_key, "supplied_mismatch": True},
                            tenant_id=ctx.tenant_id,
                        )
                    except Exception:
                        pass
                raise HTTPException(
                    403,
                    "Isolamento multi-tenant: identificador de tenant não corresponde ao contexto autenticado.",
                )
        return ctx


class TenantRepository:
    """Shared transactional PostgreSQL helper enforcing transaction-local `app.current_tenant_id` and pool cleanup."""

    @staticmethod
    @contextmanager
    def scoped_connection(conn, tenant_id: str | None, *, require_tenant: bool = True):
        tid = ""
        if require_tenant:
            tid = validate_tenant_id(tenant_id)
        try:
            with conn.cursor() as cur:
                if require_tenant:
                    cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (tid,))
                else:
                    cur.execute("SELECT set_config('app.current_tenant_id', '', true)")
                yield cur
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            try:
                with conn.cursor() as reset_cur:
                    reset_cur.execute("SELECT set_config('app.current_tenant_id', '', false)")
                conn.commit()
            except Exception:
                pass

    @staticmethod
    @contextmanager
    def scoped_identity_connection(conn, user_id: str):
        if not isinstance(user_id, str) or not user_id.strip() or len(user_id) > 256 or "\x00" in user_id:
            raise TenantIsolationError("Identidade inválida para consulta de membership.")
        identity = user_id.strip()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT set_config('app.current_user_id', %s, true)", (identity,))
                yield cur
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            try:
                with conn.cursor() as reset_cur:
                    reset_cur.execute("SELECT set_config('app.current_user_id', '', false)")
                conn.commit()
            except Exception:
                pass


_TENANT_PATH_RE = re.compile(r"(?:[A-Za-z]:)?(?:[^\"'\s]*[/\\])?tenants[/\\][A-Za-z0-9._-]+[/\\]")
_TTD_ORG_RE = re.compile(r"\bttd-[a-fA-F0-9]{16,128}\b")


def redact_internal_tenant_ids(value: Any) -> Any:
    """Strip internal `tenant_id` fields and storage path prefixes containing `TTD_ORG_ID` from API payloads."""
    if isinstance(value, str):
        return _TTD_ORG_RE.sub("[redacted-tenant]", _TENANT_PATH_RE.sub("[tenant-storage]/", value))
    if isinstance(value, dict):
        return {k: redact_internal_tenant_ids(v) for k, v in value.items() if k != "tenant_id"}
    if isinstance(value, list):
        return [redact_internal_tenant_ids(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_internal_tenant_ids(item) for item in value)
    return value
