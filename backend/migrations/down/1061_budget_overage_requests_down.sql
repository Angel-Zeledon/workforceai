-- Rollback of 1061: the requests for extra amounts (and the extras approved) are lost.
DROP TABLE IF EXISTS budget_overage_requests;
