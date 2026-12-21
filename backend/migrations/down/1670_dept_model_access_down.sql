-- Rollback of 1670_dept_model_access.sql: the model rules per department are LOST, so a department limited to local models may
-- use external ones again. Set the organization's allowed providers before rolling back if that matters.
DROP TABLE IF EXISTS dept_model_access;
