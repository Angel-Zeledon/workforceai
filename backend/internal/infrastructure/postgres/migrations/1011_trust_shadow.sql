-- Shadow mode (docs/auditoria-negocio/modelo-de-trabajo.md, error 3): for N tasks the agent proposes what it would do on its
-- own (in rehearsal: nothing external runs) and a person decides alone first, then sees the proposal and says whether they
-- coincide. The agreement is the evidence for raising autonomy.
--   trust_shadow_modes   the switch of one agent and the number of tasks asked for
--   trust_shadow_cases   one row per task: what was asked, the hidden proposal, the person's locked answer, the comparison.
--                        A task enters once per agent (source_key).
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1011_trust_shadow_down.sql.

CREATE TABLE IF NOT EXISTS trust_shadow_modes (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    agent_id   TEXT NOT NULL,
    enabled    BOOLEAN NOT NULL DEFAULT true,
    target     INT NOT NULL CHECK (target BETWEEN 1 AND 500),
    started_by TEXT NOT NULL DEFAULT '',
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    stopped_at TIMESTAMPTZ,
    PRIMARY KEY (org_id, agent_id)
);

CREATE TABLE IF NOT EXISTS trust_shadow_cases (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id          TEXT NOT NULL,
    agent_id    TEXT NOT NULL,
    source_key  TEXT NOT NULL,
    task_id     TEXT NOT NULL DEFAULT '',
    request_id  TEXT NOT NULL DEFAULT '',
    prompt      TEXT NOT NULL,
    proposal    JSONB NOT NULL DEFAULT '[]',
    summary     TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'answered', 'compared')),
    opened_at   TIMESTAMPTZ,
    answer      TEXT NOT NULL DEFAULT '',
    answered_by TEXT NOT NULL DEFAULT '',
    answered_at TIMESTAMPTZ,
    hasty       BOOLEAN NOT NULL DEFAULT false,
    agreed      BOOLEAN,
    compared_at TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id),
    UNIQUE (org_id, agent_id, source_key)
);
CREATE INDEX IF NOT EXISTS trust_shadow_cases_agent_idx ON trust_shadow_cases (org_id, agent_id, created_at DESC);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['trust_shadow_modes', 'trust_shadow_cases']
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
