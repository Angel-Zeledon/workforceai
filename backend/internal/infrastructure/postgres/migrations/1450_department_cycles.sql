-- Department cycles (internal/cycles): the calendar a department already works by.
--
-- cycle_settings     how a department reads its calendar: country, region, time zone, kind of department and the company's
--                    own days off. A department without a row uses the nearest one above it (the branch inherits).
-- cycle_activations  a cycle task a leader switched on with one click. It points at the schedule (event_triggers, kind
--                    'schedule') that runs it; the rule is frozen when it is switched on, the calendar is always read live.
--                    The schedule is NOT removed by a foreign key: deleting it from the triggers screen leaves the activation
--                    visible as "broken" so the leader can switch it on again.
-- Additive and idempotent. Down: backend/migrations/down/1450_department_cycles_down.sql.

CREATE TABLE IF NOT EXISTS cycle_settings (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id  TEXT NOT NULL CHECK (char_length(office_id) BETWEEN 1 AND 120),
    country    TEXT NOT NULL DEFAULT '' CHECK (country = '' OR country ~ '^[A-Z]{2}$'),
    region     TEXT NOT NULL DEFAULT '' CHECK (char_length(region) <= 10),
    timezone   TEXT NOT NULL DEFAULT '' CHECK (char_length(timezone) <= 64),
    profession TEXT NOT NULL DEFAULT '' CHECK (char_length(profession) <= 40),
    extra      JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id)
);

CREATE TABLE IF NOT EXISTS cycle_activations (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id          TEXT NOT NULL CHECK (char_length(id) BETWEEN 4 AND 120),
    office_id   TEXT NOT NULL CHECK (char_length(office_id) BETWEEN 1 AND 120),
    event_id    TEXT NOT NULL CHECK (char_length(event_id) BETWEEN 1 AND 80),
    trigger_id  TEXT NOT NULL CHECK (char_length(trigger_id) BETWEEN 8 AND 80),
    agent_role  TEXT NOT NULL DEFAULT '',
    rule        JSONB NOT NULL,
    profession  TEXT NOT NULL DEFAULT '',
    locale      TEXT NOT NULL DEFAULT 'es' CHECK (locale IN ('es', 'en', 'pt')),
    created_by  TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id),
    CONSTRAINT cycle_activations_one_per_event UNIQUE (org_id, office_id, event_id)
);
CREATE INDEX IF NOT EXISTS cycle_activations_trigger_idx ON cycle_activations (org_id, trigger_id);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['cycle_settings', 'cycle_activations'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org())', t);
    END LOOP;
END
$$;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON cycle_settings, cycle_activations TO app_user;
    END IF;
END
$$;
