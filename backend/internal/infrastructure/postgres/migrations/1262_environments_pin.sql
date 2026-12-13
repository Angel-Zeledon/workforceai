-- 1262: production is a pin (the environment a request runs in) and the sole approver of a promotion is marked.
--   request_runs.env:        '' = live traffic (the production snapshot for an agent that has environments), 'draft' = a
--                            test of the draft (evaluations), so a resumed request keeps its environment.
--   agent_promotions.sole:   the direction had one person: they approved their own request with a written reason.
ALTER TABLE request_runs ADD COLUMN IF NOT EXISTS env TEXT NOT NULL DEFAULT '';
ALTER TABLE agent_promotions ADD COLUMN IF NOT EXISTS sole BOOLEAN NOT NULL DEFAULT false;
