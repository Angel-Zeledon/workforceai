-- Monthly quota per person (docs/competitive-review-2026-12-corporativo.md, point 6).
--   person_quota_config    one row per organization: the default quota per person (USD/month, 0 = none) and the most
--                          a department leader may give a person of their department (0 = the default quota).
--   person_quotas          the exceptions: one row per person (0 = explicitly no quota; no row = follows the default).
--   person_quota_extras    what a leader added to one person for one month ('YYYY-MM') by approving a request.
--   person_quota_requests  "Pedir más a mi responsable": one row per request, pending until a leader decides.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS person_quota_config (
    org_id         TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    default_usd    DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (default_usd >= 0),
    leader_max_usd DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (leader_max_usd >= 0)
);

CREATE TABLE IF NOT EXISTS person_quotas (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    person_id   TEXT NOT NULL,
    monthly_usd DOUBLE PRECISION NOT NULL CHECK (monthly_usd >= 0),
    set_by      TEXT NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, person_id)
);

CREATE TABLE IF NOT EXISTS person_quota_extras (
    org_id    TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    person_id TEXT NOT NULL,
    month     TEXT NOT NULL CHECK (month ~ '^[0-9]{4}-[0-9]{2}$'),
    extra_usd DOUBLE PRECISION NOT NULL CHECK (extra_usd >= 0),
    PRIMARY KEY (org_id, person_id, month)
);

CREATE TABLE IF NOT EXISTS person_quota_requests (
    id          TEXT NOT NULL,
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    person_id   TEXT NOT NULL,
    office_id   TEXT NOT NULL DEFAULT '',
    month       TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'denied')),
    extra_usd   DOUBLE PRECISION NOT NULL DEFAULT 0,
    resolved_by TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at TIMESTAMPTZ,
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS person_quota_requests_open_idx ON person_quota_requests (org_id, status, created_at);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['person_quota_config', 'person_quotas', 'person_quota_extras', 'person_quota_requests']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
                 USING      (org_id = app_current_org())
                 WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
        END IF;
    END LOOP;
END
$$;
