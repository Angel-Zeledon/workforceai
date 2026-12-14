-- Rollback of 1610_agent_builder.sql: the drafts of agents (written or imported), their proposals and import reports are lost.
-- Agents that were already created from a draft are not touched.
DROP TABLE IF EXISTS agent_builder_drafts;
