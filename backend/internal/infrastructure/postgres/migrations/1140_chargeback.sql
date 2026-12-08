-- Imputación (showback / chargeback): the monthly allocation of the AI consumption to cost centres.
--
-- chargeback_centres: the cost-centre code (and optional GL account) of a department. Set by Finanzas or the business
--   direction; when a department has no row the code of the org chart is shown instead.
-- chargeback_settings: the rule Finanzas picks for the shared (General) cost: none | by_usage | by_headcount.
-- chargeback_periods: a CLOSED month. snapshot is the frozen report (in the contract's currency): later usage or a
--   later change of the contract rate never touches it. Re-opening deletes the row; chargeback_log keeps who and why.
-- chargeback_log: closing and re-opening of every period (re-opening carries its reason).
--
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1140_chargeback_down.sql.

CREATE TABLE IF NOT EXISTS chargeback_centres (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    department_id TEXT NOT NULL,
    code          TEXT NOT NULL CHECK (char_length(code) BETWEEN 1 AND 32),
    gl_account    TEXT NOT NULL DEFAULT '' CHECK (char_length(gl_account) <= 32),
    updated_by    TEXT NOT NULL DEFAULT '',
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, department_id)
);

CREATE TABLE IF NOT EXISTS chargeback_settings (
    org_id      TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    shared_rule TEXT NOT NULL DEFAULT 'none' CHECK (shared_rule IN ('none','by_usage','by_headcount')),
    updated_by  TEXT NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS chargeback_periods (
    org_id    TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    period    TEXT NOT NULL CHECK (period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    currency  TEXT NOT NULL,
    total     DOUBLE PRECISION NOT NULL DEFAULT 0,
    snapshot  JSONB NOT NULL,
    closed_by TEXT NOT NULL DEFAULT '',
    closed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    rate      DOUBLE PRECISION NOT NULL DEFAULT 1, -- the contract's rate then: ours, never shown
    PRIMARY KEY (org_id, period)
);

CREATE TABLE IF NOT EXISTS chargeback_log (
    id       TEXT PRIMARY KEY,
    org_id   TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    period   TEXT NOT NULL,
    action   TEXT NOT NULL CHECK (action IN ('close','reopen')),
    actor    TEXT NOT NULL DEFAULT '',
    reason   TEXT NOT NULL DEFAULT '',
    total    DOUBLE PRECISION NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT '',
    ts       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS chargeback_log_org_ts_idx ON chargeback_log (org_id, ts DESC);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['chargeback_centres', 'chargeback_settings', 'chargeback_periods', 'chargeback_log']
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
