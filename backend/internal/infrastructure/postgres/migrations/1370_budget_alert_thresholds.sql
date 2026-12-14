-- Configurable budget alerts: the percentages of a cap at which the budget owners are told (e.g. 50 / 80 / 100), and the
-- ledger that makes each notice go out ONCE per threshold and period even when several instances run.
--
-- budget_cap_modes.alert_pcts      the thresholds of the department or agent cap; empty = nobody configured it (the notice
--                                  at 80 % it always had).
-- person_quota_config.alert_pcts   the same for the monthly quota per person; empty = the notice at 80 %.
-- budget_alerts_sent               one row per notice already sent; the INSERT ... ON CONFLICT DO NOTHING is the claim:
--                                  whoever inserts the row sends the notice, any other instance finds it taken.
--
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1370_budget_alert_thresholds_down.sql.

ALTER TABLE budget_cap_modes ADD COLUMN IF NOT EXISTS alert_pcts INT[] NOT NULL DEFAULT '{}';
ALTER TABLE person_quota_config ADD COLUMN IF NOT EXISTS alert_pcts INT[] NOT NULL DEFAULT '{}';

CREATE TABLE IF NOT EXISTS budget_alerts_sent (
    org_id    TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    alert_key TEXT NOT NULL CHECK (char_length(alert_key) BETWEEN 1 AND 400),
    sent_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, alert_key)
);

DO $$
BEGIN
    ALTER TABLE budget_alerts_sent ENABLE ROW LEVEL SECURITY;
    ALTER TABLE budget_alerts_sent FORCE ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON budget_alerts_sent;
    CREATE POLICY tenant_isolation ON budget_alerts_sent
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON budget_alerts_sent TO app_user;
    END IF;
END $$;
