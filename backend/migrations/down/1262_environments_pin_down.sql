-- Down of 1262_environments_pin.sql: a resumed request forgets its environment and the sole-approver mark is lost.
ALTER TABLE agent_promotions DROP COLUMN IF EXISTS sole;
ALTER TABLE request_runs DROP COLUMN IF EXISTS env;
