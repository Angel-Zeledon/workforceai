-- Retention of documents BY TYPE (audit datos-y-conocimiento #4 and #6; docs: internal/docretention). Types of document
-- (invoice, CV, contract...), what each department requires for each type (retain_days = obligation to keep, max_days = privacy
-- limit; they go down the department tree), classification of folders and files, the settings of the janitor and the log of
-- every deletion. Nothing here deletes by itself: the janitor (off by default) reads it. Additive and idempotent.
-- Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS doc_types (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id          TEXT NOT NULL,
    name        TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    description TEXT NOT NULL DEFAULT '',
    start_event TEXT NOT NULL DEFAULT 'created' CHECK (start_event IN ('created', 'modified', 'event')),
    keywords    JSONB NOT NULL DEFAULT '[]',
    archived    BOOLEAN NOT NULL DEFAULT false,
    created_by  TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);
CREATE UNIQUE INDEX IF NOT EXISTS doc_types_name_idx ON doc_types (org_id, lower(name));

-- office_id '' = the whole company.
CREATE TABLE IF NOT EXISTS doc_retention_policies (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id   TEXT NOT NULL DEFAULT '',
    type_id     TEXT NOT NULL,
    retain_days INT NOT NULL DEFAULT 0 CHECK (retain_days BETWEEN 0 AND 36500),
    max_days    INT NOT NULL DEFAULT 0 CHECK (max_days BETWEEN 0 AND 36500),
    note        TEXT NOT NULL DEFAULT '',
    set_by      TEXT NOT NULL DEFAULT '',
    set_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id, type_id),
    FOREIGN KEY (org_id, type_id) REFERENCES doc_types (org_id, id) ON DELETE CASCADE,
    CHECK (max_days = 0 OR retain_days = 0 OR max_days >= retain_days)
);

CREATE TABLE IF NOT EXISTS doc_folder_rules (
    org_id    TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    folder_id TEXT NOT NULL,
    type_id   TEXT NOT NULL,
    set_by    TEXT NOT NULL DEFAULT '',
    set_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, folder_id),
    FOREIGN KEY (org_id, type_id) REFERENCES doc_types (org_id, id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS doc_file_class (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    file_id    TEXT NOT NULL,
    type_id    TEXT NOT NULL,
    event_date TIMESTAMPTZ,
    set_by     TEXT NOT NULL DEFAULT '',
    set_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, file_id),
    FOREIGN KEY (org_id, type_id) REFERENCES doc_types (org_id, id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS doc_retention_settings (
    org_id      TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    enabled     BOOLEAN NOT NULL DEFAULT false,
    updated_by  TEXT NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_run_at TIMESTAMPTZ,
    last_result JSONB,
    claimed_at  TIMESTAMPTZ
);

-- The durable record of every deletion by retention (it survives the purge of the audit trail).
CREATE TABLE IF NOT EXISTS doc_retention_log (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id          TEXT NOT NULL,
    run_id      TEXT NOT NULL,
    file_id     TEXT NOT NULL,
    file_name   TEXT NOT NULL DEFAULT '',
    folder_path TEXT NOT NULL DEFAULT '',
    type_id     TEXT NOT NULL DEFAULT '',
    type_name   TEXT NOT NULL DEFAULT '',
    office_id   TEXT NOT NULL DEFAULT '',
    source      TEXT NOT NULL DEFAULT '',
    rule        JSONB NOT NULL DEFAULT '{}',
    start_at    TIMESTAMPTZ,
    age_days    INT NOT NULL DEFAULT 0,
    done_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    done_by     TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS doc_retention_log_at_idx ON doc_retention_log (org_id, done_at DESC);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['doc_types', 'doc_retention_policies', 'doc_folder_rules', 'doc_file_class', 'doc_retention_settings', 'doc_retention_log']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            -- the log is append-only for the application
            IF t = 'doc_retention_log' THEN
                EXECUTE format('GRANT SELECT, INSERT ON %I TO app_user', t);
                EXECUTE format('REVOKE UPDATE, DELETE, TRUNCATE ON %I FROM app_user', t);
            ELSE
                EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
            END IF;
        END IF;
    END LOOP;
END
$$;
