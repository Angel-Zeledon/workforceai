-- Rollback of 1354_connection_user_tokens.sql: personal credentials are forgotten (everybody uses the company's again).
DROP TABLE IF EXISTS connection_user_tokens;
ALTER TABLE oauth_states DROP COLUMN IF EXISTS personal;
