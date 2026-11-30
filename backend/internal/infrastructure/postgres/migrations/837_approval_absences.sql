-- Substitute approver ("suplente"): while a person is away, another member also gets (and may decide) the approvals
-- the absent person would. One row per (organization, absent person); the window [from_at, until_at) is checked on
-- every read, so the delegation stops by itself at until_at. The substitute must be a member who sees the work of
-- the offices the absent person leads and may decide approvals; the application validates that when the row is
-- written and again, per approval, when it is read (the role each approval needs, the requester).
--
-- Idempotent. Tenant isolation follows 202_rls_policies.sql.
-- Down: backend/migrations/down/837_approval_absences_down.sql.
CREATE TABLE IF NOT EXISTS approval_absences (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id       TEXT NOT NULL,
    substitute_id TEXT NOT NULL,
    from_at       TIMESTAMPTZ NOT NULL,
    until_at      TIMESTAMPTZ NOT NULL,
    set_by        TEXT NOT NULL DEFAULT '',
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, user_id),
    CHECK (substitute_id <> user_id),
    CHECK (until_at > from_at)
);

DO $$
BEGIN
    ALTER TABLE approval_absences ENABLE ROW LEVEL SECURITY;
    ALTER TABLE approval_absences FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON approval_absences;
    CREATE POLICY tenant_isolation ON approval_absences
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON approval_absences TO app_user;
    END IF;
END
$$;
