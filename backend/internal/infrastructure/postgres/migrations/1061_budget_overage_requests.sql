-- Requests for an extra amount when a cap in «approve» mode is reached. A request stays pending until the budget
-- owner (the leader of the department, else the direction) answers; an approved extra_usd raises that cap for the
-- period that starts at period_start and for nothing else.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS budget_overage_requests (
    id            TEXT NOT NULL,
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    scope         TEXT NOT NULL CHECK (scope IN ('department', 'agent', 'contract')),
    scope_id      TEXT NOT NULL,
    label         TEXT NOT NULL DEFAULT '',
    office_id     TEXT NOT NULL DEFAULT '',
    agent_id      TEXT NOT NULL DEFAULT '',
    period_start  TIMESTAMPTZ NOT NULL,
    cap_usd       DOUBLE PRECISION NOT NULL DEFAULT 0,
    spent_usd     DOUBLE PRECISION NOT NULL DEFAULT 0,
    needed_usd    DOUBLE PRECISION NOT NULL DEFAULT 0,
    suggested_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
    extra_usd     DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (extra_usd >= 0),
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'denied')),
    resolved_by   TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at   TIMESTAMPTZ,
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS budget_overage_open_idx ON budget_overage_requests (org_id, status, created_at);

DO $$
BEGIN
    ALTER TABLE budget_overage_requests ENABLE ROW LEVEL SECURITY;
    ALTER TABLE budget_overage_requests FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON budget_overage_requests;
    CREATE POLICY tenant_isolation ON budget_overage_requests
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON budget_overage_requests TO app_user;
    END IF;
END
$$;
