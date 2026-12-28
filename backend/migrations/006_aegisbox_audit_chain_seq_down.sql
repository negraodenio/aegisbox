-- AegisBox v2.1.3 — DOWN migration for audit chain_seq (version 6 -> version 5)
BEGIN;

DROP INDEX IF EXISTS aegisbox_security.idx_sec_audit_tenant_seq;
ALTER TABLE aegisbox_security.audit_events
    DROP COLUMN IF EXISTS chain_seq;
DELETE FROM aegisbox_security.schema_migrations WHERE version = 6;

COMMIT;
