-- Rollback of 1040_agent_intake.sql: the fichas of the agents are dropped (the agents stay and keep working).
DROP TABLE IF EXISTS agent_intake;
