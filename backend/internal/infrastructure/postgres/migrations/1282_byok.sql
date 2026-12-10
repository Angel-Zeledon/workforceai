-- BYOK (internal/byok): the company's own key for the encryption of its data at rest (envelope encryption).
--
-- The company's data key (DEK, random) never leaves memory in the clear: it is stored here WRAPPED by a key the company
-- manages in its own KMS (kms_kind + key_ref). Secrets (the vault) and files are sealed under that DEK. When the company
-- revokes its key (status = 'revoked', or its KMS refuses to unwrap), the platform cannot unwrap the DEK any more and fails
-- closed with a clear message: what was sealed stays sealed. Restoring the key in the KMS and reconnecting brings it back
-- (the wrapped DEK is kept, never the DEK).
--
--   status  'active' | 'revoked'
--
-- Additive and idempotent. Tenant isolation as in 840_academy.sql. Down: backend/migrations/down/1282_byok_down.sql.

CREATE TABLE IF NOT EXISTS org_byok_keys (
    org_id      TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    kms_kind    TEXT NOT NULL CHECK (char_length(kms_kind) BETWEEN 1 AND 40),
    key_ref     TEXT NOT NULL CHECK (char_length(key_ref) BETWEEN 1 AND 500),
    wrapped_dek BYTEA NOT NULL,
    status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked')),
    enabled_by  TEXT NOT NULL DEFAULT '',
    enabled_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_by  TEXT NOT NULL DEFAULT '',
    revoked_at  TIMESTAMPTZ,
    revoke_note TEXT NOT NULL DEFAULT ''
);

ALTER TABLE org_byok_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE org_byok_keys FORCE  ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON org_byok_keys;
CREATE POLICY tenant_isolation ON org_byok_keys
    USING      (org_id = app_current_org())
    WITH CHECK (org_id = app_current_org());

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE ON org_byok_keys TO app_user;
        REVOKE DELETE ON org_byok_keys FROM app_user;
    END IF;
END
$$;
