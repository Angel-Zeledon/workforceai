-- Requests to another department (docs/superpowers/specs/2026-12-07-uso-corporativo-de-la-ia.md, change 2).
--   xreq_types     what a department publishes under "Lo que puedes pedirnos": a request type with a small form, whether
--                  attachments are allowed, whether the receiving leader approves before work starts, and the turnaround.
--   xreq_requests  one row per request from a department to another. The attachments carry their extracted text and are
--                  shared ONLY for this request (they never become files of the receiving department). work_request_id is
--                  the request the RECEIVING department's agents run; result_* is what goes back to the requester.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS xreq_types (
    id                TEXT NOT NULL,
    org_id            TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id         TEXT NOT NULL,
    title             TEXT NOT NULL,
    description       TEXT NOT NULL DEFAULT '',
    fields            JSONB NOT NULL DEFAULT '[]',
    allow_attachments BOOLEAN NOT NULL DEFAULT FALSE,
    needs_approval    BOOLEAN NOT NULL DEFAULT TRUE,
    turnaround_days   INTEGER NOT NULL DEFAULT 0 CHECK (turnaround_days >= 0),
    active            BOOLEAN NOT NULL DEFAULT TRUE,
    created_by        TEXT NOT NULL DEFAULT '',
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS xreq_types_office_idx ON xreq_types (org_id, office_id);

CREATE TABLE IF NOT EXISTS xreq_requests (
    id                TEXT NOT NULL,
    org_id            TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    type_id           TEXT NOT NULL,
    type_title        TEXT NOT NULL,
    from_office       TEXT NOT NULL,
    to_office         TEXT NOT NULL,
    requested_by      TEXT NOT NULL DEFAULT '',
    requested_by_name TEXT NOT NULL DEFAULT '',
    title             TEXT NOT NULL,
    answers           JSONB NOT NULL DEFAULT '[]',
    attachments       JSONB NOT NULL DEFAULT '[]',
    needs_approval    BOOLEAN NOT NULL DEFAULT TRUE,
    status            TEXT NOT NULL DEFAULT 'sent'
                      CHECK (status IN ('sent', 'accepted', 'running', 'delivered', 'rejected', 'failed', 'cancelled')),
    reason            TEXT NOT NULL DEFAULT '',
    decided_by        TEXT NOT NULL DEFAULT '',
    decided_at        TIMESTAMPTZ,
    work_request_id   TEXT NOT NULL DEFAULT '',
    result_text       TEXT NOT NULL DEFAULT '',
    result_path       TEXT NOT NULL DEFAULT '',
    due_at            TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    delivered_at      TIMESTAMPTZ,
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS xreq_requests_to_idx ON xreq_requests (org_id, to_office, status, created_at);
CREATE INDEX IF NOT EXISTS xreq_requests_from_idx ON xreq_requests (org_id, from_office, created_at);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['xreq_types', 'xreq_requests']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
                 USING      (org_id = app_current_org())
                 WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
        END IF;
    END LOOP;
END
$$;
