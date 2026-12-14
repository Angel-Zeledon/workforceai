-- Rollback of 1421_request_forms.sql: forms go back to plain blanks; the version history is dropped.
DROP TABLE IF EXISTS request_library_versions;
ALTER TABLE request_library DROP COLUMN IF EXISTS schema, DROP COLUMN IF EXISTS version;
