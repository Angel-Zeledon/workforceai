-- Down of 1370_budget_alert_thresholds.sql: the configured thresholds and the ledger of sent notices are lost (every cap
-- tells at 80 % again, and the notices may repeat once).
DROP TABLE IF EXISTS budget_alerts_sent;
ALTER TABLE person_quota_config DROP COLUMN IF EXISTS alert_pcts;
ALTER TABLE budget_cap_modes DROP COLUMN IF EXISTS alert_pcts;
