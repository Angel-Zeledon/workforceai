-- Rollback of 1250_event_triggers.sql: every trigger, its replay cache and its history are dropped. The requests the
-- triggers already started stay as they are.
DROP TABLE IF EXISTS trigger_runs;
DROP TABLE IF EXISTS trigger_seen;
DROP TABLE IF EXISTS event_triggers;
