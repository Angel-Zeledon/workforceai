-- Column mapping of a bank or ledger file, remembered per bank account (fs.finance_report): the person tells once which
-- column is the date, the amount and the description, and the next file of the same account is read without asking.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS bank_statement_mappings (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    account_key TEXT NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('bank', 'ledger')),
    mapping     JSONB NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, account_key, role)
);

DO $$
BEGIN
    ALTER TABLE bank_statement_mappings ENABLE ROW LEVEL SECURITY;
    ALTER TABLE bank_statement_mappings FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON bank_statement_mappings;
    CREATE POLICY tenant_isolation ON bank_statement_mappings
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON bank_statement_mappings TO app_user;
    END IF;
END
$$;
