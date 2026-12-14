-- Rollback of 1531_gmail_addon.sql: the Gmail add-on settings and the action dedupe rows are lost; the add-on stops
-- answering (404) until the migration is applied again and an administrator configures it again.
DROP TABLE IF EXISTS gmail_addon_actions;
DROP TABLE IF EXISTS gmail_addon_settings;
