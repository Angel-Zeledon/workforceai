-- Rollback of 1313_shared_services.sql: departments stop being marked as shared services (their request types stay).
DROP TABLE IF EXISTS shared_services;
