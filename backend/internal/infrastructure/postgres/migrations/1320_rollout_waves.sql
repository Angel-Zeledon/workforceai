-- Despliegue por oleadas (internal/rollout): Dirección planea oleadas de departamentos, cada departamento pasa una lista de
-- preparación y el paso de una oleada a la siguiente es una decisión go / no-go registrada con los criterios medidos.
--
-- rollout_waves: one wave (seq 1 = the pilot). status planned -> active -> completed; only a go completes it.
-- rollout_depts: the wave a department belongs to (one wave per department).
-- rollout_readiness: the checklist items attested per department (the leader item is read from the org chart).
-- rollout_decisions: append-only record of the start, go and no_go decisions with the figures that backed them.
--
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1320_rollout_waves_down.sql.

CREATE TABLE IF NOT EXISTS rollout_waves (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id            TEXT NOT NULL,
    seq           INT  NOT NULL CHECK (seq >= 1),
    name          TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    status        TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','active','completed')),
    planned_start TEXT NOT NULL DEFAULT '' CHECK (planned_start = '' OR planned_start ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'),
    criteria      JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by    TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at    TIMESTAMPTZ,
    started_by    TEXT NOT NULL DEFAULT '',
    completed_at  TIMESTAMPTZ,
    PRIMARY KEY (org_id, id),
    UNIQUE (org_id, seq),
    CHECK ((status = 'planned') = (started_at IS NULL)),
    CHECK ((status = 'completed') = (completed_at IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS rollout_depts (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    department_id TEXT NOT NULL,
    wave_id       TEXT NOT NULL,
    assigned_by   TEXT NOT NULL DEFAULT '',
    assigned_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, department_id),
    FOREIGN KEY (org_id, wave_id) REFERENCES rollout_waves(org_id, id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS rollout_readiness (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    department_id TEXT NOT NULL,
    item          TEXT NOT NULL CHECK (item IN ('rules_set','training_done','connectors_approved')),
    done          BOOLEAN NOT NULL DEFAULT false,
    note          TEXT NOT NULL DEFAULT '' CHECK (char_length(note) <= 300),
    set_by        TEXT NOT NULL DEFAULT '',
    set_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, department_id, item)
);

CREATE TABLE IF NOT EXISTS rollout_decisions (
    org_id   TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id       TEXT NOT NULL,
    wave_id  TEXT NOT NULL,
    kind     TEXT NOT NULL CHECK (kind IN ('start','go','no_go')),
    reason   TEXT NOT NULL DEFAULT '',
    override BOOLEAN NOT NULL DEFAULT false,
    results  JSONB NOT NULL DEFAULT '[]'::jsonb,
    actor    TEXT NOT NULL DEFAULT '',
    ts       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id),
    FOREIGN KEY (org_id, wave_id) REFERENCES rollout_waves(org_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS rollout_decisions_org_ts_idx ON rollout_decisions (org_id, ts);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['rollout_waves', 'rollout_depts', 'rollout_readiness', 'rollout_decisions']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I
                            USING      (org_id = app_current_org())
                            WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            IF t = 'rollout_decisions' THEN
                -- the record of decisions is append-only for the application
                EXECUTE format('REVOKE ALL ON %I FROM app_user', t);  -- default privileges (203) grant everything
                EXECUTE format('GRANT SELECT, INSERT ON %I TO app_user', t);
            ELSE
                EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
            END IF;
        END IF;
    END LOOP;
END
$$;
