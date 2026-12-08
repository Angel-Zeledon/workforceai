-- Down of 1020_outcomes.sql: the baselines of the leaders and the per-person usage detail switch are lost (usage then
-- goes back to aggregated). Tasks, approvals and everything measured stay.
DROP TABLE IF EXISTS org_usage_detail;
DROP TABLE IF EXISTS work_baselines;
