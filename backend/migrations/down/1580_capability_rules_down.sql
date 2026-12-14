-- Rollback of 1580_capability_rules.sql: the choices of the company, the departments and the agents about their skills, tools
-- and connections are dropped (every agent goes back to having everything its role and kit give it).
DROP TABLE IF EXISTS capability_rules;
