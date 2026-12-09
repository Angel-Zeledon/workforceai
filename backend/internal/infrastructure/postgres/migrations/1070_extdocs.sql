-- Documents the company keeps in Microsoft 365 (SharePoint, OneDrive) and Google Drive, read where they live
-- (internal/extdocs). The index keeps the name, the link to the original, the text in passages and WHO CAN READ each
-- document at the source (principal keys: user:, group:, domain:, org, anyone). Nothing is copied into the drive.
-- A document with a sensitivity label nobody allowed keeps no passages.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS extdocs_connections (
    org_id         TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    provider       TEXT NOT NULL CHECK (provider IN ('m365', 'google')),
    config         JSONB NOT NULL DEFAULT '{}',
    sealed_secret  BYTEA NOT NULL,
    allowed_labels TEXT[] NOT NULL DEFAULT '{}',
    last_error     TEXT NOT NULL DEFAULT '',
    last_sync_at   TIMESTAMPTZ,
    connected_by   TEXT NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, provider)
);

CREATE TABLE IF NOT EXISTS extdocs_cursors (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    provider   TEXT NOT NULL,
    scope      TEXT NOT NULL,
    cursor     TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, provider, scope)
);

CREATE TABLE IF NOT EXISTS extdocs_documents (
    org_id           TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    provider         TEXT NOT NULL,
    id               TEXT NOT NULL,
    scope            TEXT NOT NULL DEFAULT '',
    parent_id        TEXT NOT NULL DEFAULT '',
    name             TEXT NOT NULL DEFAULT '',
    link             TEXT NOT NULL DEFAULT '',
    mime             TEXT NOT NULL DEFAULT '',
    etag             TEXT NOT NULL DEFAULT '',
    modified_at      TIMESTAMPTZ,
    status           TEXT NOT NULL DEFAULT 'indexed' CHECK (status IN ('indexed', 'label')),
    labels           TEXT[] NOT NULL DEFAULT '{}',
    readers          TEXT[] NOT NULL DEFAULT '{}',
    perms_checked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    indexed_at       TIMESTAMPTZ,
    PRIMARY KEY (org_id, provider, id)
);
CREATE INDEX IF NOT EXISTS extdocs_documents_readers_idx ON extdocs_documents USING GIN (readers);
CREATE INDEX IF NOT EXISTS extdocs_documents_parent_idx ON extdocs_documents (org_id, provider, parent_id);
CREATE INDEX IF NOT EXISTS extdocs_documents_perms_idx ON extdocs_documents (org_id, provider, perms_checked_at);

CREATE TABLE IF NOT EXISTS extdocs_passages (
    org_id    TEXT NOT NULL,
    provider  TEXT NOT NULL,
    doc_id    TEXT NOT NULL,
    idx       INT NOT NULL,
    heading   TEXT NOT NULL DEFAULT '',
    page      INT NOT NULL DEFAULT 0,
    text      TEXT NOT NULL DEFAULT '',
    fts       TSVECTOR,
    embedding REAL[],
    model     TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (org_id, provider, doc_id, idx),
    FOREIGN KEY (org_id, provider, doc_id) REFERENCES extdocs_documents (org_id, provider, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS extdocs_passages_fts_idx ON extdocs_passages USING GIN (fts);

CREATE TABLE IF NOT EXISTS extdocs_office_groups (
    org_id    TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    provider  TEXT NOT NULL,
    office_id TEXT NOT NULL,
    group_ref TEXT NOT NULL,
    PRIMARY KEY (org_id, provider, office_id, group_ref)
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['extdocs_connections', 'extdocs_cursors', 'extdocs_documents', 'extdocs_passages', 'extdocs_office_groups']
    LOOP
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
