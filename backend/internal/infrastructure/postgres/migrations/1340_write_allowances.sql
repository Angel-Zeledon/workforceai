-- Permisos de escritura sin aprobación (internal/riskallow): por defecto toda acción de clase WRITE de una conexión
-- espera a una persona, sea cual sea la autonomía del agente. Solo la función de cumplimiento puede dar, por capacidad y
-- por departamento, un permiso (con motivo) para que esa capacidad corra sin aprobación en ese departamento y en los
-- que cuelgan de él. Las acciones DESTRUCTIVAS nunca tienen permiso.
--
-- write_allowances: una fila por (departamento o '' = toda la empresa, capacidad "proveedor/capacidad").
--   allow = true  concede el permiso; allow = false lo niega expresamente (la regla más estricta del árbol gana).
--   reason es obligatorio: queda en la auditoría y a la vista de quien lo mira.
--
-- Aditiva e idempotente. Aislamiento por empresa como 202_rls_policies.sql. Down: backend/migrations/down/1340_write_allowances_down.sql.

CREATE TABLE IF NOT EXISTS write_allowances (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    department_id TEXT NOT NULL DEFAULT '',
    capability    TEXT NOT NULL CHECK (capability <> ''),
    allow         BOOLEAN NOT NULL,
    reason        TEXT NOT NULL CHECK (btrim(reason) <> ''),
    set_by        TEXT NOT NULL DEFAULT '',
    set_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, department_id, capability)
);

DO $$
BEGIN
    ALTER TABLE write_allowances ENABLE ROW LEVEL SECURITY;
    ALTER TABLE write_allowances FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON write_allowances;
    CREATE POLICY tenant_isolation ON write_allowances
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON write_allowances TO app_user;
    END IF;
END
$$;
