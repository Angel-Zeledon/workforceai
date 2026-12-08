-- Exceptional access to a private department (acceso excepcional): requested with a reason by someone of compliance,
-- approved by a SECOND person (compliance or direction of the business), time-limited (default 72 h), audited and
-- visible to the department leader afterwards. Rows are never deleted: they are the record.
-- Down: backend/migrations/down/1051_exceptional_access_down.sql.

CREATE TABLE IF NOT EXISTS exceptional_access (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id            TEXT NOT NULL,
    office_id     TEXT NOT NULL,
    office_name   TEXT NOT NULL DEFAULT '',
    requested_by  TEXT NOT NULL,
    reason        TEXT NOT NULL CHECK (char_length(reason) BETWEEN 10 AND 600),
    hours         INT  NOT NULL CHECK (hours BETWEEN 1 AND 168),
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'denied', 'revoked')),
    requested_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_by    TEXT NOT NULL DEFAULT '',
    decided_at    TIMESTAMPTZ,
    decision_note TEXT NOT NULL DEFAULT '' CHECK (char_length(decision_note) <= 600),
    expires_at    TIMESTAMPTZ,
    PRIMARY KEY (org_id, id),
    CHECK (decided_by <> requested_by)
);
CREATE INDEX IF NOT EXISTS exceptional_access_office_idx ON exceptional_access (org_id, office_id, requested_at DESC);

ALTER TABLE exceptional_access ENABLE ROW LEVEL SECURITY;
ALTER TABLE exceptional_access FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON exceptional_access;
CREATE POLICY tenant_isolation ON exceptional_access
    USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE ON exceptional_access TO app_user;
        REVOKE DELETE ON exceptional_access FROM app_user;
    END IF;
END
$$;
