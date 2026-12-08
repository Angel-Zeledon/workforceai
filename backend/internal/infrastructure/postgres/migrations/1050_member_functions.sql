-- Functions of direction (owner decision 2026-12-07): an administrator holds the functions the owner gave them
-- (business, platform, compliance, finance). NULL = not set: the administrator holds the defaults (business + platform). memberships is not under RLS (like the rest of the auth tables).
-- Down: backend/migrations/down/1050_member_functions_down.sql.

ALTER TABLE memberships ADD COLUMN IF NOT EXISTS functions TEXT[];
ALTER TABLE memberships DROP CONSTRAINT IF EXISTS memberships_functions_valid;
ALTER TABLE memberships ADD CONSTRAINT memberships_functions_valid
    CHECK (functions IS NULL OR functions <@ ARRAY['business', 'platform', 'compliance', 'finance']::TEXT[]);
-- Existing administrators keep exactly what they had (owner decision 2026-12-07, least privilege): the business and the
-- platform; compliance only for those the owner had delegated the export to (compliance_delegates); finance for nobody
-- (only the owner held billing). New administrators start with business + platform (NULL = that default).
UPDATE memberships m SET functions = ARRAY['business', 'platform']::TEXT[]
 WHERE m.role = 'admin' AND m.functions IS NULL;
DO $$
BEGIN
    IF to_regclass('compliance_delegates') IS NOT NULL THEN
        EXECUTE $q$UPDATE memberships m SET functions = ARRAY['business', 'platform', 'compliance']::TEXT[]
                     WHERE m.role = 'admin'
                       AND EXISTS (SELECT 1 FROM compliance_delegates d WHERE d.org_id = m.org_id AND d.user_id = m.user_id)$q$;
    END IF;
END
$$;
