-- "Ficha del agente" (intake): the record a corporation keeps of an agent: purpose, data categories it uses, who approved
-- it (or that it was registered, when low risk) and at which risk. The systems and the outside actions are derived from the connections and are
-- not stored; only the fingerprint of what was approved is (a later change re-opens the review). An agent without a row
-- is one from before the ficha ("ficha pendiente") and keeps working; `legacy` keeps an agent working while its first
-- ficha is in review.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS agent_intake (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    agent_id      TEXT NOT NULL,
    purpose       TEXT NOT NULL DEFAULT '',
    data          JSONB NOT NULL DEFAULT '[]',
    status        TEXT NOT NULL DEFAULT 'pending',
    legacy        BOOLEAN NOT NULL DEFAULT false,
    registered    BOOLEAN NOT NULL DEFAULT false,
    self_approved BOOLEAN NOT NULL DEFAULT false,
    fingerprint   TEXT NOT NULL DEFAULT '',
    level         TEXT NOT NULL DEFAULT '',
    route         TEXT NOT NULL DEFAULT '',
    review_reason TEXT NOT NULL DEFAULT '',
    created_by    TEXT NOT NULL DEFAULT '',
    submitted_by  TEXT NOT NULL DEFAULT '',
    submitted_at  TIMESTAMPTZ,
    decided_by    TEXT NOT NULL DEFAULT '',
    decided_at    TIMESTAMPTZ,
    decision_note TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, agent_id)
);
CREATE INDEX IF NOT EXISTS agent_intake_status_idx ON agent_intake (org_id, status);

ALTER TABLE agent_intake ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_intake FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON agent_intake;
CREATE POLICY tenant_isolation ON agent_intake USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON agent_intake TO app_user;
    END IF;
END
$$;
