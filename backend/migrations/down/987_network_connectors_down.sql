-- Rollback of 987_network_connectors.sql. The registered connectors are dropped: MCP connections that went through
-- them stop working ("conector no disponible") until they are pointed at a direct address; no programs inside the
-- companies' networks can link any more. Their stored codes were hashes only, so nothing else is lost.
DROP TABLE IF EXISTS network_connectors;
