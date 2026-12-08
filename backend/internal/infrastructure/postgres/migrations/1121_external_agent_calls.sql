-- Every call through us to an external agent: the audit of what went in and what came out (summaries), who asked, what it
-- cost the department (cost_usd, charged only when the agent answered, so the cost can be charged back) and, for a call
-- that waits for a person, the full input (`payload`, dropped as soon as it is decided).
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS external_agent_calls (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id            TEXT NOT NULL,
    ext_id        TEXT NOT NULL,
    office_id     TEXT NOT NULL DEFAULT '',
    caller        TEXT NOT NULL DEFAULT '',
    caller_kind   TEXT NOT NULL DEFAULT 'person',
    on_behalf_of  TEXT NOT NULL DEFAULT '',
    caller_office TEXT NOT NULL DEFAULT '',
    skill         TEXT NOT NULL DEFAULT '',
    input         TEXT NOT NULL DEFAULT '',
    output        TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL CHECK (status IN ('ok', 'failed', 'denied', 'pending', 'rejected')),
    reason        TEXT NOT NULL DEFAULT '',
    cost_usd      DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (cost_usd >= 0),
    effect        BOOLEAN NOT NULL DEFAULT false,
    latency_ms    BIGINT NOT NULL DEFAULT 0,
    payload       TEXT NOT NULL DEFAULT '',
    decided_by    TEXT NOT NULL DEFAULT '',
    decision_note TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at   TIMESTAMPTZ,
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS external_agent_calls_agent_idx ON external_agent_calls (org_id, ext_id, created_at DESC);
CREATE INDEX IF NOT EXISTS external_agent_calls_office_idx ON external_agent_calls (org_id, office_id, created_at);
CREATE INDEX IF NOT EXISTS external_agent_calls_pending_idx ON external_agent_calls (org_id, status) WHERE status = 'pending';

DO $$
BEGIN
    ALTER TABLE external_agent_calls ENABLE ROW LEVEL SECURITY;
    ALTER TABLE external_agent_calls FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON external_agent_calls;
    CREATE POLICY tenant_isolation ON external_agent_calls
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON external_agent_calls TO app_user;
    END IF;
END
$$;
