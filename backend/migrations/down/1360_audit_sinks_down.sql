-- Down of 1360_audit_sinks.sql: the destinations and cursors of the audit export are removed (the audit trail itself is untouched).
DROP TABLE IF EXISTS audit_sinks;
