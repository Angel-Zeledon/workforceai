-- External agents: the agents a corporation built on other platforms (Copilot Studio, Agentforce, Bedrock, Vertex,
-- in-house), registered in a department so they are governed, audited and paid for here. The ficha (purpose, data,
-- outside actions, level of risk, approval) follows the rules of agent_intake; the secret of the endpoint is sealed by the
-- vault and never leaves the server; `killed` is the kill switch and `paused` the pause.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS external_agents (
    org_id            TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id                TEXT NOT NULL,
    office_id         TEXT NOT NULL,
    name              TEXT NOT NULL,
    platform          TEXT NOT NULL DEFAULT '',
    purpose           TEXT NOT NULL DEFAULT '',
    owner_id          TEXT NOT NULL DEFAULT '',
    owner_name        TEXT NOT NULL DEFAULT '',
    endpoint_type     TEXT NOT NULL CHECK (endpoint_type IN ('a2a', 'mcp', 'webhook')),
    endpoint_url      TEXT NOT NULL DEFAULT '',
    card_url          TEXT NOT NULL DEFAULT '',
    tool              TEXT NOT NULL DEFAULT '',
    auth_kind         TEXT NOT NULL DEFAULT 'none' CHECK (auth_kind IN ('none', 'bearer', 'header')),
    auth_header       TEXT NOT NULL DEFAULT '',
    secret            BYTEA,
    data              JSONB NOT NULL DEFAULT '[]',
    actions           JSONB NOT NULL DEFAULT '[]',
    skills            JSONB NOT NULL DEFAULT '[]',
    status            TEXT NOT NULL DEFAULT 'pending',
    level             TEXT NOT NULL DEFAULT '',
    route             TEXT NOT NULL DEFAULT '',
    registered        BOOLEAN NOT NULL DEFAULT false,
    self_approved     BOOLEAN NOT NULL DEFAULT false,
    fingerprint       TEXT NOT NULL DEFAULT '',
    review_reason     TEXT NOT NULL DEFAULT '',
    cost_per_call_usd DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (cost_per_call_usd >= 0),
    monthly_cap_usd   DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (monthly_cap_usd >= 0),
    cap_mode          TEXT NOT NULL DEFAULT 'approve' CHECK (cap_mode IN ('warn', 'approve', 'stop')),
    paused            BOOLEAN NOT NULL DEFAULT false,
    paused_by         TEXT NOT NULL DEFAULT '',
    killed            BOOLEAN NOT NULL DEFAULT false,
    killed_by         TEXT NOT NULL DEFAULT '',
    killed_at         TIMESTAMPTZ,
    created_by        TEXT NOT NULL DEFAULT '',
    submitted_by      TEXT NOT NULL DEFAULT '',
    submitted_at      TIMESTAMPTZ,
    decided_by        TEXT NOT NULL DEFAULT '',
    decided_at        TIMESTAMPTZ,
    decision_note     TEXT NOT NULL DEFAULT '',
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS external_agents_office_idx ON external_agents (org_id, office_id);

DO $$
BEGIN
    ALTER TABLE external_agents ENABLE ROW LEVEL SECURITY;
    ALTER TABLE external_agents FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON external_agents;
    CREATE POLICY tenant_isolation ON external_agents
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON external_agents TO app_user;
    END IF;
END
$$;
