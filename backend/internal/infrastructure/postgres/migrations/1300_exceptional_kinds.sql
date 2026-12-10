-- Exceptional access to a private department, second stage (docs/auditoria-negocio/estructura-y-personas.md, #2):
--   kind          'standard' (decided by the leader of the department) or 'investigation' (two people of compliance)
--   mode          always 'read': the access never changes anything
--   confidential  an investigation whose existence the leader learns only after it is closed (needs legal_basis)
--   legal_basis   what the company recorded for a confidential investigation
--   approvals     who approved, with which role and when (jsonb array); an investigation needs two different people
-- Rows written before keep working: they are standard cases with their one approval inside decided_by.
-- Additive and idempotent. Down: backend/migrations/down/1300_exceptional_kinds_down.sql.
ALTER TABLE exceptional_access ADD COLUMN IF NOT EXISTS kind         TEXT    NOT NULL DEFAULT 'standard';
ALTER TABLE exceptional_access ADD COLUMN IF NOT EXISTS mode         TEXT    NOT NULL DEFAULT 'read';
ALTER TABLE exceptional_access ADD COLUMN IF NOT EXISTS confidential BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE exceptional_access ADD COLUMN IF NOT EXISTS legal_basis  TEXT    NOT NULL DEFAULT '';
ALTER TABLE exceptional_access ADD COLUMN IF NOT EXISTS approvals    JSONB   NOT NULL DEFAULT '[]'::jsonb;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'exceptional_access_kind_chk') THEN
        ALTER TABLE exceptional_access ADD CONSTRAINT exceptional_access_kind_chk CHECK (kind IN ('standard', 'investigation'));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'exceptional_access_mode_chk') THEN
        ALTER TABLE exceptional_access ADD CONSTRAINT exceptional_access_mode_chk CHECK (mode = 'read');
    END IF;
    -- a confidential case is an investigation with a legal basis
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'exceptional_access_confidential_chk') THEN
        ALTER TABLE exceptional_access ADD CONSTRAINT exceptional_access_confidential_chk
            CHECK (NOT confidential OR (kind = 'investigation' AND char_length(btrim(legal_basis)) >= 10));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'exceptional_access_basis_len_chk') THEN
        ALTER TABLE exceptional_access ADD CONSTRAINT exceptional_access_basis_len_chk CHECK (char_length(legal_basis) <= 600);
    END IF;
END
$$;
