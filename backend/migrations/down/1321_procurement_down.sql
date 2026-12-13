-- Down of 1321_procurement.sql: the invoice records and the annual budgets are lost (the monthly limits fall back to the
-- ones set by hand).
DROP TABLE IF EXISTS annual_budget_lines;
DROP TABLE IF EXISTS annual_budgets;
DROP TABLE IF EXISTS org_invoices;
DROP FUNCTION IF EXISTS wf_cents_min(BIGINT[]);
DROP FUNCTION IF EXISTS wf_cents_sum(BIGINT[]);
