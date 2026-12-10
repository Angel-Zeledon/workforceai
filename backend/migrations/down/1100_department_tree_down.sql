-- Down of 1100_department_tree.sql: the name is unique in the whole company again. It stops with a message when two
-- departments of different branches share a name (rename one of them first); nothing is changed then.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM departments GROUP BY org_id, lower(name) HAVING count(*) > 1) THEN
        RAISE EXCEPTION 'departments with the same name in different branches exist: rename them before going down';
    END IF;
END $$;
DROP INDEX IF EXISTS departments_sibling_name_uq;
DROP INDEX IF EXISTS departments_parent_idx;
DROP INDEX IF EXISTS office_members_office_idx;
CREATE UNIQUE INDEX IF NOT EXISTS departments_name_uq ON departments (org_id, lower(name));
