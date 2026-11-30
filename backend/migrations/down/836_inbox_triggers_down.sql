-- Rollback of 836_inbox_triggers.sql. Every inbox goes back to storing files only (triggers are lost); the
-- history of which pushes started a request is dropped. The requests already started stay as they are.
DROP INDEX IF EXISTS data_inbox_pushes_triggered_idx;
ALTER TABLE data_inbox_pushes DROP COLUMN IF EXISTS triggered_at;
ALTER TABLE data_inbox_pushes DROP COLUMN IF EXISTS request_id;
ALTER TABLE data_inbox_pushes DROP COLUMN IF EXISTS payload_hash;
ALTER TABLE data_inboxes DROP COLUMN IF EXISTS trigger_by;
ALTER TABLE data_inboxes DROP COLUMN IF EXISTS trigger_max_per_hour;
ALTER TABLE data_inboxes DROP COLUMN IF EXISTS trigger_agent;
ALTER TABLE data_inboxes DROP COLUMN IF EXISTS trigger_office;
ALTER TABLE data_inboxes DROP COLUMN IF EXISTS trigger_instruction;
ALTER TABLE data_inboxes DROP COLUMN IF EXISTS trigger_enabled;
