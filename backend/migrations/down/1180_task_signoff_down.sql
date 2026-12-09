-- Down of 1180_task_signoff.sql: sign-off steps waiting for a person would run as ordinary agent steps.
ALTER TABLE tasks DROP COLUMN IF EXISTS signoff;
