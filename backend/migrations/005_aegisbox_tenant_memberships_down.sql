-- AegisBox v2.1.3 — DOWN migration; intentionally refuses to discard provisioned identities.
BEGIN;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM aegisbox_security.tenant_memberships) THEN
        RAISE EXCEPTION 'Refusing to drop tenant_memberships while identity mappings exist';
    END IF;
END $$;
DROP TABLE aegisbox_security.tenant_memberships;
DELETE FROM aegisbox_security.schema_migrations WHERE version = 5;
COMMIT;
