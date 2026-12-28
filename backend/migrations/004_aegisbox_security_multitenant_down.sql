-- AegisBox Europe v2.1.2 — Multi-Tenant Isolation Migration for `aegisbox_security` (DOWN)

BEGIN;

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
        EXECUTE format('DROP POLICY IF EXISTS aegisbox_sec_tenant_isolation ON aegisbox_security.%I', tbl);
        EXECUTE format('ALTER TABLE aegisbox_security.%I NO FORCE ROW LEVEL SECURITY', tbl);
        EXECUTE format('ALTER TABLE aegisbox_security.%I DISABLE ROW LEVEL SECURITY', tbl);
    END LOOP;
END $$;

ALTER TABLE aegisbox_security.platform_config DROP CONSTRAINT IF EXISTS platform_config_pkey;
ALTER TABLE aegisbox_security.platform_config ADD PRIMARY KEY (config_key);

ALTER TABLE aegisbox_security.sovereignty_records DROP CONSTRAINT IF EXISTS sovereignty_records_pkey;
ALTER TABLE aegisbox_security.sovereignty_records ADD PRIMARY KEY (record_id);

ALTER TABLE aegisbox_security.compliance_controls DROP CONSTRAINT IF EXISTS compliance_controls_pkey;
ALTER TABLE aegisbox_security.compliance_controls ADD PRIMARY KEY (control_id);

ALTER TABLE aegisbox_security.assets DROP CONSTRAINT IF EXISTS assets_pkey;
ALTER TABLE aegisbox_security.assets ADD PRIMARY KEY (asset_id);

ALTER TABLE aegisbox_security.compliance_controls DROP CONSTRAINT IF EXISTS uq_sec_compliance_controls_tenant_code;
ALTER TABLE aegisbox_security.findings DROP CONSTRAINT IF EXISTS uq_sec_findings_tenant_fingerprint;
ALTER TABLE aegisbox_security.findings ADD CONSTRAINT findings_fingerprint_key UNIQUE (fingerprint);

DROP INDEX IF EXISTS aegisbox_security.idx_sec_assets_tenant;
DROP INDEX IF EXISTS aegisbox_security.idx_sec_scan_jobs_tenant_status;
DROP INDEX IF EXISTS aegisbox_security.idx_sec_sbom_tenant_asset;
DROP INDEX IF EXISTS aegisbox_security.idx_sec_findings_tenant_sev;
DROP INDEX IF EXISTS aegisbox_security.idx_sec_findings_hist_tenant;
DROP INDEX IF EXISTS aegisbox_security.idx_sec_correlations_tenant;
DROP INDEX IF EXISTS aegisbox_security.idx_sec_ai_assess_tenant;
DROP INDEX IF EXISTS aegisbox_security.idx_sec_ai_cases_tenant;
DROP INDEX IF EXISTS aegisbox_security.idx_sec_comp_ctrl_tenant;
DROP INDEX IF EXISTS aegisbox_security.idx_sec_comp_evid_tenant;
DROP INDEX IF EXISTS aegisbox_security.idx_sec_sovereignty_tenant;
DROP INDEX IF EXISTS aegisbox_security.idx_sec_audit_tenant_created;

ALTER TABLE aegisbox_security.platform_config DROP COLUMN IF EXISTS tenant_id;
ALTER TABLE aegisbox_security.audit_events DROP COLUMN IF EXISTS event_hash;
ALTER TABLE aegisbox_security.audit_events DROP COLUMN IF EXISTS prev_hash;
ALTER TABLE aegisbox_security.audit_events DROP COLUMN IF EXISTS tenant_id;
ALTER TABLE aegisbox_security.sovereignty_records DROP COLUMN IF EXISTS tenant_id;
ALTER TABLE aegisbox_security.compliance_evidence DROP COLUMN IF EXISTS tenant_id;
ALTER TABLE aegisbox_security.compliance_controls DROP COLUMN IF EXISTS tenant_id;
ALTER TABLE aegisbox_security.ai_assessment_cases DROP COLUMN IF EXISTS tenant_id;
ALTER TABLE aegisbox_security.ai_assessments DROP COLUMN IF EXISTS tenant_id;
ALTER TABLE aegisbox_security.correlations DROP COLUMN IF EXISTS tenant_id;
ALTER TABLE aegisbox_security.findings_history DROP COLUMN IF EXISTS tenant_id;
ALTER TABLE aegisbox_security.findings DROP COLUMN IF EXISTS tenant_id;
ALTER TABLE aegisbox_security.sbom_artifacts DROP COLUMN IF EXISTS tenant_id;
ALTER TABLE aegisbox_security.scan_jobs DROP COLUMN IF EXISTS tenant_id;
ALTER TABLE aegisbox_security.assets DROP COLUMN IF EXISTS tenant_id;

DELETE FROM aegisbox_security.schema_migrations WHERE version = 4;

COMMIT;
