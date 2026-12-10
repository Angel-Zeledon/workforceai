-- Soft delete of branches of the department tree (Ola B, tree part 2). Nothing is physically deleted: a department
-- that is closed (or merged into another) keeps its row, its id and everything keyed to that id (files, memory,
-- history, audit) and can be restored for a period.
--   deleted_at     when the branch was closed; NULL = alive. Every read of the tree skips the closed rows.
--   delete_batch   the whole branch closed together shares one batch: restoring the root restores the batch.
--   delete_reason  'archived' (closed by a person) | 'merged' (its content went into merged_into).
--   recover_until  the recovery period; after it the API refuses to restore (the data is still there).
-- The name stays unique among LIVE siblings only, so a closed «Proveedores» does not block a new one.
-- Additive and idempotent. Down: backend/migrations/down/1220_department_archive_down.sql.

ALTER TABLE departments ADD COLUMN IF NOT EXISTS deleted_at    TIMESTAMPTZ;
ALTER TABLE departments ADD COLUMN IF NOT EXISTS deleted_by    TEXT NOT NULL DEFAULT '';
ALTER TABLE departments ADD COLUMN IF NOT EXISTS delete_batch  TEXT NOT NULL DEFAULT '';
ALTER TABLE departments ADD COLUMN IF NOT EXISTS delete_reason TEXT NOT NULL DEFAULT '';
ALTER TABLE departments ADD COLUMN IF NOT EXISTS merged_into   TEXT NOT NULL DEFAULT '';
ALTER TABLE departments ADD COLUMN IF NOT EXISTS recover_until TIMESTAMPTZ;

DROP INDEX IF EXISTS departments_sibling_name_uq;
CREATE UNIQUE INDEX IF NOT EXISTS departments_sibling_name_uq ON departments (org_id, parent_id, lower(name)) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS departments_archived_idx ON departments (org_id, delete_batch) WHERE deleted_at IS NOT NULL;
