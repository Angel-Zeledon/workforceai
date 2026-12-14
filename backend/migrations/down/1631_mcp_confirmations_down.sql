-- Rollback of 1631_mcp_confirmations.sql: pending second-confirmation codes of destructive MCP tools are lost (they last 2 minutes).
DROP TABLE IF EXISTS mcp_confirmations;
