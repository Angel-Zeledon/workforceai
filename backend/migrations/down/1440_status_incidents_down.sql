-- Rollback of 1440_status_incidents.sql: the published incidents are dropped.
DROP TABLE IF EXISTS status_incidents;
