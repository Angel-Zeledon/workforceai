-- Defaults of a department (docs/superpowers/specs/2026-12-07-puesto-agente-configuracion-design.md, P5): what its
-- positions and agents inherit. One row per department that has any:
--   default_level   starting level of the agents of the department ('' = none: the company's / the specialty's applies)
--   spend_cap_usd   monthly spend cap of EACH agent of the department (0 = none); the strictest cap always wins
--   nothing_leaves  every outbound or external action of its agents needs a person's approval, whatever their level
-- Additive and idempotent. Down: backend/migrations/down/946_office_defaults_down.sql.
-- Tenant isolation follows 202_rls_policies.sql. No foreign key to the offices (a closed office keeps its rows, like
-- office_positions).

CREATE TABLE IF NOT EXISTS office_defaults (
    org_id         TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id      TEXT NOT NULL,
    default_level  TEXT NOT NULL DEFAULT '' CHECK (default_level IN ('', 'suggest', 'approve_each', 'rules', 'autonomous')),
    spend_cap_usd  DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (spend_cap_usd >= 0),
    nothing_leaves BOOLEAN NOT NULL DEFAULT false,
    updated_by     TEXT NOT NULL DEFAULT '',
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id)
);

ALTER TABLE office_defaults ENABLE ROW LEVEL SECURITY;
ALTER TABLE office_defaults FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON office_defaults;
CREATE POLICY tenant_isolation ON office_defaults USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON office_defaults TO app_user;
    END IF;
END
$$;
