-- Rollback of 1520_doc_templates.sql. The registered templates and their version history are dropped: agents go back to
-- producing deliverables in the generic layout. The immutability trigger goes with its table.
DROP TABLE IF EXISTS doc_template_versions;
DROP TABLE IF EXISTS doc_templates;
