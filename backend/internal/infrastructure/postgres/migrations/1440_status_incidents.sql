-- Public status page (/estado): the incidents the platform's operator publishes. Platform-wide on purpose (the page is
-- public and the same for every company), so there is no org_id and no row security: it holds only text the operator
-- chose to publish, never tenant data. Written by `server ctl incident-*`; the server only reads it.
-- Additive and idempotent. Down: backend/migrations/down/1440_status_incidents_down.sql.

CREATE TABLE IF NOT EXISTS status_incidents (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL CHECK (char_length(title) BETWEEN 1 AND 160),
    body        TEXT NOT NULL DEFAULT '' CHECK (char_length(body) <= 2000),
    impact      TEXT NOT NULL DEFAULT 'minor' CHECK (impact IN ('minor','major','critical','maintenance')),
    state       TEXT NOT NULL DEFAULT 'investigating' CHECK (state IN ('investigating','identified','monitoring','resolved')),
    components  TEXT[] NOT NULL DEFAULT '{}',
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS status_incidents_started_idx ON status_incidents (started_at DESC);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE ON status_incidents TO app_user;
    END IF;
END
$$;
