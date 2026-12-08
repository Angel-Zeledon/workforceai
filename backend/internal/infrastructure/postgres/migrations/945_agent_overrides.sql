-- Own values of an agent (docs/superpowers/specs/2026-12-07-puesto-agente-configuracion-design.md, P6). One row per
-- setting that a person set just for one agent ('autonomy_level', 'tone'): the agents without a row inherit that setting
-- from their position or department, so a change up there reaches them; the ones with a row are left alone.
-- Additive and idempotent. Down: backend/migrations/down/945_agent_overrides_down.sql.
-- Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS agent_overrides (
    org_id   TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    agent_id TEXT NOT NULL,
    setting  TEXT NOT NULL CHECK (setting IN ('autonomy_level', 'tone')),
    set_by   TEXT NOT NULL DEFAULT '',
    set_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, agent_id, setting)
);

ALTER TABLE agent_overrides ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_overrides FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON agent_overrides;
CREATE POLICY tenant_isolation ON agent_overrides USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON agent_overrides TO app_user;
    END IF;
END
$$;
