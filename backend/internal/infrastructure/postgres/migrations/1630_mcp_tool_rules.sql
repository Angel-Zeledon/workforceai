-- First-party MCP server (internal/mcpserver, docs/architecture/mcp-server.md): which tools of the catalog the company lets
-- its people reach through MCP, and which departments turn some off for their people. The strictest wins: a department
-- can only turn a tool OFF; the destructive tools are off until the company turns them on (a missing row means the default).
--
-- scope = 'company' (scope_id '') or 'office' (scope_id = department id).
-- Idempotent. Tenant isolation follows 202_rls_policies.sql.
CREATE TABLE IF NOT EXISTS mcp_tool_rules (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    scope      TEXT NOT NULL CHECK (scope IN ('company', 'office')),
    scope_id   TEXT NOT NULL DEFAULT '',
    tool       TEXT NOT NULL,
    enabled    BOOLEAN NOT NULL,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, scope, scope_id, tool)
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['mcp_tool_rules']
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
