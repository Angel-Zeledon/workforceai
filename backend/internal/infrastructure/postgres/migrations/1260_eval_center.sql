-- Centro de evaluaciones: sets of cases (exact facts, forbidden texts, sources, a rubric judged by a model) that a
-- department writes once and runs in batch against its agents, and the append-only history of those runs.
--
-- eval_sets: one set of ONE department (office_id; 'general' = the whole company). agent_id is set when the set was
--   written for a single agent. revision grows with every edit: a run is evidence only for the revision it ran.
-- eval_runs: one batch run of a set against ONE configuration of an agent (version + config_hash, the fingerprint of the
--   snapshot of agenthistory). Append-only for the application role.
--
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.
-- Down: backend/migrations/down/1260_eval_center_down.sql.

CREATE TABLE IF NOT EXISTS eval_sets (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id          TEXT NOT NULL,
    office_id   TEXT NOT NULL CHECK (char_length(office_id) BETWEEN 1 AND 120),
    agent_id    TEXT NOT NULL DEFAULT '',
    name        TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 120),
    description TEXT NOT NULL DEFAULT '',
    cases       JSONB NOT NULL DEFAULT '[]',
    revision    INT  NOT NULL DEFAULT 1 CHECK (revision >= 1),
    created_by  TEXT NOT NULL DEFAULT '',
    updated_by  TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS eval_sets_office_idx ON eval_sets (org_id, office_id);

CREATE TABLE IF NOT EXISTS eval_runs (
    org_id       TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id           TEXT NOT NULL,
    set_id       TEXT NOT NULL,
    set_name     TEXT NOT NULL DEFAULT '',
    set_revision INT  NOT NULL DEFAULT 1,
    set_office   TEXT NOT NULL DEFAULT '',
    agent_id     TEXT NOT NULL,
    version      INT  NOT NULL DEFAULT 0,
    config_hash  TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL CHECK (status IN ('done', 'incomplete', 'stale')),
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
CREATE INDEX IF NOT EXISTS eval_runs_agent_idx ON eval_runs (org_id, agent_id, finished_at DESC);
CREATE INDEX IF NOT EXISTS eval_runs_set_idx ON eval_runs (org_id, set_id, finished_at DESC);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['eval_sets', 'eval_runs']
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
        GRANT SELECT, INSERT, UPDATE, DELETE ON eval_sets TO app_user;
        GRANT SELECT, INSERT ON eval_runs TO app_user;
        REVOKE UPDATE, DELETE ON eval_runs FROM app_user;
    END IF;
END
$$;
