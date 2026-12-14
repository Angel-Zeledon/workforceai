-- Microsoft 365 (decision of the owner, 2026-12-13): `@agente` in Teams (a Bot Framework bot) and add-ins for Word,
-- Excel, PowerPoint and Outlook (internal/m365). Everything goes through the same API, permissions, budgets and audit as
-- the employee chat; nothing here grants a permission.
--
-- m365_tenants     the Microsoft tenant (Entra ID directory) an organization is bound to. tenant_id is UNIQUE across the
--                  whole platform: one tenant can belong to ONE organization, and every call of Teams or of an add-in is
--                  attributed to the organization bound to the tenant that signed it, never to one the caller names.
--                  offices = departments that may use it (empty = all). A public call arrives without an organization, so a
--                  read-only policy lets a transaction that announced the tenant see exactly that row (as 1283).
-- m365_user_links  (tenant, Entra object id) -> platform user, resolved by the verified e-mail. A link carries no role: the
--                  current membership is read on every request, so a removed person loses Teams and the add-ins at once.
-- m365_refs        where to write to a person in Teams (proactive approval cards). References only, no content.
-- m365_dedupe      one row per card press / delivered activity: a replayed or double-clicked action decides once.
--
-- Additive and idempotent. Down: backend/migrations/down/1430_m365_down.sql.
CREATE TABLE IF NOT EXISTS m365_tenants (
    org_id     TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    tenant_id  TEXT NOT NULL CHECK (char_length(tenant_id) BETWEEN 8 AND 64),
    enabled    BOOLEAN NOT NULL DEFAULT true,
    offices    JSONB NOT NULL DEFAULT '[]'::jsonb,
    locale     TEXT NOT NULL DEFAULT 'es' CHECK (locale IN ('es', 'en', 'pt')),
    high_risk_in_app BOOLEAN NOT NULL DEFAULT true,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- PROOF of ownership: a claim on a tenant is PENDING until an Entra administrator of that tenant signs in through our OIDC flow
-- and the token's tid matches (internal/m365/proof.go). Only a proven claim is unique platform-wide (one tenant, one organization)
-- and only a proven claim is ever served to Teams or the add-ins; several organizations may hold a pending claim on the same
-- tenant, and the first that is proven wins (so nobody can squat a tenant that is not theirs).
ALTER TABLE m365_tenants ADD COLUMN IF NOT EXISTS verified    BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE m365_tenants ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ;
ALTER TABLE m365_tenants ADD COLUMN IF NOT EXISTS verified_by TEXT NOT NULL DEFAULT '';
DROP INDEX IF EXISTS m365_tenants_tenant_idx;
CREATE INDEX IF NOT EXISTS m365_tenants_claim_idx ON m365_tenants (tenant_id);
CREATE UNIQUE INDEX IF NOT EXISTS m365_tenants_proven_idx ON m365_tenants (tenant_id) WHERE verified;

CREATE TABLE IF NOT EXISTS m365_user_links (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    tenant_id  TEXT NOT NULL,
    aad_oid    TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, tenant_id, aad_oid)
);
CREATE INDEX IF NOT EXISTS m365_user_links_user_idx ON m365_user_links (org_id, user_id);

CREATE TABLE IF NOT EXISTS m365_refs (
    org_id       TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id      TEXT NOT NULL,
    conversation TEXT NOT NULL,
    service_url  TEXT NOT NULL,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, user_id)
);

CREATE TABLE IF NOT EXISTS m365_dedupe (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    dedupe_key TEXT NOT NULL,
    outcome    TEXT NOT NULL DEFAULT 'processing',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, dedupe_key)
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['m365_tenants', 'm365_user_links', 'm365_refs', 'm365_dedupe']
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

DROP POLICY IF EXISTS tenant_lookup ON m365_tenants;
CREATE POLICY tenant_lookup ON m365_tenants FOR SELECT
    USING (tenant_id = NULLIF(current_setting('app.m365_tenant', true), ''));
