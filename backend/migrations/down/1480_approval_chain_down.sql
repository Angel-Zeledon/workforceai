-- Rollback of 1480_approval_chain.sql: the chain of levels of the approvals still pending is dropped (they go back to
-- being decided by whoever the first level names, with RequiredApprovals distinct approvers).
ALTER TABLE approvals DROP COLUMN IF EXISTS chain;
