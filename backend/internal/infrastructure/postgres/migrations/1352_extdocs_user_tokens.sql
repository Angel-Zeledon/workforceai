-- Per-person access to Microsoft 365 / Google Drive (internal/extdocs): the OAuth grant each person made for themselves.
-- Idempotent. Tenant isolation as 202_rls_policies.sql.
--
-- sealed is the person's token (access, refresh, expiry), encrypted under the organization's data key with the purpose
-- "extdocs:user:<provider>:<user id>" bound as associated data: a copy of the row under another person's name cannot be
-- opened. It is never returned by any API. Rows are deleted when the person disconnects, leaves the company, or the source
-- refuses the grant.
CREATE TABLE IF NOT EXISTS extdocs_user_conns (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id    TEXT NOT NULL,
    provider   TEXT NOT NULL CHECK (provider IN ('m365', 'google')),
    sealed     BYTEA NOT NULL,
    account    TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, user_id, provider)
);

-- The single-use record between "connect" and the source's redirect (only the hash of the state is kept).
CREATE TABLE IF NOT EXISTS extdocs_oauth_state (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    hash       TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    provider   TEXT NOT NULL CHECK (provider IN ('m365', 'google')),
    verifier   TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (org_id, hash)
);
CREATE INDEX IF NOT EXISTS extdocs_oauth_state_expiry_idx ON extdocs_oauth_state (expires_at);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['extdocs_user_conns', 'extdocs_oauth_state']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
                 USING      (org_id = app_current_org())
                 WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
        END IF;
    END LOOP;
END
$$;
