-- Rollback of 1461_request_practice.sql.
ALTER TABLE requests DROP COLUMN IF EXISTS practice;
