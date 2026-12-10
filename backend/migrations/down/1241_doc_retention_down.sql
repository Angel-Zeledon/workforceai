-- Rollback of 1241: the types, policies, classifications and the log of deletions by retention are lost. Files already moved to
-- the trash stay in the trash (recoverable by the drive's own restore).
DROP TABLE IF EXISTS doc_retention_log;
DROP TABLE IF EXISTS doc_retention_settings;
DROP TABLE IF EXISTS doc_file_class;
DROP TABLE IF EXISTS doc_folder_rules;
DROP TABLE IF EXISTS doc_retention_policies;
DROP TABLE IF EXISTS doc_types;
