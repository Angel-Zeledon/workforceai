-- Rollback of 1530_slack_ask.sql: the per-department enablement of the Slack assistant is lost; the channel keeps
-- working for approvals and commands.
ALTER TABLE slack_app_settings DROP COLUMN IF EXISTS office_ids;
ALTER TABLE slack_app_settings DROP COLUMN IF EXISTS ask_enabled;
