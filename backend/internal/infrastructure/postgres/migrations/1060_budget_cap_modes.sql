-- Mode of each spending cap and budget period per organization (owner decision 2026-12-07: at 100 % the service is
-- not cut by default).
--   budget_cap_modes        one row per department (office id) or agent cap: warn | approve | stop. A cap without a
--                           row behaves as 'approve'. Every cap that exists now is migrated to 'approve'.
--   budget_period_settings  one row per organization: monthly (default) or a fiscal year starting in start_month.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS budget_cap_modes (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    scope      TEXT NOT NULL CHECK (scope IN ('department', 'agent')),
    scope_id   TEXT NOT NULL,
    mode       TEXT NOT NULL DEFAULT 'approve' CHECK (mode IN ('warn', 'approve', 'stop')),
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, scope, scope_id)
);

CREATE TABLE IF NOT EXISTS budget_period_settings (
    org_id      TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL DEFAULT 'monthly' CHECK (kind IN ('monthly', 'fiscal_year')),
    start_month INT NOT NULL DEFAULT 1 CHECK (start_month BETWEEN 1 AND 12),
    updated_by  TEXT NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Existing caps: «pedir aprobación del excedente» (before this, every cap stopped the work).
INSERT INTO budget_cap_modes (org_id, scope, scope_id, mode, updated_by)
SELECT org_id, 'department', department, 'approve', 'migration' FROM department_limits
ON CONFLICT (org_id, scope, scope_id) DO NOTHING;

INSERT INTO budget_cap_modes (org_id, scope, scope_id, mode, updated_by)
SELECT org_id, 'agent', scope_id, 'approve', 'migration' FROM budget_caps WHERE scope = 'agent'
ON CONFLICT (org_id, scope, scope_id) DO NOTHING;

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['budget_cap_modes', 'budget_period_settings']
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
