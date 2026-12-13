-- Down of 1220_department_archive.sql: closed departments stop being recoverable. It stops with a message while any
-- department is closed (restore or purge them first), and then the name is unique among siblings again, as in 1100.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM departments WHERE deleted_at IS NOT NULL) THEN
        RAISE EXCEPTION 'closed departments exist: restore them or purge them before going down';
    END IF;
END $$;
DROP INDEX IF EXISTS departments_archived_idx;
DROP INDEX IF EXISTS departments_sibling_name_uq;
CREATE UNIQUE INDEX IF NOT EXISTS departments_sibling_name_uq ON departments (org_id, parent_id, lower(name));
ALTER TABLE departments DROP COLUMN IF EXISTS recover_until;
ALTER TABLE departments DROP COLUMN IF EXISTS merged_into;
ALTER TABLE departments DROP COLUMN IF EXISTS delete_reason;
ALTER TABLE departments DROP COLUMN IF EXISTS delete_batch;
ALTER TABLE departments DROP COLUMN IF EXISTS deleted_by;
ALTER TABLE departments DROP COLUMN IF EXISTS deleted_at;
