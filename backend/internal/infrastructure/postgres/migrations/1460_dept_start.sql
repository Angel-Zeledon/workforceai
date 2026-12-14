-- Department start (audit 2026-12-13 #9, #10, #22, #23; docs: internal/deptstart): the type of each department (its profession),
-- the practice mode (sample files installed or not), who finished which quick win of the first week, the champions (a flag on a
-- member of ONE department) and what each leader changed of the default success criteria. Additive and idempotent.
-- Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1460_dept_start_down.sql.

CREATE TABLE IF NOT EXISTS dept_profiles (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id  TEXT NOT NULL,
    profession TEXT NOT NULL CHECK (char_length(profession) BETWEEN 1 AND 40),
    set_by     TEXT NOT NULL DEFAULT '',
    set_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id)
);

CREATE TABLE IF NOT EXISTS dept_practice (
    org_id    TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id TEXT NOT NULL,
    enabled   BOOLEAN NOT NULL DEFAULT false,
    path      TEXT NOT NULL DEFAULT '',
    files     INT NOT NULL DEFAULT 0 CHECK (files >= 0),
    set_by    TEXT NOT NULL DEFAULT '',
    set_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id)
);

CREATE TABLE IF NOT EXISTS dept_week_one (
    org_id    TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id TEXT NOT NULL,
    user_id   TEXT NOT NULL,
    win_id    TEXT NOT NULL,
    done_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id, user_id, win_id)
);

CREATE TABLE IF NOT EXISTS dept_champions (
    org_id    TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id TEXT NOT NULL,
    user_id   TEXT NOT NULL,
    set_by    TEXT NOT NULL DEFAULT '',
    set_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id, user_id)
);
CREATE INDEX IF NOT EXISTS dept_champions_user_idx ON dept_champions (org_id, user_id);

CREATE TABLE IF NOT EXISTS dept_success (
    org_id       TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    office_id    TEXT NOT NULL,
    criterion_id TEXT NOT NULL,
    target       DOUBLE PRECISION NOT NULL CHECK (target >= 0),
    enabled      BOOLEAN NOT NULL DEFAULT true,
    manual_value DOUBLE PRECISION,
    manual_at    TIMESTAMPTZ,
    set_by       TEXT NOT NULL DEFAULT '',
    set_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, office_id, criterion_id)
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['dept_profiles', 'dept_practice', 'dept_week_one', 'dept_champions', 'dept_success']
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
