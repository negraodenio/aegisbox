"""Native PostgreSQL Knowledge Graph repository with RLS + SQLite test compatibility.

Implements `GraphStoreProtocol` so a dedicated graph backend adapter can be added in the future
without rewriting extraction, traversal, GraphRAG, or Document Intelligence services.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Protocol, runtime_checkable
import uuid

from ..aegisbox.db import KNOWLEDGE_RLS_TABLES, verify_runtime_role

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover
    psycopg = None
    dict_row = None


KNOWLEDGE_SCHEMA = "aegisbox_knowledge"
KNOWLEDGE_MIGRATION_VERSION = 3

_MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def stable_kg_id(prefix: str, *parts: str) -> str:
    raw = "|".join(str(p or "") for p in parts)
    return f"{prefix}-{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:24]}"


def normalize_entity_name(value: str) -> str:
    import re

    clean = re.sub(r"\s+", " ", (value or "").strip()).lower()
    clean = re.sub(r"[^a-z0-9à-ÿ._:/\- ]+", "", clean)
    return clean[:240]


@runtime_checkable
class GraphStoreProtocol(Protocol):
    """Abstract storage interface isolating callers from PostgreSQL vs future graph engines."""

    def upsert_entity(self, tenant_id: str, entity: dict[str, Any]) -> tuple[dict[str, Any], bool]: ...
    def get_entity(self, tenant_id: str, entity_id: str) -> dict[str, Any] | None: ...
    def list_entities(self, tenant_id: str, *, entity_type: str | None = None, domain: str | None = None, validation_status: str | None = None, query: str | None = None, limit: int = 50, offset: int = 0) -> tuple[list[dict[str, Any]], int]: ...
    def upsert_relationship(self, tenant_id: str, rel: dict[str, Any]) -> tuple[dict[str, Any], bool]: ...
    def get_entity_relationships(self, tenant_id: str, entity_id: str, *, relationship_type: str | None = None, valid_at: str | None = None, limit: int = 100) -> list[dict[str, Any]]: ...
    def add_fact(self, tenant_id: str, fact: dict[str, Any]) -> dict[str, Any]: ...
    def add_evidence(self, tenant_id: str, evidence: dict[str, Any]) -> dict[str, Any]: ...
    def search_evidence_lexical(self, tenant_id: str, query: str, *, domain: str | None = None, limit: int = 12) -> list[dict[str, Any]]: ...


_SQLITE_DDL = [
    """CREATE TABLE IF NOT EXISTS schema_migrations (
        version INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        applied_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS knowledge_entities (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        entity_type TEXT NOT NULL,
        canonical_name TEXT NOT NULL,
        normalized_name TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        domain TEXT NOT NULL DEFAULT 'general',
        attributes TEXT NOT NULL DEFAULT '{}',
        confidence REAL NOT NULL DEFAULT 0.7,
        extraction_status TEXT NOT NULL DEFAULT 'EXTRACTED',
        validation_status TEXT NOT NULL DEFAULT 'EXTRACTED',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (tenant_id, entity_type, normalized_name)
    )""",
    """CREATE TABLE IF NOT EXISTS knowledge_relationships (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        source_entity_id TEXT NOT NULL,
        target_entity_id TEXT NOT NULL,
        relationship_type TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        properties TEXT NOT NULL DEFAULT '{}',
        confidence REAL NOT NULL DEFAULT 0.7,
        extraction_status TEXT NOT NULL DEFAULT 'EXTRACTED',
        validation_status TEXT NOT NULL DEFAULT 'EXTRACTED',
        source_document_id TEXT,
        source_chunk_id TEXT,
        valid_from TEXT,
        valid_until TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (tenant_id, source_entity_id, target_entity_id, relationship_type, source_document_id)
    )""",
    """CREATE TABLE IF NOT EXISTS knowledge_facts (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        subject_entity_id TEXT NOT NULL,
        predicate TEXT NOT NULL,
        object_value TEXT NOT NULL DEFAULT '{}',
        source_document_id TEXT NOT NULL,
        source_chunk_id TEXT,
        confidence REAL NOT NULL DEFAULT 0.7,
        validation_status TEXT NOT NULL DEFAULT 'EXTRACTED',
        valid_from TEXT,
        valid_until TEXT,
        created_at TEXT NOT NULL,
        UNIQUE (tenant_id, subject_entity_id, predicate, source_document_id)
    )""",
    """CREATE TABLE IF NOT EXISTS knowledge_evidence (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        document_id TEXT NOT NULL,
        chunk_id TEXT NOT NULL,
        page_number INTEGER,
        section_reference TEXT NOT NULL DEFAULT '',
        quoted_text TEXT NOT NULL,
        source_url TEXT NOT NULL DEFAULT '',
        evidence_type TEXT NOT NULL DEFAULT 'document_chunk',
        content_hash TEXT NOT NULL,
        domain TEXT NOT NULL DEFAULT 'general',
        created_at TEXT NOT NULL,
        UNIQUE (tenant_id, document_id, chunk_id, content_hash)
    )""",
    """CREATE TABLE IF NOT EXISTS knowledge_versions (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        entity_id TEXT,
        relationship_id TEXT,
        previous_state TEXT,
        new_state TEXT NOT NULL,
        change_type TEXT NOT NULL,
        source_document_id TEXT,
        effective_date TEXT,
        recorded_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS knowledge_extraction_jobs (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        document_id TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'queued',
        extraction_model TEXT NOT NULL DEFAULT 'deterministic+ollama',
        chunks_processed INTEGER NOT NULL DEFAULT 0,
        entities_extracted INTEGER NOT NULL DEFAULT 0,
        relationships_extracted INTEGER NOT NULL DEFAULT 0,
        facts_extracted INTEGER NOT NULL DEFAULT 0,
        errors TEXT NOT NULL DEFAULT '[]',
        retry_count INTEGER NOT NULL DEFAULT 0,
        started_at TEXT,
        completed_at TEXT,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS document_intelligence_jobs (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        document_id TEXT NOT NULL,
        document_name TEXT NOT NULL DEFAULT '',
        review_type TEXT NOT NULL DEFAULT 'general',
        status TEXT NOT NULL DEFAULT 'completed',
        summary TEXT NOT NULL DEFAULT '{}',
        proposed_revision TEXT NOT NULL DEFAULT '',
        disclaimer TEXT NOT NULL DEFAULT '',
        requested_by TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        completed_at TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS document_intelligence_findings (
        id TEXT PRIMARY KEY,
        job_id TEXT NOT NULL,
        tenant_id TEXT NOT NULL,
        document_id TEXT NOT NULL,
        section_reference TEXT NOT NULL DEFAULT '',
        original_text TEXT NOT NULL DEFAULT '',
        category TEXT NOT NULL,
        explanation TEXT NOT NULL,
        severity TEXT NOT NULL,
        confidence REAL NOT NULL DEFAULT 0.7,
        entity_ids TEXT NOT NULL DEFAULT '[]',
        relationship_ids TEXT NOT NULL DEFAULT '[]',
        evidence_ids TEXT NOT NULL DEFAULT '[]',
        source_references TEXT NOT NULL DEFAULT '[]',
        proposed_correction TEXT NOT NULL DEFAULT '',
        validation_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
        reviewer_id TEXT,
        review_note TEXT,
        reviewed_at TEXT,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS ingestion_documents (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        document_id TEXT NOT NULL,
        filename TEXT NOT NULL,
        extension TEXT NOT NULL,
        document_type TEXT NOT NULL DEFAULT 'generic',
        domain TEXT NOT NULL DEFAULT 'general',
        strategy TEXT NOT NULL DEFAULT 'generic',
        source_url TEXT NOT NULL DEFAULT '',
        version_number INTEGER NOT NULL DEFAULT 1,
        content_sha256 TEXT NOT NULL,
        document_date TEXT,
        metadata TEXT NOT NULL DEFAULT '{}',
        unit_count INTEGER NOT NULL DEFAULT 0,
        chunk_count INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'completed',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (tenant_id, document_id, version_number)
    )""",
    """CREATE TABLE IF NOT EXISTS semantic_units (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        document_id TEXT NOT NULL,
        version_number INTEGER NOT NULL DEFAULT 1,
        unit_index INTEGER NOT NULL,
        unit_type TEXT NOT NULL DEFAULT 'section',
        title TEXT NOT NULL DEFAULT '',
        section_path TEXT NOT NULL DEFAULT '',
        parent_unit_id TEXT,
        page_number INTEGER,
        sheet_name TEXT,
        text TEXT NOT NULL,
        token_count INTEGER NOT NULL DEFAULT 0,
        content_hash TEXT NOT NULL,
        metadata TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        UNIQUE (tenant_id, document_id, version_number, content_hash, unit_index)
    )""",
    """CREATE TABLE IF NOT EXISTS retrieval_chunks (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        document_id TEXT NOT NULL,
        version_number INTEGER NOT NULL DEFAULT 1,
        semantic_unit_id TEXT NOT NULL,
        chunk_index INTEGER NOT NULL,
        section_reference TEXT NOT NULL DEFAULT '',
        page_number INTEGER,
        sheet_name TEXT,
        text TEXT NOT NULL,
        token_count INTEGER NOT NULL DEFAULT 0,
        content_hash TEXT NOT NULL,
        embedding_cache_key TEXT NOT NULL DEFAULT '',
        model_id TEXT NOT NULL DEFAULT 'bge-m3:567m',
        model_version TEXT NOT NULL DEFAULT '1.0',
        vector_dim INTEGER NOT NULL DEFAULT 1024,
        is_active INTEGER NOT NULL DEFAULT 1,
        metadata TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        UNIQUE (tenant_id, document_id, version_number, chunk_index)
    )""",
    """CREATE TABLE IF NOT EXISTS embedding_cache (
        cache_key TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        model_id TEXT NOT NULL,
        model_version TEXT NOT NULL,
        preprocessing_version TEXT NOT NULL,
        vector_dim INTEGER NOT NULL,
        vector_json TEXT NOT NULL,
        hit_count INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        last_used_at TEXT NOT NULL,
        UNIQUE (tenant_id, content_hash, model_id, model_version, preprocessing_version)
    )""",
    """CREATE TABLE IF NOT EXISTS adaptive_ingestion_jobs (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        document_id TEXT NOT NULL,
        filename TEXT NOT NULL DEFAULT '',
        priority INTEGER NOT NULL DEFAULT 2,
        status TEXT NOT NULL DEFAULT 'queued',
        strategy TEXT NOT NULL DEFAULT 'auto',
        profile TEXT NOT NULL DEFAULT 'economy',
        batch_size INTEGER NOT NULL DEFAULT 2,
        chunks_total INTEGER NOT NULL DEFAULT 0,
        chunks_created INTEGER NOT NULL DEFAULT 0,
        chunks_reused INTEGER NOT NULL DEFAULT 0,
        embeddings_generated INTEGER NOT NULL DEFAULT 0,
        embeddings_reused INTEGER NOT NULL DEFAULT 0,
        duplicates_avoided INTEGER NOT NULL DEFAULT 0,
        ingestion_ms REAL NOT NULL DEFAULT 0.0,
        embedding_ms REAL NOT NULL DEFAULT 0.0,
        retry_count INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        created_at TEXT NOT NULL,
        started_at TEXT,
        completed_at TEXT
    )""",
]


def public_kg_row(row: dict[str, Any] | None) -> dict[str, Any] | None:
    """Return a copy of a Knowledge Graph row with raw tenant_id stripped (prevents TTD_ORG_ID disclosure)."""
    if row is None:
        return None
    clean = dict(row)
    clean.pop("tenant_id", None)
    return clean


def tenant_scope_hash(tenant_id: str) -> str:
    return "scope-" + hashlib.sha256(tenant_id.encode("utf-8")).hexdigest()[:12]


def _require_tenant(tenant_id: str) -> str:
    clean = str(tenant_id or "").strip()
    if not clean or "\x00" in clean or ".." in clean or "/" in clean or "\\" in clean:
        raise ValueError("tenant_id obrigatório ou inválido para aceder ao Grafo de Conhecimento.")
    return clean


def _parse_json_field(val: Any, default: Any) -> Any:
    if val is None:
        return default
    if isinstance(val, (dict, list)):
        return val
    if isinstance(val, str):
        try:
            return json.loads(val)
        except ValueError:
            return default
    return default


class KnowledgeRepository:
    """Thread-safe Knowledge Graph repository using PostgreSQL (RLS + CTEs) or SQLite (unit tests)."""

    def __init__(self, *, dsn: str | None = None, sqlite_path: Path | None = None, migrate_on_startup: bool = False, role_kind: str | None = None, read_only: bool = False):
        self.dsn = dsn
        self.sqlite_path = sqlite_path
        self.read_only = bool(read_only)
        self._lock = threading.RLock()
        self._sqlite_conn: sqlite3.Connection | None = None
        if self.read_only and not self.dsn:
            raise RuntimeError("O papel runtime read-only exige PostgreSQL; SQLite não pode ser migrado neste modo.")
        if self.dsn:
            if psycopg is None:
                raise RuntimeError("psycopg é necessário quando POSTGRES/AEGISBOX_DB_DSN está configurado")
            self.backend = "postgresql"
        else:
            if not sqlite_path:
                raise ValueError("sqlite_path é necessário quando o DSN PostgreSQL não está configurado")
            self.backend = "sqlite"
            sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            self._sqlite_conn = sqlite3.connect(sqlite_path, check_same_thread=False)
            self._sqlite_conn.row_factory = sqlite3.Row
            self._sqlite_conn.execute("PRAGMA journal_mode=WAL")
        if self.backend == "postgresql":
            if migrate_on_startup:
                raise RuntimeError("Migrations PostgreSQL só podem correr pelo runner administrativo controlado.")
            kind = (role_kind or os.environ.get("AEGISBOX_DB_ROLE_KIND", "app")).strip().lower()
            verify_runtime_role(
                self.dsn,
                schema=KNOWLEDGE_SCHEMA,
                tables=KNOWLEDGE_RLS_TABLES,
                minimum_version=KNOWLEDGE_MIGRATION_VERSION,
                role_kind=kind,
                read_only=self.read_only,
            )
        else:
            if os.environ.get("AEGISBOX_REQUIRE_POSTGRES", "false").strip().lower() == "true":
                raise RuntimeError("PostgreSQL runtime é obrigatório; SQLite foi recusado pela configuração.")
            self._migrate()

    def _tbl(self, name: str) -> str:
        return f"{KNOWLEDGE_SCHEMA}.{name}" if self.backend == "postgresql" else name

    def _p(self) -> str:
        return "%s" if self.backend == "postgresql" else "?"

    def _ph(self, count: int) -> str:
        tok = self._p()
        return ", ".join(tok for _ in range(count))

    @contextmanager
    def _cursor(self, tenant_id: str | None = None, *, statement_timeout_ms: int = 5000):
        if self.backend == "postgresql":
            connect_options = "-c default_transaction_read_only=on" if self.read_only else ""
            connect_kwargs = {"options": connect_options} if connect_options else {}
            with psycopg.connect(self.dsn, row_factory=dict_row, **connect_kwargs) as conn:
                try:
                    with conn.cursor() as cur:
                        if tenant_id:
                            clean = _require_tenant(tenant_id)
                            cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (clean,))
                        else:
                            cur.execute("SELECT set_config('app.current_tenant_id', '', true)")
                        cur.execute(f"SET LOCAL statement_timeout = {int(statement_timeout_ms)}")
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
        else:
            with self._lock:
                assert self._sqlite_conn is not None
                cur = self._sqlite_conn.cursor()
                try:
                    yield cur
                    self._sqlite_conn.commit()
                except Exception:
                    self._sqlite_conn.rollback()
                    raise

    def _migrate(self):
        if self.backend == "postgresql":
            raise RuntimeError("Migrations PostgreSQL só podem correr pelo runner administrativo controlado.")
        else:
            with self._cursor() as cur:
                for stmt in _SQLITE_DDL:
                    cur.execute(stmt)
                cur.execute("SELECT version FROM schema_migrations WHERE version = ?", (KNOWLEDGE_MIGRATION_VERSION,))
                if cur.fetchone() is None:
                    cur.execute(
                        "INSERT OR IGNORE INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                        (KNOWLEDGE_MIGRATION_VERSION, "aegisbox_adaptive_ingestion_v21", utcnow_iso()),
                    )

    def close(self):
        if self._sqlite_conn is not None:
            with self._lock:
                self._sqlite_conn.close()
                self._sqlite_conn = None

    def schema_version(self) -> int:
        with self._cursor() as cur:
            cur.execute(f"SELECT COALESCE(MAX(version), 0) AS v FROM {self._tbl('schema_migrations')}")
            row = cur.fetchone()
            return int(row["v"] if isinstance(row, dict) else row[0])

    def _serialize_row(self, row: dict | sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        d = dict(row)
        for k in ("attributes", "properties", "object_value", "previous_state", "new_state", "errors", "summary", "entity_ids", "relationship_ids", "evidence_ids", "source_references", "metadata", "vector_json"):
            if k in d:
                default = [] if k in ("errors", "entity_ids", "relationship_ids", "evidence_ids", "source_references", "vector_json") else {}
                d[k] = _parse_json_field(d[k], default)
        if "is_active" in d:
            d["is_active"] = bool(d["is_active"])
        for ts_col in ("created_at", "updated_at", "started_at", "completed_at", "recorded_at", "reviewed_at", "last_used_at"):
            if ts_col in d and d[ts_col] is not None and not isinstance(d[ts_col], str):
                d[ts_col] = d[ts_col].isoformat()
        d.pop("search_vector", None)
        return d

    # ── Entities & Versioning ────────────────────────────────────────────────

    def upsert_entity(self, tenant_id: str, entity: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        tid = _require_tenant(tenant_id)
        etype = str(entity["entity_type"]).strip().upper()
        canon = str(entity["canonical_name"]).strip()[:240]
        norm = normalize_entity_name(entity.get("normalized_name") or canon)
        eid = entity.get("id") or stable_kg_id("ent", tid, etype, norm)
        now = utcnow_iso()
        attrs_json = json.dumps(entity.get("attributes") or {}, ensure_ascii=False)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('knowledge_entities')} WHERE tenant_id = {p} AND entity_type = {p} AND normalized_name = {p}",
                (tid, etype, norm),
            )
            existing = self._serialize_row(cur.fetchone())
            if existing:
                merged_attrs = {**existing.get("attributes", {}), **(entity.get("attributes") or {})}
                merged_desc = entity.get("description") or existing.get("description") or ""
                if len(str(existing.get("description") or "")) > len(str(merged_desc)):
                    merged_desc = existing["description"]
                conf = max(float(existing.get("confidence", 0.5)), float(entity.get("confidence", 0.7)))
                cur.execute(
                    f"UPDATE {self._tbl('knowledge_entities')} SET description = {p}, domain = {p}, attributes = {p}, confidence = {p}, updated_at = {p} WHERE tenant_id = {p} AND id = {p}",
                    (
                        merged_desc,
                        entity.get("domain") or existing.get("domain") or "general",
                        json.dumps(merged_attrs, ensure_ascii=False),
                        conf,
                        now,
                        tid,
                        existing["id"],
                    ),
                )
                cur.execute(
                    f"SELECT * FROM {self._tbl('knowledge_entities')} WHERE tenant_id = {p} AND id = {p}",
                    (tid, existing["id"]),
                )
                updated = self._serialize_row(cur.fetchone())
                assert updated is not None
                if existing.get("attributes") != updated.get("attributes") or existing.get("description") != updated.get("description"):
                    cur.execute(
                        f"INSERT INTO {self._tbl('knowledge_versions')} (id, tenant_id, entity_id, relationship_id, previous_state, new_state, change_type, source_document_id, effective_date, recorded_at) VALUES ({self._ph(10)})",
                        ("ver-" + uuid.uuid4().hex[:16], tid, existing["id"], None, json.dumps(existing, ensure_ascii=False), json.dumps(updated, ensure_ascii=False), "ENTITY_UPDATED", entity.get("source_document_id"), entity.get("effective_date"), now),
                    )
                return updated, False

            cur.execute(
                f"""INSERT INTO {self._tbl('knowledge_entities')}
                (id, tenant_id, entity_type, canonical_name, normalized_name, description, domain, attributes, confidence, extraction_status, validation_status, created_at, updated_at)
                VALUES ({self._ph(13)})""",
                (
                    eid, tid, etype, canon, norm, str(entity.get("description") or ""),
                    str(entity.get("domain") or "general"), attrs_json, float(entity.get("confidence", 0.7)),
                    str(entity.get("extraction_status") or "EXTRACTED"),
                    str(entity.get("validation_status") or "EXTRACTED"),
                    now, now,
                ),
            )
            cur.execute(f"SELECT * FROM {self._tbl('knowledge_entities')} WHERE tenant_id = {p} AND id = {p}", (tid, eid))
            created = self._serialize_row(cur.fetchone())
            assert created is not None
            cur.execute(
                f"INSERT INTO {self._tbl('knowledge_versions')} (id, tenant_id, entity_id, relationship_id, previous_state, new_state, change_type, source_document_id, effective_date, recorded_at) VALUES ({self._ph(10)})",
                ("ver-" + uuid.uuid4().hex[:16], tid, eid, None, None, json.dumps(created, ensure_ascii=False), "ENTITY_CREATED", entity.get("source_document_id"), entity.get("effective_date"), now),
            )
            return created, True

    def get_entity(self, tenant_id: str, entity_id: str) -> dict[str, Any] | None:
        tid = _require_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(f"SELECT * FROM {self._tbl('knowledge_entities')} WHERE tenant_id = {p} AND id = {p}", (tid, entity_id))
            return self._serialize_row(cur.fetchone())

    def set_entity_validation_status(self, tenant_id: str, entity_id: str, validation_status: str) -> dict[str, Any] | None:
        tid = _require_tenant(tenant_id)
        p = self._p()
        now = utcnow_iso()
        with self._cursor(tid) as cur:
            cur.execute(f"SELECT * FROM {self._tbl('knowledge_entities')} WHERE tenant_id = {p} AND id = {p}", (tid, entity_id))
            existing = self._serialize_row(cur.fetchone())
            if not existing:
                return None
            cur.execute(
                f"UPDATE {self._tbl('knowledge_entities')} SET validation_status = {p}, updated_at = {p} WHERE tenant_id = {p} AND id = {p}",
                (validation_status, now, tid, entity_id),
            )
            cur.execute(f"SELECT * FROM {self._tbl('knowledge_entities')} WHERE tenant_id = {p} AND id = {p}", (tid, entity_id))
            updated = self._serialize_row(cur.fetchone())
            cur.execute(
                f"INSERT INTO {self._tbl('knowledge_versions')} (id, tenant_id, entity_id, relationship_id, previous_state, new_state, change_type, source_document_id, effective_date, recorded_at) VALUES ({self._ph(10)})",
                ("ver-" + uuid.uuid4().hex[:16], tid, entity_id, None, json.dumps(existing, ensure_ascii=False), json.dumps(updated, ensure_ascii=False), f"STATUS_{validation_status}", None, None, now),
            )
            return updated

    def list_entities(
        self,
        tenant_id: str,
        *,
        entity_type: str | None = None,
        domain: str | None = None,
        validation_status: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        tid = _require_tenant(tenant_id)
        bounded_limit = max(1, min(int(limit), 200))
        bounded_offset = max(0, min(int(offset), 100_000))
        p = self._p()
        clauses = [f"tenant_id = {p}"]
        params: list[Any] = [tid]
        if entity_type:
            clauses.append(f"entity_type = {p}")
            params.append(entity_type.strip().upper())
        if domain:
            clauses.append(f"domain = {p}")
            params.append(domain.strip().lower())
        if validation_status:
            clauses.append(f"validation_status = {p}")
            params.append(validation_status.strip().upper())
        if query and query.strip():
            q_norm = f"%{query.strip().lower()}%"
            if self.backend == "postgresql":
                clauses.append(f"(LOWER(canonical_name) LIKE {p} OR LOWER(normalized_name) LIKE {p} OR search_vector @@ plainto_tsquery('simple', {p}))")
                params.extend([q_norm, q_norm, query.strip()])
            else:
                clauses.append(f"(LOWER(canonical_name) LIKE {p} OR LOWER(normalized_name) LIKE {p} OR LOWER(description) LIKE {p})")
                params.extend([q_norm, q_norm, q_norm])
        where = " WHERE " + " AND ".join(clauses)
        with self._cursor(tid) as cur:
            cur.execute(f"SELECT COUNT(*) AS cnt FROM {self._tbl('knowledge_entities')}{where}", tuple(params))
            row = cur.fetchone()
            total = int(row["cnt"] if isinstance(row, dict) else row[0])
            cur.execute(
                f"SELECT * FROM {self._tbl('knowledge_entities')}{where} ORDER BY confidence DESC, updated_at DESC LIMIT {p} OFFSET {p}",
                tuple(params + [bounded_limit, bounded_offset]),
            )
            items = [self._serialize_row(r) for r in cur.fetchall() if r is not None]
        return items, total  # type: ignore[return-value]

    # ── Relationships ────────────────────────────────────────────────────────

    def upsert_relationship(self, tenant_id: str, rel: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        tid = _require_tenant(tenant_id)
        src = str(rel["source_entity_id"])
        tgt = str(rel["target_entity_id"])
        rtype = str(rel["relationship_type"]).strip().upper()
        doc_id = str(rel.get("source_document_id") or "")
        rid = rel.get("id") or stable_kg_id("rel", tid, src, tgt, rtype, doc_id)
        now = utcnow_iso()
        props = json.dumps(rel.get("properties") or {}, ensure_ascii=False)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"""SELECT * FROM {self._tbl('knowledge_relationships')}
                WHERE tenant_id = {p} AND source_entity_id = {p} AND target_entity_id = {p} AND relationship_type = {p} AND COALESCE(source_document_id, '') = {p}""",
                (tid, src, tgt, rtype, doc_id),
            )
            existing = self._serialize_row(cur.fetchone())
            if existing:
                cur.execute(
                    f"""UPDATE {self._tbl('knowledge_relationships')}
                    SET description = {p}, properties = {p}, confidence = {p}, valid_from = COALESCE({p}, valid_from), valid_until = COALESCE({p}, valid_until), updated_at = {p}
                    WHERE tenant_id = {p} AND id = {p}""",
                    (
                        rel.get("description") or existing.get("description") or "",
                        props,
                        max(float(existing.get("confidence", 0.5)), float(rel.get("confidence", 0.7))),
                        rel.get("valid_from"),
                        rel.get("valid_until"),
                        now,
                        tid,
                        existing["id"],
                    ),
                )
                cur.execute(f"SELECT * FROM {self._tbl('knowledge_relationships')} WHERE tenant_id = {p} AND id = {p}", (tid, existing["id"]))
                return self._serialize_row(cur.fetchone()), False  # type: ignore[return-value]

            cur.execute(
                f"""INSERT INTO {self._tbl('knowledge_relationships')}
                (id, tenant_id, source_entity_id, target_entity_id, relationship_type, description, properties, confidence, extraction_status, validation_status, source_document_id, source_chunk_id, valid_from, valid_until, created_at, updated_at)
                VALUES ({self._ph(16)})""",
                (
                    rid, tid, src, tgt, rtype, str(rel.get("description") or ""), props,
                    float(rel.get("confidence", 0.7)),
                    str(rel.get("extraction_status") or "EXTRACTED"),
                    str(rel.get("validation_status") or "EXTRACTED"),
                    doc_id or None, rel.get("source_chunk_id"), rel.get("valid_from"), rel.get("valid_until"),
                    now, now,
                ),
            )
            cur.execute(f"SELECT * FROM {self._tbl('knowledge_relationships')} WHERE tenant_id = {p} AND id = {p}", (tid, rid))
            created = self._serialize_row(cur.fetchone())
            assert created is not None
            cur.execute(
                f"INSERT INTO {self._tbl('knowledge_versions')} (id, tenant_id, entity_id, relationship_id, previous_state, new_state, change_type, source_document_id, effective_date, recorded_at) VALUES ({self._ph(10)})",
                ("ver-" + uuid.uuid4().hex[:16], tid, None, rid, None, json.dumps(created, ensure_ascii=False), "RELATIONSHIP_CREATED", doc_id or None, rel.get("valid_from"), now),
            )
            return created, True

    def get_entity_relationships(
        self,
        tenant_id: str,
        entity_id: str,
        *,
        relationship_type: str | None = None,
        valid_at: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        tid = _require_tenant(tenant_id)
        bounded = max(1, min(int(limit), 200))
        p = self._p()
        clauses = [f"r.tenant_id = {p}", f"(r.source_entity_id = {p} OR r.target_entity_id = {p})"]
        params: list[Any] = [tid, entity_id, entity_id]
        if relationship_type:
            clauses.append(f"r.relationship_type = {p}")
            params.append(relationship_type.strip().upper())
        if valid_at:
            clauses.append(f"(r.valid_from IS NULL OR r.valid_from <= {p}) AND (r.valid_until IS NULL OR r.valid_until >= {p})")
            params.extend([valid_at, valid_at])
        where = " WHERE " + " AND ".join(clauses)
        with self._cursor(tid) as cur:
            cur.execute(
                f"""SELECT r.*, s.canonical_name AS source_name, s.entity_type AS source_type,
                           t.canonical_name AS target_name, t.entity_type AS target_type
                    FROM {self._tbl('knowledge_relationships')} r
                    LEFT JOIN {self._tbl('knowledge_entities')} s ON s.id = r.source_entity_id AND s.tenant_id = r.tenant_id
                    LEFT JOIN {self._tbl('knowledge_entities')} t ON t.id = r.target_entity_id AND t.tenant_id = r.tenant_id
                    {where}
                    ORDER BY r.confidence DESC, r.updated_at DESC LIMIT {p}""",
                tuple(params + [bounded]),
            )
            return [self._serialize_row(r) for r in cur.fetchall() if r is not None]  # type: ignore[return-value]

    def list_relationships(self, tenant_id: str, *, relationship_type: str | None = None, document_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        tid = _require_tenant(tenant_id)
        bounded = max(1, min(int(limit), 200))
        p = self._p()
        clauses = [f"r.tenant_id = {p}"]
        params: list[Any] = [tid]
        if relationship_type:
            clauses.append(f"r.relationship_type = {p}")
            params.append(relationship_type.strip().upper())
        if document_id:
            clauses.append(f"r.source_document_id = {p}")
            params.append(document_id)
        where = " WHERE " + " AND ".join(clauses)
        with self._cursor(tid) as cur:
            cur.execute(
                f"""SELECT r.*, s.canonical_name AS source_name, s.entity_type AS source_type,
                           t.canonical_name AS target_name, t.entity_type AS target_type
                    FROM {self._tbl('knowledge_relationships')} r
                    LEFT JOIN {self._tbl('knowledge_entities')} s ON s.id = r.source_entity_id AND s.tenant_id = r.tenant_id
                    LEFT JOIN {self._tbl('knowledge_entities')} t ON t.id = r.target_entity_id AND t.tenant_id = r.tenant_id
                    {where}
                    ORDER BY r.confidence DESC, r.updated_at DESC LIMIT {p}""",
                tuple(params + [bounded]),
            )
            return [self._serialize_row(r) for r in cur.fetchall() if r is not None]  # type: ignore[return-value]

    # ── Facts & Evidence ─────────────────────────────────────────────────────

    def add_fact(self, tenant_id: str, fact: dict[str, Any]) -> dict[str, Any]:
        tid = _require_tenant(tenant_id)
        subj = str(fact["subject_entity_id"])
        pred = str(fact["predicate"]).strip().lower()[:120]
        doc_id = str(fact["source_document_id"])
        fid = fact.get("id") or stable_kg_id("fct", tid, subj, pred, doc_id, json.dumps(fact.get("object_value") or {}, sort_keys=True))
        obj_json = json.dumps(fact.get("object_value") if fact.get("object_value") is not None else {}, ensure_ascii=False)
        now = utcnow_iso()
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('knowledge_facts')} WHERE tenant_id = {p} AND subject_entity_id = {p} AND predicate = {p} AND source_document_id = {p}",
                (tid, subj, pred, doc_id),
            )
            existing = self._serialize_row(cur.fetchone())
            if existing:
                return existing
            cur.execute(
                f"""INSERT INTO {self._tbl('knowledge_facts')}
                (id, tenant_id, subject_entity_id, predicate, object_value, source_document_id, source_chunk_id, confidence, validation_status, valid_from, valid_until, created_at)
                VALUES ({self._ph(12)})""",
                (
                    fid, tid, subj, pred, obj_json, doc_id, fact.get("source_chunk_id"),
                    float(fact.get("confidence", 0.7)), str(fact.get("validation_status") or "EXTRACTED"),
                    fact.get("valid_from"), fact.get("valid_until"), now,
                ),
            )
            cur.execute(f"SELECT * FROM {self._tbl('knowledge_facts')} WHERE tenant_id = {p} AND id = {p}", (tid, fid))
            return self._serialize_row(cur.fetchone())  # type: ignore[return-value]

    def list_facts_for_entity(self, tenant_id: str, entity_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        tid = _require_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('knowledge_facts')} WHERE tenant_id = {p} AND subject_entity_id = {p} ORDER BY created_at DESC LIMIT {p}",
                (tid, entity_id, max(1, min(int(limit), 200))),
            )
            return [self._serialize_row(r) for r in cur.fetchall() if r is not None]  # type: ignore[return-value]

    def add_evidence(self, tenant_id: str, evidence: dict[str, Any]) -> dict[str, Any]:
        tid = _require_tenant(tenant_id)
        doc_id = str(evidence["document_id"])
        chunk_id = str(evidence["chunk_id"])
        chash = str(evidence["content_hash"])
        eid = evidence.get("id") or stable_kg_id("kev", tid, doc_id, chunk_id, chash)
        now = utcnow_iso()
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('knowledge_evidence')} WHERE tenant_id = {p} AND document_id = {p} AND chunk_id = {p} AND content_hash = {p}",
                (tid, doc_id, chunk_id, chash),
            )
            existing = self._serialize_row(cur.fetchone())
            if existing:
                return existing
            cur.execute(
                f"""INSERT INTO {self._tbl('knowledge_evidence')}
                (id, tenant_id, document_id, chunk_id, page_number, section_reference, quoted_text, source_url, evidence_type, content_hash, domain, created_at)
                VALUES ({self._ph(12)})""",
                (
                    eid, tid, doc_id, chunk_id, evidence.get("page_number"),
                    str(evidence.get("section_reference") or "")[:240],
                    str(evidence["quoted_text"])[:4000],
                    str(evidence.get("source_url") or "")[:500],
                    str(evidence.get("evidence_type") or "document_chunk"),
                    chash, str(evidence.get("domain") or "general"), now,
                ),
            )
            cur.execute(f"SELECT * FROM {self._tbl('knowledge_evidence')} WHERE tenant_id = {p} AND id = {p}", (tid, eid))
            return self._serialize_row(cur.fetchone())  # type: ignore[return-value]

    def list_document_evidence_hashes(self, tenant_id: str, document_id: str) -> set[str]:
        tid = _require_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT content_hash FROM {self._tbl('knowledge_evidence')} WHERE tenant_id = {p} AND document_id = {p}",
                (tid, document_id),
            )
            return {r["content_hash"] if isinstance(r, dict) else r[0] for r in cur.fetchall()}

    def get_entity_evidence(self, tenant_id: str, entity_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        tid = _require_tenant(tenant_id)
        p = self._p()
        bounded = max(1, min(int(limit), 200))
        with self._cursor(tid) as cur:
            cur.execute(
                f"""SELECT DISTINCT e.* FROM {self._tbl('knowledge_evidence')} e
                    WHERE e.tenant_id = {p} AND (
                        e.document_id IN (
                            SELECT source_document_id FROM {self._tbl('knowledge_relationships')}
                            WHERE tenant_id = {p} AND (source_entity_id = {p} OR target_entity_id = {p}) AND source_document_id IS NOT NULL
                        )
                        OR e.document_id IN (
                            SELECT source_document_id FROM {self._tbl('knowledge_facts')}
                            WHERE tenant_id = {p} AND subject_entity_id = {p}
                        )
                    )
                    ORDER BY e.created_at DESC LIMIT {p}""",
                (tid, tid, entity_id, entity_id, tid, entity_id, bounded),
            )
            return [self._serialize_row(r) for r in cur.fetchall() if r is not None]  # type: ignore[return-value]

    def list_entity_document_ids(
        self,
        tenant_id: str,
        entity_ids: list[str] | None = None,
    ) -> dict[str, set[str]]:
        """Map each entity_id to the set of source document_ids proving its visibility (relationships, facts, entity attrs)."""
        tid = _require_tenant(tenant_id)
        p = self._p()
        filter_set = {str(eid) for eid in entity_ids} if entity_ids is not None else None
        if filter_set is not None and not filter_set:
            return {}
        mapping: dict[str, set[str]] = {}

        def _add(eid: Any, did: Any) -> None:
            if not eid or not did:
                return
            seid, sdid = str(eid), str(did)
            if filter_set is not None and seid not in filter_set:
                return
            mapping.setdefault(seid, set()).add(sdid)

        with self._cursor(tid) as cur:
            # 1. Relationships provenance
            cur.execute(
                f"SELECT source_entity_id, target_entity_id, source_document_id "
                f"FROM {self._tbl('knowledge_relationships')} "
                f"WHERE tenant_id = {p} AND source_document_id IS NOT NULL",
                (tid,),
            )
            for row in cur.fetchall():
                src = row["source_entity_id"] if isinstance(row, dict) else row[0]
                tgt = row["target_entity_id"] if isinstance(row, dict) else row[1]
                did = row["source_document_id"] if isinstance(row, dict) else row[2]
                _add(src, did)
                _add(tgt, did)

            # 2. Facts provenance
            cur.execute(
                f"SELECT subject_entity_id, source_document_id "
                f"FROM {self._tbl('knowledge_facts')} "
                f"WHERE tenant_id = {p} AND source_document_id IS NOT NULL",
                (tid,),
            )
            for row in cur.fetchall():
                subj = row["subject_entity_id"] if isinstance(row, dict) else row[0]
                did = row["source_document_id"] if isinstance(row, dict) else row[1]
                _add(subj, did)

            # 3. Direct document_id attribute on entity (e.g. DOCUMENT / CONTRACT node)
            if filter_set is not None and self.backend == "postgresql":
                cur.execute(
                    f"SELECT id, attributes FROM {self._tbl('knowledge_entities')} "
                    f"WHERE tenant_id = {p} AND id = ANY({p})",
                    (tid, list(filter_set)),
                )
            else:
                cur.execute(
                    f"SELECT id, attributes FROM {self._tbl('knowledge_entities')} "
                    f"WHERE tenant_id = {p}",
                    (tid,),
                )
            for row in cur.fetchall():
                eid = row["id"] if isinstance(row, dict) else row[0]
                raw_attrs = row["attributes"] if isinstance(row, dict) else row[1]
                attrs: dict[str, Any] = {}
                if isinstance(raw_attrs, dict):
                    attrs = raw_attrs
                elif isinstance(raw_attrs, str) and raw_attrs.strip():
                    try:
                        parsed = json.loads(raw_attrs)
                        if isinstance(parsed, dict):
                            attrs = parsed
                    except ValueError:
                        attrs = {}
                did = attrs.get("document_id")
                if did:
                    _add(eid, did)
        return mapping

    def count_facts_and_evidence_for_documents(
        self,
        tenant_id: str,
        document_ids: set[str],
    ) -> tuple[int, int]:
        """Return (facts_count, evidence_count) strictly scoped to the provided document_ids."""
        tid = _require_tenant(tenant_id)
        clean_ids = sorted(str(d) for d in document_ids if d)
        if not clean_ids:
            return (0, 0)
        p = self._p()
        with self._cursor(tid) as cur:
            if self.backend == "postgresql":
                cur.execute(
                    f"SELECT COUNT(*) AS cnt FROM {self._tbl('knowledge_facts')} WHERE tenant_id = {p} AND source_document_id = ANY({p})",
                    (tid, clean_ids),
                )
                r1 = cur.fetchone()
                cur.execute(
                    f"SELECT COUNT(*) AS cnt FROM {self._tbl('knowledge_evidence')} WHERE tenant_id = {p} AND document_id = ANY({p})",
                    (tid, clean_ids),
                )
                r2 = cur.fetchone()
            else:
                placeholders = ",".join([p] * len(clean_ids))
                cur.execute(
                    f"SELECT COUNT(*) AS cnt FROM {self._tbl('knowledge_facts')} WHERE tenant_id = {p} AND source_document_id IN ({placeholders})",
                    (tid, *clean_ids),
                )
                r1 = cur.fetchone()
                cur.execute(
                    f"SELECT COUNT(*) AS cnt FROM {self._tbl('knowledge_evidence')} WHERE tenant_id = {p} AND document_id IN ({placeholders})",
                    (tid, *clean_ids),
                )
                r2 = cur.fetchone()
        facts_cnt = int(r1["cnt"] if isinstance(r1, dict) else r1[0]) if r1 else 0
        ev_cnt = int(r2["cnt"] if isinstance(r2, dict) else r2[0]) if r2 else 0
        return (facts_cnt, ev_cnt)

    def search_evidence_lexical(self, tenant_id: str, query: str, *, domain: str | None = None, limit: int = 12) -> list[dict[str, Any]]:
        tid = _require_tenant(tenant_id)
        clean_q = (query or "").strip()
        if not clean_q:
            return []
        bounded = max(1, min(int(limit), 50))
        p = self._p()
        import re as _re

        stop = {"que", "qual", "quais", "para", "com", "uma", "dos", "das", "pelos", "pelas", "sobre", "the", "and", "for", "what", "are", "this"}
        raw_toks = _re.findall(r"[a-zA-Z0-9à-ÿ._/-]{3,}", clean_q.lower())
        tokens = [t.strip("._/-") for t in raw_toks if t.strip("._/-") and t not in stop][:10]
        if not tokens:
            tokens = [clean_q.lower()]
        with self._cursor(tid) as cur:
            if self.backend == "postgresql":
                clauses = [f"tenant_id = {p}"]
                params: list[Any] = [tid]
                if domain:
                    clauses.append(f"domain = {p}")
                    params.append(domain.lower())
                ts_expr = " OR ".join(["search_vector @@ plainto_tsquery('simple', " + p + ")"] + [f"LOWER(quoted_text) LIKE {p}" for _ in tokens])
                clauses.append(f"({ts_expr})")
                params.append(clean_q)
                params.extend([f"%{tok}%" for tok in tokens])
                where = " WHERE " + " AND ".join(clauses)
                cur.execute(
                    f"""SELECT *, ts_rank(search_vector, plainto_tsquery('simple', {p})) AS lexical_score
                        FROM {self._tbl('knowledge_evidence')}{where}
                        ORDER BY lexical_score DESC, created_at DESC LIMIT {p}""",
                    tuple([clean_q] + params + [max(bounded * 4, 30)]),
                )
                rows = [self._serialize_row(r) for r in cur.fetchall() if r is not None]
                for r in rows:
                    assert r is not None
                    low = (r.get("quoted_text", "") + " " + r.get("section_reference", "")).lower()
                    tok_score = sum(1 for tok in tokens if tok in low) / max(1, len(tokens))
                    r["lexical_score"] = max(float(r.get("lexical_score") or 0.0), tok_score)
                rows.sort(key=lambda x: x["lexical_score"], reverse=True)  # type: ignore[index]
                return rows[:bounded]  # type: ignore[return-value]

            clauses = [f"tenant_id = {p}"]
            params = [tid]
            if domain:
                clauses.append(f"domain = {p}")
                params.append(domain.lower())
            like_parts = " OR ".join(f"(LOWER(quoted_text) LIKE {p} OR LOWER(section_reference) LIKE {p})" for _ in tokens)
            clauses.append(f"({like_parts})")
            for tok in tokens:
                params.extend([f"%{tok}%", f"%{tok}%"])
            cur.execute(
                f"SELECT * FROM {self._tbl('knowledge_evidence')} WHERE {' AND '.join(clauses)} ORDER BY created_at DESC LIMIT {p}",
                tuple(params + [max(bounded * 4, 30)]),
            )
            rows = [self._serialize_row(r) for r in cur.fetchall() if r is not None]
            for r in rows:
                assert r is not None
                low = (r.get("quoted_text", "") + " " + r.get("section_reference", "")).lower()
                r["lexical_score"] = sum(1 for tok in tokens if tok in low) / max(1, len(tokens))
            rows.sort(key=lambda x: x["lexical_score"], reverse=True)  # type: ignore[index]
            return rows[:bounded]  # type: ignore[return-value]

    # ── Extraction Jobs & Versions ───────────────────────────────────────────

    def create_extraction_job(self, tenant_id: str, document_id: str, *, extraction_model: str = "deterministic+ollama") -> dict[str, Any]:
        tid = _require_tenant(tenant_id)
        jid = "kjob-" + uuid.uuid4().hex[:16]
        now = utcnow_iso()
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"""INSERT INTO {self._tbl('knowledge_extraction_jobs')}
                (id, tenant_id, document_id, status, extraction_model, created_at)
                VALUES ({self._ph(6)})""",
                (jid, tid, document_id, "queued", extraction_model, now),
            )
            cur.execute(f"SELECT * FROM {self._tbl('knowledge_extraction_jobs')} WHERE tenant_id = {p} AND id = {p}", (tid, jid))
            return self._serialize_row(cur.fetchone())  # type: ignore[return-value]

    def claim_next_extraction_job(self, tenant_id: str | None = None) -> dict[str, Any] | None:
        now = utcnow_iso()
        p = self._p()
        tid = _require_tenant(tenant_id) if tenant_id is not None else None
        if self.backend == "postgresql":
            if tid is None:
                raise ValueError("PostgreSQL worker exige tenant_id explícito para reivindicar jobs.")
            with self._cursor(tid) as cur:
                cur.execute(
                    f"""UPDATE {KNOWLEDGE_SCHEMA}.knowledge_extraction_jobs
                        SET status = 'processing', started_at = COALESCE(started_at, %s)
                        WHERE tenant_id = %s AND id = (
                            SELECT id FROM {KNOWLEDGE_SCHEMA}.knowledge_extraction_jobs
                            WHERE tenant_id = %s AND status IN ('queued', 'retry')
                            ORDER BY created_at ASC LIMIT 1 FOR UPDATE SKIP LOCKED
                        ) AND tenant_id = %s RETURNING *""",
                    (now, tid, tid, tid),
                )
                return self._serialize_row(cur.fetchone())
        with self._cursor() as cur:
            if tid is None:
                cur.execute("SELECT * FROM knowledge_extraction_jobs WHERE status IN ('queued', 'retry') ORDER BY created_at ASC LIMIT 1")
            else:
                cur.execute(f"SELECT * FROM knowledge_extraction_jobs WHERE tenant_id = {p} AND status IN ('queued', 'retry') ORDER BY created_at ASC LIMIT 1", (tid,))
            row = self._serialize_row(cur.fetchone())
            if not row:
                return None
            if tid is None:
                cur.execute(f"UPDATE knowledge_extraction_jobs SET status = 'processing', started_at = COALESCE(started_at, {p}) WHERE id = {p}", (now, row["id"]))
                cur.execute(f"SELECT * FROM knowledge_extraction_jobs WHERE id = {p}", (row["id"],))
            else:
                cur.execute(f"UPDATE knowledge_extraction_jobs SET status = 'processing', started_at = COALESCE(started_at, {p}) WHERE tenant_id = {p} AND id = {p}", (now, tid, row["id"]))
                cur.execute(f"SELECT * FROM knowledge_extraction_jobs WHERE tenant_id = {p} AND id = {p}", (tid, row["id"]))
            return self._serialize_row(cur.fetchone())

    def finish_extraction_job(
        self,
        tenant_id: str,
        job_id: str,
        *,
        status: str,
        chunks_processed: int = 0,
        entities_extracted: int = 0,
        relationships_extracted: int = 0,
        facts_extracted: int = 0,
        errors: list[str] | None = None,
        retry_count: int | None = None,
    ) -> dict[str, Any] | None:
        tid = _require_tenant(tenant_id)
        now = utcnow_iso()
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"""UPDATE {self._tbl('knowledge_extraction_jobs')}
                    SET status = {p}, chunks_processed = {p}, entities_extracted = {p},
                        relationships_extracted = {p}, facts_extracted = {p},
                        errors = {p}, retry_count = COALESCE({p}, retry_count),
                        started_at = COALESCE(started_at, {p}),
                        completed_at = {p}
                    WHERE tenant_id = {p} AND id = {p}""",
                (
                    status, chunks_processed, entities_extracted, relationships_extracted, facts_extracted,
                    json.dumps(errors or [], ensure_ascii=False), retry_count, now,
                    now if status in ("completed", "failed") else None,
                    tid, job_id,
                ),
            )
            cur.execute(f"SELECT * FROM {self._tbl('knowledge_extraction_jobs')} WHERE tenant_id = {p} AND id = {p}", (tid, job_id))
            return self._serialize_row(cur.fetchone())

    def get_extraction_job(self, tenant_id: str, job_id: str) -> dict[str, Any] | None:
        tid = _require_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(f"SELECT * FROM {self._tbl('knowledge_extraction_jobs')} WHERE tenant_id = {p} AND id = {p}", (tid, job_id))
            return self._serialize_row(cur.fetchone())

    def list_extraction_jobs(self, tenant_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        tid = _require_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('knowledge_extraction_jobs')} WHERE tenant_id = {p} ORDER BY created_at DESC LIMIT {p}",
                (tid, max(1, min(int(limit), 200))),
            )
            return [self._serialize_row(r) for r in cur.fetchall() if r is not None]  # type: ignore[return-value]

    def list_versions(self, tenant_id: str, *, entity_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        tid = _require_tenant(tenant_id)
        p = self._p()
        clauses = [f"tenant_id = {p}"]
        params: list[Any] = [tid]
        if entity_id:
            clauses.append(f"entity_id = {p}")
            params.append(entity_id)
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('knowledge_versions')} WHERE {' AND '.join(clauses)} ORDER BY recorded_at DESC LIMIT {p}",
                tuple(params + [max(1, min(int(limit), 200))]),
            )
            return [self._serialize_row(r) for r in cur.fetchall() if r is not None]  # type: ignore[return-value]

    # ── Document Intelligence Persistence ────────────────────────────────────

    def save_doc_intel_analysis(
        self,
        tenant_id: str,
        *,
        document_id: str,
        document_name: str,
        review_type: str,
        summary: dict[str, Any],
        proposed_revision: str,
        disclaimer: str,
        requested_by: str,
        findings: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        tid = _require_tenant(tenant_id)
        jid = "dijob-" + uuid.uuid4().hex[:16]
        now = utcnow_iso()
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"""INSERT INTO {self._tbl('document_intelligence_jobs')}
                (id, tenant_id, document_id, document_name, review_type, status, summary, proposed_revision, disclaimer, requested_by, created_at, completed_at)
                VALUES ({self._ph(12)})""",
                (
                    jid, tid, document_id, document_name, review_type, "completed",
                    json.dumps(summary, ensure_ascii=False), proposed_revision, disclaimer, requested_by, now, now,
                ),
            )
            saved_findings: list[dict[str, Any]] = []
            for f in findings:
                fid = f.get("id") or ("difnd-" + uuid.uuid4().hex[:16])
                cur.execute(
                    f"""INSERT INTO {self._tbl('document_intelligence_findings')}
                    (id, job_id, tenant_id, document_id, section_reference, original_text, category, explanation, severity, confidence, entity_ids, relationship_ids, evidence_ids, source_references, proposed_correction, validation_status, created_at)
                    VALUES ({self._ph(17)})""",
                    (
                        fid, jid, tid, document_id,
                        str(f.get("section_reference") or ""),
                        str(f.get("original_text") or "")[:2000],
                        str(f["category"]),
                        str(f["explanation"]),
                        str(f["severity"]),
                        float(f.get("confidence", 0.75)),
                        json.dumps(f.get("entity_ids") or [], ensure_ascii=False),
                        json.dumps(f.get("relationship_ids") or [], ensure_ascii=False),
                        json.dumps(f.get("evidence_ids") or [], ensure_ascii=False),
                        json.dumps(f.get("source_references") or [], ensure_ascii=False),
                        str(f.get("proposed_correction") or ""),
                        str(f.get("validation_status") or "PENDING_REVIEW"),
                        now,
                    ),
                )
                cur.execute(f"SELECT * FROM {self._tbl('document_intelligence_findings')} WHERE tenant_id = {p} AND id = {p}", (tid, fid))
                row = self._serialize_row(cur.fetchone())
                if row:
                    saved_findings.append(row)
            cur.execute(f"SELECT * FROM {self._tbl('document_intelligence_jobs')} WHERE tenant_id = {p} AND id = {p}", (tid, jid))
            job_row = self._serialize_row(cur.fetchone())
            assert job_row is not None
            return job_row, saved_findings

    def get_doc_intel_job(self, tenant_id: str, job_id: str) -> dict[str, Any] | None:
        tid = _require_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(f"SELECT * FROM {self._tbl('document_intelligence_jobs')} WHERE tenant_id = {p} AND id = {p}", (tid, job_id))
            job = self._serialize_row(cur.fetchone())
            if not job:
                return None
            cur.execute(
                f"SELECT * FROM {self._tbl('document_intelligence_findings')} WHERE tenant_id = {p} AND job_id = {p} ORDER BY created_at ASC",
                (tid, job_id),
            )
            job["findings"] = [self._serialize_row(r) for r in cur.fetchall() if r is not None]
            return job

    def list_doc_intel_jobs(self, tenant_id: str, *, limit: int = 30) -> list[dict[str, Any]]:
        tid = _require_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('document_intelligence_jobs')} WHERE tenant_id = {p} ORDER BY created_at DESC LIMIT {p}",
                (tid, max(1, min(int(limit), 100))),
            )
            return [self._serialize_row(r) for r in cur.fetchall() if r is not None]  # type: ignore[return-value]

    def get_doc_intel_finding(self, tenant_id: str, finding_id: str) -> dict[str, Any] | None:
        tid = _require_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(f"SELECT * FROM {self._tbl('document_intelligence_findings')} WHERE tenant_id = {p} AND id = {p}", (tid, finding_id))
            return self._serialize_row(cur.fetchone())

    def list_doc_intel_findings(self, tenant_id: str, *, job_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        tid = _require_tenant(tenant_id)
        p = self._p()
        clauses = [f"tenant_id = {p}"]
        params: list[Any] = [tid]
        if job_id:
            clauses.append(f"job_id = {p}")
            params.append(job_id)
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('document_intelligence_findings')} WHERE {' AND '.join(clauses)} ORDER BY created_at DESC LIMIT {p}",
                tuple(params + [max(1, min(int(limit), 200))]),
            )
            return [self._serialize_row(r) for r in cur.fetchall() if r is not None]  # type: ignore[return-value]

    def decide_doc_intel_finding(
        self,
        tenant_id: str,
        finding_id: str,
        *,
        decision: str,
        reviewer_id: str,
        note: str = "",
    ) -> dict[str, Any] | None:
        tid = _require_tenant(tenant_id)
        p = self._p()
        now = utcnow_iso()
        with self._cursor(tid) as cur:
            cur.execute(f"SELECT * FROM {self._tbl('document_intelligence_findings')} WHERE tenant_id = {p} AND id = {p}", (tid, finding_id))
            if not cur.fetchone():
                return None
            cur.execute(
                f"""UPDATE {self._tbl('document_intelligence_findings')}
                    SET validation_status = {p}, reviewer_id = {p}, review_note = {p}, reviewed_at = {p}
                    WHERE tenant_id = {p} AND id = {p}""",
                (decision, reviewer_id, note[:1000], now, tid, finding_id),
            )
            cur.execute(f"SELECT * FROM {self._tbl('document_intelligence_findings')} WHERE tenant_id = {p} AND id = {p}", (tid, finding_id))
            return self._serialize_row(cur.fetchone())

    # ── Statistics & Health ──────────────────────────────────────────────────

    def get_statistics(self, tenant_id: str) -> dict[str, Any]:
        tid = _require_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            counts = {}
            for tbl_key, tbl_name in (
                ("entities", "knowledge_entities"),
                ("relationships", "knowledge_relationships"),
                ("facts", "knowledge_facts"),
                ("evidence", "knowledge_evidence"),
                ("versions", "knowledge_versions"),
                ("extraction_jobs", "knowledge_extraction_jobs"),
                ("doc_intel_jobs", "document_intelligence_jobs"),
                ("doc_intel_findings", "document_intelligence_findings"),
            ):
                cur.execute(f"SELECT COUNT(*) AS cnt FROM {self._tbl(tbl_name)} WHERE tenant_id = {p}", (tid,))
                row = cur.fetchone()
                counts[tbl_key] = int(row["cnt"] if isinstance(row, dict) else row[0])

            cur.execute(
                f"SELECT domain, COUNT(*) AS cnt FROM {self._tbl('knowledge_entities')} WHERE tenant_id = {p} GROUP BY domain",
                (tid,),
            )
            domain_dist = {(r["domain"] if isinstance(r, dict) else r[0]): int(r["cnt"] if isinstance(r, dict) else r[1]) for r in cur.fetchall()}

            cur.execute(
                f"SELECT entity_type, COUNT(*) AS cnt FROM {self._tbl('knowledge_entities')} WHERE tenant_id = {p} GROUP BY entity_type ORDER BY cnt DESC LIMIT 12",
                (tid,),
            )
            type_dist = {(r["entity_type"] if isinstance(r, dict) else r[0]): int(r["cnt"] if isinstance(r, dict) else r[1]) for r in cur.fetchall()}

            cur.execute(
                f"SELECT validation_status, COUNT(*) AS cnt FROM {self._tbl('knowledge_entities')} WHERE tenant_id = {p} GROUP BY validation_status",
                (tid,),
            )
            val_dist = {(r["validation_status"] if isinstance(r, dict) else r[0]): int(r["cnt"] if isinstance(r, dict) else r[1]) for r in cur.fetchall()}

            cur.execute(
                f"SELECT status, COUNT(*) AS cnt FROM {self._tbl('knowledge_extraction_jobs')} WHERE tenant_id = {p} GROUP BY status",
                (tid,),
            )
            job_dist = {(r["status"] if isinstance(r, dict) else r[0]): int(r["cnt"] if isinstance(r, dict) else r[1]) for r in cur.fetchall()}

            cur.execute(
                f"SELECT DISTINCT source_document_id FROM {self._tbl('knowledge_facts')} WHERE tenant_id = {p}",
                (tid,),
            )
            extracted_docs = [r["source_document_id"] if isinstance(r, dict) else r[0] for r in cur.fetchall()]

            cur.execute(
                f"SELECT MAX(updated_at) AS ts FROM {self._tbl('knowledge_entities')} WHERE tenant_id = {p}",
                (tid,),
            )
            ts_row = cur.fetchone()
            fresh_ts = ts_row["ts"] if isinstance(ts_row, dict) else ts_row[0]
            if fresh_ts is not None and not isinstance(fresh_ts, str):
                fresh_ts = fresh_ts.isoformat()

        return {
            "backend": self.backend,
            "schema": KNOWLEDGE_SCHEMA if self.backend == "postgresql" else "sqlite",
            "migration_version": self.schema_version(),
            "rls_enforced": self.backend == "postgresql",
            "counts": counts,
            "domain_distribution": domain_dist,
            "entity_type_distribution": type_dist,
            "validation_distribution": val_dist,
            "job_status_distribution": job_dist,
            "extracted_document_ids": extracted_docs,
            "pending_validation_count": val_dist.get("EXTRACTED", 0) + val_dist.get("INFERRED", 0),
            "extraction_failures": job_dist.get("failed", 0),
            "last_knowledge_update_at": fresh_ts,
        }

    # ── Adaptive Ingestion, Hierarchical Chunks & Embedding Cache ─────────────

    def get_latest_ingestion_document(self, tenant_id: str, document_id: str) -> dict[str, Any] | None:
        tid = _require_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('ingestion_documents')} WHERE tenant_id = {p} AND document_id = {p} ORDER BY version_number DESC LIMIT 1",
                (tid, document_id),
            )
            return self._serialize_row(cur.fetchone())

    def find_ingestion_document_by_hash(self, tenant_id: str, content_sha256: str) -> dict[str, Any] | None:
        tid = _require_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('ingestion_documents')} WHERE tenant_id = {p} AND content_sha256 = {p} ORDER BY created_at DESC LIMIT 1",
                (tid, content_sha256),
            )
            return self._serialize_row(cur.fetchone())

    def record_ingestion_document(self, tenant_id: str, doc: dict[str, Any]) -> dict[str, Any]:
        tid = _require_tenant(tenant_id)
        p = self._p()
        now = utcnow_iso()
        did = str(doc.get("id") or f"ing-{uuid.uuid4().hex[:16]}")
        ver = int(doc.get("version_number") or 1)
        meta_json = json.dumps(doc.get("metadata") or {}, ensure_ascii=False)
        with self._cursor(tid) as cur:
            cur.execute(
                f"""INSERT INTO {self._tbl('ingestion_documents')}
                    (id, tenant_id, document_id, filename, extension, document_type, domain, strategy, source_url,
                     version_number, content_sha256, document_date, metadata, unit_count, chunk_count, status, created_at, updated_at)
                    VALUES ({self._ph(18)})""",
                (
                    did,
                    tid,
                    doc["document_id"],
                    doc["filename"][:240],
                    str(doc.get("extension") or "")[:32],
                    str(doc.get("document_type") or "generic")[:64],
                    str(doc.get("domain") or "general")[:64],
                    str(doc.get("strategy") or "generic")[:64],
                    str(doc.get("source_url") or "")[:400],
                    ver,
                    str(doc["content_sha256"]),
                    doc.get("document_date"),
                    meta_json,
                    int(doc.get("unit_count") or 0),
                    int(doc.get("chunk_count") or 0),
                    str(doc.get("status") or "completed"),
                    now,
                    now,
                ),
            )
            cur.execute(
                f"SELECT * FROM {self._tbl('ingestion_documents')} WHERE tenant_id = {p} AND id = {p}",
                (tid, did),
            )
            return self._serialize_row(cur.fetchone())  # type: ignore[return-value]

    def replace_document_hierarchy(
        self,
        tenant_id: str,
        *,
        document_id: str,
        version_number: int,
        units: list[dict[str, Any]],
        chunks: list[dict[str, Any]],
    ) -> None:
        tid = _require_tenant(tenant_id)
        p = self._p()
        now = utcnow_iso()
        inactive_val: Any = False if self.backend == "postgresql" else 0
        active_val: Any = True if self.backend == "postgresql" else 1
        with self._cursor(tid) as cur:
            # Preserve old versions for audit & rollback, marking only prior chunks inactive
            cur.execute(
                f"UPDATE {self._tbl('retrieval_chunks')} SET is_active = {p} WHERE tenant_id = {p} AND document_id = {p}",
                (inactive_val, tid, document_id),
            )
            for u in units:
                cur.execute(
                    f"""INSERT INTO {self._tbl('semantic_units')}
                        (id, tenant_id, document_id, version_number, unit_index, unit_type, title, section_path,
                         parent_unit_id, page_number, sheet_name, text, token_count, content_hash, metadata, created_at)
                        VALUES ({self._ph(16)})
                        ON CONFLICT (tenant_id, document_id, version_number, content_hash, unit_index) DO NOTHING""",
                    (
                        u["id"],
                        tid,
                        document_id,
                        int(version_number),
                        int(u["unit_index"]),
                        str(u.get("unit_type") or "section")[:64],
                        str(u.get("title") or "")[:240],
                        str(u.get("section_path") or "")[:360],
                        u.get("parent_unit_id"),
                        u.get("page_number"),
                        u.get("sheet_name"),
                        str(u["text"]),
                        int(u.get("token_count") or 0),
                        str(u["content_hash"]),
                        json.dumps(u.get("metadata") or {}, ensure_ascii=False),
                        now,
                    ),
                )
            for c in chunks:
                cur.execute(
                    f"""INSERT INTO {self._tbl('retrieval_chunks')}
                        (id, tenant_id, document_id, version_number, semantic_unit_id, chunk_index, section_reference,
                         page_number, sheet_name, text, token_count, content_hash, embedding_cache_key, model_id,
                         model_version, vector_dim, is_active, metadata, created_at)
                        VALUES ({self._ph(19)})
                        ON CONFLICT (tenant_id, document_id, version_number, chunk_index) DO NOTHING""",
                    (
                        c["id"],
                        tid,
                        document_id,
                        int(version_number),
                        c["semantic_unit_id"],
                        int(c["chunk_index"]),
                        str(c.get("section_reference") or "")[:240],
                        c.get("page_number"),
                        c.get("sheet_name"),
                        str(c["text"]),
                        int(c.get("token_count") or 0),
                        str(c["content_hash"]),
                        str(c.get("embedding_cache_key") or ""),
                        str(c.get("model_id") or "bge-m3:567m"),
                        str(c.get("model_version") or "1.0"),
                        int(c.get("vector_dim") or 1024),
                        active_val,
                        json.dumps(c.get("metadata") or {}, ensure_ascii=False),
                        now,
                    ),
                )

    def deactivate_document_chunks(self, tenant_id: str, document_id: str) -> int:
        """Mark retrieval chunks inactive for a removed or unindexed document."""
        tid = _require_tenant(tenant_id)
        p = self._p()
        inactive_val: Any = False if self.backend == "postgresql" else 0
        with self._cursor(tid) as cur:
            cur.execute(
                f"UPDATE {self._tbl('retrieval_chunks')} SET is_active = {p} WHERE tenant_id = {p} AND document_id = {p}",
                (inactive_val, tid, document_id),
            )
            return int(cur.rowcount or 0)

    def purge_document_knowledge(self, tenant_id: str, document_id: str) -> dict[str, int]:
        """Hard-delete all adaptive ingestion, chunk, evidence, and graph rows for a document."""
        tid = _require_tenant(tenant_id)
        p = self._p()
        targets = (
            ("retrieval_chunks", "document_id"),
            ("semantic_units", "document_id"),
            ("ingestion_documents", "document_id"),
            ("adaptive_ingestion_jobs", "document_id"),
            ("knowledge_evidence", "document_id"),
            ("knowledge_relationships", "source_document_id"),
            ("knowledge_facts", "source_document_id"),
            ("knowledge_versions", "document_id"),
            ("knowledge_extraction_jobs", "document_id"),
            ("document_intelligence_findings", "document_id"),
            ("document_intelligence_jobs", "document_id"),
        )
        deleted: dict[str, int] = {}
        with self._cursor(tid) as cur:
            for tbl_name, col_name in targets:
                try:
                    cur.execute(
                        f"DELETE FROM {self._tbl(tbl_name)} WHERE tenant_id = {p} AND {col_name} = {p}",
                        (tid, document_id),
                    )
                    deleted[tbl_name] = int(cur.rowcount or 0)
                except Exception:
                    deleted[tbl_name] = 0
        return deleted

    def get_active_chunks_by_document(self, tenant_id: str, document_id: str) -> list[dict[str, Any]]:
        tid = _require_tenant(tenant_id)
        p = self._p()
        active_val: Any = True if self.backend == "postgresql" else 1
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('retrieval_chunks')} WHERE tenant_id = {p} AND document_id = {p} AND is_active = {p} ORDER BY chunk_index ASC",
                (tid, document_id, active_val),
            )
            return [self._serialize_row(r) for r in cur.fetchall() if r is not None]  # type: ignore[return-value]

    def get_semantic_unit(self, tenant_id: str, unit_id: str) -> dict[str, Any] | None:
        tid = _require_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('semantic_units')} WHERE tenant_id = {p} AND id = {p}",
                (tid, unit_id),
            )
            return self._serialize_row(cur.fetchone())

    def get_cached_embedding(self, tenant_id: str, cache_key: str) -> dict[str, Any] | None:
        tid = _require_tenant(tenant_id)
        p = self._p()
        now = utcnow_iso()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('embedding_cache')} WHERE tenant_id = {p} AND cache_key = {p}",
                (tid, cache_key),
            )
            row = cur.fetchone()
            if not row:
                return None
            cur.execute(
                f"UPDATE {self._tbl('embedding_cache')} SET hit_count = hit_count + 1, last_used_at = {p} WHERE tenant_id = {p} AND cache_key = {p}",
                (now, tid, cache_key),
            )
            return self._serialize_row(row)

    def put_cached_embedding(
        self,
        tenant_id: str,
        *,
        cache_key: str,
        content_hash: str,
        model_id: str,
        model_version: str,
        preprocessing_version: str,
        vector_dim: int,
        vector: list[float],
    ) -> dict[str, Any]:
        tid = _require_tenant(tenant_id)
        p = self._p()
        now = utcnow_iso()
        vec_json = json.dumps([round(float(x), 6) for x in vector])
        with self._cursor(tid) as cur:
            cur.execute(
                f"""INSERT INTO {self._tbl('embedding_cache')}
                    (cache_key, tenant_id, content_hash, model_id, model_version, preprocessing_version,
                     vector_dim, vector_json, hit_count, created_at, last_used_at)
                    VALUES ({self._ph(11)})
                    ON CONFLICT (cache_key) DO UPDATE SET
                      last_used_at = EXCLUDED.last_used_at,
                      hit_count = {self._tbl('embedding_cache')}.hit_count + 1""",
                (
                    cache_key,
                    tid,
                    content_hash,
                    model_id,
                    model_version,
                    preprocessing_version,
                    int(vector_dim),
                    vec_json,
                    1,
                    now,
                    now,
                ),
            )
            cur.execute(
                f"SELECT * FROM {self._tbl('embedding_cache')} WHERE tenant_id = {p} AND cache_key = {p}",
                (tid, cache_key),
            )
            return self._serialize_row(cur.fetchone())  # type: ignore[return-value]

    def search_retrieval_chunks_lexical(
        self,
        tenant_id: str,
        query: str,
        *,
        domain: str | None = None,
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        tid = _require_tenant(tenant_id)
        p = self._p()
        bounded = max(1, min(int(limit), 30))
        active_val: Any = True if self.backend == "postgresql" else 1
        _stop = {
            "com", "base", "nos", "nas", "das", "dos", "que", "qual", "quais", "para",
            "uma", "uns", "umas", "como", "pela", "pelo", "este", "esta", "isto", "isso",
            "sobre", "entre", "por", "sem", "sao", "foi", "era", "ser", "ter", "mais",
            "menos", "muito", "cada", "todos", "todas", "constava", "carregados",
            "aplicam", "aplicados", "afect", "afetad", "sistemas", "the", "and", "for",
            "what", "are", "this",
        }
        raw_parts = [w.strip("._:-/") for w in re.split(r"[^a-zA-Z0-9à-ÿ._:/-]+", (query or "").strip()) if w.strip("._:-/")]
        raw_tokens: list[str] = []
        for part in raw_parts:
            if "/" in part and not any(c.isdigit() for c in part):
                raw_tokens.extend(sub.strip("._:-") for sub in part.split("/") if len(sub.strip("._:-")) >= 3)
            elif len(part) >= 3:
                raw_tokens.append(part)
        seen_tok: set[str] = set()
        tokens: list[str] = []
        for t in raw_tokens:
            low_t = t.lower()
            if low_t in _stop or low_t in seen_tok:
                continue
            seen_tok.add(low_t)
            tokens.append(t)
        tokens.sort(key=lambda w: (0 if (any(c.isdigit() for c in w) or "-" in w or "/" in w or w[:1].isupper()) else 1))
        tokens = tokens[:16]
        if not tokens:
            return []

        with self._cursor(tid) as cur:
            if self.backend == "postgresql":
                doc_join = (
                    f"JOIN {self._tbl('ingestion_documents')} d ON d.tenant_id = c.tenant_id AND d.document_id = c.document_id AND d.version_number = c.version_number"
                )
                extra = f"AND d.domain = {p}" if domain else ""
                or_query = " OR ".join(tokens[:16])
                pg_params: list[Any] = [or_query, tid, active_val]
                if domain:
                    pg_params.append(domain)
                pg_params.extend([or_query, bounded])
                cur.execute(
                    f"""SELECT c.*, ts_rank_cd(c.search_vector, websearch_to_tsquery('simple', {p})) AS lexical_score,
                               u.title AS semantic_unit_title, u.unit_type AS semantic_unit_type, u.text AS semantic_unit_text
                        FROM {self._tbl('retrieval_chunks')} c
                        {doc_join}
                        LEFT JOIN {self._tbl('semantic_units')} u ON u.tenant_id = c.tenant_id AND u.id = c.semantic_unit_id
                        WHERE c.tenant_id = {p} AND c.is_active = {p} {extra}
                          AND c.search_vector @@ websearch_to_tsquery('simple', {p})
                        ORDER BY lexical_score DESC LIMIT {p}""",
                    tuple(pg_params),
                )
                rows = [self._serialize_row(r) for r in cur.fetchall() if r is not None]
                return [r for r in rows if r is not None]

            code_tokens = [t for t in tokens if (any(c.isdigit() for c in t) or "-" in t or "/" in t or "_" in t)]
            filter_tokens = code_tokens if code_tokens else tokens
            like_clauses = [f"(LOWER(c.text) LIKE {p} OR LOWER(c.section_reference) LIKE {p} OR LOWER(COALESCE(c.sheet_name,'')) LIKE {p})" for _ in filter_tokens]
            params_sq: list[Any] = [tid, active_val]
            domain_sql = ""
            if domain:
                domain_sql = "AND d.domain = ?"
                params_sq.append(domain)
            for t in filter_tokens:
                like = f"%{t.lower()}%"
                params_sq.extend([like, like, like])
            params_sq.append(max(250, bounded * 30))
            cur.execute(
                f"""SELECT c.*, u.title AS semantic_unit_title, u.unit_type AS semantic_unit_type, u.text AS semantic_unit_text
                    FROM retrieval_chunks c
                    JOIN ingestion_documents d ON d.tenant_id = c.tenant_id AND d.document_id = c.document_id AND d.version_number = c.version_number
                    LEFT JOIN semantic_units u ON u.tenant_id = c.tenant_id AND u.id = c.semantic_unit_id
                    WHERE c.tenant_id = ? AND c.is_active = ? {domain_sql}
                      AND ({' OR '.join(like_clauses)})
                    ORDER BY c.created_at DESC LIMIT ?""",
                tuple(params_sq),
            )
            scored: list[dict[str, Any]] = []
            for row in cur.fetchall():
                d_row = self._serialize_row(row)
                if not d_row:
                    continue
                hay = f"{d_row.get('section_reference','')} {d_row.get('sheet_name','')} {d_row.get('text','')}".lower()
                hits = sum((6 if (any(c.isdigit() for c in t) or "-" in t or "/" in t or "_" in t) else 1) for t in tokens if t.lower() in hay)
                max_pts = sum((6 if (any(c.isdigit() for c in t) or "-" in t or "/" in t or "_" in t) else 1) for t in tokens)
                d_row["lexical_score"] = round(hits / max(1, max_pts), 4)
                scored.append(d_row)
            scored.sort(key=lambda r: r["lexical_score"], reverse=True)
            return scored[:bounded]

    def count_active_vector_chunks(
        self,
        tenant_id: str,
        *,
        model_id: str,
        model_version: str,
        vector_dim: int,
    ) -> int:
        tid = _require_tenant(tenant_id)
        p = self._p()
        active_val: Any = True if self.backend == "postgresql" else 1
        with self._cursor(tid) as cur:
            cur.execute(
                f"""SELECT COUNT(*) AS cnt
                    FROM {self._tbl('retrieval_chunks')} c
                    JOIN {self._tbl('embedding_cache')} ec
                      ON ec.tenant_id = c.tenant_id AND ec.cache_key = c.embedding_cache_key
                    WHERE c.tenant_id = {p} AND c.is_active = {p}
                      AND c.model_id = {p} AND c.model_version = {p} AND c.vector_dim = {p}""",
                (tid, active_val, model_id, model_version, int(vector_dim)),
            )
            row = cur.fetchone()
            return int((row["cnt"] if isinstance(row, dict) else row[0]) or 0)

    def search_retrieval_chunks_vector(
        self,
        tenant_id: str,
        query_vector: list[float],
        *,
        model_id: str,
        model_version: str,
        vector_dim: int,
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        """Cosine similarity search restricted strictly to active tenant chunks matching model & dimension."""
        tid = _require_tenant(tenant_id)
        if not query_vector or len(query_vector) != int(vector_dim):
            raise ValueError("Dimensão do vetor de consulta incompatível com o modelo ativo.")
        q_norm = math.sqrt(sum(float(x) * float(x) for x in query_vector))
        if q_norm <= 0:
            return []
        p = self._p()
        active_val: Any = True if self.backend == "postgresql" else 1
        with self._cursor(tid) as cur:
            cur.execute(
                f"""SELECT c.*, ec.vector_json, u.title AS semantic_unit_title, u.unit_type AS semantic_unit_type, u.text AS semantic_unit_text
                    FROM {self._tbl('retrieval_chunks')} c
                    JOIN {self._tbl('embedding_cache')} ec
                      ON ec.tenant_id = c.tenant_id AND ec.cache_key = c.embedding_cache_key
                    LEFT JOIN {self._tbl('semantic_units')} u
                      ON u.tenant_id = c.tenant_id AND u.id = c.semantic_unit_id
                    WHERE c.tenant_id = {p} AND c.is_active = {p}
                      AND c.model_id = {p} AND c.model_version = {p} AND c.vector_dim = {p}
                    LIMIT 2500""",
                (tid, active_val, model_id, model_version, int(vector_dim)),
            )
            hits: list[dict[str, Any]] = []
            for r in cur.fetchall():
                d_row = self._serialize_row(r)
                if not d_row:
                    continue
                vec = d_row.pop("vector_json", [])
                if not isinstance(vec, list) or len(vec) != int(vector_dim):
                    continue
                v_norm = math.sqrt(sum(float(x) * float(x) for x in vec))
                if v_norm <= 0:
                    continue
                dot = sum(float(a) * float(b) for a, b in zip(query_vector, vec))
                sim = max(0.0, min(1.0, dot / (q_norm * v_norm)))
                d_row["vector_score"] = round(sim, 4)
                hits.append(d_row)
            hits.sort(key=lambda x: x["vector_score"], reverse=True)
            return hits[: max(1, min(int(limit), 30))]

    def enqueue_adaptive_job(
        self,
        tenant_id: str,
        *,
        document_id: str,
        filename: str = "",
        priority: int = 2,
        strategy: str = "auto",
        profile: str = "economy",
    ) -> dict[str, Any]:
        tid = _require_tenant(tenant_id)
        p = self._p()
        jid = f"aij-{uuid.uuid4().hex[:16]}"
        now = utcnow_iso()
        prio = max(1, min(int(priority), 4))
        with self._cursor(tid) as cur:
            cur.execute(
                f"""INSERT INTO {self._tbl('adaptive_ingestion_jobs')}
                    (id, tenant_id, document_id, filename, priority, status, strategy, profile, created_at)
                    VALUES ({self._ph(9)})""",
                (jid, tid, document_id, filename[:240], prio, "queued", strategy, profile, now),
            )
            cur.execute(
                f"SELECT * FROM {self._tbl('adaptive_ingestion_jobs')} WHERE tenant_id = {p} AND id = {p}",
                (tid, jid),
            )
            return self._serialize_row(cur.fetchone())  # type: ignore[return-value]

    def claim_next_adaptive_job(self, *, max_priority: int = 4, tenant_id: str | None = None) -> dict[str, Any] | None:
        now = utcnow_iso()
        p = self._p()
        mp = max(1, min(int(max_priority), 4))
        tid = _require_tenant(tenant_id) if tenant_id is not None else None
        if self.backend == "postgresql":
            if tid is None:
                raise ValueError("PostgreSQL worker exige tenant_id explícito para reivindicar jobs.")
            with self._cursor(tid, statement_timeout_ms=5000) as cur:
                cur.execute(
                    f"""SELECT * FROM {self._tbl('adaptive_ingestion_jobs')}
                        WHERE tenant_id = %s AND status IN ('queued', 'retry') AND priority <= %s
                        ORDER BY priority ASC, created_at ASC LIMIT 1
                        FOR UPDATE SKIP LOCKED""",
                    (tid, mp),
                )
                row = cur.fetchone()
                if not row:
                    return None
                cur.execute(
                    f"UPDATE {self._tbl('adaptive_ingestion_jobs')} SET status = 'running', started_at = %s WHERE tenant_id = %s AND id = %s",
                    (now, tid, row["id"]),
                )
                cur.execute(f"SELECT * FROM {self._tbl('adaptive_ingestion_jobs')} WHERE tenant_id = %s AND id = %s", (tid, row["id"]))
                return self._serialize_row(cur.fetchone())
        with self._cursor() as cur:
            if tid is None:
                cur.execute(f"SELECT * FROM adaptive_ingestion_jobs WHERE status IN ('queued', 'retry') AND priority <= {p} ORDER BY priority ASC, created_at ASC LIMIT 1", (mp,))
            else:
                cur.execute(f"SELECT * FROM adaptive_ingestion_jobs WHERE tenant_id = {p} AND status IN ('queued', 'retry') AND priority <= {p} ORDER BY priority ASC, created_at ASC LIMIT 1", (tid, mp))
            row = cur.fetchone()
            if not row:
                return None
            if tid is None:
                cur.execute("UPDATE adaptive_ingestion_jobs SET status = 'running', started_at = ? WHERE id = ?", (now, row["id"]))
                cur.execute("SELECT * FROM adaptive_ingestion_jobs WHERE id = ?", (row["id"],))
            else:
                cur.execute("UPDATE adaptive_ingestion_jobs SET status = 'running', started_at = ? WHERE tenant_id = ? AND id = ?", (now, tid, row["id"]))
                cur.execute("SELECT * FROM adaptive_ingestion_jobs WHERE tenant_id = ? AND id = ?", (tid, row["id"]))
            return self._serialize_row(cur.fetchone())

    def finish_adaptive_job(
        self,
        tenant_id: str,
        job_id: str,
        *,
        status: str,
        strategy: str | None = None,
        profile: str | None = None,
        batch_size: int = 1,
        chunks_total: int = 0,
        chunks_created: int = 0,
        chunks_reused: int = 0,
        embeddings_generated: int = 0,
        embeddings_reused: int = 0,
        duplicates_avoided: int = 0,
        ingestion_ms: float = 0.0,
        embedding_ms: float = 0.0,
        retry_count: int = 0,
        error: str | None = None,
    ) -> dict[str, Any] | None:
        tid = _require_tenant(tenant_id)
        p = self._p()
        now = utcnow_iso()
        with self._cursor(tid) as cur:
            cur.execute(
                f"""UPDATE {self._tbl('adaptive_ingestion_jobs')}
                    SET status = {p},
                        strategy = COALESCE({p}, strategy),
                        profile = COALESCE({p}, profile),
                        batch_size = {p},
                        chunks_total = {p},
                        chunks_created = {p},
                        chunks_reused = {p},
                        embeddings_generated = {p},
                        embeddings_reused = {p},
                        duplicates_avoided = {p},
                        ingestion_ms = {p},
                        embedding_ms = {p},
                        retry_count = {p},
                        error = {p},
                        completed_at = {p}
                    WHERE tenant_id = {p} AND id = {p}""",
                (
                    status,
                    strategy,
                    profile,
                    int(batch_size),
                    int(chunks_total),
                    int(chunks_created),
                    int(chunks_reused),
                    int(embeddings_generated),
                    int(embeddings_reused),
                    int(duplicates_avoided),
                    round(float(ingestion_ms), 2),
                    round(float(embedding_ms), 2),
                    int(retry_count),
                    error,
                    now,
                    tid,
                    job_id,
                ),
            )
            cur.execute(
                f"SELECT * FROM {self._tbl('adaptive_ingestion_jobs')} WHERE tenant_id = {p} AND id = {p}",
                (tid, job_id),
            )
            return self._serialize_row(cur.fetchone())

    def list_adaptive_jobs(self, tenant_id: str, *, limit: int = 30) -> list[dict[str, Any]]:
        tid = _require_tenant(tenant_id)
        p = self._p()
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT * FROM {self._tbl('adaptive_ingestion_jobs')} WHERE tenant_id = {p} ORDER BY created_at DESC LIMIT {p}",
                (tid, max(1, min(int(limit), 100))),
            )
            return [self._serialize_row(r) for r in cur.fetchall() if r is not None]  # type: ignore[return-value]

    def get_adaptive_ingestion_stats(self, tenant_id: str) -> dict[str, Any]:
        tid = _require_tenant(tenant_id)
        p = self._p()
        active_val: Any = True if self.backend == "postgresql" else 1
        with self._cursor(tid) as cur:
            cur.execute(
                f"SELECT COUNT(DISTINCT document_id) AS docs_cnt, COALESCE(SUM(unit_count), 0) AS units_cnt FROM {self._tbl('ingestion_documents')} WHERE tenant_id = {p}",
                (tid,),
            )
            drow = cur.fetchone()
            docs_processed = int((drow["docs_cnt"] if isinstance(drow, dict) else drow[0]) or 0)

            cur.execute(
                f"SELECT COUNT(*) AS cnt FROM {self._tbl('semantic_units')} WHERE tenant_id = {p}",
                (tid,),
            )
            urow = cur.fetchone()
            semantic_units_total = int((urow["cnt"] if isinstance(urow, dict) else urow[0]) or 0)

            cur.execute(
                f"SELECT COUNT(*) AS cnt FROM {self._tbl('retrieval_chunks')} WHERE tenant_id = {p} AND is_active = {p}",
                (tid, active_val),
            )
            crow = cur.fetchone()
            active_chunks_total = int((crow["cnt"] if isinstance(crow, dict) else crow[0]) or 0)

            cur.execute(
                f"""SELECT status, COUNT(*) AS cnt FROM {self._tbl('adaptive_ingestion_jobs')}
                    WHERE tenant_id = {p} GROUP BY status""",
                (tid,),
            )
            job_counts = {(r["status"] if isinstance(r, dict) else r[0]): int(r["cnt"] if isinstance(r, dict) else r[1]) for r in cur.fetchall()}

            cur.execute(
                f"""SELECT COALESCE(SUM(chunks_created), 0) AS cc,
                           COALESCE(SUM(chunks_reused), 0) AS cr,
                           COALESCE(SUM(embeddings_generated), 0) AS eg,
                           COALESCE(SUM(embeddings_reused), 0) AS er,
                           COALESCE(SUM(duplicates_avoided), 0) AS da,
                           COALESCE(AVG(NULLIF(ingestion_ms, 0)), 0.0) AS avg_ms,
                           COALESCE(SUM(retry_count), 0) AS retries
                    FROM {self._tbl('adaptive_ingestion_jobs')}
                    WHERE tenant_id = {p}""",
                (tid,),
            )
            agg = cur.fetchone()
            if isinstance(agg, dict):
                cc, cr, eg, er, da, avg_ms, retries = agg["cc"], agg["cr"], agg["eg"], agg["er"], agg["da"], agg["avg_ms"], agg["retries"]
            else:
                cc, cr, eg, er, da, avg_ms, retries = agg

            cur.execute(
                f"""SELECT strategy, COUNT(*) AS cnt FROM {self._tbl('ingestion_documents')}
                    WHERE tenant_id = {p} GROUP BY strategy""",
                (tid,),
            )
            strategy_dist = {(r["strategy"] if isinstance(r, dict) else r[0]): int(r["cnt"] if isinstance(r, dict) else r[1]) for r in cur.fetchall()}

            cur.execute(
                f"SELECT COUNT(*) AS cnt, COALESCE(SUM(hit_count), 0) AS hits FROM {self._tbl('embedding_cache')} WHERE tenant_id = {p}",
                (tid,),
            )
            ec_row = cur.fetchone()
            cache_entries = int((ec_row["cnt"] if isinstance(ec_row, dict) else ec_row[0]) or 0)

        return {
            "documents_processed": docs_processed,
            "documents_pending": job_counts.get("queued", 0) + job_counts.get("running", 0) + job_counts.get("retry", 0) + job_counts.get("paused", 0),
            "semantic_units_total": semantic_units_total,
            "active_chunks_total": active_chunks_total,
            "chunks_created": int(cc or 0),
            "chunks_reused": int(cr or 0),
            "embeddings_generated": int(eg or 0),
            "embeddings_reused": int(er or 0),
            "duplicates_avoided": int(da or 0),
            "embedding_cache_entries": cache_entries,
            "avg_ingestion_ms": round(float(avg_ms or 0.0), 2),
            "errors_count": job_counts.get("failed", 0),
            "retries_count": int(retries or 0),
            "job_status_distribution": job_counts,
            "strategy_distribution": strategy_dist,
        }
