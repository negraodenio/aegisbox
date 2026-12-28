-- AegisBox v2.1.3 — user-to-tenant membership lookup (version 5)
-- Runtime can read only the authenticated user's mapping. Provision rows with the migration/admin role.
BEGIN;
CREATE TABLE IF NOT EXISTS aegisbox_security.tenant_memberships (
    user_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'USER',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked', 'disabled')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE aegisbox_security.tenant_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE aegisbox_security.tenant_memberships FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS aegisbox_membership_self_read ON aegisbox_security.tenant_memberships;
CREATE POLICY aegisbox_membership_self_read ON aegisbox_security.tenant_memberships FOR SELECT
    USING (user_id = NULLIF(current_setting('app.current_user_id', true), ''));
INSERT INTO aegisbox_security.schema_migrations (version, name, applied_at)
VALUES (5, '005_aegisbox_tenant_memberships_up', to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
ON CONFLICT (version) DO NOTHING;
COMMIT;
