-- The monthly limit of each account by department (internal/personquota): an administrator account sets it, it goes down the
-- department tree and the strictest of the branch wins; the exception of an account still comes first. A leader asks for more
-- for their whole department (person_quota_requests.scope = 'department') and an administrator answers with the new limit.
--
-- Idempotent. Tenant isolation follows 202_rls_policies.sql.
CREATE TABLE IF NOT EXISTS dept_account_quotas (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id   TEXT NOT NULL,
    monthly_usd DOUBLE PRECISION NOT NULL CHECK (monthly_usd >= 0),
    set_by      TEXT NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id)
);

ALTER TABLE person_quota_requests ADD COLUMN IF NOT EXISTS scope       TEXT NOT NULL DEFAULT 'account';
ALTER TABLE person_quota_requests ADD COLUMN IF NOT EXISTS note        TEXT NOT NULL DEFAULT '';
ALTER TABLE person_quota_requests ADD COLUMN IF NOT EXISTS monthly_usd DOUBLE PRECISION NOT NULL DEFAULT 0;

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['dept_account_quotas']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
        END IF;
    END LOOP;
END
$$;
