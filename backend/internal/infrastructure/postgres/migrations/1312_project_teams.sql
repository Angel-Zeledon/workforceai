-- Cross-department project teams (docs/auditoria-negocio/estructura-y-personas.md #6): a team with its own members,
-- its own agents, its own memory (notes) and an END DATE. Access is the union of explicit memberships and never implicit:
-- being in a department puts nobody in a team, and the team does not open any department. When the team ends (or a person
-- leaves it) the access ends with it.
--   project_teams         the team; ends_at is mandatory (a project is for a time), owner_id answers for it.
--   project_team_members  who is in it (lead | member).
--   project_team_agents   the agents the team may use: each one granted by the leader of the agent's own department.
--   project_team_notes    the team's memory: read and written by its active members only.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1312_project_teams_down.sql.

CREATE TABLE IF NOT EXISTS project_teams (
    id          TEXT NOT NULL,
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name        TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 120),
    description TEXT NOT NULL DEFAULT '' CHECK (char_length(description) <= 600),
    owner_id    TEXT NOT NULL,
    starts_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    ends_at     TIMESTAMPTZ NOT NULL,
    closed_at   TIMESTAMPTZ,
    created_by  TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id),
    CONSTRAINT project_teams_dates CHECK (ends_at > starts_at)
);

CREATE TABLE IF NOT EXISTS project_team_members (
    org_id   TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    team_id  TEXT NOT NULL,
    user_id  TEXT NOT NULL,
    role     TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('lead', 'member')),
    added_by TEXT NOT NULL DEFAULT '',
    added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, team_id, user_id),
    FOREIGN KEY (org_id, team_id) REFERENCES project_teams (org_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS project_team_members_user_idx ON project_team_members (org_id, user_id);

CREATE TABLE IF NOT EXISTS project_team_agents (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    team_id    TEXT NOT NULL,
    agent_id   TEXT NOT NULL,
    granted_by TEXT NOT NULL DEFAULT '',
    granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, team_id, agent_id),
    FOREIGN KEY (org_id, team_id) REFERENCES project_teams (org_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS project_team_agents_agent_idx ON project_team_agents (org_id, agent_id);

CREATE TABLE IF NOT EXISTS project_team_notes (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id         TEXT NOT NULL,
    team_id    TEXT NOT NULL,
    text       TEXT NOT NULL CHECK (char_length(text) BETWEEN 1 AND 4000),
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id),
    FOREIGN KEY (org_id, team_id) REFERENCES project_teams (org_id, id) ON DELETE CASCADE
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['project_teams', 'project_team_members', 'project_team_agents', 'project_team_notes']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
                 USING      (org_id = app_current_org())
                 WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
        END IF;
    END LOOP;
END
$$;
