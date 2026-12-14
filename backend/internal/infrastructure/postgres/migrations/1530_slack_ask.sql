-- Slack as an entry to the assistant (docs/runbooks/slack-y-gmail.md): people may ask from Slack (@mention, DM,
-- /workforce) and the answer comes from the agents of the departments the administrator enabled. No department listed
-- = nobody is answered (explicit opt-in). Idempotent.
ALTER TABLE slack_app_settings ADD COLUMN IF NOT EXISTS ask_enabled BOOLEAN NOT NULL DEFAULT true;
ALTER TABLE slack_app_settings ADD COLUMN IF NOT EXISTS office_ids TEXT[] NOT NULL DEFAULT '{}';
