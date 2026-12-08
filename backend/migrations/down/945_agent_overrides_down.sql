-- Down of 945_agent_overrides.sql: every own value is forgotten, so every agent follows its position and department again
-- (the values the agents have now stay as they are).
DROP TABLE IF EXISTS agent_overrides;
