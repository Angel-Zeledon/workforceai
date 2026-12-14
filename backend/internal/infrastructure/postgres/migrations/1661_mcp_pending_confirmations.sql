-- Second confirmation of the destructive MCP tools, ON SCREEN (internal/mcpserver/pending.go): besides the code the MCP
-- client repeats, the first call leaves a pending confirmation that its person sees in «Te necesitan» («Tu herramienta X
-- quiere detener el departamento Y») and confirms or rejects there; confirming runs the tool and burns the code.
-- Only the person who made the call may decide it. The arguments are kept (RLS by organization) only until the
-- confirmation is decided or expires; rows older than a day are removed. token_hash is the hash of the code (never the code).
--
-- status: pending | confirmed | rejected | superseded (the same call was made again) | used (the client repeated the call with the code) | failed (confirmed, but the
-- tool could not run). Idempotent. Tenant isolation follows 202_rls_policies.sql.
CREATE TABLE IF NOT EXISTS mcp_pending_confirmations (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id          TEXT NOT NULL,
    user_id     TEXT NOT NULL,
    app_id      TEXT NOT NULL DEFAULT '',
    app_name    TEXT NOT NULL DEFAULT '',
    tool        TEXT NOT NULL,
    office_id   TEXT NOT NULL DEFAULT '',
    args        JSONB NOT NULL DEFAULT '{}',
    scopes      JSONB NOT NULL DEFAULT '[]',
    app_offices JSONB NOT NULL DEFAULT '[]',
    rpm         INTEGER NOT NULL DEFAULT 0,
    token_hash  TEXT NOT NULL,
    binding     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'confirmed', 'rejected', 'used', 'failed', 'superseded')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL,
    decided_at  TIMESTAMPTZ,
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS mcp_pending_confirmations_user ON mcp_pending_confirmations (org_id, user_id, status, expires_at);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['mcp_pending_confirmations']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
        END IF;
    END LOOP;
END
$$;
