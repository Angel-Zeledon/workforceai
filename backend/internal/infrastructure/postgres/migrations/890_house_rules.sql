-- "Cómo trabajamos": the instructions every agent of the company follows (company layer: ref '') and the ones of each
-- department (office layer: ref = the office id). Every save is a new row, so the history (who, when, what) is the
-- table itself; going back to an earlier version inserts a new row that copies it (restored_from). The current text of
-- a layer is its highest version. Who may write is decided by the application (offices model).
--
-- Idempotent. Tenant isolation follows 202_rls_policies.sql.
-- Down: backend/migrations/down/890_house_rules_down.sql.
CREATE TABLE IF NOT EXISTS house_rules_versions (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    scope         TEXT NOT NULL CHECK (scope IN ('company', 'office')),
    ref           TEXT NOT NULL DEFAULT '',
    version       INT  NOT NULL CHECK (version >= 1),
    id            TEXT NOT NULL,
    body          TEXT NOT NULL DEFAULT '' CHECK (char_length(body) <= 4000),
    author_id     TEXT NOT NULL DEFAULT '',
    author_name   TEXT NOT NULL DEFAULT '',
    restored_from INT  NOT NULL DEFAULT 0,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, scope, ref, version),
    CHECK ((scope = 'company' AND ref = '') OR (scope = 'office' AND ref <> ''))
);

DO $$
BEGIN
    ALTER TABLE house_rules_versions ENABLE ROW LEVEL SECURITY;
    ALTER TABLE house_rules_versions FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON house_rules_versions;
    CREATE POLICY tenant_isolation ON house_rules_versions
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT ON house_rules_versions TO app_user;
    END IF;
END
$$;
