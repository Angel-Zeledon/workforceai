-- Functions of direction (owner decision 2026-12-07): an administrator holds the functions the owner gave them
-- (business, platform, compliance, finance). NULL = not narrowed yet: the administrator keeps every function, which is
-- what every administrator had before. Existing administrators are set explicitly to all four so nothing changes
-- for them and the owner can narrow them afterwards. memberships is not under RLS (like the rest of the auth tables).
-- Down: backend/migrations/down/1050_member_functions_down.sql.

ALTER TABLE memberships ADD COLUMN IF NOT EXISTS functions TEXT[];
ALTER TABLE memberships DROP CONSTRAINT IF EXISTS memberships_functions_valid;
ALTER TABLE memberships ADD CONSTRAINT memberships_functions_valid
    CHECK (functions IS NULL OR functions <@ ARRAY['business', 'platform', 'compliance', 'finance']::TEXT[]);
UPDATE memberships SET functions = ARRAY['business', 'platform', 'compliance', 'finance']::TEXT[]
 WHERE role = 'admin' AND functions IS NULL;
