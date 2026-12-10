-- Autonomy ceiling of a department: the highest autonomy level any agent of the department and of every department
-- under it may have (the strictest ceiling along the path wins; the specialty's and the position's still apply).
-- A department without a row sets no ceiling of its own. Additive and idempotent. Tenant isolation follows
-- 202_rls_policies.sql. Down: backend/migrations/down/1221_department_autonomy_ceilings_down.sql.

CREATE TABLE IF NOT EXISTS department_autonomy_ceilings (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    department_id TEXT NOT NULL,
    max_level     TEXT NOT NULL CHECK (max_level IN ('suggest', 'approve_each', 'rules', 'autonomous')),
    set_by        TEXT NOT NULL DEFAULT '',
    set_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, department_id)
);

ALTER TABLE department_autonomy_ceilings ENABLE ROW LEVEL SECURITY;
ALTER TABLE department_autonomy_ceilings FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON department_autonomy_ceilings;
CREATE POLICY tenant_isolation ON department_autonomy_ceilings USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON department_autonomy_ceilings TO app_user;
    END IF;
END
$$;
