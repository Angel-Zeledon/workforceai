-- Rollback of 1050_member_functions.sql: administrators go back to holding everything.
ALTER TABLE memberships DROP CONSTRAINT IF EXISTS memberships_functions_valid;
ALTER TABLE memberships DROP COLUMN IF EXISTS functions;
