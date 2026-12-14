-- SAML 2.0 single sign-on next to OIDC (internal/sso). Idempotent. Tenant isolation as 202_rls_policies.sql.
-- Nothing secret is stored here: the identity provider's metadata (entity id, endpoints, PUBLIC signing certificates) is
-- public by nature. The service provider side needs no key (requests go unsigned, assertions must be signed).
CREATE TABLE IF NOT EXISTS org_saml_configs (
    org_id              TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    enabled             BOOLEAN NOT NULL DEFAULT false,
    idp_entity_id       TEXT NOT NULL,
    idp_metadata        BYTEA NOT NULL,
    metadata_url        TEXT NOT NULL DEFAULT '',
    email_attr          TEXT NOT NULL DEFAULT '',
    name_attr           TEXT NOT NULL DEFAULT '',
    department_attr     TEXT NOT NULL DEFAULT '',
    manager_attr        TEXT NOT NULL DEFAULT '',
    default_role        TEXT NOT NULL DEFAULT 'member' CHECK (default_role IN ('admin', 'member', 'viewer')),
    jit                 BOOLEAN NOT NULL DEFAULT false,
    allow_idp_initiated BOOLEAN NOT NULL DEFAULT false,
    updated_by          TEXT NOT NULL DEFAULT '',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

DO $$
BEGIN
    ALTER TABLE org_saml_configs ENABLE ROW LEVEL SECURITY;
    ALTER TABLE org_saml_configs FORCE ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON org_saml_configs;
    CREATE POLICY tenant_isolation ON org_saml_configs
        USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON org_saml_configs TO app_user;
    END IF;
END
$$;

-- Single-use records of the SAML flow share the pre-tenant sso_pending table: the request we sent (InResponseTo) and the
-- assertion ids already redeemed (replay protection).
ALTER TABLE sso_pending DROP CONSTRAINT IF EXISTS sso_pending_kind_check;
ALTER TABLE sso_pending ADD CONSTRAINT sso_pending_kind_check
    CHECK (kind IN ('state', 'exchange', 'saml_assertion'));
