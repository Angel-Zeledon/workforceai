-- The AI pool of a Corporativo contract asks for an extra amount like a department cap does: the overage requests
-- (migration 1061) also accept the scope 'contract' (scope_id = the organization).
--
-- Migrations apply in numeric order, so on a new database 1061 creates the table later and already accepts 'contract'
-- (its CHECK was widened too); this one widens the constraint on a database where 1061 ran before. Additive and
-- idempotent. Down: backend/migrations/down/1031_overage_contract_scope_down.sql.
DO $$
BEGIN
    IF to_regclass('budget_overage_requests') IS NOT NULL THEN
        ALTER TABLE budget_overage_requests DROP CONSTRAINT IF EXISTS budget_overage_requests_scope_check;
        ALTER TABLE budget_overage_requests ADD CONSTRAINT budget_overage_requests_scope_check CHECK (scope IN ('department', 'agent', 'contract'));
    END IF;
END
$$;
