-- Down of 1261_agent_environments.sql: the environments, the record of promotions, the publication requirements and the
-- per-environment connector bindings are lost.
DROP TABLE IF EXISTS agent_env_bindings;
DROP TABLE IF EXISTS promotion_requirements;
DROP TABLE IF EXISTS agent_promotions;
DROP TABLE IF EXISTS agent_env_pointers;
