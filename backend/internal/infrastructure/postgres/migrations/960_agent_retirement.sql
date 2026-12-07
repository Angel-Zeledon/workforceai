-- Retiring an agent («dar de baja», P8). The agent row stays (agents.state = 'retired': the stores leave it out of every
-- normal listing and never overwrite that state); this table keeps what was decided so it can be listed under
-- «Dados de baja» and rehired with its configuration and archived memory.
--   memory_choice  archive | handover | delete       tasks_choice  cancel | reassign
--   memory_skipped a deletion was asked for but a legal hold covered the memory: it was archived instead
--   position_id    the position it held (freed on retirement; the rehire tries to give it back)
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS agent_retirements (
    org_id          TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    agent_id        TEXT NOT NULL,
    retired_by      TEXT NOT NULL DEFAULT '',
    retired_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    reason          TEXT NOT NULL DEFAULT '',
    memory_choice   TEXT NOT NULL DEFAULT 'archive',
    memory_to       TEXT NOT NULL DEFAULT '',
    memory_skipped  BOOLEAN NOT NULL DEFAULT false,
    tasks_choice    TEXT NOT NULL DEFAULT 'cancel',
    tasks_to        TEXT NOT NULL DEFAULT '',
    tasks_cancelled INT NOT NULL DEFAULT 0,
    tasks_moved     INT NOT NULL DEFAULT 0,
    position_id     TEXT NOT NULL DEFAULT '',
    office_id       TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (org_id, agent_id)
);

ALTER TABLE agent_retirements ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_retirements FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON agent_retirements;
CREATE POLICY tenant_isolation ON agent_retirements USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON agent_retirements TO app_user;
    END IF;
END
$$;
