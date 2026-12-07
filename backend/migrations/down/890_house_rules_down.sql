-- Rollback of 890_house_rules.sql. The instructions and their history are dropped: agents go back to working without
-- the company's and the departments' written instructions.
DROP TABLE IF EXISTS house_rules_versions;
