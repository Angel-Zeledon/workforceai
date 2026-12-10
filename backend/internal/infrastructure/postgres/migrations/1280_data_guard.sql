-- Data guard (internal/dataguard): zero retention per provider and data residency.
--   org_data_guard         one row per company: is zero retention mandatory for the whole company, which providers the company
--                          attests have a zero-data-retention contract (who and when), the region where its data lives, the
--                          regions where it may be processed and where each provider/endpoint runs.
--   office_zero_retention  zero retention made mandatory for ONE department; it binds the departments under it too (the code
--                          walks the tree: the strictest rule wins). A row with required=false never relaxes a parent's rule.
-- Additive and idempotent. Tenant isolation as in 840_academy.sql.
-- Down: backend/migrations/down/1280_data_guard_down.sql.

CREATE TABLE IF NOT EXISTS org_data_guard (
    org_id            TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    zero_retention    BOOLEAN NOT NULL DEFAULT false,
    zdr_attested      JSONB   NOT NULL DEFAULT '[]'::jsonb,
    zdr_attested_by   TEXT    NOT NULL DEFAULT '',
    zdr_attested_at   TIMESTAMPTZ,
    home_region       TEXT    NOT NULL DEFAULT '' CHECK (home_region = '' OR home_region ~ '^[a-z]{2,6}$'),
    allowed_regions   JSONB   NOT NULL DEFAULT '[]'::jsonb,
    provider_regions  JSONB   NOT NULL DEFAULT '{}'::jsonb,
    updated_by        TEXT    NOT NULL DEFAULT '',
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS office_zero_retention (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id  TEXT NOT NULL CHECK (char_length(office_id) BETWEEN 1 AND 120),
    required   BOOLEAN NOT NULL DEFAULT false,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id)
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['org_data_guard', 'office_zero_retention']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
                 USING      (org_id = app_current_org())
                 WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE ON %I TO app_user', t);
            EXECUTE format('REVOKE DELETE ON %I FROM app_user', t);
        END IF;
    END LOOP;
END
$$;
