-- RR. HH. and Legal work objects (internal/hrlegal): contract calendar, transparency packs, signing envelopes, powers,
-- records of processing, rights requests, training, offboarding checklists (hl_docs) and the CONFIDENTIAL ones
-- (hl_private: cases, case notes, the access log of a case, payroll reviews and period snapshots).
--
-- One row = one JSON document of a kind; the rules of who may read it live in the service, never in a screen.
-- hl_private is NEVER part of the organization export (tenantdata.ExcludedFromExport): a case or a payroll review is
-- readable only through the service, by the people named in it, and every read of a case is logged.
-- Columns avoid person-looking names on purpose (people are inside data); created_by is an attribution (auto-pseudonymized).
--
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1490_hr_legal_down.sql.

CREATE TABLE IF NOT EXISTS hl_docs (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,
    id         TEXT NOT NULL,
    dept_id    TEXT NOT NULL DEFAULT '',
    data       JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, kind, id)
);
CREATE INDEX IF NOT EXISTS hl_docs_kind_idx ON hl_docs (org_id, kind, dept_id);

CREATE TABLE IF NOT EXISTS hl_private (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,
    id         TEXT NOT NULL,
    case_id    TEXT NOT NULL DEFAULT '',
    data       JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, kind, id)
);
CREATE INDEX IF NOT EXISTS hl_private_case_idx ON hl_private (org_id, kind, case_id);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['hl_docs', 'hl_private']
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
