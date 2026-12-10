-- Directory from the identity provider (SCIM enterprise extension and OIDC claims): the department and the manager of
-- each person, and the administrator's mapping of IdP department names to offices of the tree.
--   directory_settings  the OIDC claims that carry the department and the manager (one row per organization)
--   directory_mappings  IdP department (normalized key) -> office, or ignored. A department with no row is NEVER turned
--                       into an office: its people wait in the review queue (directory_people.review).
--   directory_people    what the directory granted to each person and who their manager is
-- Additive and idempotent. Tenant isolation as in 840_academy.sql.
-- Down: backend/migrations/down/1230_directory_down.sql.

CREATE TABLE IF NOT EXISTS directory_settings (
    org_id           TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    department_claim TEXT NOT NULL DEFAULT '' CHECK (char_length(department_claim) <= 80),
    manager_claim    TEXT NOT NULL DEFAULT '' CHECK (char_length(manager_claim) <= 80),
    updated_by       TEXT NOT NULL DEFAULT '',
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS directory_mappings (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    key        TEXT NOT NULL CHECK (char_length(key) BETWEEN 1 AND 200),
    label      TEXT NOT NULL DEFAULT '',
    office_id  TEXT NOT NULL DEFAULT '',
    ignored    BOOLEAN NOT NULL DEFAULT false,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, key),
    CHECK (ignored OR office_id <> '')
);

CREATE TABLE IF NOT EXISTS directory_people (
    org_id          TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id         TEXT NOT NULL,
    source          TEXT NOT NULL DEFAULT '' CHECK (source IN ('', 'scim', 'sso')),
    department      TEXT NOT NULL DEFAULT '',
    dept_key        TEXT NOT NULL DEFAULT '',
    office_id       TEXT NOT NULL DEFAULT '',
    review          BOOLEAN NOT NULL DEFAULT false,
    manager_ref     TEXT NOT NULL DEFAULT '',
    manager_user_id TEXT NOT NULL DEFAULT '',
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, user_id)
);
CREATE INDEX IF NOT EXISTS directory_people_review_idx ON directory_people (org_id, dept_key) WHERE review;
CREATE INDEX IF NOT EXISTS directory_people_waiting_idx ON directory_people (org_id) WHERE manager_ref <> '' AND manager_user_id = '';

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['directory_settings', 'directory_mappings', 'directory_people'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
        END IF;
    END LOOP;
END
$$;
