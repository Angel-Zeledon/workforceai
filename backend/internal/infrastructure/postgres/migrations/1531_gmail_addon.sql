-- Gmail add-on (Google Workspace side panel; docs/runbooks/slack-y-gmail.md, internal/gmailaddon).
--
-- gmail_addon_settings  one row per organization: the Google Workspace domain whose people may use the add-on (hd claim of
--                       the identity token), the OAuth client id the tokens are issued for (aud) and the departments whose
--                       agents answer in Gmail. No department listed = nobody is answered. There are no secrets here: the add-on
--                       proves who the person is with a Google identity token; the platform never holds a Gmail credential.
-- gmail_addon_actions   dedupe of the actions that create something (a double click creates one request).
--
-- Idempotent. Tenant isolation follows 202_rls_policies.sql.
CREATE TABLE IF NOT EXISTS gmail_addon_settings (
    org_id           TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    enabled          BOOLEAN NOT NULL DEFAULT false,
    workspace_domain TEXT NOT NULL DEFAULT '',
    client_id        TEXT NOT NULL DEFAULT '',
    office_ids       TEXT[] NOT NULL DEFAULT '{}',
    inbound          JSONB NOT NULL DEFAULT '{}',
    locale           TEXT NOT NULL DEFAULT 'es' CHECK (locale IN ('es', 'en', 'pt')),
    updated_by       TEXT NOT NULL DEFAULT '',
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS gmail_addon_actions (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    action_key TEXT NOT NULL,
    request_id TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, action_key)
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['gmail_addon_settings', 'gmail_addon_actions']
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
