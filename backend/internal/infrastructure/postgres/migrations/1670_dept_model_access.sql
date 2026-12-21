-- Which models each department may use (internal/application/modelaccess.go): an administrator account sets "only models inside
-- the company" (local) or a list of provider/model. The rules go down the department tree and a model must meet every rule of
-- the branch. A missing row = no rule of its own ("all" is stored as no row).
--
-- Work done in the background keeps the account whose rules it follows: who asked for a request, who created a schedule.
--
-- Idempotent. Tenant isolation follows 202_rls_policies.sql.
CREATE TABLE IF NOT EXISTS dept_model_access (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id  TEXT NOT NULL,
    mode       TEXT NOT NULL CHECK (mode IN ('local', 'list')),
    models     JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id)
);

ALTER TABLE request_runs ADD COLUMN IF NOT EXISTS model_account TEXT NOT NULL DEFAULT '';
ALTER TABLE schedules    ADD COLUMN IF NOT EXISTS created_by    TEXT NOT NULL DEFAULT '';

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['dept_model_access']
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
