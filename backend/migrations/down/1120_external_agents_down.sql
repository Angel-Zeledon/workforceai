-- Rollback of 1120: the registry of external agents is dropped (the external platforms are not touched).
DROP TABLE IF EXISTS external_agents;
