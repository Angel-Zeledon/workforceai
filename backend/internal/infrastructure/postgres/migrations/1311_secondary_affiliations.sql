-- Matrix (docs/auditoria-negocio/estructura-y-personas.md #6): a person has ONE primary department (where they are
-- evaluated and where their costs go: the org chart placement) and any number of secondary ones, each with its own role
-- and optionally an end date. The access itself is still the explicit office membership (office_members); this table
-- says which of those memberships is a secondary one, what the person does there and until when. Nothing is implied: no
-- row here and no office_members row means no access, and a secondary membership opens that office only, never the primary.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1311_secondary_affiliations_down.sql.

CREATE TABLE IF NOT EXISTS secondary_affiliations (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id    TEXT NOT NULL,
    office_id  TEXT NOT NULL,
    role       TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('lead', 'member')),
    title      TEXT NOT NULL DEFAULT '' CHECK (char_length(title) <= 120),
    ends_at    TIMESTAMPTZ,
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, user_id, office_id)
);
CREATE INDEX IF NOT EXISTS secondary_affiliations_ends_idx ON secondary_affiliations (org_id, ends_at) WHERE ends_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS secondary_affiliations_office_idx ON secondary_affiliations (org_id, office_id);

DO $$
BEGIN
    ALTER TABLE secondary_affiliations ENABLE ROW LEVEL SECURITY;
    ALTER TABLE secondary_affiliations FORCE ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON secondary_affiliations;
    CREATE POLICY tenant_isolation ON secondary_affiliations
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON secondary_affiliations TO app_user;
    END IF;
END
$$;
