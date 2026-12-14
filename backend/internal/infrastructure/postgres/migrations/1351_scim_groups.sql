-- SCIM groups beyond the three role groups (internal/scim). Idempotent. Tenant isolation as 202_rls_policies.sql.
-- A group the identity provider pushes is stored unmapped (target_kind = ''): it waits in the review queue and grants
-- NOTHING until an administrator maps it to a department (an office of this organization) or, for the owner only, to a
-- direction function. Membership rows remember whether the group is what created the access (added), so that taking
-- a person out of the group takes back exactly what the group gave and nothing else.
CREATE TABLE IF NOT EXISTS scim_groups (
    org_id       TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id           TEXT NOT NULL,
    external_id  TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL,
    target_kind  TEXT NOT NULL DEFAULT '' CHECK (target_kind IN ('', 'none', 'office', 'function')),
    target_id    TEXT NOT NULL DEFAULT '',
    mapped_by    TEXT NOT NULL DEFAULT '',
    mapped_at    TIMESTAMPTZ,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);
CREATE UNIQUE INDEX IF NOT EXISTS scim_groups_name_idx ON scim_groups (org_id, lower(display_name));

CREATE TABLE IF NOT EXISTS scim_group_members (
    org_id     TEXT NOT NULL,
    group_id   TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    applied    BOOLEAN NOT NULL DEFAULT false, -- the access of the group's target is in force for this person
    added      BOOLEAN NOT NULL DEFAULT false, -- ...and this group is what created it (it did not exist before)
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, group_id, user_id),
    FOREIGN KEY (org_id, group_id) REFERENCES scim_groups (org_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS scim_group_members_user_idx ON scim_group_members (org_id, user_id);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['scim_groups', 'scim_group_members']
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
