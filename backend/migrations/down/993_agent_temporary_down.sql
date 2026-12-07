-- Rollback of 993_agent_temporary.sql: the end dates of the temporary helpers are lost (the agents stay).
DROP TABLE IF EXISTS agent_temporary;
