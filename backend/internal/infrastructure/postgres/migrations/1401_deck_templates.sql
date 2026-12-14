-- Plantilla de PowerPoint de un departamento (internal/docassets): el .potx/.pptx de la empresa. Los agentes crean y
-- editan presentaciones con sus diseños y su tema; nunca se dibuja a mano.
--
-- deck_templates: una plantilla por departamento (subirla de nuevo la reemplaza; el departamento "general" es la de toda
-- la empresa y vale para los que no tienen una propia). El archivo se guarda aquí (máx. 20 MB, lo vigila el servicio).
--
-- Aditiva e idempotente. Aislamiento por empresa como 202_rls_policies.sql. Down: backend/migrations/down/1401_deck_templates_down.sql.

CREATE TABLE IF NOT EXISTS deck_templates (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    department_id TEXT NOT NULL CHECK (department_id <> ''),
    file_name     TEXT NOT NULL DEFAULT '',
    layouts       JSONB NOT NULL DEFAULT '[]'::jsonb,
    data          BYTEA NOT NULL,
    uploaded_by   TEXT NOT NULL DEFAULT '',
    uploaded_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, department_id)
);

DO $$
BEGIN
    ALTER TABLE deck_templates ENABLE ROW LEVEL SECURITY;
    ALTER TABLE deck_templates FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON deck_templates;
    CREATE POLICY tenant_isolation ON deck_templates
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON deck_templates TO app_user;
    END IF;
END
$$;
