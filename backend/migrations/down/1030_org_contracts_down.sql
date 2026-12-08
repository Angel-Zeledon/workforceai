-- Down of 1030_org_contracts.sql: the limits and the contract data of every organization are lost; an organization on
-- the 'corporate' plan goes back to 'paid' (the legacy plan without plan limits) so the constraint can be restored.
DROP TABLE IF EXISTS org_contracts;
DROP TABLE IF EXISTS org_limits;
UPDATE org_plans SET plan = 'paid' WHERE plan = 'corporate';
ALTER TABLE org_plans DROP CONSTRAINT IF EXISTS org_plans_plan_check;
ALTER TABLE org_plans ADD CONSTRAINT org_plans_plan_check CHECK (plan IN ('free','pro','max','paid'));
