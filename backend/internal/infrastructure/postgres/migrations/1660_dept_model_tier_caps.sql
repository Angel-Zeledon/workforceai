-- Model routing by organization (internal/application/modelrouting.go): the platform administration (TI) may put a ceiling
-- on the model tier a department can use (small | standard | large). The ceiling goes down the department tree and the
-- strictest of the branch wins (computed by the application, as for the MCP switches). A missing row = no ceiling.
-- The tiers, the adaptive switch and the fallback order of the organization live in org_model_policy (310), not here.
--
-- Idempotent. Tenant isolation follows 202_rls_policies.sql.
CREATE TABLE IF NOT EXISTS dept_model_tier_caps (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id  TEXT NOT NULL,
    max_tier   TEXT NOT NULL CHECK (max_tier IN ('small', 'standard', 'large')),
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id)
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['dept_model_tier_caps']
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
