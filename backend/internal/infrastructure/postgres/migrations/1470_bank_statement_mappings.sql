-- Column mapping of a bank or ledger file, remembered per department and bank account (fs.finance_report, the finance
-- screen): the person tells once which column is the date, the amount and the description, and the next file of the same
-- account is read without asking. A department never sees the mappings of another. office_id '' = General.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS bank_statement_mappings (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id   TEXT NOT NULL DEFAULT '',
    account_key TEXT NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('bank', 'ledger')),
    mapping     JSONB NOT NULL,
    updated_by  TEXT NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id, account_key, role)
);

-- One reconciliation run kept for a person to review: suggestions are confirmed or rejected in batch, audited, and the
-- workbook is exported again with the decisions in it (internal/reconreview). version is the optimistic lock.
CREATE TABLE IF NOT EXISTS recon_reviews (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id         TEXT NOT NULL,
    office_id  TEXT NOT NULL,
    title      TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    version    INT NOT NULL DEFAULT 1,
    state      JSONB NOT NULL,
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS recon_reviews_office_idx ON recon_reviews (org_id, office_id, created_at DESC);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['bank_statement_mappings', 'recon_reviews'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
        END IF;
    END LOOP;
END
$$;
