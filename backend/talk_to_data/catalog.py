"""Durable, namespace-scoped catalog with strict tenant path containment and optional multi-tenant mode."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import os
import sqlite3
import threading
import time
import uuid

from .tenancy import TenantIsolationError, safe_tenant_path, validate_tenant_id


def now():
    return datetime.now(timezone.utc).isoformat()


def public_document(row, *, viewer_user_id: str | None = None):
    data = {key: row[key] for key in ("id", "name", "size", "status", "error", "created_at", "updated_at")}
    data["scope"] = row.get("scope") or "corporate"
    data["is_owner"] = bool(viewer_user_id and row.get("owner_user_id") == viewer_user_id)
    data["version_number"] = int(row.get("version_number") or 1)
    if row.get("sector"):
        data["sector"] = row["sector"]
    if row.get("classification"):
        data["classification"] = row["classification"]
    if row.get("group_id"):
        data["group_id"] = row["group_id"]
    if row.get("group_name"):
        data["group_name"] = row["group_name"]
    if row.get("deposited_by"):
        data["deposited_by"] = row["deposited_by"]
    if row.get("deposited_at"):
        data["deposited_at"] = row["deposited_at"]
    if row.get("deposited_source_sha256"):
        data["deposited_source_sha256"] = row["deposited_source_sha256"]
    return data


_CATALOG_SCHEMA_DDL = '''
    CREATE TABLE IF NOT EXISTS documents (
        id TEXT PRIMARY KEY, namespace TEXT NOT NULL, name TEXT NOT NULL,
        extension TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('queued','processing','ready','error','deleting')),
        error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        next_attempt REAL NOT NULL DEFAULT 0, UNIQUE(namespace, sha256));
    CREATE INDEX IF NOT EXISTS queue_idx ON documents(namespace,status,next_attempt);
    CREATE TABLE IF NOT EXISTS audit (
        seq INTEGER PRIMARY KEY, namespace TEXT NOT NULL, document_id TEXT NOT NULL,
        event TEXT NOT NULL, actor_id TEXT, timestamp TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS tenant_settings (
        namespace TEXT NOT NULL,
        key TEXT NOT NULL,
        value TEXT NOT NULL,
        PRIMARY KEY (namespace, key)
    );
    CREATE TABLE IF NOT EXISTS document_scopes (
        document_id TEXT PRIMARY KEY,
        namespace TEXT NOT NULL,
        scope TEXT NOT NULL DEFAULT 'corporate' CHECK(scope IN ('corporate','personal','reference')),
        owner_user_id TEXT,
        sector TEXT,
        classification TEXT,
        group_id TEXT,
        deposited_by TEXT,
        deposited_at TEXT,
        deposited_source_sha256 TEXT,
        created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS document_scopes_ns_idx ON document_scopes(namespace, scope, owner_user_id);
    CREATE TABLE IF NOT EXISTS vault_erasure_tombstones (
        namespace TEXT NOT NULL,
        user_id TEXT NOT NULL,
        certificate_id TEXT NOT NULL,
        erased_at TEXT NOT NULL,
        executed_by TEXT NOT NULL,
        export_zip_sha256 TEXT,
        deleted_doc_ids_json TEXT NOT NULL,
        PRIMARY KEY (namespace, user_id)
    );
    CREATE TABLE IF NOT EXISTS access_groups (
        id TEXT PRIMARY KEY,
        namespace TEXT NOT NULL,
        name TEXT NOT NULL,
        slug TEXT NOT NULL,
        description TEXT,
        created_by TEXT,
        created_at TEXT NOT NULL,
        UNIQUE(namespace, slug)
    );
    CREATE TABLE IF NOT EXISTS group_memberships (
        namespace TEXT NOT NULL,
        group_id TEXT NOT NULL,
        user_id TEXT NOT NULL,
        added_by TEXT,
        created_at TEXT NOT NULL,
        PRIMARY KEY (namespace, group_id, user_id)
    );
    CREATE INDEX IF NOT EXISTS group_memberships_user_idx ON group_memberships(namespace, user_id);
    CREATE TABLE IF NOT EXISTS document_versions (
        id TEXT PRIMARY KEY,
        document_id TEXT NOT NULL,
        namespace TEXT NOT NULL,
        version_number INTEGER NOT NULL,
        size INTEGER NOT NULL,
        sha256 TEXT NOT NULL,
        extension TEXT NOT NULL,
        actor_id TEXT,
        change_note TEXT,
        created_at TEXT NOT NULL,
        UNIQUE(namespace, document_id, version_number)
    );
    CREATE INDEX IF NOT EXISTS document_versions_ns_doc_idx ON document_versions(namespace, document_id, version_number DESC);
'''

_CATALOG_REQUIRED_COLUMNS = {
    "documents": {"id", "namespace", "name", "extension", "size", "sha256", "status", "error", "created_at", "updated_at", "next_attempt"},
    "audit": {"seq", "namespace", "document_id", "event", "actor_id", "timestamp"},
    "settings": {"key", "value"},
    "tenant_settings": {"namespace", "key", "value"},
}


class CatalogSchemaError(RuntimeError):
    """The existing catalog database is absent or not compatible with this runtime."""


def _validate_catalog_schema(db):
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    missing = set(_CATALOG_REQUIRED_COLUMNS) - tables
    if missing:
        raise CatalogSchemaError("Schema do catálogo ausente ou incompleto; execute o provisionador controlado.")
    for table, expected in _CATALOG_REQUIRED_COLUMNS.items():
        columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
        if not expected.issubset(columns):
            raise CatalogSchemaError("Schema do catálogo incompatível; execute a revisão controlada do esquema.")

    document_sql = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='documents'").fetchone()[0]
    normalized = "".join(document_sql.lower().split())
    if "check(statusin('queued','processing','ready','error','deleting'))" not in normalized:
        raise CatalogSchemaError("Constraint de estado do catálogo ausente ou incompatível.")

    indexes = {row[1]: row for row in db.execute("PRAGMA index_list(documents)")}
    queue_index = indexes.get("queue_idx")
    if not queue_index or [r[2] for r in db.execute("PRAGMA index_info(queue_idx)")] != ["namespace", "status", "next_attempt"]:
        raise CatalogSchemaError("Índice de fila do catálogo ausente ou incompatível.")
    unique_pair = False
    for row in indexes.values():
        index_name = '"' + str(row[1]).replace('"', '""') + '"'
        columns = [item[2] for item in db.execute(f"PRAGMA index_info({index_name})")]
        if row[2] and columns == ["namespace", "sha256"]:
            unique_pair = True
            break
    if not unique_pair:
        raise CatalogSchemaError("Constraint de unicidade do catálogo ausente ou incompatível.")


def provision_catalog_schema(data_dir: Path, namespace: str, *, multi_tenant: bool = False):
    """Provision the SQLite catalog explicitly; never called by runtime construction."""
    data_dir = Path(data_dir)
    namespace = validate_tenant_id(namespace)
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "originals").mkdir(exist_ok=True)
    safe_tenant_path(data_dir, namespace, "originals").mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(data_dir / "catalog.sqlite3", timeout=30)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(_CATALOG_SCHEMA_DDL)
        _validate_catalog_schema(db)
        organisation_id = namespace.removeprefix("ttd-")
        if not multi_tenant:
            stored = db.execute("SELECT value FROM settings WHERE key='organisation_id'").fetchone()
            existing = {r[0] for r in db.execute("SELECT DISTINCT namespace FROM documents UNION SELECT DISTINCT namespace FROM audit")}
            if (stored and stored[0] != organisation_id) or any(value != namespace for value in existing):
                raise RuntimeError("TTD_ORG_ID não corresponde à organização deste catálogo. Restaure a configuração original; não regenere a chave.")
            db.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('organisation_id',?)", (organisation_id,))
        tenant_setting = db.execute(
            "SELECT value FROM tenant_settings WHERE namespace=? AND key='organisation_id'", (namespace,)
        ).fetchone()
        if tenant_setting and tenant_setting[0] != organisation_id:
            raise RuntimeError("Vínculo de tenant não corresponde à organização deste catálogo.")
        db.execute(
            "INSERT OR IGNORE INTO tenant_settings(namespace,key,value) VALUES(?,?,?)",
            (namespace, "organisation_id", organisation_id),
        )
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


class Catalog:
    def __init__(self, data_dir: Path, namespace: str, *, multi_tenant: bool = False, read_only: bool = False):
        self.data_dir = Path(data_dir)
        self.namespace = validate_tenant_id(namespace)
        self.multi_tenant = bool(multi_tenant)
        self.read_only = bool(read_only)
        self.legacy_originals = self.data_dir / "originals"
        self.originals = safe_tenant_path(self.data_dir, self.namespace, "originals")
        self.lock = threading.RLock()
        db_path = self.data_dir / "catalog.sqlite3"
        mode = "ro" if self.read_only else "rw"
        try:
            self.db = sqlite3.connect(db_path.resolve().as_uri() + f"?mode={mode}", uri=True, check_same_thread=False, timeout=30)
        except sqlite3.Error:
            raise CatalogSchemaError("Ficheiro do catálogo ausente ou inacessível; execute a verificação do provisionador.") from None
        self.db.row_factory = sqlite3.Row
        if self.read_only:
            self.db.execute("PRAGMA query_only=ON")
        _validate_catalog_schema(self.db)
        organisation_id = self.namespace.removeprefix("ttd-")
        if not self.multi_tenant:
            stored = self.db.execute("SELECT value FROM settings WHERE key='organisation_id'").fetchone()
            existing = {r[0] for r in self.db.execute("SELECT DISTINCT namespace FROM documents UNION SELECT DISTINCT namespace FROM audit")}
            if (stored and stored[0] != organisation_id) or any(n != self.namespace for n in existing):
                self.db.close()
                raise RuntimeError("TTD_ORG_ID não corresponde à organização deste catálogo. Restaure a configuração original; não regenere a chave.")
            if not stored:
                self.db.close()
                raise CatalogSchemaError("Catálogo sem vínculo de organização; execute o provisionador controlado.")
        tenant_setting = self.db.execute(
            "SELECT value FROM tenant_settings WHERE namespace=? AND key='organisation_id'", (self.namespace,)
        ).fetchone()
        if not tenant_setting or tenant_setting[0] != organisation_id:
            self.db.close()
            raise CatalogSchemaError("Catálogo sem vínculo de tenant provisionado ou incompatível.")
        if not self.read_only:
            self.db.execute(
                """CREATE TABLE IF NOT EXISTS document_scopes (
                    document_id TEXT PRIMARY KEY,
                    namespace TEXT NOT NULL,
                    scope TEXT NOT NULL DEFAULT 'corporate' CHECK(scope IN ('corporate','personal','reference')),
                    owner_user_id TEXT,
                    sector TEXT,
                    classification TEXT,
                    created_at TEXT NOT NULL
                )"""
            )
            ddl_row = self.db.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='document_scopes'"
            ).fetchone()
            ddl_sql = str(ddl_row[0] or "") if ddl_row else ""
            if ddl_sql and "'reference'" not in ddl_sql.lower():
                self.db.execute(
                    """CREATE TABLE IF NOT EXISTS document_scopes_v3 (
                        document_id TEXT PRIMARY KEY,
                        namespace TEXT NOT NULL,
                        scope TEXT NOT NULL DEFAULT 'corporate' CHECK(scope IN ('corporate','personal','reference')),
                        owner_user_id TEXT,
                        sector TEXT,
                        classification TEXT,
                        created_at TEXT NOT NULL
                    )"""
                )
                self.db.execute(
                    """INSERT OR REPLACE INTO document_scopes_v3(document_id, namespace, scope, owner_user_id, created_at)
                       SELECT document_id, namespace, scope, owner_user_id, created_at FROM document_scopes"""
                )
                self.db.execute("DROP TABLE document_scopes")
                self.db.execute("ALTER TABLE document_scopes_v3 RENAME TO document_scopes")
            else:
                cols = {r[1] for r in self.db.execute("PRAGMA table_info(document_scopes)").fetchall()}
                if "sector" not in cols:
                    self.db.execute("ALTER TABLE document_scopes ADD COLUMN sector TEXT")
                if "classification" not in cols:
                    self.db.execute("ALTER TABLE document_scopes ADD COLUMN classification TEXT")
                if "group_id" not in cols:
                    self.db.execute("ALTER TABLE document_scopes ADD COLUMN group_id TEXT")
                if "deposited_by" not in cols:
                    self.db.execute("ALTER TABLE document_scopes ADD COLUMN deposited_by TEXT")
                if "deposited_at" not in cols:
                    self.db.execute("ALTER TABLE document_scopes ADD COLUMN deposited_at TEXT")
                if "deposited_source_sha256" not in cols:
                    self.db.execute("ALTER TABLE document_scopes ADD COLUMN deposited_source_sha256 TEXT")
            self.db.execute(
                """CREATE TABLE IF NOT EXISTS vault_erasure_tombstones (
                    namespace TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    certificate_id TEXT NOT NULL,
                    erased_at TEXT NOT NULL,
                    executed_by TEXT NOT NULL,
                    export_zip_sha256 TEXT,
                    deleted_doc_ids_json TEXT NOT NULL,
                    PRIMARY KEY (namespace, user_id)
                )"""
            )
            self.db.execute(
                "CREATE INDEX IF NOT EXISTS document_scopes_ns_idx ON document_scopes(namespace, scope, owner_user_id)"
            )
            self.db.execute(
                """CREATE TABLE IF NOT EXISTS access_groups (
                    id TEXT PRIMARY KEY,
                    namespace TEXT NOT NULL,
                    name TEXT NOT NULL,
                    slug TEXT NOT NULL,
                    description TEXT,
                    created_by TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(namespace, slug)
                )"""
            )
            self.db.execute(
                """CREATE TABLE IF NOT EXISTS group_memberships (
                    namespace TEXT NOT NULL,
                    group_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    added_by TEXT,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (namespace, group_id, user_id)
                )"""
            )
            self.db.execute(
                "CREATE INDEX IF NOT EXISTS group_memberships_user_idx ON group_memberships(namespace, user_id)"
            )
            self.db.execute(
                """CREATE TABLE IF NOT EXISTS document_versions (
                    id TEXT PRIMARY KEY,
                    document_id TEXT NOT NULL,
                    namespace TEXT NOT NULL,
                    version_number INTEGER NOT NULL,
                    size INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    extension TEXT NOT NULL,
                    actor_id TEXT,
                    change_note TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(namespace, document_id, version_number)
                )"""
            )
            self.db.execute(
                "CREATE INDEX IF NOT EXISTS document_versions_ns_doc_idx ON document_versions(namespace, document_id, version_number DESC)"
            )
            self.db.commit()

    def _ns(self, tenant_id: str | None = None) -> str:
        if tenant_id is None:
            return self.namespace
        ns = validate_tenant_id(tenant_id)
        if not self.multi_tenant and ns != self.namespace:
            raise TenantIsolationError(
                "Violação de isolamento no catálogo: acesso ao namespace negado."
            )
        return ns

    @contextmanager
    def transaction(self):
        if self.read_only:
            raise RuntimeError("O catálogo foi aberto em modo read-only.")
        with self.lock:
            try:
                yield self.db
                self.db.commit()
            except BaseException:
                self.db.rollback()
                raise

    def _attach_scopes(self, rows: list[dict], ns: str) -> list[dict]:
        if not rows:
            return []
        group_names: dict[str, str] = {}
        try:
            g_rows = self.db.execute(
                "SELECT id, name FROM access_groups WHERE namespace=?",
                (ns,),
            ).fetchall()
            group_names = {str(g["id"]): str(g["name"]) for g in g_rows}
        except sqlite3.OperationalError:
            group_names = {}
        scope_map: dict[str, tuple] = {}
        try:
            cols = {r[1] for r in self.db.execute("PRAGMA table_info(document_scopes)").fetchall()}
            sel_cols = "document_id, scope, owner_user_id"
            for col in ("sector", "classification", "group_id", "deposited_by", "deposited_at", "deposited_source_sha256"):
                if col in cols:
                    sel_cols += f", {col}"
            scoped_rows = self.db.execute(
                f"SELECT {sel_cols} FROM document_scopes WHERE namespace=?",
                (ns,),
            ).fetchall()
            for r in scoped_rows:
                keys = r.keys()
                scope_map[str(r["document_id"])] = (
                    str(r["scope"] or "corporate"),
                    r["owner_user_id"],
                    r["sector"] if "sector" in keys else None,
                    r["classification"] if "classification" in keys else None,
                    r["group_id"] if "group_id" in keys else None,
                    r["deposited_by"] if "deposited_by" in keys else None,
                    r["deposited_at"] if "deposited_at" in keys else None,
                    r["deposited_source_sha256"] if "deposited_source_sha256" in keys else None,
                )
        except sqlite3.OperationalError:
            scope_map = {}
        ver_map: dict[str, int] = {}
        try:
            ver_rows = self.db.execute(
                "SELECT document_id, MAX(version_number) AS max_ver FROM document_versions WHERE namespace=? GROUP BY document_id",
                (ns,),
            ).fetchall()
            for vr in ver_rows:
                ver_map[str(vr["document_id"])] = int(vr["max_ver"] or 1)
        except sqlite3.OperationalError:
            ver_map = {}
        for row in rows:
            scope, owner, sector, classification, group_id, dep_by, dep_at, dep_sha = scope_map.get(
                str(row["id"]), ("corporate", None, None, None, None, None, None, None)
            )
            row["scope"] = scope
            row["owner_user_id"] = owner
            row["sector"] = sector
            row["classification"] = classification
            row["group_id"] = group_id
            row["group_name"] = group_names.get(str(group_id)) if group_id else None
            row["deposited_by"] = dep_by
            row["deposited_at"] = dep_at
            row["deposited_source_sha256"] = dep_sha
            row["version_number"] = ver_map.get(str(row["id"]), 1)
        return rows

    def get(self, identifier, *, tenant_id: str | None = None):
        ns = self._ns(tenant_id)
        with self.lock:
            row = self.db.execute("SELECT * FROM documents WHERE namespace=? AND id=?", (ns, identifier)).fetchone()
            if not row:
                return None
            return self._attach_scopes([dict(row)], ns)[0]

    def list(self, *, tenant_id: str | None = None):
        ns = self._ns(tenant_id)
        with self.lock:
            rows = [dict(r) for r in self.db.execute("SELECT * FROM documents WHERE namespace=? ORDER BY created_at DESC", (ns,)).fetchall()]
            return self._attach_scopes(rows, ns)

    # ── Access Groups & Department ACL ───────────────────────────────────────

    @staticmethod
    def _slugify_group(name: str) -> str:
        import re as _re
        import unicodedata as _ud

        raw = _ud.normalize("NFKD", name or "").encode("ascii", "ignore").decode("ascii").lower()
        slug = _re.sub(r"[^a-z0-9]+", "-", raw).strip("-")[:48]
        return slug or "grupo"

    def create_group(
        self,
        name: str,
        description: str = "",
        actor_id: str | None = None,
        *,
        tenant_id: str | None = None,
    ) -> dict:
        clean_name = str(name or "").strip()
        if not 2 <= len(clean_name) <= 80:
            raise ValueError("O nome do grupo deve ter entre 2 e 80 caracteres.")
        slug = self._slugify_group(clean_name)
        ns = self._ns(tenant_id)
        gid = "grp-" + uuid.uuid4().hex[:12]
        stamp = now()
        desc = str(description or "").strip()[:280]
        try:
            with self.transaction() as db:
                db.execute(
                    """INSERT INTO access_groups(id, namespace, name, slug, description, created_by, created_at)
                       VALUES(?,?,?,?,?,?,?)""",
                    (gid, ns, clean_name, slug, desc, actor_id, stamp),
                )
        except sqlite3.IntegrityError:
            raise ValueError(f"Já existe um grupo com o nome '{clean_name}'.") from None
        return self.get_group(gid, tenant_id=ns)  # type: ignore[return-value]

    def get_group(self, group_id: str, *, tenant_id: str | None = None) -> dict | None:
        ns = self._ns(tenant_id)
        with self.lock:
            try:
                row = self.db.execute(
                    "SELECT id, namespace, name, slug, description, created_by, created_at FROM access_groups WHERE namespace=? AND id=?",
                    (ns, str(group_id)),
                ).fetchone()
                if not row:
                    return None
                members = [
                    str(r["user_id"])
                    for r in self.db.execute(
                        "SELECT user_id FROM group_memberships WHERE namespace=? AND group_id=? ORDER BY created_at ASC",
                        (ns, str(group_id)),
                    ).fetchall()
                ]
                doc_cnt = self.db.execute(
                    "SELECT COUNT(*) AS c FROM document_scopes WHERE namespace=? AND group_id=?",
                    (ns, str(group_id)),
                ).fetchone()
                return {
                    "id": str(row["id"]),
                    "name": str(row["name"]),
                    "slug": str(row["slug"]),
                    "description": str(row["description"] or ""),
                    "created_by": row["created_by"],
                    "created_at": str(row["created_at"]),
                    "member_user_ids": members,
                    "member_count": len(members),
                    "document_count": int(doc_cnt["c"] if doc_cnt else 0),
                }
            except sqlite3.OperationalError:
                return None

    def list_groups(self, *, tenant_id: str | None = None) -> list[dict]:
        ns = self._ns(tenant_id)
        with self.lock:
            try:
                rows = self.db.execute(
                    "SELECT id, name, slug, description, created_by, created_at FROM access_groups WHERE namespace=? ORDER BY name ASC",
                    (ns,),
                ).fetchall()
                member_rows = self.db.execute(
                    "SELECT group_id, user_id FROM group_memberships WHERE namespace=? ORDER BY created_at ASC",
                    (ns,),
                ).fetchall()
                members_by_g: dict[str, list[str]] = {}
                for mr in member_rows:
                    members_by_g.setdefault(str(mr["group_id"]), []).append(str(mr["user_id"]))
                doc_counts: dict[str, int] = {}
                for dr in self.db.execute(
                    "SELECT group_id, COUNT(*) AS c FROM document_scopes WHERE namespace=? AND group_id IS NOT NULL GROUP BY group_id",
                    (ns,),
                ).fetchall():
                    doc_counts[str(dr["group_id"])] = int(dr["c"] or 0)
                out = []
                for row in rows:
                    gid = str(row["id"])
                    mems = members_by_g.get(gid, [])
                    out.append({
                        "id": gid,
                        "name": str(row["name"]),
                        "slug": str(row["slug"]),
                        "description": str(row["description"] or ""),
                        "created_by": row["created_by"],
                        "created_at": str(row["created_at"]),
                        "member_user_ids": mems,
                        "member_count": len(mems),
                        "document_count": doc_counts.get(gid, 0),
                    })
                return out
            except sqlite3.OperationalError:
                return []

    def delete_group(self, group_id: str, *, tenant_id: str | None = None) -> bool:
        ns = self._ns(tenant_id)
        gid = str(group_id)
        with self.transaction() as db:
            doc_cnt = db.execute(
                "SELECT COUNT(*) AS c FROM document_scopes WHERE namespace=? AND group_id=?",
                (ns, gid),
            ).fetchone()
            if doc_cnt and int(doc_cnt["c"] or 0) > 0:
                raise ValueError("Remova ou reatribua os documentos deste grupo antes de o eliminar.")
            db.execute("DELETE FROM group_memberships WHERE namespace=? AND group_id=?", (ns, gid))
            res = db.execute("DELETE FROM access_groups WHERE namespace=? AND id=?", (ns, gid))
            return bool(res.rowcount)

    def add_group_member(
        self,
        group_id: str,
        user_id: str,
        actor_id: str | None = None,
        *,
        tenant_id: str | None = None,
    ) -> dict:
        ns = self._ns(tenant_id)
        gid = str(group_id)
        uid = str(user_id or "").strip()
        if not uid:
            raise ValueError("Identificador de utilizador inválido.")
        grp = self.get_group(gid, tenant_id=ns)
        if not grp:
            raise KeyError("Grupo não encontrado.")
        with self.transaction() as db:
            db.execute(
                """INSERT OR IGNORE INTO group_memberships(namespace, group_id, user_id, added_by, created_at)
                   VALUES(?,?,?,?,?)""",
                (ns, gid, uid, actor_id, now()),
            )
        return self.get_group(gid, tenant_id=ns)  # type: ignore[return-value]

    def remove_group_member(
        self,
        group_id: str,
        user_id: str,
        *,
        tenant_id: str | None = None,
    ) -> bool:
        ns = self._ns(tenant_id)
        with self.transaction() as db:
            res = db.execute(
                "DELETE FROM group_memberships WHERE namespace=? AND group_id=? AND user_id=?",
                (ns, str(group_id), str(user_id)),
            )
            return bool(res.rowcount)

    def user_group_ids(self, user_id: str | None, *, tenant_id: str | None = None) -> set[str]:
        if not user_id:
            return set()
        ns = self._ns(tenant_id)
        with self.lock:
            try:
                rows = self.db.execute(
                    "SELECT group_id FROM group_memberships WHERE namespace=? AND user_id=?",
                    (ns, str(user_id)),
                ).fetchall()
                return {str(r["group_id"]) for r in rows}
            except sqlite3.OperationalError:
                return set()

    def set_document_scope(
        self,
        identifier: str,
        *,
        scope: str = "corporate",
        owner_user_id: str | None = None,
        sector: str | None = None,
        classification: str | None = None,
        group_id: str | None = None,
        deposited_by: str | None = None,
        deposited_at: str | None = None,
        deposited_source_sha256: str | None = None,
        tenant_id: str | None = None,
    ) -> None:
        if scope not in ("corporate", "personal", "reference"):
            raise ValueError("Âmbito documental inválido.")
        if scope == "personal" and not owner_user_id:
            raise ValueError("Documento pessoal exige proprietário autenticado.")
        ns = self._ns(tenant_id)
        grp_val = str(group_id).strip() if group_id and str(group_id).strip() else None
        if grp_val is not None:
            if scope != "corporate":
                raise ValueError("Grupos/departamentos só se aplicam a documentos corporativos.")
            if not self.get_group(grp_val, tenant_id=ns):
                raise ValueError("Grupo indicado não existe neste ambiente.")
        owner_val = str(owner_user_id) if scope == "personal" else None
        sec_val = str(sector).strip()[:120] if sector else None
        cls_val = str(classification).strip()[:64] if classification else None
        with self.transaction() as db:
            db.execute(
                """INSERT INTO document_scopes(document_id, namespace, scope, owner_user_id, sector, classification, group_id, deposited_by, deposited_at, deposited_source_sha256, created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(document_id) DO UPDATE SET
                     scope=excluded.scope,
                     owner_user_id=excluded.owner_user_id,
                     sector=excluded.sector,
                     classification=excluded.classification,
                     group_id=excluded.group_id,
                     deposited_by=COALESCE(excluded.deposited_by, document_scopes.deposited_by),
                     deposited_at=COALESCE(excluded.deposited_at, document_scopes.deposited_at),
                     deposited_source_sha256=COALESCE(excluded.deposited_source_sha256, document_scopes.deposited_source_sha256)""",
                (
                    identifier, ns, scope, owner_val, sec_val, cls_val, grp_val,
                    deposited_by, deposited_at, deposited_source_sha256, now(),
                ),
            )

    def list_personal_documents_for_owner(
        self,
        owner_user_id: str,
        *,
        tenant_id: str | None = None,
    ) -> list[dict]:
        """Internal helper strictly for owner operations and certified offboarding export/erasure."""
        ns = self._ns(tenant_id)
        return [
            r for r in self.list(tenant_id=ns)
            if r.get("scope") == "personal" and str(r.get("owner_user_id") or "") == str(owner_user_id)
        ]

    def count_corporate_deposited_by(self, user_id: str, *, tenant_id: str | None = None) -> int:
        ns = self._ns(tenant_id)
        with self.lock:
            try:
                row = self.db.execute(
                    "SELECT COUNT(*) AS c FROM document_scopes WHERE namespace=? AND scope='corporate' AND deposited_by=?",
                    (ns, str(user_id)),
                ).fetchone()
                return int(row["c"] if row else 0)
            except sqlite3.OperationalError:
                return 0

    def purge_document_versions_dir(self, document_id: str, *, tenant_id: str | None = None) -> None:
        import shutil

        ns = self._ns(tenant_id)
        vdir = safe_tenant_path(self.data_dir, ns, "versions", str(document_id))
        if vdir.is_dir():
            shutil.rmtree(vdir, ignore_errors=True)

    def record_erasure_tombstone(
        self,
        user_id: str,
        *,
        certificate_id: str,
        erased_at: str,
        executed_by: str,
        export_zip_sha256: str | None,
        deleted_doc_ids: list[str],
        tenant_id: str | None = None,
    ) -> None:
        import json as _json

        ns = self._ns(tenant_id)
        with self.transaction() as db:
            db.execute(
                """INSERT INTO vault_erasure_tombstones(namespace, user_id, certificate_id, erased_at, executed_by, export_zip_sha256, deleted_doc_ids_json)
                   VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(namespace, user_id) DO UPDATE SET
                     certificate_id=excluded.certificate_id,
                     erased_at=excluded.erased_at,
                     executed_by=excluded.executed_by,
                     export_zip_sha256=excluded.export_zip_sha256,
                     deleted_doc_ids_json=excluded.deleted_doc_ids_json""",
                (ns, str(user_id), str(certificate_id), str(erased_at), str(executed_by), export_zip_sha256, _json.dumps(list(deleted_doc_ids))),
            )

    def list_erasure_tombstones(self, *, tenant_id: str | None = None) -> list[dict]:
        import json as _json

        ns = self._ns(tenant_id)
        with self.lock:
            try:
                rows = self.db.execute(
                    "SELECT user_id, certificate_id, erased_at, executed_by, export_zip_sha256, deleted_doc_ids_json FROM vault_erasure_tombstones WHERE namespace=?",
                    (ns,),
                ).fetchall()
                return [
                    {
                        "user_id": str(r["user_id"]),
                        "certificate_id": str(r["certificate_id"]),
                        "erased_at": str(r["erased_at"]),
                        "executed_by": str(r["executed_by"]),
                        "export_zip_sha256": r["export_zip_sha256"],
                        "deleted_doc_ids": _json.loads(r["deleted_doc_ids_json"] or "[]"),
                    }
                    for r in rows
                ]
            except sqlite3.OperationalError:
                return []

    def apply_erasure_tombstones(self, *, tenant_id: str | None = None) -> list[str]:
        """Re-enforce erasure tombstones after backup restore so deleted vault data never resurrects."""
        ns = self._ns(tenant_id)
        purged_ids: list[str] = []
        for tomb in self.list_erasure_tombstones(tenant_id=ns):
            uid = tomb["user_id"]
            for row in self.list_personal_documents_for_owner(uid, tenant_id=ns):
                try:
                    self.path(row, tenant_id=ns).unlink(missing_ok=True)
                except OSError:
                    pass
                self.purge_document_versions_dir(row["id"], tenant_id=ns)
                self.remove(row["id"], actor="tombstone_guard", tenant_id=ns)
                purged_ids.append(str(row["id"]))
        return purged_ids

    def set_document_group(
        self,
        identifier: str,
        group_id: str | None,
        *,
        tenant_id: str | None = None,
    ) -> dict:
        ns = self._ns(tenant_id)
        row = self.get(identifier, tenant_id=ns)
        if not row:
            raise KeyError("Documento não encontrado.")
        if (row.get("scope") or "corporate") != "corporate":
            raise ValueError("Grupos/departamentos só se aplicam a documentos corporativos.")
        grp_val = str(group_id).strip() if group_id and str(group_id).strip() else None
        if grp_val is not None and not self.get_group(grp_val, tenant_id=ns):
            raise ValueError("Grupo indicado não existe neste ambiente.")
        self.set_document_scope(
            identifier,
            scope="corporate",
            owner_user_id=None,
            sector=row.get("sector"),
            classification=row.get("classification"),
            group_id=grp_val,
            tenant_id=ns,
        )
        return self.get(identifier, tenant_id=ns)  # type: ignore[return-value]

    @staticmethod
    def can_access(
        row: dict | None,
        *,
        user_id: str | None,
        user_group_ids: set[str] | None = None,
    ) -> bool:
        if not row:
            return False
        scope = row.get("scope") or "corporate"
        if scope == "reference":
            return True
        if scope == "personal":
            return bool(user_id and row.get("owner_user_id") == user_id)
        if scope == "corporate":
            req_group = row.get("group_id")
            if not req_group:
                return True
            return bool(user_group_ids and str(req_group) in user_group_ids)
        return False

    @staticmethod
    def can_modify(row: dict | None, *, user_id: str | None, is_admin: bool) -> bool:
        if not row:
            return False
        scope = row.get("scope") or "corporate"
        if scope in ("corporate", "reference"):
            return bool(is_admin)
        if scope == "personal":
            return bool(user_id and row.get("owner_user_id") == user_id)
        return False

    def list_visible(
        self,
        *,
        tenant_id: str | None = None,
        user_id: str | None = None,
        scope_filter: str = "all",
        user_group_ids: set[str] | None = None,
    ) -> list[dict]:
        resolved_groups = (
            user_group_ids
            if user_group_ids is not None
            else (self.user_group_ids(user_id, tenant_id=tenant_id) if user_id else set())
        )
        rows = self.list(tenant_id=tenant_id)
        visible: list[dict] = []
        for row in rows:
            if not self.can_access(row, user_id=user_id, user_group_ids=resolved_groups):
                continue
            row_scope = row.get("scope") or "corporate"
            if scope_filter in ("corporate", "personal", "reference") and row_scope != scope_filter:
                continue
            visible.append(row)
        return visible

    def by_hash(self, digest, *, tenant_id: str | None = None):
        ns = self._ns(tenant_id)
        with self.lock:
            row = self.db.execute("SELECT id FROM documents WHERE namespace=? AND sha256=?", (ns, digest)).fetchone()
            return row["id"] if row else None

    def insert(self, identifier, name, extension, size, digest, actor, *, tenant_id: str | None = None):
        ns = self._ns(tenant_id)
        stamp = now()
        with self.transaction() as db:
            db.execute(
                "INSERT INTO documents(id,namespace,name,extension,size,sha256,status,created_at,updated_at) VALUES(?,?,?,?,?,?,'queued',?,?)",
                (identifier, ns, name, extension, size, digest, stamp, stamp),
            )
            self.audit(db, identifier, "uploaded", actor, tenant_id=ns)
        return self.get(identifier, tenant_id=ns)

    def audit(self, db, identifier, event, actor=None, *, tenant_id: str | None = None):
        ns = self._ns(tenant_id)
        db.execute("INSERT INTO audit(namespace,document_id,event,actor_id,timestamp) VALUES(?,?,?,?,?)", (ns, identifier, event, actor, now()))

    def set_status(self, identifier, status, error=None, delay=0, expected=None, actor=None, *, tenant_id: str | None = None):
        ns = self._ns(tenant_id)
        with self.transaction() as db:
            sql = "UPDATE documents SET status=?,error=?,updated_at=?,next_attempt=? WHERE namespace=? AND id=?"
            args = [status, error, now(), time.time() + delay, ns, identifier]
            if expected:
                sql += " AND status=?"
                args.append(expected)
            result = db.execute(sql, args)
            if result.rowcount:
                self.audit(db, identifier, status, actor, tenant_id=ns)
            return bool(result.rowcount)

    def recover(self, *, tenant_id: str | None = None):
        ns = self._ns(tenant_id)
        with self.transaction() as db:
            db.execute("UPDATE documents SET status='queued',updated_at=?,next_attempt=0 WHERE namespace=? AND status='processing'", (now(), ns))
            db.execute("UPDATE documents SET next_attempt=0 WHERE namespace=? AND status='deleting'", (ns,))

    def recover_all(self):
        if not self.multi_tenant:
            return self.recover()
        with self.transaction() as db:
            db.execute("UPDATE documents SET status='queued',updated_at=?,next_attempt=0 WHERE status='processing'", (now(),))
            db.execute("UPDATE documents SET next_attempt=0 WHERE status='deleting'")

    def next_job(self, *, tenant_id: str | None = None):
        with self.lock:
            if tenant_id is not None or not self.multi_tenant:
                ns = self._ns(tenant_id)
                row = self.db.execute(
                    "SELECT * FROM documents WHERE namespace=? AND status IN ('queued','deleting') AND next_attempt<=? ORDER BY CASE WHEN status='deleting' THEN 0 ELSE 1 END,created_at LIMIT 1",
                    (ns, time.time()),
                ).fetchone()
            else:
                row = self.db.execute(
                    "SELECT * FROM documents WHERE status IN ('queued','deleting') AND next_attempt<=? ORDER BY CASE WHEN status='deleting' THEN 0 ELSE 1 END,created_at LIMIT 1",
                    (time.time(),),
                ).fetchone()
            return dict(row) if row else None

    def path(self, row, *, tenant_id: str | None = None) -> Path:
        if not isinstance(row, dict) or not row.get("id") or not row.get("namespace"):
            raise TenantIsolationError("Metadados de documento inválidos para acesso ao ficheiro.")
        expected_ns = self._ns(tenant_id)
        row_ns = validate_tenant_id(row["namespace"])
        if row_ns != expected_ns:
            raise TenantIsolationError("Violação de isolamento: documento pertence a outro tenant.")
        filename = str(row["id"]) + str(row.get("extension") or "")
        isolated = safe_tenant_path(self.data_dir, expected_ns, "originals", filename)
        if not self.read_only:
            isolated.parent.mkdir(parents=True, exist_ok=True)
        if isolated.exists() or self.multi_tenant:
            return isolated
        # Preserve safe read-only fallback ONLY for single-tenant pre-v2.1.2 deployments without symlinks.
        legacy_root = self.legacy_originals.resolve()
        legacy_raw = self.legacy_originals / filename
        if self.legacy_originals.is_symlink() or legacy_raw.is_symlink():
            raise TenantIsolationError("Acesso a ligações simbólicas legado negado.")
        legacy_candidate = legacy_raw.resolve()
        if legacy_candidate.is_symlink():
            raise TenantIsolationError("Acesso a ligações simbólicas legado negado.")
        try:
            legacy_candidate.relative_to(legacy_root)
        except ValueError as exc:
            raise TenantIsolationError("Caminho legado inválido fora da diretoria do catálogo.") from exc
        if legacy_candidate.is_file():
            return legacy_candidate
        return isolated

    def version_path(self, document_id: str, version_number: int, extension: str, *, tenant_id: str | None = None) -> Path:
        ns = self._ns(tenant_id)
        safe_ext = str(extension or ".md")
        if not safe_ext.startswith("."):
            safe_ext = "." + safe_ext
        path = safe_tenant_path(self.data_dir, ns, "versions", str(document_id), f"v{int(version_number)}{safe_ext}")
        if not self.read_only:
            path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def current_version_number(self, document_id: str, *, tenant_id: str | None = None) -> int:
        ns = self._ns(tenant_id)
        with self.lock:
            try:
                row = self.db.execute(
                    "SELECT MAX(version_number) AS max_ver FROM document_versions WHERE namespace=? AND document_id=?",
                    (ns, document_id),
                ).fetchone()
                return int(row["max_ver"]) if row and row["max_ver"] is not None else 1
            except sqlite3.OperationalError:
                return 1

    def list_versions(self, document_id: str, *, tenant_id: str | None = None) -> list[dict]:
        ns = self._ns(tenant_id)
        with self.lock:
            try:
                rows = self.db.execute(
                    """SELECT id, document_id, version_number, size, sha256, extension, actor_id, change_note, created_at
                       FROM document_versions WHERE namespace=? AND document_id=? ORDER BY version_number DESC""",
                    (ns, document_id),
                ).fetchall()
                return [dict(r) for r in rows]
            except sqlite3.OperationalError:
                return []

    def record_version(
        self,
        document_id: str,
        version_number: int,
        size: int,
        sha256: str,
        extension: str,
        actor_id: str | None,
        change_note: str | None = None,
        *,
        created_at: str | None = None,
        tenant_id: str | None = None,
    ) -> dict:
        ns = self._ns(tenant_id)
        vid = uuid.uuid4().hex
        stamp = created_at or now()
        note = str(change_note).strip()[:280] if change_note else None
        with self.transaction() as db:
            db.execute(
                """INSERT INTO document_versions(id, document_id, namespace, version_number, size, sha256, extension, actor_id, change_note, created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (vid, document_id, ns, int(version_number), int(size), str(sha256), str(extension), actor_id, note, stamp),
            )
        return {
            "id": vid,
            "document_id": document_id,
            "version_number": int(version_number),
            "size": int(size),
            "sha256": str(sha256),
            "extension": str(extension),
            "actor_id": actor_id,
            "change_note": note,
            "created_at": stamp,
        }

    def update_document_content(
        self,
        document_id: str,
        new_bytes: bytes,
        new_sha256: str,
        actor_id: str | None,
        change_note: str | None = None,
        *,
        tenant_id: str | None = None,
    ) -> dict:
        """Atomically snapshot previous version (if first edit), persist new bytes, record version N+1, and requeue."""
        if self.read_only:
            raise RuntimeError("O catálogo foi aberto em modo read-only.")
        ns = self._ns(tenant_id)
        row = self.get(document_id, tenant_id=ns)
        if not row:
            raise FileNotFoundError("Documento não encontrado.")
        other = self.by_hash(new_sha256, tenant_id=ns)
        if other and other != document_id:
            raise ValueError("Já existe outro documento com exatamente o mesmo conteúdo na biblioteca.")

        ext = str(row["extension"])
        active_path = self.path(row, tenant_id=ns)
        existing_versions = self.list_versions(document_id, tenant_id=ns)
        if not existing_versions:
            v1_path = self.version_path(document_id, 1, ext, tenant_id=ns)
            if active_path.is_file() and not v1_path.exists():
                old_bytes = active_path.read_bytes()
                tmp_v1 = v1_path.with_suffix(v1_path.suffix + ".part")
                with tmp_v1.open("wb") as fh:
                    fh.write(old_bytes)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_v1, v1_path)
            self.record_version(
                document_id,
                1,
                int(row["size"]),
                str(row["sha256"]),
                ext,
                row.get("owner_user_id") or actor_id,
                "Versão inicial",
                created_at=str(row["created_at"]),
                tenant_id=ns,
            )
            next_ver = 2
        else:
            next_ver = max(int(v["version_number"]) for v in existing_versions) + 1

        new_ver_path = self.version_path(document_id, next_ver, ext, tenant_id=ns)
        tmp_ver = new_ver_path.with_suffix(new_ver_path.suffix + ".part")
        tmp_active = active_path.with_suffix(active_path.suffix + ".part")
        try:
            with tmp_ver.open("wb") as fh:
                fh.write(new_bytes)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_ver, new_ver_path)
            active_path.parent.mkdir(parents=True, exist_ok=True)
            with tmp_active.open("wb") as fh:
                fh.write(new_bytes)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_active, active_path)
        except BaseException:
            tmp_ver.unlink(missing_ok=True)
            tmp_active.unlink(missing_ok=True)
            raise

        stamp = now()
        note = str(change_note).strip()[:280] if change_note else f"Atualização v{next_ver}"
        with self.transaction() as db:
            db.execute(
                "UPDATE documents SET size=?, sha256=?, status='queued', error=NULL, updated_at=?, next_attempt=0 WHERE namespace=? AND id=?",
                (len(new_bytes), new_sha256, stamp, ns, document_id),
            )
            db.execute(
                """INSERT INTO document_versions(id, document_id, namespace, version_number, size, sha256, extension, actor_id, change_note, created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (uuid.uuid4().hex, document_id, ns, next_ver, len(new_bytes), new_sha256, ext, actor_id, note, stamp),
            )
            self.audit(db, document_id, f"updated_v{next_ver}", actor_id, tenant_id=ns)
        return self.get(document_id, tenant_id=ns)

    def remove(self, identifier, actor=None, *, tenant_id: str | None = None):
        ns = self._ns(tenant_id)
        with self.transaction() as db:
            db.execute("DELETE FROM documents WHERE namespace=? AND id=?", (ns, identifier))
            try:
                db.execute("DELETE FROM document_scopes WHERE namespace=? AND document_id=?", (ns, identifier))
            except sqlite3.OperationalError:
                pass
            try:
                db.execute("DELETE FROM document_versions WHERE namespace=? AND document_id=?", (ns, identifier))
            except sqlite3.OperationalError:
                pass
            self.audit(db, identifier, "deleted", actor, tenant_id=ns)

    def get_setting(self, key: str, default: str | None = None, *, tenant_id: str | None = None) -> str | None:
        ns = self._ns(tenant_id)
        with self.lock:
            row = self.db.execute("SELECT value FROM tenant_settings WHERE namespace=? AND key=?", (ns, key)).fetchone()
            return row["value"] if row is not None else default

    def set_setting(self, key: str, value: str, *, tenant_id: str | None = None) -> None:
        ns = self._ns(tenant_id)
        with self.transaction() as db:
            db.execute(
                "INSERT INTO tenant_settings(namespace, key, value) VALUES(?,?,?) ON CONFLICT(namespace, key) DO UPDATE SET value=excluded.value",
                (ns, key, value),
            )

    def list_audit(self, limit: int = 50, offset: int = 0, *, tenant_id: str | None = None):
        ns = self._ns(tenant_id)
        bounded = max(1, min(int(limit), 200))
        safe_offset = max(0, min(int(offset), 100_000))
        with self.lock:
            rows = self.db.execute(
                "SELECT seq, namespace, document_id, event, actor_id, timestamp FROM audit WHERE namespace=? ORDER BY seq DESC LIMIT ? OFFSET ?",
                (ns, bounded, safe_offset),
            ).fetchall()
            return [dict(r) for r in rows]

    def count_audit(self, *, tenant_id: str | None = None) -> int:
        ns = self._ns(tenant_id)
        with self.lock:
            row = self.db.execute(
                "SELECT COUNT(*) AS total FROM audit WHERE namespace=?",
                (ns,),
            ).fetchone()
            return int(row["total"]) if row is not None else 0

    def storage_stats(self, *, tenant_id: str | None = None):
        ns = self._ns(tenant_id)
        originals_dir = safe_tenant_path(self.data_dir, ns, "originals")
        with self.lock:
            self.db.execute("SELECT 1").fetchone()
            sqlite_path = self.data_dir / "catalog.sqlite3"
            sqlite_bytes = sqlite_path.stat().st_size if sqlite_path.is_file() else 0
            originals_bytes = 0
            originals_count = 0
            seen_names: set[str] = set()
            for folder in (originals_dir, self.legacy_originals):
                if folder.is_dir():
                    for entry in folder.iterdir():
                        if entry.is_file() and not entry.name.endswith(".part") and entry.name not in seen_names:
                            if folder == self.legacy_originals and self.multi_tenant:
                                continue
                            seen_names.add(entry.name)
                            originals_count += 1
                            originals_bytes += entry.stat().st_size
            return {
                "sqlite_ok": True,
                "sqlite_bytes": sqlite_bytes,
                "originals_count": originals_count,
                "originals_bytes": originals_bytes,
            }

    def close(self):
        with self.lock:
            self.db.close()
