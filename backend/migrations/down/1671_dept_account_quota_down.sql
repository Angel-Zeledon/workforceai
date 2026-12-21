-- Rollback of 1671_dept_account_quota.sql: the monthly limits per department are LOST (every account goes back to the company's
-- default or to its own exception), and so are the reasons of the requests for more.
DROP TABLE IF EXISTS dept_account_quotas;
ALTER TABLE person_quota_requests DROP COLUMN IF EXISTS scope;
ALTER TABLE person_quota_requests DROP COLUMN IF EXISTS note;
ALTER TABLE person_quota_requests DROP COLUMN IF EXISTS monthly_usd;
