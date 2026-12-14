-- Sales and customer-service documents (internal/sdoc): price lists, CRM proposed changes, customer cases, SLA policies,
-- knowledge proposals, return rules, PROFECO complaints, renewals, forecast and surveys. One row per document, tenant
-- table under forced RLS; each module keeps its own typed JSON in `data` and its department in `office_id`, so a case
-- or a price list of one department is never listed for another.
-- Additive and idempotent. Down: backend/migrations/down/1510_sales_service_docs_down.sql.

CREATE TABLE IF NOT EXISTS sales_docs (
    org_id     TEXT        NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    kind       TEXT        NOT NULL CHECK (char_length(kind) BETWEEN 1 AND 40),
    id         TEXT        NOT NULL CHECK (char_length(id) BETWEEN 1 AND 120),
    office_id  TEXT        NOT NULL DEFAULT '',
    data       JSONB       NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, kind, id)
);
CREATE INDEX IF NOT EXISTS sales_docs_office_idx ON sales_docs (org_id, kind, office_id, created_at);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['sales_docs']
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
