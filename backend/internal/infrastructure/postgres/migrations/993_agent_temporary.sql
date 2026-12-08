-- "Ayudantes temporales": an agent hired for a peak (month-end close, a campaign) with an end date (internal/tenure).
--   ends_on     the last day it works (a date; it is over from the start of the next day, UTC)
--   notice_at   when the responsible and the leader were told it ends soon (null = not yet)
--   ended_at    when it stopped taking new work (null = still working); in_progress is what it had in hand then
--   extensions  how many times the end was moved
-- The agent itself, its files and its history stay where they are: ending a stay never deletes anything.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS agent_temporary (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    agent_id    TEXT NOT NULL,
    ends_on     DATE NOT NULL,
    hired_by    TEXT NOT NULL DEFAULT '',
    hired_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    extensions  INT  NOT NULL DEFAULT 0 CHECK (extensions >= 0),
    notice_at   TIMESTAMPTZ,
    ended_at    TIMESTAMPTZ,
    in_progress JSONB NOT NULL DEFAULT '[]',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, agent_id)
);
CREATE INDEX IF NOT EXISTS agent_temporary_ends_idx ON agent_temporary (org_id, ends_on);

ALTER TABLE agent_temporary ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_temporary FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON agent_temporary;
CREATE POLICY tenant_isolation ON agent_temporary USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON agent_temporary TO app_user;
    END IF;
END
$$;
