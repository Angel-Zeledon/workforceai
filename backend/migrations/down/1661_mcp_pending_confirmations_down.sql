-- Rollback of 1661_mcp_pending_confirmations.sql: the confirmations waiting on screen are lost (they last minutes); the
-- destructive MCP tools keep working with the code the client repeats (1631). The audit trail is not touched.
DROP TABLE IF EXISTS mcp_pending_confirmations;
