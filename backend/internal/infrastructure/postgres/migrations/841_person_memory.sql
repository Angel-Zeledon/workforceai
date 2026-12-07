-- 841: what the agents remember about a person (the employee's "Lo que recuerda tu agente").
--   team_notes.agent_id    the agent the person was talking to when it saved the note ('' = the person wrote it)
--   team_notes.edited_at   set when the person corrected the text
--   person_memory_prefs    the switch "that my agents remember things about me" (no row = on)
ALTER TABLE team_notes ADD COLUMN IF NOT EXISTS agent_id TEXT NOT NULL DEFAULT '';
ALTER TABLE team_notes ADD COLUMN IF NOT EXISTS edited_at TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS person_memory_prefs (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id    TEXT NOT NULL,
    enabled    BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, user_id)
);

ALTER TABLE person_memory_prefs ENABLE ROW LEVEL SECURITY;
ALTER TABLE person_memory_prefs FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON person_memory_prefs;
CREATE POLICY tenant_isolation ON person_memory_prefs USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org());
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON person_memory_prefs TO app_user;
    END IF;
END $$;
