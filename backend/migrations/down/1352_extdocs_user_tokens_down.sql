-- Rollback of 1352_extdocs_user_tokens.sql: the people's personal accounts are forgotten (everybody is served by the
-- company's app again until they connect once more).
DROP TABLE IF EXISTS extdocs_oauth_state;
DROP TABLE IF EXISTS extdocs_user_conns;
