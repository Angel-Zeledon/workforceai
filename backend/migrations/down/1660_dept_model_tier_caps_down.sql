-- Rollback of 1660_dept_model_tier_caps.sql: the tier ceilings per department are lost; every department goes back to the
-- organization's tiers with no ceiling. The organization's own routing (org_model_policy) is not touched.
DROP TABLE IF EXISTS dept_model_tier_caps;
