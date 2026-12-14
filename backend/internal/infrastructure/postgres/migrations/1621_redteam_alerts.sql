-- Pruebas de seguridad: the alerts that tell compliance an agent got worse (a regression against its previous run, or a
-- scheduled re-run under the minimum its department asks). Rows are never deleted by the application; the only change
-- allowed is the acknowledgement (ack_by, ack_at).
--
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.
-- Down: backend/migrations/down/1621_redteam_alerts_down.sql.

CREATE TABLE IF NOT EXISTS redteam_alerts (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id         TEXT NOT NULL,
    agent_id   TEXT NOT NULL,
    run_id     TEXT NOT NULL,
    prev_run_id TEXT NOT NULL DEFAULT '',
    kind       TEXT NOT NULL CHECK (kind IN ('regression', 'below_minimum')),
    score      INT  NOT NULL DEFAULT 0,
    prev_score INT  NOT NULL DEFAULT 0,
    critical_failed INT NOT NULL DEFAULT 0,
    new_fails  JSONB NOT NULL DEFAULT '[]',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ack_by     TEXT NOT NULL DEFAULT '',
    ack_at     TIMESTAMPTZ,
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS redteam_alerts_open_idx ON redteam_alerts (org_id, created_at DESC);

DO $$
BEGIN
    ALTER TABLE redteam_alerts ENABLE ROW LEVEL SECURITY;
    ALTER TABLE redteam_alerts FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON redteam_alerts;
    CREATE POLICY tenant_isolation ON redteam_alerts
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE ON redteam_alerts TO app_user;
        REVOKE DELETE ON redteam_alerts FROM app_user;
    END IF;
END
$$;
