-- Rollback of 1121: the record of the calls to external agents (and the chargeback it carried) is lost.
DROP TABLE IF EXISTS external_agent_calls;
