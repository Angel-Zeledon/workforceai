-- Plazos de aprobación configurables (internal/approvalsla): cuánto espera cada nivel de la cadena (líder, líder superior,
-- dirección) antes de que la aprobación suba, y cada cuánto se recuerda al nivel en curso. Una aprobación sin respuesta
-- sube de nivel y solo caduca (como rechazo, sin culpar al agente) tras el último plazo.
--
-- approval_sla: one row per organization (department_id = '') or per department. The effective plazo of an approval is
--   the STRICTEST (smallest level_hours) of its department, the departments above it and the organization: rules go down
--   the tree and the strictest wins. level_hours are business hours (Monday to Friday).
--
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1322_approval_sla_down.sql.

CREATE TABLE IF NOT EXISTS approval_sla (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    department_id TEXT NOT NULL DEFAULT '',
    level_hours   INT  NOT NULL CHECK (level_hours BETWEEN 1 AND 720),
    remind_hours  INT  NOT NULL DEFAULT 0 CHECK (remind_hours BETWEEN 0 AND 720),
    updated_by    TEXT NOT NULL DEFAULT '',
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, department_id),
    CHECK (remind_hours = 0 OR remind_hours < level_hours)
);

DO $$
BEGIN
    ALTER TABLE approval_sla ENABLE ROW LEVEL SECURITY;
    ALTER TABLE approval_sla FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON approval_sla;
    CREATE POLICY tenant_isolation ON approval_sla
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON approval_sla TO app_user;
    END IF;
END
$$;
