-- Down of 1010_trust_evidence.sql: the organization's evidence rules and the origin of the test cases are lost; the cases
-- themselves stay (as if written by hand).
DROP INDEX IF EXISTS employee_test_cases_origin_idx;
ALTER TABLE employee_test_cases DROP COLUMN IF EXISTS origin_ref;
ALTER TABLE employee_test_cases DROP COLUMN IF EXISTS source;
DROP TABLE IF EXISTS trust_settings;
