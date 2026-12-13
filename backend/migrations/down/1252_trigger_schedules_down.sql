-- Rollback of 1252_trigger_schedules.sql: schedule triggers are deleted (the old kinds cannot hold them), the lease table is dropped.
DELETE FROM event_triggers WHERE kind = 'schedule';
DROP TABLE IF EXISTS scheduler_leases;
ALTER TABLE event_triggers DROP CONSTRAINT IF EXISTS event_triggers_schedule_check;
ALTER TABLE event_triggers DROP CONSTRAINT IF EXISTS event_triggers_kind_check;
ALTER TABLE event_triggers ADD CONSTRAINT event_triggers_kind_check CHECK (kind IN ('webhook', 'connector_event', 'folder'));
ALTER TABLE event_triggers DROP COLUMN IF EXISTS timezone;
ALTER TABLE event_triggers DROP COLUMN IF EXISTS cron;
