-- Rollback of 1240: every organization goes back to public addresses only (the allowlists are lost).
DROP TABLE IF EXISTS external_net_policy;
