-- Employee training with a completion record (constancia de formación) instead of an exam. One row per person, module
-- and module version: the record a company keeps for compliance (e.g. AI literacy, art. 4 of the EU AI Act).
--   from_version  0 for a full completion; otherwise the version the person had completed before, when the row is the
--                 review of what changed in a new version.
-- Append-only (nobody updates or deletes a record). Additive and idempotent. Tenant isolation as in 840_academy.sql.
-- Down: backend/migrations/down/1090_academy_training_down.sql.

CREATE TABLE IF NOT EXISTS academy_training_records (
    org_id       TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id      TEXT NOT NULL,
    module       TEXT NOT NULL CHECK (char_length(module) BETWEEN 1 AND 60),
    version      INT  NOT NULL CHECK (version >= 1),
    from_version INT  NOT NULL DEFAULT 0 CHECK (from_version >= 0),
    completed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, user_id, module, version)
);
CREATE INDEX IF NOT EXISTS academy_training_org_idx ON academy_training_records (org_id, module, version);

ALTER TABLE academy_training_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE academy_training_records FORCE  ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON academy_training_records;
CREATE POLICY tenant_isolation ON academy_training_records
    USING      (org_id = app_current_org())
    WITH CHECK (org_id = app_current_org());

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT ON academy_training_records TO app_user;
        REVOKE UPDATE, DELETE ON academy_training_records FROM app_user;
    END IF;
END
$$;
