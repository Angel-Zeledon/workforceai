-- Down of 1031_overage_contract_scope.sql: the requests for an extra of a contract's pool are deleted and the table
-- goes back to the scopes department and agent.
DO $$
BEGIN
    IF to_regclass('budget_overage_requests') IS NOT NULL THEN
        DELETE FROM budget_overage_requests WHERE scope = 'contract';
        ALTER TABLE budget_overage_requests DROP CONSTRAINT IF EXISTS budget_overage_requests_scope_check;
        ALTER TABLE budget_overage_requests ADD CONSTRAINT budget_overage_requests_scope_check CHECK (scope IN ('department', 'agent'));
    END IF;
END
$$;
