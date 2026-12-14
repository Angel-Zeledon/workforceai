-- Rollback of 1450_department_cycles.sql: the country settings and the switched-on cycle tasks are dropped. The schedules
-- the tasks created stay in event_triggers (they would then fire every day at their hour: delete them from the triggers
-- screen, or run the statement below first).
DELETE FROM event_triggers WHERE id IN (SELECT trigger_id FROM cycle_activations);
DROP TABLE IF EXISTS cycle_activations;
DROP TABLE IF EXISTS cycle_settings;
