-- Compra corporativa (internal/procurement): facturas con datos fiscales y presupuesto anual por departamento / centro de
-- costos repartido en meses. El contrato (plazo, orden de compra, moneda, condiciones de pago) ya vive en org_contracts
-- (1030); aquí solo lo que faltaba.
--
-- org_invoices: one invoice of the platform to the organization (amounts in cents, in the contract's currency). The
--   operator issues it (server ctl invoice-*); the company reads it. A number is unique per organization.
-- annual_budgets: the budget of one fiscal year (start month, total, status draft | approved).
-- annual_budget_lines: the annual amount of a department and its 12 months. The months can never add up to more than the
--   annual amount and can never be negative (checked here as well as in the service).
--
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1321_procurement_down.sql.

CREATE OR REPLACE FUNCTION wf_cents_sum(v BIGINT[]) RETURNS BIGINT LANGUAGE sql IMMUTABLE AS
$$ SELECT COALESCE(SUM(x), 0)::BIGINT FROM unnest(v) AS x $$;

CREATE OR REPLACE FUNCTION wf_cents_min(v BIGINT[]) RETURNS BIGINT LANGUAGE sql IMMUTABLE AS
$$ SELECT COALESCE(MIN(x), 0)::BIGINT FROM unnest(v) AS x $$;

CREATE TABLE IF NOT EXISTS org_invoices (
    org_id             TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id                 TEXT NOT NULL,
    number             TEXT NOT NULL CHECK (char_length(number) BETWEEN 1 AND 40),
    po_number          TEXT NOT NULL DEFAULT '',
    currency           TEXT NOT NULL CHECK (char_length(currency) BETWEEN 1 AND 8),
    issue_date         DATE NOT NULL,
    due_date           DATE NOT NULL,
    payment_terms_days INT  NOT NULL DEFAULT 0 CHECK (payment_terms_days BETWEEN 0 AND 365),
    period_from        DATE,
    period_to          DATE,
    amount_cents       BIGINT NOT NULL CHECK (amount_cents > 0 AND amount_cents <= 10000000000000),
    tax_cents          BIGINT NOT NULL DEFAULT 0 CHECK (tax_cents >= 0 AND tax_cents <= 10000000000000),
    legal_name         TEXT NOT NULL DEFAULT '',
    tax_id             TEXT NOT NULL DEFAULT '',
    fiscal_address     TEXT NOT NULL DEFAULT '',
    country            TEXT NOT NULL DEFAULT '',
    status             TEXT NOT NULL DEFAULT 'issued' CHECK (status IN ('issued','paid','void')),
    paid_at            TIMESTAMPTZ,
    payment_ref        TEXT NOT NULL DEFAULT '',
    void_reason        TEXT NOT NULL DEFAULT '',
    notes              TEXT NOT NULL DEFAULT '',
    created_by         TEXT NOT NULL DEFAULT '',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id),
    UNIQUE (org_id, number),
    CHECK (due_date >= issue_date),
    CHECK ((status = 'paid') = (paid_at IS NOT NULL)),
    CHECK (period_from IS NULL OR period_to IS NULL OR period_to >= period_from)
);
CREATE INDEX IF NOT EXISTS org_invoices_org_issue_idx ON org_invoices (org_id, issue_date DESC);

CREATE TABLE IF NOT EXISTS annual_budgets (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    fiscal_year INT  NOT NULL CHECK (fiscal_year BETWEEN 2000 AND 2200),
    start_month INT  NOT NULL DEFAULT 1 CHECK (start_month BETWEEN 1 AND 12),
    currency    TEXT NOT NULL CHECK (char_length(currency) BETWEEN 1 AND 8),
    total_cents BIGINT NOT NULL CHECK (total_cents >= 0 AND total_cents <= 10000000000000),
    status      TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','approved')),
    updated_by  TEXT NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    approved_by TEXT NOT NULL DEFAULT '',
    approved_at TIMESTAMPTZ,
    PRIMARY KEY (org_id, fiscal_year),
    CHECK ((status = 'approved') = (approved_at IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS annual_budget_lines (
    org_id        TEXT NOT NULL,
    fiscal_year   INT  NOT NULL,
    department_id TEXT NOT NULL,
    annual_cents  BIGINT NOT NULL CHECK (annual_cents >= 0 AND annual_cents <= 10000000000000),
    months_cents  BIGINT[] NOT NULL,
    PRIMARY KEY (org_id, fiscal_year, department_id),
    FOREIGN KEY (org_id, fiscal_year) REFERENCES annual_budgets(org_id, fiscal_year) ON DELETE CASCADE,
    CHECK (array_length(months_cents, 1) = 12),
    CHECK (wf_cents_min(months_cents) >= 0),
    CHECK (wf_cents_sum(months_cents) <= annual_cents)
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['org_invoices', 'annual_budgets', 'annual_budget_lines']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I
                            USING      (org_id = app_current_org())
                            WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
        END IF;
    END LOOP;
END
$$;
