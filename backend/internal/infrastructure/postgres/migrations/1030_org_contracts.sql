-- Corporativo: the plan by contract (annual commitment, purchase order, invoice; no card checkout).
--
-- org_plans.plan also accepts 'corporate'. Its AI is not a hard wall: going over the pool is an overage handled by
-- the contract's rule.
--
-- org_limits: the limits of ONE organization, set by the platform's operator for its contract. 0 = "the plan decides",
-- a positive value replaces the plan's one. pool_monthly / pool_annual are the AI pool in the contract's currency
-- (not cost of the model).
--
-- org_contracts: what the company's direction / finance sees (read only on the screen): term, currency, the rate
-- that turns our internal cost of the model into the unit the customer pays, the overage rule, billing contact,
-- purchase order, invoice e-mail, tax id and payment terms.
--
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down:
-- backend/migrations/down/1030_org_contracts_down.sql.

ALTER TABLE org_plans DROP CONSTRAINT IF EXISTS org_plans_plan_check;
ALTER TABLE org_plans ADD CONSTRAINT org_plans_plan_check CHECK (plan IN ('free','pro','max','paid','corporate'));

CREATE TABLE IF NOT EXISTS org_limits (
    org_id       TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    seats        INTEGER NOT NULL DEFAULT 0 CHECK (seats >= 0),
    agents       INTEGER NOT NULL DEFAULT 0 CHECK (agents >= 0),
    departments  INTEGER NOT NULL DEFAULT 0 CHECK (departments >= 0),
    concurrency  INTEGER NOT NULL DEFAULT 0 CHECK (concurrency >= 0),
    pool_monthly DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (pool_monthly >= 0),
    pool_annual  DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (pool_annual >= 0),
    updated_by   TEXT NOT NULL DEFAULT '',
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS org_contracts (
    org_id             TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    term_start         DATE,
    term_end           DATE,
    currency           TEXT NOT NULL DEFAULT 'USD',
    rate_per_cost_usd  DOUBLE PRECISION NOT NULL DEFAULT 1 CHECK (rate_per_cost_usd > 0),
    overage_rule       TEXT NOT NULL DEFAULT 'bill_excess' CHECK (overage_rule IN ('bill_excess','warn_and_approve')),
    billing_contact    TEXT NOT NULL DEFAULT '',
    po_number          TEXT NOT NULL DEFAULT '',
    invoice_email      TEXT NOT NULL DEFAULT '',
    tax_id             TEXT NOT NULL DEFAULT '',
    payment_terms_days INTEGER NOT NULL DEFAULT 30 CHECK (payment_terms_days >= 0),
    updated_by         TEXT NOT NULL DEFAULT '',
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['org_limits', 'org_contracts']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I
                            USING      (org_id = app_current_org())
                            WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE ON %I TO app_user', t);
        END IF;
    END LOOP;
END
$$;
