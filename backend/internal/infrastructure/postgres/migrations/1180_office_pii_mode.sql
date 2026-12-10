-- Personal data of one department: what the agents do with national and bank identifiers (RFC, CURP, IBAN, CLABE...).
--   mask    (default, also when there is no row) they never reach the model; the answer gets the real values back
--   strict  they never reach the model and the answer keeps the markers
--   allow   the department's task needs them as they are (payroll): nothing is hidden
-- One row per department; who changed it and when is kept here, the old->new history in the audit log.
-- Additive and idempotent. Tenant isolation as in 840_academy.sql.
-- Down: backend/migrations/down/1180_office_pii_mode_down.sql.

CREATE TABLE IF NOT EXISTS office_pii_modes (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id  TEXT NOT NULL CHECK (char_length(office_id) BETWEEN 1 AND 120),
    mode       TEXT NOT NULL CHECK (mode IN ('mask', 'strict', 'allow')),
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id)
);

ALTER TABLE office_pii_modes ENABLE ROW LEVEL SECURITY;
ALTER TABLE office_pii_modes FORCE  ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON office_pii_modes;
CREATE POLICY tenant_isolation ON office_pii_modes
    USING      (org_id = app_current_org())
    WITH CHECK (org_id = app_current_org());

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE ON office_pii_modes TO app_user;
        REVOKE DELETE ON office_pii_modes FROM app_user;
    END IF;
END
$$;
