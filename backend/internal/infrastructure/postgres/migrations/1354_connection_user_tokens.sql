-- Per-person OAuth credentials for MCP and custom API connections (internal/connections). Idempotent.
-- Each person who signs in to a connection with their own account keeps their token here, sealed with the vault under the
-- purpose "connuser:<connection>:<person>" (the person is part of the associated data: a row copied under another name
-- cannot be opened). Rows are deleted when the person disconnects, leaves the company, or the connection is revoked.
CREATE TABLE IF NOT EXISTS connection_user_tokens (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    connection_id TEXT NOT NULL,
    user_id       TEXT NOT NULL,
    sealed        BYTEA NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, connection_id, user_id)
);
CREATE INDEX IF NOT EXISTS connection_user_tokens_user_idx ON connection_user_tokens (org_id, user_id);

-- The state of a login a person starts for themselves (as opposed to the company login an administrator makes).
ALTER TABLE oauth_states ADD COLUMN IF NOT EXISTS personal BOOLEAN NOT NULL DEFAULT false;

DO $$
BEGIN
    ALTER TABLE connection_user_tokens ENABLE ROW LEVEL SECURITY;
    ALTER TABLE connection_user_tokens FORCE ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON connection_user_tokens;
    CREATE POLICY tenant_isolation ON connection_user_tokens
        USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON connection_user_tokens TO app_user;
    END IF;
END
$$;
