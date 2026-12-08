-- Department help desk, «Ventanilla» (docs/superpowers/specs/2026-12-07-uso-corporativo-de-la-ia.md, change 1).
--   desk_settings  one row per department that ever configured its desk: on/off, the agent that answers and the
--                  files or folders (besides the default «Publicado para la ventanilla» folder) it publishes.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS desk_settings (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id  TEXT NOT NULL,
    enabled    BOOLEAN NOT NULL DEFAULT false,
    agent_id   TEXT NOT NULL DEFAULT '',
    paths      TEXT[] NOT NULL DEFAULT '{}',
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id)
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['desk_settings']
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
