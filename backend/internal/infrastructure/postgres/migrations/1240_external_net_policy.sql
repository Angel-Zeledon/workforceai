-- Permission of an organization to let its external agents reach the PRIVATE network (owner decision 2026-12-09: «permitir
-- red interna»). Off by default; set only by the platform administration. `allow` holds CIDRs and host names (the code
-- validates them and refuses loopback, link-local and metadata ranges whatever is typed); `ports` are extra ports besides
-- 80 and 443. Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS external_net_policy (
    org_id      TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    enabled     BOOLEAN NOT NULL DEFAULT false,
    allow       JSONB NOT NULL DEFAULT '[]',
    ports       JSONB NOT NULL DEFAULT '[]',
    updated_by  TEXT NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

DO $$
BEGIN
    ALTER TABLE external_net_policy ENABLE ROW LEVEL SECURITY;
    ALTER TABLE external_net_policy FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON external_net_policy;
    CREATE POLICY tenant_isolation ON external_net_policy
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON external_net_policy TO app_user;
    END IF;
END
$$;
