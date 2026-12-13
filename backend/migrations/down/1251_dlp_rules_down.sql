-- Rollback of 1251_dlp_rules.sql: the rules are dropped and calls are no longer looked at.
DROP TABLE IF EXISTS dlp_rules;
