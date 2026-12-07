-- Who answers for each agent (Agent 365 / Entra Agent ID: "who is responsible for this agent?"). Not the same as
-- agent_access.owner (who may use it): the responsible is one person of the company, set when the agent is hired and
-- changed only by the direction or the leader of the agent's office. When that person leaves, stops leading the office
-- or is removed, the application shows the agent as "without a responsible" (computed, nothing is deleted here).
--   lead_at_assign  the person led the office (or was an admin) when assigned: losing that leaves the agent unowned.
-- Existing agents get the leader of their office or, if there is none, the owner of the organization.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS agent_responsible (
    org_id         TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    agent_id       TEXT NOT NULL,
    user_id        TEXT NOT NULL,
    lead_at_assign BOOLEAN NOT NULL DEFAULT false,
    assigned_by    TEXT NOT NULL DEFAULT '',
    assigned_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, agent_id)
);
CREATE INDEX IF NOT EXISTS agent_responsible_user_idx ON agent_responsible (org_id, user_id);

ALTER TABLE agent_responsible ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_responsible FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON agent_responsible;
CREATE POLICY tenant_isolation ON agent_responsible USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON agent_responsible TO app_user;
    END IF;
END
$$;

-- Backfill (the migration role bypasses RLS; the insert names org_id explicitly).
INSERT INTO agent_responsible (org_id, agent_id, user_id, lead_at_assign, assigned_by)
SELECT x.org_id, x.id, x.uid, true, 'migration'
  FROM (
    SELECT a.org_id, a.id,
           COALESCE(
               (SELECT min(m.user_id) FROM office_members m
                 WHERE m.org_id = a.org_id AND m.role = 'lead' AND m.office_id = COALESCE(j.department_id, '')),
               (SELECT min(ms.user_id) FROM memberships ms WHERE ms.org_id = a.org_id AND ms.role = 'owner')) AS uid
      FROM agents a
      LEFT JOIN agent_jobs j ON j.org_id = a.org_id AND j.agent_id = a.id
  ) x
 WHERE x.uid IS NOT NULL
ON CONFLICT (org_id, agent_id) DO NOTHING;
