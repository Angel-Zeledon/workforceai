-- Rollback of 990_agent_change_requests.sql: the employees' requests for a change in their agent are lost.
DROP TABLE IF EXISTS agent_change_requests;
