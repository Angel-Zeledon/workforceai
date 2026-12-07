-- Training centre and certifications (docs/superpowers/specs/2026-12-06-capacitacion-y-certificaciones-design.md).
--   academy_progress      one row per unit a person marked as done.
--   academy_exams         one row per exam attempt: the 30 questions drawn (items: question, options in the order shown,
--                         right one: never sent to the browser), the answers saved while the person marks them, the
--                         server-side start and end, and the result once graded. One open attempt per person and
--                         certification (partial unique index).
--   academy_certificates  the proof of a passed exam, with a public code (WFA-XXXX-XXXX); append-only.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql; the only thing readable across tenants is
-- one certificate by its exact code, for the public verification (the application sets app.academy_verify to the code
-- it looks up in that same transaction).

CREATE TABLE IF NOT EXISTS academy_progress (
    org_id  TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    unit_id TEXT NOT NULL CHECK (char_length(unit_id) BETWEEN 5 AND 200),
    done_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, user_id, unit_id)
);

CREATE TABLE IF NOT EXISTS academy_exams (
    id           TEXT NOT NULL,
    org_id       TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id      TEXT NOT NULL,
    cert         TEXT NOT NULL,
    items        JSONB NOT NULL DEFAULT '[]',
    answers      JSONB NOT NULL DEFAULT '[]',
    started_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    ends_at      TIMESTAMPTZ NOT NULL,
    submitted_at TIMESTAMPTZ,
    score        INT NOT NULL DEFAULT 0,
    passed       BOOLEAN NOT NULL DEFAULT false,
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS academy_exams_user_idx ON academy_exams (org_id, user_id, started_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS academy_exams_one_open ON academy_exams (org_id, user_id, cert) WHERE submitted_at IS NULL;

CREATE TABLE IF NOT EXISTS academy_certificates (
    code      TEXT PRIMARY KEY CHECK (code ~ '^WFA-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}$'),
    org_id    TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id   TEXT NOT NULL,
    cert      TEXT NOT NULL,
    full_name TEXT NOT NULL,
    issued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    exam_id   TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS academy_certificates_person_idx ON academy_certificates (org_id, user_id, cert);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['academy_progress', 'academy_exams', 'academy_certificates']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
                 USING      (org_id = app_current_org())
                 WITH CHECK (org_id = app_current_org())', t);
    END LOOP;
    -- the public verification: one certificate by its exact code, read only
    DROP POLICY IF EXISTS public_verify ON academy_certificates;
    CREATE POLICY public_verify ON academy_certificates FOR SELECT
        USING (code = NULLIF(current_setting('app.academy_verify', true), ''));
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, DELETE ON academy_progress TO app_user;
        GRANT SELECT, INSERT, UPDATE ON academy_exams TO app_user;
        GRANT SELECT, INSERT ON academy_certificates TO app_user;
        REVOKE UPDATE, DELETE ON academy_certificates FROM app_user;
    END IF;
END
$$;
