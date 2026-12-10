-- A closed branch (1220) that was not restored within its recovery period is "permanently closed" by the janitor: it can no
-- longer be restored or listed, and its row, its id and everything keyed to that id (files, memory, history, audit) stay
-- where they are. Nothing is physically deleted, and the janitor never closes for good a branch under a legal hold.
-- Additive and idempotent. Down: backend/migrations/down/1223_department_purged_down.sql.

ALTER TABLE departments ADD COLUMN IF NOT EXISTS purged_at TIMESTAMPTZ;
