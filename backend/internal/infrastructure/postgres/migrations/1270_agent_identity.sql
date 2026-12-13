-- Agent identity: every agent (ours and registered external ones) has a stable, verifiable identity.
--
-- agent_signing_keys: the Ed25519 keys of one organization that sign the short-lived credentials of its agents. The
--   private half is sealed with the vault; the public half is published in the JWKS of the organization. One key is
--   'active' (signs), 'retired' keys keep verifying until their credentials expire, 'revoked' keys never verify again.
-- agent_identities: per agent (subject 'agent:<id>' or 'extagent:<id>') the epoch of its credentials. Revoking an agent
--   raises the epoch: every credential issued with a lower one stops working at once.
-- agent_credentials: the credentials that were issued (never the token itself): who, for which audience, on behalf of
--   which person, when it expires and when it was consumed (single use).
--
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1270_agent_identity_down.sql.

CREATE TABLE IF NOT EXISTS agent_signing_keys (
    org_id         TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    kid            TEXT NOT NULL CHECK (char_length(kid) BETWEEN 8 AND 64),
    public_key     BYTEA NOT NULL CHECK (octet_length(public_key) = 32),
    sealed_private BYTEA NOT NULL,
    status         TEXT NOT NULL CHECK (status IN ('active', 'retired', 'revoked')),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    retired_at     TIMESTAMPTZ,
    PRIMARY KEY (org_id, kid)
);
CREATE UNIQUE INDEX IF NOT EXISTS agent_signing_keys_one_active ON agent_signing_keys (org_id) WHERE status = 'active';

CREATE TABLE IF NOT EXISTS agent_identities (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    subject    TEXT NOT NULL CHECK (char_length(subject) BETWEEN 3 AND 200),
    epoch      INT  NOT NULL DEFAULT 0 CHECK (epoch >= 0),
    revoked_by TEXT NOT NULL DEFAULT '',
    reason     TEXT NOT NULL DEFAULT '' CHECK (char_length(reason) <= 300),
    revoked_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, subject)
);

CREATE TABLE IF NOT EXISTS agent_credentials (
    org_id       TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    jti          TEXT NOT NULL CHECK (char_length(jti) BETWEEN 8 AND 64),
    subject      TEXT NOT NULL,
    audience     TEXT NOT NULL CHECK (char_length(audience) BETWEEN 1 AND 200),
    on_behalf_of TEXT NOT NULL DEFAULT '',
    kid          TEXT NOT NULL,
    epoch        INT  NOT NULL DEFAULT 0,
    issued_at    TIMESTAMPTZ NOT NULL,
    expires_at   TIMESTAMPTZ NOT NULL,
    used_at      TIMESTAMPTZ,
    PRIMARY KEY (org_id, jti)
);
CREATE INDEX IF NOT EXISTS agent_credentials_subject_idx ON agent_credentials (org_id, subject, issued_at DESC);
CREATE INDEX IF NOT EXISTS agent_credentials_expires_idx ON agent_credentials (expires_at);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['agent_signing_keys', 'agent_identities', 'agent_credentials']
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
        END IF;
    END LOOP;
    -- only the expired credentials are ever deleted (the purge)
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT DELETE ON agent_credentials TO app_user;
    END IF;
END
$$;
