-- Bounded PILOTS (audit dinero-compra-y-precios #6 and adopcion-y-despliegue #3; docs: internal/pilots): a sponsor, named people,
-- departments in scope, success criteria written before the start, start and decision dates, a budget, the decisions taken
-- (with the report frozen at the moment) and the reminders already sent. While a pilot is open only the named people use the
-- platform. Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS pilots (
    org_id          TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id              TEXT NOT NULL,
    name            TEXT NOT NULL CHECK (char_length(name) BETWEEN 3 AND 80),
    sponsor_id      TEXT NOT NULL,
    sponsor_name    TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'converted', 'ended')),
    start_date      DATE NOT NULL,
    decision_date   DATE NOT NULL,
    budget_usd      DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (budget_usd >= 0),
    offices         JSONB NOT NULL DEFAULT '[]',
    participants    JSONB NOT NULL DEFAULT '[]',
    criteria        JSONB NOT NULL DEFAULT '[]',
    restrict_access BOOLEAN NOT NULL DEFAULT true,
    data_handling   TEXT NOT NULL DEFAULT 'export_then_delete' CHECK (data_handling IN ('delete', 'export_then_delete', 'keep_per_contract')),
    keep_days       INT NOT NULL DEFAULT 30 CHECK (keep_days BETWEEN 1 AND 365),
    note            TEXT NOT NULL DEFAULT '',
    extensions      INT NOT NULL DEFAULT 0 CHECK (extensions BETWEEN 0 AND 2),
    decisions       JSONB NOT NULL DEFAULT '[]',
    created_by      TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_at       TIMESTAMPTZ,
    PRIMARY KEY (org_id, id),
    CHECK (decision_date > start_date)
);
CREATE INDEX IF NOT EXISTS pilots_status_idx ON pilots (org_id, status);

CREATE TABLE IF NOT EXISTS pilot_reminders (
    org_id   TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    pilot_id TEXT NOT NULL,
    tier     TEXT NOT NULL,
    sent_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, pilot_id, tier),
    FOREIGN KEY (org_id, pilot_id) REFERENCES pilots (org_id, id) ON DELETE CASCADE
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['pilots', 'pilot_reminders']
    LOOP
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
