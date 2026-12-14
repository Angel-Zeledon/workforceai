-- "Crear un agente": drafts of agents written in plain words by a leader (or proposed by an employee) and the ones imported from
-- other platforms (internal/agentbuilder, internal/agentimport).
--   A draft is a DESCRIPTION, not an agent: it becomes one only when the leader of the department creates it (or approves the
--   employee's proposal, never the proposer) through the normal hiring path; the agent is born held in test and goes through the
--   ficha, the promotion path and the mandatory evaluations. `status` 'creating' is the claim of the one request that is doing it.
--   spec        what the person described (texts, starters, folder ids, tools chosen among those the department allows, level).
--   knowledge   files of the original platform to upload by hand (checklist). proposed_connections: actions that only an
--   administrator may turn into connections (never enabled by the import). unmapped / findings: the report of the import.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS agent_builder_drafts (
    org_id               TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id                   TEXT NOT NULL,
    office_id            TEXT NOT NULL DEFAULT '',
    origin               TEXT NOT NULL DEFAULT 'builder' CHECK (char_length(origin) <= 40),
    status               TEXT NOT NULL CHECK (status IN ('draft', 'proposed', 'rejected', 'creating', 'created')),
    spec                 JSONB NOT NULL DEFAULT '{}',
    knowledge            JSONB NOT NULL DEFAULT '[]',
    proposed_connections JSONB NOT NULL DEFAULT '[]',
    unmapped             JSONB NOT NULL DEFAULT '[]',
    findings             JSONB NOT NULL DEFAULT '[]',
    created_by           TEXT NOT NULL DEFAULT '',
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    proposed_by          TEXT NOT NULL DEFAULT '',
    proposed_at          TIMESTAMPTZ,
    decided_by           TEXT NOT NULL DEFAULT '',
    decided_at           TIMESTAMPTZ,
    note                 TEXT NOT NULL DEFAULT '' CHECK (char_length(note) <= 2000),
    agent_id             TEXT NOT NULL DEFAULT '',
    previews             INT  NOT NULL DEFAULT 0,
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS agent_builder_drafts_office_idx ON agent_builder_drafts (org_id, office_id, created_at DESC);

DO $$
BEGIN
    ALTER TABLE agent_builder_drafts ENABLE ROW LEVEL SECURITY;
    ALTER TABLE agent_builder_drafts FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON agent_builder_drafts;
    CREATE POLICY tenant_isolation ON agent_builder_drafts
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON agent_builder_drafts TO app_user;
    END IF;
END
$$;
