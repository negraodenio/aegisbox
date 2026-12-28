-- AegisBox Europe v2.1 — Adaptive Ingestion Engine Migration (UP, version 3)
-- Extends existing `aegisbox_knowledge` schema with 3-level hierarchical chunking,
-- tenant-isolated embedding cache, and resource-aware prioritized ingestion queue.
-- Preserves `public` (LibreChat RAG pgvector), `aegisbox_security`, and v2.1 KG tables.

CREATE TABLE IF NOT EXISTS aegisbox_knowledge.ingestion_documents (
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
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    unit_count INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'completed',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, document_id, version_number)
);

CREATE INDEX IF NOT EXISTS idx_ing_docs_tenant_doc
    ON aegisbox_knowledge.ingestion_documents (tenant_id, document_id, version_number DESC);
CREATE INDEX IF NOT EXISTS idx_ing_docs_tenant_sha
    ON aegisbox_knowledge.ingestion_documents (tenant_id, content_sha256);

CREATE TABLE IF NOT EXISTS aegisbox_knowledge.semantic_units (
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
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, document_id, version_number, content_hash, unit_index)
);

CREATE INDEX IF NOT EXISTS idx_sem_units_tenant_doc
    ON aegisbox_knowledge.semantic_units (tenant_id, document_id, version_number, unit_index);

CREATE TABLE IF NOT EXISTS aegisbox_knowledge.retrieval_chunks (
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
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    search_vector tsvector GENERATED ALWAYS AS (
        to_tsvector('simple', coalesce(section_reference, '') || ' ' || coalesce(sheet_name, '') || ' ' || coalesce(text, ''))
    ) STORED,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, document_id, version_number, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_ret_chunks_active
    ON aegisbox_knowledge.retrieval_chunks (tenant_id, is_active, document_id);
CREATE INDEX IF NOT EXISTS idx_ret_chunks_unit
    ON aegisbox_knowledge.retrieval_chunks (tenant_id, semantic_unit_id);
CREATE INDEX IF NOT EXISTS idx_ret_chunks_cache
    ON aegisbox_knowledge.retrieval_chunks (tenant_id, embedding_cache_key);
CREATE INDEX IF NOT EXISTS idx_ret_chunks_search_gin
    ON aegisbox_knowledge.retrieval_chunks USING GIN (search_vector);

CREATE TABLE IF NOT EXISTS aegisbox_knowledge.embedding_cache (
    cache_key TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    model_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    preprocessing_version TEXT NOT NULL,
    vector_dim INTEGER NOT NULL,
    vector_json JSONB NOT NULL,
    hit_count INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, content_hash, model_id, model_version, preprocessing_version)
);

CREATE INDEX IF NOT EXISTS idx_emb_cache_tenant_model
    ON aegisbox_knowledge.embedding_cache (tenant_id, model_id, model_version, vector_dim);

CREATE TABLE IF NOT EXISTS aegisbox_knowledge.adaptive_ingestion_jobs (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    filename TEXT NOT NULL DEFAULT '',
    priority INTEGER NOT NULL DEFAULT 2 CHECK (priority >= 1 AND priority <= 4),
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
    ingestion_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    embedding_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    retry_count INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_aij_queue_pending
    ON aegisbox_knowledge.adaptive_ingestion_jobs (priority ASC, created_at ASC)
    WHERE status IN ('queued', 'retry');
CREATE INDEX IF NOT EXISTS idx_aij_tenant_doc
    ON aegisbox_knowledge.adaptive_ingestion_jobs (tenant_id, document_id, created_at DESC);

-- Fail-Closed Tenant Isolation via PostgreSQL Row-Level Security (transaction-local app.current_tenant_id)
DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'ingestion_documents',
        'semantic_units',
        'retrieval_chunks',
        'embedding_cache',
        'adaptive_ingestion_jobs'
    ]
    LOOP
        EXECUTE format('ALTER TABLE aegisbox_knowledge.%I ENABLE ROW LEVEL SECURITY', tbl);
        EXECUTE format('ALTER TABLE aegisbox_knowledge.%I FORCE ROW LEVEL SECURITY', tbl);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation_policy ON aegisbox_knowledge.%I', tbl);
        EXECUTE format(
            'CREATE POLICY tenant_isolation_policy ON aegisbox_knowledge.%I FOR ALL USING (tenant_id = NULLIF(current_setting(''app.current_tenant_id'', true), '''')) WITH CHECK (tenant_id = NULLIF(current_setting(''app.current_tenant_id'', true), ''''))',
            tbl
        );
    END LOOP;
END $$;
