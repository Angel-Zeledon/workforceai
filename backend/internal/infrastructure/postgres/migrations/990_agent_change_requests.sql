-- "Pedir un cambio a mi agente" (docs/superpowers/specs/2026-12-07-puesto-agente-configuracion-design.md, P14): an
-- employee describes what they would like different in their agent; the agent's responsible (else the department's
-- leader, else the direction) answers it from "Te necesitan" with a short note the employee reads.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS agent_change_requests (
    id          TEXT NOT NULL,
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    person_id   TEXT NOT NULL,
    agent_id    TEXT NOT NULL,
    office_id   TEXT NOT NULL DEFAULT '',
    text        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'declined')),
    note        TEXT NOT NULL DEFAULT '',
    resolved_by TEXT NOT NULL DEFAULT '',
    seen        BOOLEAN NOT NULL DEFAULT false,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at TIMESTAMPTZ,
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS agent_change_requests_open_idx ON agent_change_requests (org_id, status, created_at);
CREATE INDEX IF NOT EXISTS agent_change_requests_person_idx ON agent_change_requests (org_id, person_id, created_at);

DO $$
BEGIN
    ALTER TABLE agent_change_requests ENABLE ROW LEVEL SECURITY;
    ALTER TABLE agent_change_requests FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON agent_change_requests;
    CREATE POLICY tenant_isolation ON agent_change_requests
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON agent_change_requests TO app_user;
    END IF;
END
$$;
