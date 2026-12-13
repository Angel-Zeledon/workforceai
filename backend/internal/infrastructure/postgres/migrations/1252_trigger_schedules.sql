-- Schedule triggers (internal/triggers/schedule.go): a trigger may start work on a cron-like schedule read in an IANA time zone.
--
-- event_triggers.cron / timezone   the schedule ("0 9 * * mon-fri", "America/Mexico_City"); only kind 'schedule' uses them.
-- scheduler_leases                 one row per named lease: the instance that holds "triggers-scheduler" scans the schedules, the
--                                  others wait. It carries no tenant data, so it has no row-level security. Each occurrence is
--                                  still claimed once in trigger_seen (migration 1250), so a lease that changes hands in the middle
--                                  of a pass cannot fire an occurrence twice.
-- Additive and idempotent. Down: backend/migrations/down/1252_trigger_schedules_down.sql.

ALTER TABLE event_triggers ADD COLUMN IF NOT EXISTS cron     TEXT NOT NULL DEFAULT '' CHECK (char_length(cron) <= 120);
ALTER TABLE event_triggers ADD COLUMN IF NOT EXISTS timezone TEXT NOT NULL DEFAULT '' CHECK (char_length(timezone) <= 64);

ALTER TABLE event_triggers DROP CONSTRAINT IF EXISTS event_triggers_kind_check;
ALTER TABLE event_triggers ADD CONSTRAINT event_triggers_kind_check CHECK (kind IN ('webhook', 'connector_event', 'folder', 'schedule'));
ALTER TABLE event_triggers DROP CONSTRAINT IF EXISTS event_triggers_schedule_check;
ALTER TABLE event_triggers ADD CONSTRAINT event_triggers_schedule_check CHECK (kind <> 'schedule' OR (cron <> '' AND timezone <> ''));

CREATE TABLE IF NOT EXISTS scheduler_leases (
    name   TEXT PRIMARY KEY CHECK (char_length(name) BETWEEN 1 AND 80),
    holder TEXT NOT NULL CHECK (char_length(holder) BETWEEN 1 AND 200),
    until  TIMESTAMPTZ NOT NULL
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE ON scheduler_leases TO app_user;
    END IF;
END
$$;
