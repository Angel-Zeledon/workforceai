-- Marketing, comunicación y Dirección/PMO (docs/auditoria-negocio/departamentos/marketing-y-direccion.md, C2-C10):
-- one table for the working records of those areas. The kind says what a row is (claim, brand voice, editorial item,
-- agreement, key result, check-in, status report, board pack, AI-content register entry, budget capture...); the typed
-- content lives in data. What decides who sees a row is NOT in the data, it is in columns the database can enforce:
--   office_id        the department the row belongs to ('' = the whole company)
--   audience         a SEALED row (board pack): only the people named here read it. Empty = the office rule applies.
--   embargo_until    a press embargo: while it lasts only the members of the office read the row
-- Never deleted by the application (status 'archived' instead). Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS work_records (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id            TEXT NOT NULL,
    kind          TEXT NOT NULL CHECK (char_length(kind) BETWEEN 1 AND 40),
    office_id     TEXT NOT NULL DEFAULT '',
    parent_id     TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT '',
    audience      TEXT[] NOT NULL DEFAULT '{}',
    embargo       BOOLEAN NOT NULL DEFAULT false,
    embargo_until TIMESTAMPTZ,
    data          JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by    TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS work_records_kind_idx ON work_records (org_id, kind, created_at DESC);
CREATE INDEX IF NOT EXISTS work_records_parent_idx ON work_records (org_id, parent_id) WHERE parent_id <> '';

DO $$
BEGIN
    ALTER TABLE work_records ENABLE ROW LEVEL SECURITY;
    ALTER TABLE work_records FORCE ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON work_records;
    CREATE POLICY tenant_isolation ON work_records USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE ON work_records TO app_user;
        REVOKE DELETE ON work_records FROM app_user;
    END IF;
END
$$;
