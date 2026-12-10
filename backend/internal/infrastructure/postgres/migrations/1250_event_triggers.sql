-- Event triggers (internal/triggers): a department's trigger starts work when a signed webhook arrives, an ERP/connector
-- event is pushed, or a file appears under the department's folder. One row per trigger, always inside ONE department.
--
-- event_triggers  the configuration. secret_sealed / prev_secret_sealed are the HMAC secrets sealed with the organization's
--                 data key (never stored in clear); prev_* stays valid for a few minutes after a rotation.
-- trigger_seen    replay cache: the signed messages and event ids already accepted (a second arrival starts nothing).
-- trigger_runs    what happened to each event (started or skipped and why). The payload itself is never stored, only its hash.
--
-- The public endpoint knows only the trigger id, which is a random value of secret length: the trigger_lookup policy shows
-- that single row to a transaction that announced it (app.trigger_id) and nothing else.
-- Additive and idempotent. Down: backend/migrations/down/1250_event_triggers_down.sql.

CREATE TABLE IF NOT EXISTS event_triggers (
    org_id             TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id                 TEXT NOT NULL CHECK (char_length(id) BETWEEN 8 AND 80),
    office_id          TEXT NOT NULL CHECK (char_length(office_id) BETWEEN 1 AND 120),
    name               TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
    kind               TEXT NOT NULL CHECK (kind IN ('webhook', 'connector_event', 'folder')),
    instruction        TEXT NOT NULL CHECK (char_length(instruction) BETWEEN 1 AND 4000),
    agent_id           TEXT NOT NULL DEFAULT '',
    enabled            BOOLEAN NOT NULL DEFAULT true,
    paused_reason      TEXT NOT NULL DEFAULT '',
    max_per_hour       INTEGER NOT NULL DEFAULT 20 CHECK (max_per_hour BETWEEN 1 AND 60),
    cooldown_seconds   INTEGER NOT NULL DEFAULT 30 CHECK (cooldown_seconds BETWEEN 0 AND 3600),
    folder_path        TEXT NOT NULL DEFAULT '',
    connection_id      TEXT NOT NULL DEFAULT '',
    event_types        JSONB NOT NULL DEFAULT '[]'::jsonb,
    allow_agent_events BOOLEAN NOT NULL DEFAULT false,
    secret_sealed      BYTEA,
    secret_hint        TEXT NOT NULL DEFAULT '',
    prev_secret_sealed BYTEA,
    prev_until         TIMESTAMPTZ,
    requested_by       TEXT NOT NULL DEFAULT '',
    created_by         TEXT NOT NULL DEFAULT '',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_fired_at      TIMESTAMPTZ,
    PRIMARY KEY (org_id, id),
    CONSTRAINT event_triggers_id_unique UNIQUE (id),
    CHECK (kind <> 'folder' OR folder_path <> ''),
    CHECK (kind <> 'connector_event' OR connection_id <> ''),
    CHECK (allow_agent_events = false OR kind = 'folder')
);
CREATE INDEX IF NOT EXISTS event_triggers_office_idx ON event_triggers (org_id, office_id, created_at);

CREATE TABLE IF NOT EXISTS trigger_seen (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    trigger_id TEXT NOT NULL,
    key        TEXT NOT NULL CHECK (char_length(key) BETWEEN 1 AND 300),
    seen_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, trigger_id, key)
);
CREATE INDEX IF NOT EXISTS trigger_seen_at_idx ON trigger_seen (org_id, seen_at);

CREATE TABLE IF NOT EXISTS trigger_runs (
    org_id       TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id           TEXT NOT NULL,
    trigger_id   TEXT NOT NULL,
    office_id    TEXT NOT NULL DEFAULT '',
    at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    status       TEXT NOT NULL CHECK (status IN ('started', 'skipped')),
    reason       TEXT NOT NULL DEFAULT '',
    request_id   TEXT NOT NULL DEFAULT '',
    event_type   TEXT NOT NULL DEFAULT '',
    payload_hash TEXT NOT NULL DEFAULT '',
    agent_id     TEXT NOT NULL DEFAULT '',
    depth        INTEGER NOT NULL DEFAULT 0,
    lineage      JSONB NOT NULL DEFAULT '[]'::jsonb,
    origin       TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS trigger_runs_trigger_idx ON trigger_runs (org_id, trigger_id, at DESC);
CREATE INDEX IF NOT EXISTS trigger_runs_started_idx ON trigger_runs (org_id, at DESC) WHERE status = 'started';

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['event_triggers', 'trigger_seen', 'trigger_runs'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org())', t);
    END LOOP;
END
$$;

-- Public lookup: read-only, only the row whose id the transaction announced.
DROP POLICY IF EXISTS trigger_lookup ON event_triggers;
CREATE POLICY trigger_lookup ON event_triggers FOR SELECT
    USING (id = NULLIF(current_setting('app.trigger_id', true), ''));

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON event_triggers, trigger_seen, trigger_runs TO app_user;
    END IF;
END
$$;
