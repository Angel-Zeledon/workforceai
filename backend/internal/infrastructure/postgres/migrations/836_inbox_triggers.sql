-- Inbox triggers (internal/inboxes/trigger.go): a data inbox may START WORK when something arrives. Off by default.
-- The request it starts is asked from trigger_office (the office model decides who works on it), runs on behalf of
-- trigger_by (the person who saved the trigger) and is marked tainted (third-party content), so every side-effect
-- action in it needs a human approval.
--
-- data_inboxes        the trigger configuration (instruction, office, optional agent, requests per hour).
-- data_inbox_pushes   payload_hash / request_id / triggered_at of the pushes that started a request: they feed the
--                     per-hour rate limit and the 10-minute dedupe of the same payload.
--
-- Additive and idempotent; RLS is untouched (both tables already carry the tenant policy of 803_data_inboxes.sql).
-- Down: backend/migrations/down/836_inbox_triggers_down.sql.

ALTER TABLE data_inboxes ADD COLUMN IF NOT EXISTS trigger_enabled      BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE data_inboxes ADD COLUMN IF NOT EXISTS trigger_instruction  TEXT    NOT NULL DEFAULT '' CHECK (char_length(trigger_instruction) <= 2000);
ALTER TABLE data_inboxes ADD COLUMN IF NOT EXISTS trigger_office       TEXT    NOT NULL DEFAULT '';
ALTER TABLE data_inboxes ADD COLUMN IF NOT EXISTS trigger_agent        TEXT    NOT NULL DEFAULT '';
ALTER TABLE data_inboxes ADD COLUMN IF NOT EXISTS trigger_max_per_hour INTEGER NOT NULL DEFAULT 20 CHECK (trigger_max_per_hour BETWEEN 1 AND 20);
ALTER TABLE data_inboxes ADD COLUMN IF NOT EXISTS trigger_by           TEXT    NOT NULL DEFAULT '';

ALTER TABLE data_inbox_pushes ADD COLUMN IF NOT EXISTS payload_hash TEXT NOT NULL DEFAULT '';
ALTER TABLE data_inbox_pushes ADD COLUMN IF NOT EXISTS request_id   TEXT NOT NULL DEFAULT '';
ALTER TABLE data_inbox_pushes ADD COLUMN IF NOT EXISTS triggered_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS data_inbox_pushes_triggered_idx ON data_inbox_pushes (org_id, inbox_id, triggered_at DESC) WHERE triggered_at IS NOT NULL;
