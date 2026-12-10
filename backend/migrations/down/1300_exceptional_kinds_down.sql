-- Rollback of 1300_exceptional_kinds.sql: the cases go back to one approval (the investigations keep their rows).
ALTER TABLE exceptional_access DROP CONSTRAINT IF EXISTS exceptional_access_basis_len_chk;
ALTER TABLE exceptional_access DROP CONSTRAINT IF EXISTS exceptional_access_confidential_chk;
ALTER TABLE exceptional_access DROP CONSTRAINT IF EXISTS exceptional_access_mode_chk;
ALTER TABLE exceptional_access DROP CONSTRAINT IF EXISTS exceptional_access_kind_chk;
ALTER TABLE exceptional_access DROP COLUMN IF EXISTS approvals;
ALTER TABLE exceptional_access DROP COLUMN IF EXISTS legal_basis;
ALTER TABLE exceptional_access DROP COLUMN IF EXISTS confidential;
ALTER TABLE exceptional_access DROP COLUMN IF EXISTS mode;
ALTER TABLE exceptional_access DROP COLUMN IF EXISTS kind;
