-- Aggregated usage measurement by default (docs/auditoria-negocio/adopcion-y-despliegue.md, #6): the smallest group
-- (people of a department) whose use of the agents is shown while the named detail is off. 0 = the product default (5):
-- a department of two or three people shows no usage figures, because the aggregate would say who did what.
-- The company may raise it (up to 50), never lower it under 5 (the application applies max(5, min_group)).
-- Additive and idempotent. Down: backend/migrations/down/1302_usage_min_group_down.sql.
ALTER TABLE org_usage_detail ADD COLUMN IF NOT EXISTS min_group INT NOT NULL DEFAULT 0;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'org_usage_detail_min_group_chk') THEN
        ALTER TABLE org_usage_detail ADD CONSTRAINT org_usage_detail_min_group_chk CHECK (min_group = 0 OR min_group BETWEEN 5 AND 50);
    END IF;
END
$$;
