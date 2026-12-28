-- AegisBox v2.1.3 — monotonic per-tenant audit sequence & concurrency serialization (version 6)
BEGIN;

ALTER TABLE aegisbox_security.audit_events
    ADD COLUMN IF NOT EXISTS chain_seq BIGINT;

WITH numbered AS (
    SELECT event_id,
           ROW_NUMBER() OVER (PARTITION BY tenant_id ORDER BY created_at ASC, event_id ASC) AS seq_no
    FROM aegisbox_security.audit_events
)
UPDATE aegisbox_security.audit_events AS ae
SET chain_seq = numbered.seq_no
FROM numbered
WHERE ae.event_id = numbered.event_id
  AND ae.chain_seq IS NULL;

CREATE INDEX IF NOT EXISTS idx_sec_audit_tenant_seq
    ON aegisbox_security.audit_events (tenant_id, chain_seq DESC, created_at DESC);

INSERT INTO aegisbox_security.schema_migrations (version, name, applied_at)
VALUES (6, '006_aegisbox_audit_chain_seq_up', to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
ON CONFLICT (version) DO NOTHING;

COMMIT;
