-- Kinds of people (docs/auditoria-negocio/estructura-y-personas.md #8): employee, contractor, external (guest) and
-- auditor, each non-employee with a sponsor (the internal person who answers for them) and an end date. On the end date
-- the access ends by itself (internal/membership: the gate in front of every request, then a sweep that closes sessions,
-- takes the person out of offices and teams and tells the sponsor).
--   member_kinds  one row per person that is not a plain employee (no row = employee with no end date).
--   cleaned_at       when the sweep finished closing everything behind an ended access (NULL = not yet).
-- A non-employee without sponsor or without end date cannot exist: the CHECK says so, whatever the code does.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1310_member_kinds_down.sql.

CREATE TABLE IF NOT EXISTS member_kinds (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id     TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'employee' CHECK (kind IN ('employee', 'contractor', 'external', 'auditor')),
    sponsor_id  TEXT NOT NULL DEFAULT '',
    company     TEXT NOT NULL DEFAULT '' CHECK (char_length(company) <= 160),
    ends_at     TIMESTAMPTZ,
    notice_at   TIMESTAMPTZ,
    cleaned_at  TIMESTAMPTZ,
    updated_by  TEXT NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, user_id),
    CONSTRAINT member_kinds_sponsor_end CHECK (kind = 'employee' OR (sponsor_id <> '' AND sponsor_id <> user_id AND ends_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS member_kinds_ends_idx ON member_kinds (org_id, ends_at) WHERE ends_at IS NOT NULL;

DO $$
BEGIN
    ALTER TABLE member_kinds ENABLE ROW LEVEL SECURITY;
    ALTER TABLE member_kinds FORCE ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON member_kinds;
    CREATE POLICY tenant_isolation ON member_kinds
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON member_kinds TO app_user;
    END IF;
END
$$;
