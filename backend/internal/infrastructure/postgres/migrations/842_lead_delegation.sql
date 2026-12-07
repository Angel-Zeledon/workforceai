-- What the direction lets the responsibles of a department do by themselves (invite people to their department, hire
-- agents for it). One row per organization; no row means nothing is delegated. Only an owner or administrator writes
-- it (the application checks that and audits every change).
--
-- Idempotent. Tenant isolation follows 202_rls_policies.sql.
-- Down: backend/migrations/down/842_lead_delegation_down.sql.
CREATE TABLE IF NOT EXISTS lead_delegation (
    org_id       TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    leads_invite BOOLEAN NOT NULL DEFAULT false,
    leads_hire   BOOLEAN NOT NULL DEFAULT false,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

DO $$
BEGIN
    ALTER TABLE lead_delegation ENABLE ROW LEVEL SECURITY;
    ALTER TABLE lead_delegation FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON lead_delegation;
    CREATE POLICY tenant_isolation ON lead_delegation
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON lead_delegation TO app_user;
    END IF;
END
$$;
