-- Shared services (docs/auditoria-negocio/estructura-y-personas.md #7): a department (Finanzas, RR. HH., TI) marked as a
-- service of the whole company. The other departments send it requests (internal/xreq) and see only the status of their
-- own; the service sees only what each requester sent (the request and its attachments, never the requester's other
-- files) and its work is charged back to the department that asked (internal/chargeback), not to the service.
-- The department stays as sealed as before: marking it opens a door for requests, nothing else.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1313_shared_services_down.sql.

CREATE TABLE IF NOT EXISTS shared_services (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id   TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '' CHECK (char_length(description) <= 600),
    enabled_by  TEXT NOT NULL DEFAULT '',
    enabled_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id)
);

DO $$
BEGIN
    ALTER TABLE shared_services ENABLE ROW LEVEL SECURITY;
    ALTER TABLE shared_services FORCE ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON shared_services;
    CREATE POLICY tenant_isolation ON shared_services
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON shared_services TO app_user;
    END IF;
END
$$;
