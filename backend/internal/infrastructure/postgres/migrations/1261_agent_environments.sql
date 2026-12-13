-- Entornos y promoción (ALM): an agent goes draft -> test -> production, and every step towards production is a recorded
-- change with its diff, who asked, who approved and what was checked.
--
-- agent_env_pointers: the version (and the fingerprint of its configuration) that test and production hold.
-- agent_promotions:   every move (send to test, request to production, rollback) with its status, diff, gate and override.
-- promotion_requirements: "this evaluation set must reach this score" for the agents of a department and below; they go
--   down the tree (the strictest wins).
-- agent_env_bindings: the connection a connector slot of an agent uses in each environment.
--
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.
-- Down: backend/migrations/down/1261_agent_environments_down.sql.

CREATE TABLE IF NOT EXISTS agent_env_pointers (
    org_id       TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    agent_id     TEXT NOT NULL,
    env          TEXT NOT NULL CHECK (env IN ('test', 'production')),
    version      INT  NOT NULL,
    config_hash  TEXT NOT NULL,
    promotion_id TEXT NOT NULL DEFAULT '',
    set_by       TEXT NOT NULL DEFAULT '',
    set_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, agent_id, env)
);

CREATE TABLE IF NOT EXISTS agent_promotions (
    org_id          TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id              TEXT NOT NULL,
    agent_id        TEXT NOT NULL,
    office_id       TEXT NOT NULL DEFAULT '',
    kind            TEXT NOT NULL CHECK (kind IN ('promote', 'rollback')),
    from_env        TEXT NOT NULL,
    to_env          TEXT NOT NULL CHECK (to_env IN ('test', 'production')),
    version         INT  NOT NULL,
    config_hash     TEXT NOT NULL,
    base_version    INT  NOT NULL DEFAULT 0,
    applied_version INT  NOT NULL DEFAULT 0,
    applied_hash    TEXT NOT NULL DEFAULT '',
    partial         BOOLEAN NOT NULL DEFAULT false,
    author          TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL CHECK (status IN ('pending', 'applied', 'rejected', 'cancelled', 'superseded')),
    note            TEXT NOT NULL DEFAULT '',
    requested_by    TEXT NOT NULL,
    requested_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_by      TEXT NOT NULL DEFAULT '',
    decided_at      TIMESTAMPTZ,
    decision_note   TEXT NOT NULL DEFAULT '',
    override        BOOLEAN NOT NULL DEFAULT false,
    override_reason TEXT NOT NULL DEFAULT '',
    gate            JSONB,
    diff            JSONB NOT NULL DEFAULT '[]',
    bindings        JSONB NOT NULL DEFAULT '[]',
    PRIMARY KEY (org_id, id),
    -- an override always carries its written reason
    CONSTRAINT agent_promotions_override_reason CHECK (NOT override OR char_length(override_reason) >= 15)
);
CREATE INDEX IF NOT EXISTS agent_promotions_agent_idx ON agent_promotions (org_id, agent_id, requested_at DESC);
CREATE INDEX IF NOT EXISTS agent_promotions_status_idx ON agent_promotions (org_id, status, requested_at);
-- at most ONE request waiting per agent, whatever the replicas do
CREATE UNIQUE INDEX IF NOT EXISTS agent_promotions_one_pending ON agent_promotions (org_id, agent_id) WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS promotion_requirements (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id         TEXT NOT NULL,
    office_id  TEXT NOT NULL,
    set_id     TEXT NOT NULL,
    min_score  INT  NOT NULL CHECK (min_score BETWEEN 1 AND 100),
    note       TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id),
    UNIQUE (org_id, office_id, set_id)
);

CREATE TABLE IF NOT EXISTS agent_env_bindings (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    agent_id      TEXT NOT NULL,
    env           TEXT NOT NULL CHECK (env IN ('test', 'production')),
    connector     TEXT NOT NULL CHECK (char_length(connector) BETWEEN 1 AND 80),
    connection_id TEXT NOT NULL,
    set_by        TEXT NOT NULL DEFAULT '',
    set_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, agent_id, env, connector)
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['agent_env_pointers', 'agent_promotions', 'promotion_requirements', 'agent_env_bindings']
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
        GRANT SELECT, INSERT, UPDATE, DELETE ON agent_env_pointers, promotion_requirements, agent_env_bindings TO app_user;
        -- a promotion is never deleted: it is the record
        GRANT SELECT, INSERT, UPDATE ON agent_promotions TO app_user;
        REVOKE DELETE ON agent_promotions FROM app_user;
    END IF;
END
$$;
