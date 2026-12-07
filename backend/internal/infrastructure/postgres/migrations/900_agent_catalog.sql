-- "Catálogo de agentes de la empresa": agents a department proposes to share with the others, reviewed by the
-- direction and published only when their employee test passed (internal/agentcatalog).
--   One row per proposal/publication of a source agent. `fingerprint` is the configuration that was reviewed;
--   `uses` lists the departments that took the agent (a new agent of the same role is hired there: no memory or
--   files travel). The "in review" state is computed on read, never stored.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS agent_catalog_entries (
    org_id          TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id              TEXT NOT NULL,
    source_agent_id TEXT NOT NULL,
    source_role     TEXT NOT NULL DEFAULT '',
    name            TEXT NOT NULL DEFAULT '',
    title           TEXT NOT NULL DEFAULT '',
    summary         TEXT NOT NULL DEFAULT '' CHECK (char_length(summary) <= 2000),
    office_id       TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL CHECK (status IN ('pending', 'published', 'rejected', 'withdrawn')),
    fingerprint     TEXT NOT NULL DEFAULT '',
    test_run_id     TEXT NOT NULL DEFAULT '',
    test_score      INT  NOT NULL DEFAULT 0 CHECK (test_score BETWEEN 0 AND 100),
    test_passed     INT  NOT NULL DEFAULT 0,
    test_total      INT  NOT NULL DEFAULT 0,
    test_at         TIMESTAMPTZ,
    proposed_by     TEXT NOT NULL DEFAULT '',
    proposed_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_by      TEXT NOT NULL DEFAULT '',
    decided_at      TIMESTAMPTZ,
    note            TEXT NOT NULL DEFAULT '' CHECK (char_length(note) <= 2000),
    uses            JSONB NOT NULL DEFAULT '[]',
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS agent_catalog_entries_agent_idx ON agent_catalog_entries (org_id, source_agent_id);
-- one live entry (pending or published) per source agent
CREATE UNIQUE INDEX IF NOT EXISTS agent_catalog_entries_live_uq ON agent_catalog_entries (org_id, source_agent_id)
    WHERE status IN ('pending', 'published');

DO $$
BEGIN
    ALTER TABLE agent_catalog_entries ENABLE ROW LEVEL SECURITY;
    ALTER TABLE agent_catalog_entries FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON agent_catalog_entries;
    CREATE POLICY tenant_isolation ON agent_catalog_entries
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON agent_catalog_entries TO app_user;
    END IF;
END
$$;
