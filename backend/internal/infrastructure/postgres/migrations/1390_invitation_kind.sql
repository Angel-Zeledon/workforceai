-- An invitation carries the kind of person (employee, contractor, external, auditor), their sponsor, company and end date, so
-- accepting it creates the member already with that kind: there is never a window with employee access. Invitations created
-- before keep meaning employee (kind defaults to 'employee'). Additive and idempotent.
-- Down: backend/migrations/down/1390_invitation_kind_down.sql.
ALTER TABLE invitations ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'employee';
ALTER TABLE invitations ADD COLUMN IF NOT EXISTS sponsor_id TEXT NOT NULL DEFAULT '';
ALTER TABLE invitations ADD COLUMN IF NOT EXISTS company TEXT NOT NULL DEFAULT '';
ALTER TABLE invitations ADD COLUMN IF NOT EXISTS ends_at TIMESTAMPTZ;
