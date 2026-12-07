-- Legal holds (conservacion legal) and the compliance delegates.
--
-- A hold names a person, a department or the whole company; while it is open nothing of it is deleted (the
-- application checks every deletion path; the trigger below is the backstop for a hold on the whole company).
-- Holds are never deleted by the application role: they are closed (closed_at) and stay as the record.
-- Down: backend/migrations/down/880_legal_holds_down.sql.

CREATE TABLE IF NOT EXISTS legal_holds (
    org_id       TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id           TEXT NOT NULL,
    scope        TEXT NOT NULL CHECK (scope IN ('org', 'department', 'person')),
    target       TEXT NOT NULL DEFAULT '',
    target_label TEXT NOT NULL DEFAULT '',
    reason       TEXT NOT NULL CHECK (char_length(reason) BETWEEN 3 AND 600),
    matter_date  TIMESTAMPTZ NOT NULL DEFAULT now(),
    opened_by    TEXT NOT NULL DEFAULT '',
    opened_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_by    TEXT NOT NULL DEFAULT '',
    closed_at    TIMESTAMPTZ,
    close_note   TEXT NOT NULL DEFAULT '' CHECK (char_length(close_note) <= 600),
    PRIMARY KEY (org_id, id),
    CHECK ((scope = 'org') = (target = ''))
);
CREATE INDEX IF NOT EXISTS legal_holds_active_idx ON legal_holds (org_id) WHERE closed_at IS NULL;

CREATE TABLE IF NOT EXISTS compliance_delegates (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id    TEXT NOT NULL,
    granted_by TEXT NOT NULL DEFAULT '',
    granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, user_id)
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['legal_holds', 'compliance_delegates']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
                 USING      (org_id = app_current_org())
                 WITH CHECK (org_id = app_current_org())', t);
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE ON legal_holds TO app_user;
        REVOKE DELETE ON legal_holds FROM app_user;
        GRANT SELECT, INSERT, DELETE ON compliance_delegates TO app_user;
    END IF;
END
$$;

-- Backstop: while the whole company is under a hold, no row of the work data can be deleted by anyone who works
-- inside the organization (the purge of a whole organization runs apart and refuses on its own).
CREATE OR REPLACE FUNCTION legal_hold_guard() RETURNS trigger LANGUAGE plpgsql AS $f$
BEGIN
    IF EXISTS (SELECT 1 FROM legal_holds WHERE org_id = OLD.org_id AND scope = 'org' AND closed_at IS NULL) THEN
        RAISE EXCEPTION 'legal_hold: the data of this organization is under a legal hold' USING ERRCODE = 'P0001';
    END IF;
    RETURN OLD;
END
$f$;

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['messages', 'conversations', 'memories', 'memory_docs', 'requests', 'tasks', 'approvals', 'reports', 'agent_traces']
    LOOP
        IF to_regclass(t) IS NOT NULL THEN
            EXECUTE format('DROP TRIGGER IF EXISTS legal_hold_guard ON %I', t);
            EXECUTE format('CREATE TRIGGER legal_hold_guard BEFORE DELETE ON %I FOR EACH ROW EXECUTE FUNCTION legal_hold_guard()', t);
        END IF;
    END LOOP;
END
$$;
