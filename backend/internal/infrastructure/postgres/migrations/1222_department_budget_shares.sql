-- Split of the budget of a department among its sub-departments: each child receives a share (percentage) of the monthly
-- limit of its parent; the application turns the shares into the limits of the children (department_limits) and
-- checks that the shares of one parent add up to at most 100. A child has one share only (primary key by child).
-- Overruns follow the cap behavior of each department (budget_cap_modes: warn | approve | stop). Additive and
-- idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1222_department_budget_shares_down.sql.

CREATE TABLE IF NOT EXISTS department_budget_shares (
    org_id    TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    child_id  TEXT NOT NULL,
    parent_id TEXT NOT NULL,
    pct       NUMERIC(7,4) NOT NULL CHECK (pct > 0 AND pct <= 100),
    set_by    TEXT NOT NULL DEFAULT '',
    set_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, child_id)
);
CREATE INDEX IF NOT EXISTS department_budget_shares_parent_idx ON department_budget_shares (org_id, parent_id);

ALTER TABLE department_budget_shares ENABLE ROW LEVEL SECURITY;
ALTER TABLE department_budget_shares FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON department_budget_shares;
CREATE POLICY tenant_isolation ON department_budget_shares USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON department_budget_shares TO app_user;
    END IF;
END
$$;
