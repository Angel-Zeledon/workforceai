-- Reading the chats of the employees (docs/auditoria-negocio/estructura-y-personas.md, #3).
--
-- chat_read_rules   the company's rule per country (ISO alpha-2) and '*' for everybody else: 'none' (nobody but the owner
--                   reads a personal chat; the default when there is no row) or 'legal_basis' (the compliance function
--                   may, with the legal basis recorded here). notify_employee: the person is shown every read.
-- person_countries  the country (legal entity) each person works for; it picks the rule.
-- chat_read_log     every read of a person's chats by somebody else: who, through what, on which basis, when. Append-only:
--                   the application role cannot update or delete a row.
-- Idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1301_chat_read_policy_down.sql.
CREATE TABLE IF NOT EXISTS chat_read_rules (
    org_id          TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    country         TEXT NOT NULL CHECK (country = '*' OR country ~ '^[A-Z]{2}$'),
    mode            TEXT NOT NULL CHECK (mode IN ('none', 'legal_basis')),
    legal_basis     TEXT NOT NULL DEFAULT '' CHECK (char_length(legal_basis) <= 600),
    notify_employee BOOLEAN NOT NULL DEFAULT false,
    updated_by      TEXT NOT NULL DEFAULT '',
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, country),
    CHECK (mode = 'none' OR char_length(btrim(legal_basis)) >= 10)
);

CREATE TABLE IF NOT EXISTS person_countries (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id    TEXT NOT NULL,
    country    TEXT NOT NULL CHECK (country ~ '^[A-Z]{2}$'),
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, user_id)
);

CREATE TABLE IF NOT EXISTS chat_read_log (
    org_id    TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id        TEXT NOT NULL,
    owner_id  TEXT NOT NULL,
    reader_id TEXT NOT NULL,
    via       TEXT NOT NULL DEFAULT '',
    basis     TEXT NOT NULL DEFAULT '',
    at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    notify    BOOLEAN NOT NULL DEFAULT false,
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS chat_read_log_owner_idx ON chat_read_log (org_id, owner_id, at DESC);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['chat_read_rules', 'person_countries', 'chat_read_log'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org())', t);
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON chat_read_rules TO app_user;
        GRANT SELECT, INSERT, UPDATE, DELETE ON person_countries TO app_user;
        GRANT SELECT, INSERT ON chat_read_log TO app_user;
        REVOKE UPDATE, DELETE ON chat_read_log FROM app_user;
    END IF;
END
$$;
