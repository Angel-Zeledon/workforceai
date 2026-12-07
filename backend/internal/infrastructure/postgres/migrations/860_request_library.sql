-- "Biblioteca de pedidos": ready-to-use requests with blanks ({{cliente}}, {{mes}}) that a lead publishes for a
-- department, direction for the company (office_id = 'general') or any department, and that each person keeps for
-- themselves (status 'private') or proposes to the lead ('proposed'). The use counter tells the lead which ones work.
-- Who may see an item (members of a private office only) is decided by the application with the offices model.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS request_library (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id         TEXT NOT NULL,
    title      TEXT NOT NULL CHECK (char_length(title) BETWEEN 1 AND 120),
    body       TEXT NOT NULL CHECK (char_length(body) BETWEEN 1 AND 4000),
    office_id  TEXT NOT NULL DEFAULT '',
    agent_id   TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL CHECK (status IN ('private', 'proposed', 'published', 'archived')),
    author     TEXT NOT NULL DEFAULT '',
    uses       INT  NOT NULL DEFAULT 0 CHECK (uses >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS request_library_office_idx ON request_library (org_id, office_id, status);

DO $$
BEGIN
    ALTER TABLE request_library ENABLE ROW LEVEL SECURITY;
    ALTER TABLE request_library FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON request_library;
    CREATE POLICY tenant_isolation ON request_library
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON request_library TO app_user;
    END IF;
END
$$;
