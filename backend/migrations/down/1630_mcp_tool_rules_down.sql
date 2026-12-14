-- Rollback of 1630_mcp_tool_rules.sql: the company's and departments' switches for the MCP tools are lost; every tool goes
-- back to its default (all on, except the destructive ones). Apps, tokens and the audit trail are not touched.
DROP TABLE IF EXISTS mcp_tool_rules;
