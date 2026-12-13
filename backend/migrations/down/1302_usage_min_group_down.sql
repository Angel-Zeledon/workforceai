-- Rollback of 1302_usage_min_group.sql: the smallest group shown goes back to "everything".
ALTER TABLE org_usage_detail DROP CONSTRAINT IF EXISTS org_usage_detail_min_group_chk;
ALTER TABLE org_usage_detail DROP COLUMN IF EXISTS min_group;
