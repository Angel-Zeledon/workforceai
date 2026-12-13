-- Interruptor de un departamento (internal/controls): un responsable de la rama o la dirección detiene un departamento
-- y todo lo que cuelga de él; los agentes de esas oficinas no arrancan trabajo nuevo ni ejecutan acciones hasta que se
-- reanuda. Se hereda por el árbol (parar un departamento para a sus subdepartamentos).
--
-- office_stops: una fila por departamento detenido (al reanudar se borra; el motivo y quién queda en la auditoría).
--
-- Aditiva e idempotente. Aislamiento por empresa como 202_rls_policies.sql. Down: backend/migrations/down/1341_office_stops_down.sql.

CREATE TABLE IF NOT EXISTS office_stops (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    department_id TEXT NOT NULL CHECK (department_id <> ''),
    reason        TEXT NOT NULL CHECK (btrim(reason) <> ''),
    stopped_by    TEXT NOT NULL DEFAULT '',
    stopped_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, department_id)
);

DO $$
BEGIN
    ALTER TABLE office_stops ENABLE ROW LEVEL SECURITY;
    ALTER TABLE office_stops FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON office_stops;
    CREATE POLICY tenant_isolation ON office_stops
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON office_stops TO app_user;
    END IF;
END
$$;
