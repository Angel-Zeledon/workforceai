-- Observability and SLOs: the targets the platform administration (TI) sets per company, department or agent, and the
-- alerts raised when the error budget burns.
--
-- slo_targets: success_target is the % of tasks that must end well in the window (e.g. 99.0), p95_ms the 95th percentile
--   latency of a task that must not be exceeded (0 = no latency target). One row per (scope, scope_id); the 'org' scope
--   has scope_id ''. The most specific target wins (agent, then department, then company).
-- slo_alerts: one open alert per (scope, scope_id, kind) at a time; it closes by itself when the budget recovers.
--
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1271_slo_down.sql.

CREATE TABLE IF NOT EXISTS slo_targets (
    org_id         TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    scope          TEXT NOT NULL CHECK (scope IN ('org', 'department', 'agent')),
    scope_id       TEXT NOT NULL DEFAULT '' CHECK (char_length(scope_id) <= 120),
    success_target NUMERIC(6, 3) NOT NULL CHECK (success_target > 0 AND success_target <= 100),
    p95_ms         INT NOT NULL DEFAULT 0 CHECK (p95_ms >= 0 AND p95_ms <= 86400000),
    window_days    INT NOT NULL DEFAULT 28 CHECK (window_days BETWEEN 1 AND 90),
    updated_by     TEXT NOT NULL DEFAULT '',
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, scope, scope_id),
    CHECK ((scope = 'org') = (scope_id = ''))
);

CREATE TABLE IF NOT EXISTS slo_alerts (
    org_id    TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id        TEXT NOT NULL,
    scope     TEXT NOT NULL CHECK (scope IN ('org', 'department', 'agent')),
    scope_id  TEXT NOT NULL DEFAULT '',
    kind      TEXT NOT NULL CHECK (kind IN ('budget_burned', 'latency')),
    state     TEXT NOT NULL CHECK (state IN ('open', 'closed')),
    burn      NUMERIC(12, 3) NOT NULL DEFAULT 0,
    detail    JSONB NOT NULL DEFAULT '{}'::jsonb,
    opened_at TIMESTAMPTZ NOT NULL,
    closed_at TIMESTAMPTZ,
    PRIMARY KEY (org_id, id)
);
CREATE UNIQUE INDEX IF NOT EXISTS slo_alerts_one_open ON slo_alerts (org_id, scope, scope_id, kind) WHERE state = 'open';
CREATE INDEX IF NOT EXISTS slo_alerts_recent_idx ON slo_alerts (org_id, opened_at DESC);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['slo_targets', 'slo_alerts']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
                 USING      (org_id = app_current_org())
                 WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE ON %I TO app_user', t);
        END IF;
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT DELETE ON slo_targets TO app_user;
    END IF;
END
$$;
