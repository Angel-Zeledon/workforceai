-- Rollback of 1060: the modes and the period are lost (every cap goes back to the default).
DROP TABLE IF EXISTS budget_period_settings;
DROP TABLE IF EXISTS budget_cap_modes;
