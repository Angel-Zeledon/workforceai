-- Scheduled tasks of a PERSON (internal/mytasks): «cada lunes a las 9 mándame el resumen de ventas». Owned by the person, not
-- by a department: it runs with their permissions and stops when they leave (paused_reason 'owner_left'). The schedule is
-- read like the one of an event trigger (cron + IANA zone); its occurrences and run log live in trigger_seen / trigger_runs
-- under the task id. shared_with are people of the same department who may SEE the task.
-- Additive and idempotent. Down: backend/migrations/down/1420_my_tasks_down.sql.
CREATE TABLE IF NOT EXISTS my_tasks (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id            TEXT NOT NULL CHECK (char_length(id) BETWEEN 8 AND 80),
    office_id     TEXT NOT NULL CHECK (char_length(office_id) BETWEEN 1 AND 120),
    owner         TEXT NOT NULL CHECK (char_length(owner) BETWEEN 1 AND 200),
    title         TEXT NOT NULL CHECK (char_length(title) BETWEEN 1 AND 200),
    instruction   TEXT NOT NULL CHECK (char_length(instruction) BETWEEN 1 AND 4000),
    agent_id      TEXT NOT NULL DEFAULT '',
    cron          TEXT NOT NULL,
    timezone      TEXT NOT NULL,
    dest_kind     TEXT NOT NULL DEFAULT 'chat' CHECK (dest_kind IN ('chat', 'folder')),
    dest_folder   TEXT NOT NULL DEFAULT '',
    enabled       BOOLEAN NOT NULL DEFAULT true,
    paused_reason TEXT NOT NULL DEFAULT '',
    shared_with   JSONB NOT NULL DEFAULT '[]'::jsonb,
    last_run_at   TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS my_tasks_owner_idx ON my_tasks (org_id, owner);
CREATE INDEX IF NOT EXISTS my_tasks_office_idx ON my_tasks (org_id, office_id);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['my_tasks'] LOOP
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
