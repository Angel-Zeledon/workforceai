-- Rollback of 1422_extractions.sql: the extractions, their run log and their rows are dropped. The .xlsx files already
-- written stay in the drive.
DROP TABLE IF EXISTS extraction_rows;
DROP TABLE IF EXISTS extraction_runs;
DROP TABLE IF EXISTS extractions;
