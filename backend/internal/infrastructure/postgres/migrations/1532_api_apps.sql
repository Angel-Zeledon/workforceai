-- Public API for the company's own applications (docs/runbooks/slack-y-gmail.md, internal/publicapi).
--
-- api_apps          an app with its key (only sha256 stored), scopes, department limit, rate, whether it may act on behalf of a
--                   named member, and the exact redirect URIs of its OAuth flow. kind = sandbox never touches organization data.
-- api_app_usage     calls and errors per app per day (the usage the administrator sees).
-- api_oauth_codes   authorization codes of the PKCE flow (hash only, 5 minutes, single use).
-- api_oauth_tokens  access / refresh tokens of the people who authorized an app (hash only). A refresh token is rotated at each use;
--                   a rotated one that comes back revokes its whole family.
--
-- The key, the code and the token arrive without saying which organization they belong to: like api_tokens (711), a lookup
-- policy shows the single row whose hash the transaction announced (app.lookup_hash) and nothing else.
-- Idempotent. Tenant isolation follows 202_rls_policies.sql.
CREATE TABLE IF NOT EXISTS api_apps (
    id              TEXT PRIMARY KEY,
    org_id          TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name            TEXT NOT NULL,
    kind            TEXT NOT NULL DEFAULT 'live' CHECK (kind IN ('live', 'sandbox')),
    scopes          TEXT[] NOT NULL DEFAULT '{}',
    office_ids      TEXT[] NOT NULL DEFAULT '{}',
    rpm             INTEGER NOT NULL DEFAULT 120 CHECK (rpm BETWEEN 1 AND 1200),
    on_behalf       BOOLEAN NOT NULL DEFAULT false,
    on_behalf_users TEXT[] NOT NULL DEFAULT '{}',
    redirect_uris   TEXT[] NOT NULL DEFAULT '{}',
    key_hash        TEXT NOT NULL,
    key_prefix      TEXT NOT NULL DEFAULT '',
    key_last4       TEXT NOT NULL DEFAULT '',
    created_by      TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at      TIMESTAMPTZ,
    last_used_at    TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS api_apps_key_hash_idx ON api_apps (key_hash);
CREATE INDEX IF NOT EXISTS api_apps_org_idx ON api_apps (org_id, created_at DESC);

CREATE TABLE IF NOT EXISTS api_app_usage (
    org_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    app_id TEXT NOT NULL,
    day    DATE NOT NULL,
    calls  INTEGER NOT NULL DEFAULT 0,
    errors INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (org_id, app_id, day)
);

CREATE TABLE IF NOT EXISTS api_oauth_codes (
    code_hash    TEXT PRIMARY KEY,
    org_id       TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    app_id       TEXT NOT NULL,
    user_id      TEXT NOT NULL,
    redirect_uri TEXT NOT NULL,
    challenge    TEXT NOT NULL,
    scopes       TEXT[] NOT NULL DEFAULT '{}',
    expires_at   TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS api_oauth_tokens (
    token_hash TEXT PRIMARY KEY,
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    app_id     TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    family     TEXT NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('access', 'refresh')),
    scopes     TEXT[] NOT NULL DEFAULT '{}',
    expires_at TIMESTAMPTZ NOT NULL,
    revoked    BOOLEAN NOT NULL DEFAULT false,
    used       BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS api_oauth_tokens_family_idx ON api_oauth_tokens (org_id, family);
CREATE INDEX IF NOT EXISTS api_oauth_tokens_app_idx ON api_oauth_tokens (org_id, app_id);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['api_apps', 'api_app_usage', 'api_oauth_codes', 'api_oauth_tokens']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
        END IF;
    END LOOP;
END
$$;

-- Lookups by the hash the transaction announced (the bearer does not say which organization it belongs to).
DROP POLICY IF EXISTS app_key_lookup ON api_apps;
CREATE POLICY app_key_lookup ON api_apps FOR SELECT
    USING (key_hash = NULLIF(current_setting('app.lookup_hash', true), ''));
DROP POLICY IF EXISTS code_lookup ON api_oauth_codes;
CREATE POLICY code_lookup ON api_oauth_codes FOR SELECT
    USING (code_hash = NULLIF(current_setting('app.lookup_hash', true), ''));
DROP POLICY IF EXISTS code_take ON api_oauth_codes;
CREATE POLICY code_take ON api_oauth_codes FOR DELETE
    USING (code_hash = NULLIF(current_setting('app.lookup_hash', true), ''));
DROP POLICY IF EXISTS token_lookup ON api_oauth_tokens;
CREATE POLICY token_lookup ON api_oauth_tokens FOR SELECT
    USING (token_hash = NULLIF(current_setting('app.lookup_hash', true), ''));
