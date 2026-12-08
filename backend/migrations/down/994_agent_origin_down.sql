-- Rollback of 994_agent_origin.sql: copies no longer remember which catalog agent they came from (the agents stay).
DROP TABLE IF EXISTS agent_origin;
