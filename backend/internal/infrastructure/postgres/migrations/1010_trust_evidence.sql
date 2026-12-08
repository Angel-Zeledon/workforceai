-- Evidence for raising autonomy (docs/auditoria-negocio/modelo-de-trabajo.md, error 3):
--   trust_settings                 the organization's evidence rules: how many cases the acceptance test needs (never under
--                                  20), how many shadow tasks, and under how many seconds an approval counts as a rubber stamp.
--   employee_test_cases.source     where a case comes from: written by hand, or taken from an approved / rejected outcome
--                                  of the agent's own past work (one click); origin_ref is the approval it came from.
-- Additive and idempotent. Down: backend/migrations/down/1010_trust_evidence_down.sql.

CREATE TABLE IF NOT EXISTS trust_settings (
    org_id        TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    min_cases     INT NOT NULL DEFAULT 20 CHECK (min_cases >= 20 AND min_cases <= 500),
    shadow_tasks  INT NOT NULL DEFAULT 20 CHECK (shadow_tasks >= 10 AND shadow_tasks <= 500),
    hasty_seconds INT NOT NULL DEFAULT 5 CHECK (hasty_seconds >= 1 AND hasty_seconds <= 60),
    updated_by    TEXT NOT NULL DEFAULT '',
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE trust_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE trust_settings FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON trust_settings;
CREATE POLICY tenant_isolation ON trust_settings USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());

ALTER TABLE employee_test_cases ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'written' CHECK (source IN ('written', 'approved', 'rejected'));
ALTER TABLE employee_test_cases ADD COLUMN IF NOT EXISTS origin_ref TEXT NOT NULL DEFAULT '';
CREATE UNIQUE INDEX IF NOT EXISTS employee_test_cases_origin_idx ON employee_test_cases (org_id, agent_id, origin_ref) WHERE origin_ref <> '';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON trust_settings TO app_user;
    END IF;
END
$$;
