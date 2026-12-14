-- «Mi plantilla» (internal/doctemplate): the model file a department (or a person) already uses (its Excel reconciliation,
-- its offer letter in Word) registered as the template of a kind of deliverable. Deliverables of that kind come out as a
-- filled copy of the file.
--
-- doc_templates          one row per template: the owner (scope 'office' + the office id, or 'person' + the user id), its
--                        name, what it is for (uses), its status (draft until the mapping is confirmed, active, retired)
--                        and the number of its current version.
-- doc_template_versions  IMMUTABLE record of every version: the file bytes (or content_from: the mapping changed and the
--                        bytes are those of that earlier version), what the system learned of it (analysis) and what the
--                        person confirmed (mapping). Append-only like the house rules (1332): the application role cannot
--                        UPDATE or DELETE, and a trigger refuses it for everybody.
--
-- Additive and idempotent. Tenant isolation as in 202_rls_policies.sql. Down: backend/migrations/down/1520_doc_templates_down.sql.

CREATE TABLE IF NOT EXISTS doc_templates (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id          TEXT NOT NULL,
    scope       TEXT NOT NULL CHECK (scope IN ('office', 'person')),
    owner_ref   TEXT NOT NULL CHECK (owner_ref <> ''),
    name        TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 120),
    description TEXT NOT NULL DEFAULT '' CHECK (char_length(description) <= 400),
    format      TEXT NOT NULL CHECK (format IN ('xlsx', 'docx', 'pptx')),
    uses        TEXT[] NOT NULL DEFAULT '{}',
    status      TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'active', 'retired')),
    version     INT NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_by  TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS doc_templates_owner ON doc_templates (org_id, scope, owner_ref);

CREATE TABLE IF NOT EXISTS doc_template_versions (
    org_id       TEXT NOT NULL,
    template_id  TEXT NOT NULL,
    version      INT NOT NULL CHECK (version >= 1),
    file_name    TEXT NOT NULL DEFAULT '',
    size         INT NOT NULL DEFAULT 0,
    hash         TEXT NOT NULL DEFAULT '',
    analysis     JSONB NOT NULL DEFAULT '{}',
    mapping      JSONB NOT NULL DEFAULT '{}',
    confirmed    BOOLEAN NOT NULL DEFAULT FALSE,
    note         TEXT NOT NULL DEFAULT '',
    content_from INT NOT NULL DEFAULT 0,
    content      BYTEA,
    created_by   TEXT NOT NULL DEFAULT '',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, template_id, version),
    FOREIGN KEY (org_id, template_id) REFERENCES doc_templates (org_id, id) ON DELETE CASCADE
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['doc_templates', 'doc_template_versions']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
                 USING      (org_id = app_current_org())
                 WITH CHECK (org_id = app_current_org())', t);
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE ON doc_templates TO app_user;
        GRANT SELECT, INSERT ON doc_template_versions TO app_user;
    END IF;
END
$$;

DROP TRIGGER IF EXISTS doc_template_versions_append_only ON doc_template_versions;
CREATE TRIGGER doc_template_versions_append_only BEFORE UPDATE OR DELETE ON doc_template_versions
    FOR EACH ROW EXECUTE FUNCTION immutable_versions_guard('created_by');
