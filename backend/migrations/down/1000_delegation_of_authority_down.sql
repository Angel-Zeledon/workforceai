-- Down of 1000_delegation_of_authority.sql: the approvals lose who their rule named, their deadline and the level they
-- reached (the approvals themselves, their decisions and their audit stay). The rules keep "approver" in their JSON, which
-- the older code ignores (their role stays); "the one who asks does not approve" stays on for the approvals already
-- marked.
ALTER TABLE approvals DROP COLUMN IF EXISTS escalation_level;
ALTER TABLE approvals DROP COLUMN IF EXISTS levels;
ALTER TABLE approvals DROP COLUMN IF EXISTS deadline_hours;
ALTER TABLE approvals DROP COLUMN IF EXISTS approver_ref;
ALTER TABLE approvals DROP COLUMN IF EXISTS approver_kind;
