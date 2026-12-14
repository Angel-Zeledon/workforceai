-- Operations and IT work objects (internal/opsit): access requests with their evidence, the ledger of what was granted,
-- access templates per position, IT tickets with SLA, photo captures (count sheets, delivery notes, labels) with their
-- confirmation, imported procedures (SOP) and their runs, document validity, change windows and the CAB agenda, assets and
-- licenses imported from CSV, ITSM hand-offs.
--
-- One row = one JSON document of a kind; who may read it is decided by the service (department, role), never by a screen.
-- `ref` is a secondary key a kind looks up by (the person an access request is about, the asker of a ticket).
-- Offline drafts of the frontline are NOT here: they live only in the browser, encrypted, and are cleared on logout.
--
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1540_opsit_down.sql.

CREATE TABLE IF NOT EXISTS opsit_docs (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,
    id         TEXT NOT NULL,
    dept_id    TEXT NOT NULL DEFAULT '',
    ref        TEXT NOT NULL DEFAULT '',
    data       JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, kind, id)
);
CREATE INDEX IF NOT EXISTS opsit_docs_dept_idx ON opsit_docs (org_id, kind, dept_id);
CREATE INDEX IF NOT EXISTS opsit_docs_ref_idx  ON opsit_docs (org_id, kind, ref);

DO $$
BEGIN
    EXECUTE 'ALTER TABLE opsit_docs ENABLE ROW LEVEL SECURITY';
    EXECUTE 'ALTER TABLE opsit_docs FORCE  ROW LEVEL SECURITY';
    EXECUTE 'DROP POLICY IF EXISTS tenant_isolation ON opsit_docs';
    EXECUTE 'CREATE POLICY tenant_isolation ON opsit_docs
                 USING      (org_id = app_current_org())
                 WITH CHECK (org_id = app_current_org())';
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON opsit_docs TO app_user';
    END IF;
END
$$;
