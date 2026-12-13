-- Rollback of 1390_invitation_kind.sql: invitations go back to meaning employee.
ALTER TABLE invitations DROP COLUMN IF EXISTS kind, DROP COLUMN IF EXISTS sponsor_id, DROP COLUMN IF EXISTS company, DROP COLUMN IF EXISTS ends_at;
