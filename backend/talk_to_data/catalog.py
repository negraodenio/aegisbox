"""Durable, namespace-scoped catalog with strict tenant path containment and optional multi-tenant mode."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import threading
import time

from .tenancy import TenantIsolationError, safe_tenant_path, validate_tenant_id


def now():
    return datetime.now(timezone.utc).isoformat()


def public_document(row, *, viewer_user_id: str | None = None):
    data = {key: row[key] for key in ("id", "name", "size", "status", "error", "created_at", "updated_at")}
    data["scope"] = row.get("scope") or "corporate"
    data["is_owner"] = bool(viewer_user_id and row.get("owner_user_id") == viewer_user_id)
    if row.get("sector"):
        data["sector"] = row["sector"]
    if row.get("classification"):
        data["classification"] = row["classification"]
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
        created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS document_scopes_ns_idx ON document_scopes(namespace, scope, owner_user_id);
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
            self.db.execute(
                "CREATE INDEX IF NOT EXISTS document_scopes_ns_idx ON document_scopes(namespace, scope, owner_user_id)"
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
        scope_map: dict[str, tuple[str, str | None, str | None, str | None]] = {}
        try:
            cols = {r[1] for r in self.db.execute("PRAGMA table_info(document_scopes)").fetchall()}
            sel_cols = "document_id, scope, owner_user_id"
            if "sector" in cols:
                sel_cols += ", sector"
            if "classification" in cols:
                sel_cols += ", classification"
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
                )
        except sqlite3.OperationalError:
            scope_map = {}
        for row in rows:
            scope, owner, sector, classification = scope_map.get(str(row["id"]), ("corporate", None, None, None))
            row["scope"] = scope
            row["owner_user_id"] = owner
            row["sector"] = sector
            row["classification"] = classification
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

    def set_document_scope(
        self,
        identifier: str,
        *,
        scope: str = "corporate",
        owner_user_id: str | None = None,
        sector: str | None = None,
        classification: str | None = None,
        tenant_id: str | None = None,
    ) -> None:
        if scope not in ("corporate", "personal", "reference"):
            raise ValueError("Âmbito documental inválido.")
        if scope == "personal" and not owner_user_id:
            raise ValueError("Documento pessoal exige proprietário autenticado.")
        ns = self._ns(tenant_id)
        owner_val = str(owner_user_id) if scope == "personal" else None
        sec_val = str(sector).strip()[:120] if sector else None
        cls_val = str(classification).strip()[:64] if classification else None
        with self.transaction() as db:
            db.execute(
                """INSERT INTO document_scopes(document_id, namespace, scope, owner_user_id, sector, classification, created_at)
                   VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(document_id) DO UPDATE SET
                     scope=excluded.scope,
                     owner_user_id=excluded.owner_user_id,
                     sector=excluded.sector,
                     classification=excluded.classification""",
                (identifier, ns, scope, owner_val, sec_val, cls_val, now()),
            )

    @staticmethod
    def can_access(row: dict | None, *, user_id: str | None) -> bool:
        if not row:
            return False
        scope = row.get("scope") or "corporate"
        if scope in ("corporate", "reference"):
            return True
        if scope == "personal":
            return bool(user_id and row.get("owner_user_id") == user_id)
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
    ) -> list[dict]:
        rows = self.list(tenant_id=tenant_id)
        visible: list[dict] = []
        for row in rows:
            if not self.can_access(row, user_id=user_id):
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

    def remove(self, identifier, actor=None, *, tenant_id: str | None = None):
        ns = self._ns(tenant_id)
        with self.transaction() as db:
            db.execute("DELETE FROM documents WHERE namespace=? AND id=?", (ns, identifier))
            try:
                db.execute("DELETE FROM document_scopes WHERE namespace=? AND document_id=?", (ns, identifier))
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
