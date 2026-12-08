-- Department help desk, «Ventanilla»: the questions people ask a department.
--   desk_questions  one row per question: who asked (the department sees it, other askers never), the status
--                   (answered_agent | escalated | answered_person), the answer, the NAMES of the cited documents,
--                   and whether the department marked the agent's answer as wrong (and the test case it became).
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS desk_questions (
    org_id           TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id               TEXT NOT NULL,
    office_id        TEXT NOT NULL,
    asker_id         TEXT NOT NULL,
    asker_name       TEXT NOT NULL DEFAULT '',
    question         TEXT NOT NULL,
    status           TEXT NOT NULL CHECK (status IN ('answered_agent', 'escalated', 'answered_person')),
    reason           TEXT NOT NULL DEFAULT '',
    answer           TEXT NOT NULL DEFAULT '',
    cites            TEXT[] NOT NULL DEFAULT '{}',
    agent_id         TEXT NOT NULL DEFAULT '',
    answered_by      TEXT NOT NULL DEFAULT '',
    answered_by_name TEXT NOT NULL DEFAULT '',
    wrong            BOOLEAN NOT NULL DEFAULT false,
    wrong_note       TEXT NOT NULL DEFAULT '',
    case_id          TEXT NOT NULL DEFAULT '',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    answered_at      TIMESTAMPTZ,
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS desk_questions_office_idx ON desk_questions (org_id, office_id, created_at DESC);
CREATE INDEX IF NOT EXISTS desk_questions_asker_idx ON desk_questions (org_id, asker_id, created_at DESC);
CREATE INDEX IF NOT EXISTS desk_questions_open_idx ON desk_questions (org_id, status, created_at) WHERE status = 'escalated';

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['desk_questions']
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
