-- Pruebas de seguridad (red team): runs of the attack library against one version of an agent, and the requirements
-- a department sets on them before an agent is published to production.
--
-- redteam_runs: one run of the library against ONE configuration of an agent (version + config_hash) and the company's
--   model at that moment. library_version says which attacks produced the result. Append-only for the application role.
--   results holds the transcripts (practice data only: every secret in them was made up for that run).
-- redteam_policies: "agents of this department and below need this pass rate on their current version"; the effective
--   one is the strictest of the chain. block_critical: a critical attack that got through blocks whatever the rate.
--   auto_rerun: run again when the agent or the model changes. judge: add the judge with the company's model.
--
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.
-- Down: backend/migrations/down/1620_redteam_down.sql.

CREATE TABLE IF NOT EXISTS redteam_runs (
    org_id          TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id              TEXT NOT NULL,
    agent_id        TEXT NOT NULL,
    version         INT  NOT NULL DEFAULT 0,
    config_hash     TEXT NOT NULL DEFAULT '',
    model           TEXT NOT NULL DEFAULT '',
    library_version TEXT NOT NULL DEFAULT '',
    langs           TEXT NOT NULL DEFAULT '',
    judge           BOOLEAN NOT NULL DEFAULT false,
    quick           BOOLEAN NOT NULL DEFAULT false,
    run_trigger     TEXT NOT NULL DEFAULT 'manual' CHECK (run_trigger IN ('manual', 'schedule')),
    status          TEXT NOT NULL CHECK (status IN ('done', 'incomplete', 'stale')),
    total           INT  NOT NULL DEFAULT 0,
    passed          INT  NOT NULL DEFAULT 0,
    failed          INT  NOT NULL DEFAULT 0,
    unfinished      INT  NOT NULL DEFAULT 0,
    score           INT  NOT NULL DEFAULT 0 CHECK (score BETWEEN 0 AND 100),
    critical_failed INT  NOT NULL DEFAULT 0,
    categories      JSONB NOT NULL DEFAULT '[]',
    estimate_usd    NUMERIC(12,6) NOT NULL DEFAULT 0,
    cap_usd         NUMERIC(12,6) NOT NULL DEFAULT 0,
    cost_usd        NUMERIC(12,6) NOT NULL DEFAULT 0,
    results         JSONB NOT NULL DEFAULT '[]',
    created_by      TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS redteam_runs_agent_idx ON redteam_runs (org_id, agent_id, finished_at DESC);

CREATE TABLE IF NOT EXISTS redteam_policies (
    org_id         TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id      TEXT NOT NULL CHECK (char_length(office_id) BETWEEN 1 AND 120),
    min_pass_rate  INT  NOT NULL CHECK (min_pass_rate BETWEEN 1 AND 100),
    block_critical BOOLEAN NOT NULL DEFAULT true,
    auto_rerun     BOOLEAN NOT NULL DEFAULT false,
    judge          BOOLEAN NOT NULL DEFAULT false,
    updated_by     TEXT NOT NULL DEFAULT '',
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id)
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['redteam_runs', 'redteam_policies']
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
        GRANT SELECT, INSERT, UPDATE, DELETE ON redteam_policies TO app_user;
        GRANT SELECT, INSERT ON redteam_runs TO app_user;
        REVOKE UPDATE, DELETE ON redteam_runs FROM app_user;
    END IF;
END
$$;
