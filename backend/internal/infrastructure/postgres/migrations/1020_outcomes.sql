-- Outcomes of the work (docs/auditoria-negocio/modelo-de-trabajo.md, error 2). Replaces the estimated hours saved.
--
-- work_baselines: what the leader of a department says about a kind of work BEFORE the agents ("before we took 3
--   days"): baseline_hours, and optionally target_hours (the deadline of that kind of work). kind is a workflow key or
--   'all' (all the work of the department). One row per (org, office, kind). The screens compare what is measured now
--   against it; without a row only the trend against the previous period is shown.
-- org_usage_detail: the switch that lets the company see the use of the agents with the names of the people. Off by
--   default (usage is aggregated per department, agent and kind of work). Turning it on needs the legal basis the
--   company declares (legal_basis) and is audited.
-- Idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1020_outcomes_down.sql.
CREATE TABLE IF NOT EXISTS work_baselines (
    org_id         TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id      TEXT NOT NULL,
    kind           TEXT NOT NULL CHECK (kind <> '' AND length(kind) <= 100),
    baseline_hours DOUBLE PRECISION NOT NULL CHECK (baseline_hours > 0 AND baseline_hours <= 8760),
    target_hours   DOUBLE PRECISION CHECK (target_hours IS NULL OR (target_hours > 0 AND target_hours <= 8760)),
    note           TEXT NOT NULL DEFAULT '',
    updated_by     TEXT NOT NULL DEFAULT '',
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id, kind)
);

CREATE TABLE IF NOT EXISTS org_usage_detail (
    org_id      TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    enabled     BOOLEAN NOT NULL DEFAULT false,
    legal_basis TEXT NOT NULL DEFAULT '',
    updated_by  TEXT NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (NOT enabled OR length(btrim(legal_basis)) >= 10)
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['work_baselines', 'org_usage_detail'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
        END IF;
    END LOOP;
END
$$;
