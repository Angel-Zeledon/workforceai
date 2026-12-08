-- Who answers for the budget of each department (delegation of authority: the approver of a spend is the owner of the
-- budget it is charged to, not the person who administers the platform). A department without a row has its leader as
-- budget owner (computed by the application). Set by the direction or the leader of the department above.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1001_budget_owners_down.sql.

CREATE TABLE IF NOT EXISTS department_budget_owners (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    department_id TEXT NOT NULL,
    user_id       TEXT NOT NULL,
    set_by        TEXT NOT NULL DEFAULT '',
    set_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, department_id)
);

ALTER TABLE department_budget_owners ENABLE ROW LEVEL SECURITY;
ALTER TABLE department_budget_owners FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON department_budget_owners;
CREATE POLICY tenant_isolation ON department_budget_owners USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON department_budget_owners TO app_user;
    END IF;
END
$$;
