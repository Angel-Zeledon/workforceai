-- Authority matrix with several levels: each level of an approval must be decided by an approver who matches THAT
-- level (a role, a person or a position), in order. The chain is stored with the approval as JSON, like its decisions:
-- [{"kind":"dept_lead","ref":"","label":"Jefe de compras"},{"kind":"direction"}]. Additive and idempotent; an approval
-- without a chain behaves as before. Tenant isolation is the one of the approvals table (202_rls_policies.sql).

ALTER TABLE approvals ADD COLUMN IF NOT EXISTS chain JSONB NOT NULL DEFAULT '[]'::jsonb;
