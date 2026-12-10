-- Rollback of 1301_chat_read_policy.sql: without the rules nobody but the owner reads a personal chat again.
DROP TABLE IF EXISTS chat_read_log;
DROP TABLE IF EXISTS person_countries;
DROP TABLE IF EXISTS chat_read_rules;
