-- Playbook de cláusulas de un departamento (internal/docassets): posición estándar, alternativas aceptables y líneas
-- rojas por tipo de cláusula. Cada guardado es una versión nueva (nunca se edita una anterior): la revisión de un
-- contrato cita la versión con la que comparó.
--
-- playbook_versions: una fila por (departamento, versión). El departamento "general" es el de toda la empresa; un
-- departamento sin playbook propio hereda el del más cercano por encima.
--
-- Aditiva e idempotente. Aislamiento por empresa como 202_rls_policies.sql. Down: backend/migrations/down/1400_playbooks_down.sql.

CREATE TABLE IF NOT EXISTS playbook_versions (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    department_id TEXT NOT NULL CHECK (department_id <> ''),
    version       INTEGER NOT NULL CHECK (version >= 1),
    name          TEXT NOT NULL DEFAULT '',
    clauses       JSONB NOT NULL DEFAULT '[]'::jsonb,
    note          TEXT NOT NULL DEFAULT '',
    created_by    TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, department_id, version)
);

DO $$
BEGIN
    ALTER TABLE playbook_versions ENABLE ROW LEVEL SECURITY;
    ALTER TABLE playbook_versions FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON playbook_versions;
    CREATE POLICY tenant_isolation ON playbook_versions
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT ON playbook_versions TO app_user;
    END IF;
END
$$;
