-- A request made with the sample files of a department's practice mode is marked by the server (audit 2026-12-13 #9, #10).
-- Every report and metric leaves these requests out. Additive; default false keeps every existing request real work.
-- Down: backend/migrations/down/1461_request_practice_down.sql.
ALTER TABLE requests ADD COLUMN IF NOT EXISTS practice BOOLEAN NOT NULL DEFAULT false;
