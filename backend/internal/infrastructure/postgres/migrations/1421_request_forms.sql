-- Guided forms in the request library (internal/requestlib/forms.go): the blanks of a request get a typed schema (text,
-- number, date, choice, person, file, department) with help text, and every change of the text, the schema or the agent
-- bumps `version` and keeps the new state in request_library_versions (who and when: the audit trail of the form).
-- Existing requests keep working: empty schema = every blank is a required text field.
-- Additive and idempotent. Down: backend/migrations/down/1421_request_forms_down.sql.
ALTER TABLE request_library ADD COLUMN IF NOT EXISTS schema JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE request_library ADD COLUMN IF NOT EXISTS version INT NOT NULL DEFAULT 1;

CREATE TABLE IF NOT EXISTS request_library_versions (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    item_id    TEXT NOT NULL,
    version    INT  NOT NULL,
    title      TEXT NOT NULL,
    body       TEXT NOT NULL,
    schema     JSONB NOT NULL DEFAULT '[]'::jsonb,
    agent_id   TEXT NOT NULL DEFAULT '',
    changed_by TEXT NOT NULL DEFAULT '',
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, item_id, version)
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['request_library_versions'] LOOP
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
