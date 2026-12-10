-- Generic entry points (internal/channels): besides the employee chat (/asistente) a company can open
--   api     an authenticated HTTP endpoint (bearer token) for its own systems,
--   email   an inbound e-mail address PER DEPARTMENT (we run no mail server: the company points an inbound-parse provider at us),
--   widget  an embeddable chat for the company intranet (public key + allowed origins; short-lived signed sessions).
-- All of them end in the same routing, permissions, budgets and audit as the chat: the channel acts as its SPONSOR (a person of
-- the company who answers for it, so it can never do more than that person can) and only for the department it is tied to.
--
-- Secrets are stored hashed (sha256 of a 256-bit random value): secret_hash is the API token, the widget key or the e-mail webhook
-- token; address_hash is the hash of the unguessable local part of the department's address. A public call arrives without an
-- organization, so two read-only policies let a transaction that announced the hash see exactly that row (as 711_api_access.sql).
-- entry_usage counts the messages of a channel per day (its daily limit).
--
-- Additive and idempotent. Down: backend/migrations/down/1283_entry_channels_down.sql.

CREATE TABLE IF NOT EXISTS entry_channels (
    org_id          TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id              TEXT NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN ('api', 'email', 'widget')),
    name            TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    office_id       TEXT NOT NULL DEFAULT '',
    sponsor_id      TEXT NOT NULL CHECK (char_length(sponsor_id) BETWEEN 1 AND 120),
    secret_hash     TEXT NOT NULL,
    secret_prefix   TEXT NOT NULL DEFAULT '',
    address_hash    TEXT,
    allowed_origins JSONB NOT NULL DEFAULT '[]'::jsonb,
    allowed_senders JSONB NOT NULL DEFAULT '[]'::jsonb,
    daily_limit     INT NOT NULL DEFAULT 500 CHECK (daily_limit BETWEEN 1 AND 100000),
    created_by      TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at      TIMESTAMPTZ,
    last_used_at    TIMESTAMPTZ,
    PRIMARY KEY (org_id, id)
);
CREATE UNIQUE INDEX IF NOT EXISTS entry_channels_secret_idx ON entry_channels (secret_hash);
CREATE UNIQUE INDEX IF NOT EXISTS entry_channels_address_idx ON entry_channels (address_hash) WHERE address_hash IS NOT NULL;

CREATE TABLE IF NOT EXISTS entry_usage (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    channel_id TEXT NOT NULL,
    day        DATE NOT NULL,
    n          INT NOT NULL DEFAULT 0,
    PRIMARY KEY (org_id, channel_id, day)
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['entry_channels', 'entry_usage']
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

DROP POLICY IF EXISTS secret_lookup ON entry_channels;
CREATE POLICY secret_lookup ON entry_channels FOR SELECT
    USING (secret_hash = NULLIF(current_setting('app.token_hash', true), ''));
DROP POLICY IF EXISTS address_lookup ON entry_channels;
CREATE POLICY address_lookup ON entry_channels FOR SELECT
    USING (address_hash IS NOT NULL AND address_hash = NULLIF(current_setting('app.addr_hash', true), ''));
