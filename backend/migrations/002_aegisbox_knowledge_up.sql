-- AegisBox Europe v2.1.0 — Knowledge Intelligence & GraphRAG Migration (UP)
-- Schema strictly isolated from `public` (LibreChat RAG pgvector) and `aegisbox_security`.
-- Enforces tenant isolation via composite indexes + transaction-local Row-Level Security (RLS).

CREATE SCHEMA IF NOT EXISTS aegisbox_knowledge;

CREATE TABLE IF NOT EXISTS aegisbox_knowledge.schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS aegisbox_knowledge.knowledge_entities (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    canonical_name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    domain TEXT NOT NULL DEFAULT 'general',
    attributes JSONB NOT NULL DEFAULT '{}'::jsonb,
    confidence DOUBLE PRECISION NOT NULL DEFAULT 0.7 CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extraction_status TEXT NOT NULL DEFAULT 'EXTRACTED',
    validation_status TEXT NOT NULL DEFAULT 'EXTRACTED',
    search_vector tsvector GENERATED ALWAYS AS (
        to_tsvector('simple', coalesce(canonical_name, '') || ' ' || coalesce(description, '') || ' ' || coalesce(domain, ''))
    ) STORED,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, entity_type, normalized_name)
);

CREATE INDEX IF NOT EXISTS idx_ke_tenant_domain_val
    ON aegisbox_knowledge.knowledge_entities (tenant_id, domain, validation_status);
CREATE INDEX IF NOT EXISTS idx_ke_tenant_norm
    ON aegisbox_knowledge.knowledge_entities (tenant_id, normalized_name);
CREATE INDEX IF NOT EXISTS idx_ke_search_gin
    ON aegisbox_knowledge.knowledge_entities USING GIN (search_vector);
CREATE INDEX IF NOT EXISTS idx_ke_attrs_gin
    ON aegisbox_knowledge.knowledge_entities USING GIN (attributes jsonb_path_ops);

CREATE TABLE IF NOT EXISTS aegisbox_knowledge.knowledge_relationships (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    source_entity_id TEXT NOT NULL,
    target_entity_id TEXT NOT NULL,
    relationship_type TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    properties JSONB NOT NULL DEFAULT '{}'::jsonb,
    confidence DOUBLE PRECISION NOT NULL DEFAULT 0.7 CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extraction_status TEXT NOT NULL DEFAULT 'EXTRACTED',
    validation_status TEXT NOT NULL DEFAULT 'EXTRACTED',
    source_document_id TEXT,
    source_chunk_id TEXT,
    valid_from TEXT,
    valid_until TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, source_entity_id, target_entity_id, relationship_type, source_document_id)
);

CREATE INDEX IF NOT EXISTS idx_kr_tenant_src
    ON aegisbox_knowledge.knowledge_relationships (tenant_id, source_entity_id, relationship_type);
CREATE INDEX IF NOT EXISTS idx_kr_tenant_tgt
    ON aegisbox_knowledge.knowledge_relationships (tenant_id, target_entity_id, relationship_type);
CREATE INDEX IF NOT EXISTS idx_kr_tenant_doc
    ON aegisbox_knowledge.knowledge_relationships (tenant_id, source_document_id);
CREATE INDEX IF NOT EXISTS idx_kr_props_gin
    ON aegisbox_knowledge.knowledge_relationships USING GIN (properties jsonb_path_ops);

CREATE TABLE IF NOT EXISTS aegisbox_knowledge.knowledge_facts (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    subject_entity_id TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object_value JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_document_id TEXT NOT NULL,
    source_chunk_id TEXT,
    confidence DOUBLE PRECISION NOT NULL DEFAULT 0.7 CHECK (confidence >= 0.0 AND confidence <= 1.0),
    validation_status TEXT NOT NULL DEFAULT 'EXTRACTED',
    valid_from TEXT,
    valid_until TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, subject_entity_id, predicate, source_document_id)
);

CREATE INDEX IF NOT EXISTS idx_kf_tenant_subj
    ON aegisbox_knowledge.knowledge_facts (tenant_id, subject_entity_id, predicate);
CREATE INDEX IF NOT EXISTS idx_kf_tenant_doc
    ON aegisbox_knowledge.knowledge_facts (tenant_id, source_document_id);

CREATE TABLE IF NOT EXISTS aegisbox_knowledge.knowledge_evidence (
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
    search_vector tsvector GENERATED ALWAYS AS (
        to_tsvector('simple', coalesce(section_reference, '') || ' ' || coalesce(quoted_text, ''))
    ) STORED,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, document_id, chunk_id, content_hash)
);

CREATE INDEX IF NOT EXISTS idx_kev_tenant_doc
    ON aegisbox_knowledge.knowledge_evidence (tenant_id, document_id, content_hash);
CREATE INDEX IF NOT EXISTS idx_kev_search_gin
    ON aegisbox_knowledge.knowledge_evidence USING GIN (search_vector);

CREATE TABLE IF NOT EXISTS aegisbox_knowledge.knowledge_versions (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    entity_id TEXT,
    relationship_id TEXT,
    previous_state JSONB,
    new_state JSONB NOT NULL,
    change_type TEXT NOT NULL,
    source_document_id TEXT,
    effective_date TEXT,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_kv_tenant_ent
    ON aegisbox_knowledge.knowledge_versions (tenant_id, entity_id, recorded_at DESC);

CREATE TABLE IF NOT EXISTS aegisbox_knowledge.knowledge_extraction_jobs (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    extraction_model TEXT NOT NULL DEFAULT 'deterministic+ollama',
    chunks_processed INTEGER NOT NULL DEFAULT 0,
    entities_extracted INTEGER NOT NULL DEFAULT 0,
    relationships_extracted INTEGER NOT NULL DEFAULT 0,
    facts_extracted INTEGER NOT NULL DEFAULT 0,
    errors JSONB NOT NULL DEFAULT '[]'::jsonb,
    retry_count INTEGER NOT NULL DEFAULT 0,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_kej_queue_pending
    ON aegisbox_knowledge.knowledge_extraction_jobs (status, created_at)
    WHERE status IN ('queued', 'retry');
CREATE INDEX IF NOT EXISTS idx_kej_tenant_doc
    ON aegisbox_knowledge.knowledge_extraction_jobs (tenant_id, document_id, created_at DESC);

CREATE TABLE IF NOT EXISTS aegisbox_knowledge.document_intelligence_jobs (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    document_name TEXT NOT NULL DEFAULT '',
    review_type TEXT NOT NULL DEFAULT 'general',
    status TEXT NOT NULL DEFAULT 'completed',
    summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    proposed_revision TEXT NOT NULL DEFAULT '',
    disclaimer TEXT NOT NULL DEFAULT '',
    requested_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_dij_tenant_doc
    ON aegisbox_knowledge.document_intelligence_jobs (tenant_id, document_id, created_at DESC);

CREATE TABLE IF NOT EXISTS aegisbox_knowledge.document_intelligence_findings (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    section_reference TEXT NOT NULL DEFAULT '',
    original_text TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL,
    explanation TEXT NOT NULL,
    severity TEXT NOT NULL,
    confidence DOUBLE PRECISION NOT NULL DEFAULT 0.7 CHECK (confidence >= 0.0 AND confidence <= 1.0),
    entity_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    relationship_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    evidence_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_references JSONB NOT NULL DEFAULT '[]'::jsonb,
    proposed_correction TEXT NOT NULL DEFAULT '',
    validation_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
    reviewer_id TEXT,
    review_note TEXT,
    reviewed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_dif_tenant_job
    ON aegisbox_knowledge.document_intelligence_findings (tenant_id, job_id, severity);

-- Enforce Fail-Closed Tenant Isolation via PostgreSQL Row-Level Security (transaction-local app.current_tenant_id)
DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'knowledge_entities',
        'knowledge_relationships',
        'knowledge_facts',
        'knowledge_evidence',
        'knowledge_versions',
        'knowledge_extraction_jobs',
        'document_intelligence_jobs',
        'document_intelligence_findings'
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
