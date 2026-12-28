-- AegisBox Europe v2.1.2 — Multi-Tenant Isolation Migration for `aegisbox_security` (UP, version 4)
-- Applies fail-closed tenant ownership, composite uniqueness, and ENABLE + FORCE ROW LEVEL SECURITY
-- across the 13 tenant-owned tables of `aegisbox_security` while preserving the 3 global catalog/system tables:
--   Global/System: `schema_migrations`, `scanners`, `compliance_frameworks`
--   Tenant-Owned:  `assets`, `scan_jobs`, `sbom_artifacts`, `findings`, `findings_history`,
--                  `correlations`, `ai_assessments`, `ai_assessment_cases`,
--                  `compliance_controls`, `compliance_evidence`, `sovereignty_records`,
--                  `audit_events`, `platform_config`

BEGIN;

CREATE SCHEMA IF NOT EXISTS aegisbox_security;

-- 1. Add tenant_id and audit hash columns cleanly (idempotent)
ALTER TABLE aegisbox_security.assets ADD COLUMN IF NOT EXISTS tenant_id TEXT;
ALTER TABLE aegisbox_security.scan_jobs ADD COLUMN IF NOT EXISTS tenant_id TEXT;
ALTER TABLE aegisbox_security.sbom_artifacts ADD COLUMN IF NOT EXISTS tenant_id TEXT;
ALTER TABLE aegisbox_security.findings ADD COLUMN IF NOT EXISTS tenant_id TEXT;
ALTER TABLE aegisbox_security.findings_history ADD COLUMN IF NOT EXISTS tenant_id TEXT;
ALTER TABLE aegisbox_security.correlations ADD COLUMN IF NOT EXISTS tenant_id TEXT;
ALTER TABLE aegisbox_security.ai_assessments ADD COLUMN IF NOT EXISTS tenant_id TEXT;
ALTER TABLE aegisbox_security.ai_assessment_cases ADD COLUMN IF NOT EXISTS tenant_id TEXT;
ALTER TABLE aegisbox_security.compliance_controls ADD COLUMN IF NOT EXISTS tenant_id TEXT;
ALTER TABLE aegisbox_security.compliance_evidence ADD COLUMN IF NOT EXISTS tenant_id TEXT;
ALTER TABLE aegisbox_security.sovereignty_records ADD COLUMN IF NOT EXISTS tenant_id TEXT;
ALTER TABLE aegisbox_security.audit_events ADD COLUMN IF NOT EXISTS tenant_id TEXT;
ALTER TABLE aegisbox_security.audit_events ADD COLUMN IF NOT EXISTS prev_hash TEXT;
ALTER TABLE aegisbox_security.audit_events ADD COLUMN IF NOT EXISTS event_hash TEXT;
ALTER TABLE aegisbox_security.platform_config ADD COLUMN IF NOT EXISTS tenant_id TEXT;

-- 2. Deterministic backfill using `aegisbox.backfill_tenant_id` (falls back to 'default' for pre-existing single-tenant rows)
DO $$
DECLARE
    backfill_tid TEXT := COALESCE(NULLIF(current_setting('aegisbox.backfill_tenant_id', true), ''), 'default');
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'assets', 'scan_jobs', 'sbom_artifacts', 'findings', 'findings_history',
        'correlations', 'ai_assessments', 'ai_assessment_cases',
        'compliance_controls', 'compliance_evidence', 'sovereignty_records',
        'audit_events', 'platform_config'
    ]
    LOOP
        EXECUTE format(
            'UPDATE aegisbox_security.%I SET tenant_id = $1 WHERE tenant_id IS NULL OR btrim(tenant_id) = ''''',
            tbl
        ) USING backfill_tid;
        EXECUTE format('ALTER TABLE aegisbox_security.%I ALTER COLUMN tenant_id SET NOT NULL', tbl);
    END LOOP;
END $$;

-- 3. Composite PK & UNIQUE constraints preventing cross-tenant collisions or overwrites
ALTER TABLE aegisbox_security.findings DROP CONSTRAINT IF EXISTS findings_fingerprint_key;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_sec_findings_tenant_fingerprint') THEN
        ALTER TABLE aegisbox_security.findings
            ADD CONSTRAINT uq_sec_findings_tenant_fingerprint UNIQUE (tenant_id, fingerprint);
    END IF;
END $$;

ALTER TABLE aegisbox_security.assets DROP CONSTRAINT IF EXISTS assets_pkey;
ALTER TABLE aegisbox_security.assets ADD PRIMARY KEY (tenant_id, asset_id);

ALTER TABLE aegisbox_security.compliance_controls DROP CONSTRAINT IF EXISTS compliance_controls_pkey;
ALTER TABLE aegisbox_security.compliance_controls ADD PRIMARY KEY (tenant_id, control_id);

ALTER TABLE aegisbox_security.sovereignty_records DROP CONSTRAINT IF EXISTS sovereignty_records_pkey;
ALTER TABLE aegisbox_security.sovereignty_records ADD PRIMARY KEY (tenant_id, record_id);

ALTER TABLE aegisbox_security.platform_config DROP CONSTRAINT IF EXISTS platform_config_pkey;
ALTER TABLE aegisbox_security.platform_config ADD PRIMARY KEY (tenant_id, config_key);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_sec_compliance_controls_tenant_code') THEN
        ALTER TABLE aegisbox_security.compliance_controls
            ADD CONSTRAINT uq_sec_compliance_controls_tenant_code UNIQUE (tenant_id, framework_id, code);
    END IF;
END $$;

-- 4. Multi-tenant lookup and queue indexes
CREATE INDEX IF NOT EXISTS idx_sec_assets_tenant ON aegisbox_security.assets (tenant_id, asset_type);
CREATE INDEX IF NOT EXISTS idx_sec_scan_jobs_tenant_status ON aegisbox_security.scan_jobs (tenant_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_sec_sbom_tenant_asset ON aegisbox_security.sbom_artifacts (tenant_id, asset_id);
CREATE INDEX IF NOT EXISTS idx_sec_findings_tenant_sev ON aegisbox_security.findings (tenant_id, remediation_status, priority_score DESC);
CREATE INDEX IF NOT EXISTS idx_sec_findings_hist_tenant ON aegisbox_security.findings_history (tenant_id, finding_id, recorded_at DESC);
CREATE INDEX IF NOT EXISTS idx_sec_correlations_tenant ON aegisbox_security.correlations (tenant_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_sec_ai_assess_tenant ON aegisbox_security.ai_assessments (tenant_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_sec_ai_cases_tenant ON aegisbox_security.ai_assessment_cases (tenant_id, assessment_id);
CREATE INDEX IF NOT EXISTS idx_sec_comp_ctrl_tenant ON aegisbox_security.compliance_controls (tenant_id, framework_id);
CREATE INDEX IF NOT EXISTS idx_sec_comp_evid_tenant ON aegisbox_security.compliance_evidence (tenant_id, control_id);
CREATE INDEX IF NOT EXISTS idx_sec_sovereignty_tenant ON aegisbox_security.sovereignty_records (tenant_id, pillar);
CREATE INDEX IF NOT EXISTS idx_sec_audit_tenant_created ON aegisbox_security.audit_events (tenant_id, created_at DESC);

-- 5. Enable & FORCE fail-closed Row-Level Security on all 13 tenant-owned tables
DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'assets', 'scan_jobs', 'sbom_artifacts', 'findings', 'findings_history',
        'correlations', 'ai_assessments', 'ai_assessment_cases',
        'compliance_controls', 'compliance_evidence', 'sovereignty_records',
        'audit_events', 'platform_config'
    ]
    LOOP
        EXECUTE format('ALTER TABLE aegisbox_security.%I ENABLE ROW LEVEL SECURITY', tbl);
        EXECUTE format('ALTER TABLE aegisbox_security.%I FORCE ROW LEVEL SECURITY', tbl);
        EXECUTE format('DROP POLICY IF EXISTS aegisbox_sec_tenant_isolation ON aegisbox_security.%I', tbl);
        EXECUTE format(
            'CREATE POLICY aegisbox_sec_tenant_isolation ON aegisbox_security.%I FOR ALL ' ||
            'USING (tenant_id = NULLIF(current_setting(''app.current_tenant_id'', true), '''')) ' ||
            'WITH CHECK (tenant_id = NULLIF(current_setting(''app.current_tenant_id'', true), ''''))',
            tbl
        );
    END LOOP;
END $$;

INSERT INTO aegisbox_security.schema_migrations (version, name, applied_at)
VALUES (4, '004_aegisbox_security_multitenant_up', to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
ON CONFLICT (version) DO NOTHING;

COMMIT;
