-- "Copiado del catálogo": an agent that a department took from the company catalog is a COPY of the original (same
-- specialty and starting configuration, no memory, no files). This remembers where it came from so its configuration
-- screen can say "Copiado del catálogo: {name} de {department}". The names are kept as they were when it was copied
-- (the original may later be renamed, moved or removed); nothing here links the copy to the original's changes.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS agent_origin (
    org_id             TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    agent_id           TEXT NOT NULL,
    catalog_id         TEXT NOT NULL DEFAULT '',
    source_agent_id    TEXT NOT NULL DEFAULT '',
    source_name        TEXT NOT NULL DEFAULT '',
    source_office_id   TEXT NOT NULL DEFAULT '',
    source_office_name TEXT NOT NULL DEFAULT '',
    copied_by          TEXT NOT NULL DEFAULT '',
    copied_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, agent_id)
);
CREATE INDEX IF NOT EXISTS agent_origin_catalog_idx ON agent_origin (org_id, catalog_id);

ALTER TABLE agent_origin ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_origin FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON agent_origin;
CREATE POLICY tenant_isolation ON agent_origin USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON agent_origin TO app_user;
    END IF;
END
$$;
