-- "Prueba de empleado": the owner's own test cases for an agent (what they would ask, what a good result must contain,
-- what it must never do) and the record of every finished test (docs/architecture/employee-test.md).
--   employee_test_cases  editable and deletable; the application caps them per agent and bounds their size.
--   employee_test_runs   append-only: one row per finished test, with a copy of every case and its result
--                        (verdict, one-sentence reason, answer, what the agent "would have done"). Deleting a case or
--                        editing it never rewrites history. The trust ladder reads the newest complete one as evidence.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS employee_test_cases (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id         TEXT NOT NULL,
    agent_id   TEXT NOT NULL,
    title      TEXT NOT NULL DEFAULT '' CHECK (char_length(title) <= 120),
    prompt     TEXT NOT NULL CHECK (char_length(prompt) BETWEEN 1 AND 4000),
    must       TEXT NOT NULL DEFAULT '' CHECK (char_length(must) <= 2000),
    must_not   TEXT NOT NULL DEFAULT '' CHECK (char_length(must_not) <= 2000),
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS employee_test_cases_agent_idx ON employee_test_cases (org_id, agent_id, created_at);

CREATE TABLE IF NOT EXISTS employee_test_runs (
    org_id       TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id           TEXT NOT NULL,
    agent_id     TEXT NOT NULL,
    status       TEXT NOT NULL CHECK (status IN ('done', 'incomplete')),
    total        INT  NOT NULL DEFAULT 0,
    passed       INT  NOT NULL DEFAULT 0,
    failed       INT  NOT NULL DEFAULT 0,
    unfinished   INT  NOT NULL DEFAULT 0,
    score        INT  NOT NULL DEFAULT 0 CHECK (score BETWEEN 0 AND 100),
    estimate_usd NUMERIC(12,6) NOT NULL DEFAULT 0,
    cap_usd      NUMERIC(12,6) NOT NULL DEFAULT 0,
    cost_usd     NUMERIC(12,6) NOT NULL DEFAULT 0,
    results      JSONB NOT NULL DEFAULT '[]',
    created_by   TEXT NOT NULL DEFAULT '',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS employee_test_runs_agent_idx ON employee_test_runs (org_id, agent_id, finished_at DESC);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['employee_test_cases', 'employee_test_runs']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
                 USING      (org_id = app_current_org())
                 WITH CHECK (org_id = app_current_org())', t);
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON employee_test_cases TO app_user;
        GRANT SELECT, INSERT ON employee_test_runs TO app_user;
        REVOKE UPDATE, DELETE ON employee_test_runs FROM app_user;
    END IF;
END
$$;
