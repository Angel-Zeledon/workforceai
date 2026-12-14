-- Glosario por departamento y país (internal/glossary): the words of each department, what they mean, the other names
-- people use and the words that must not be used. A layer is the company's (scope 'company', ref '') or one
-- department's (scope 'office', ref = the office id); a term may be tied to a country (MX, ES) or apply to all ('').
--
-- glossary_terms      one row per term (editable: who changed it and when stay on the row; the audit trail has the rest).
-- glossary_countries  the countries whose terms apply to a layer (none chosen: every term applies).
--
-- Additive and idempotent. Tenant isolation as in 202_rls_policies.sql. Down: backend/migrations/down/1521_glossary_down.sql.

CREATE TABLE IF NOT EXISTS glossary_terms (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id         TEXT NOT NULL,
    scope      TEXT NOT NULL CHECK (scope IN ('company', 'office')),
    ref        TEXT NOT NULL DEFAULT '',
    country    TEXT NOT NULL DEFAULT '' CHECK (country = '' OR country ~ '^[A-Z]{2}$'),
    term       TEXT NOT NULL CHECK (char_length(term) BETWEEN 1 AND 80),
    definition TEXT NOT NULL CHECK (char_length(definition) BETWEEN 1 AND 600),
    aliases    TEXT[] NOT NULL DEFAULT '{}',
    forbidden  TEXT[] NOT NULL DEFAULT '{}',
    source     TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'import', 'starter')),
    pack       TEXT NOT NULL DEFAULT '',
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id),
    CHECK ((scope = 'company' AND ref = '') OR (scope = 'office' AND ref <> ''))
);
CREATE INDEX IF NOT EXISTS glossary_terms_layer ON glossary_terms (org_id, scope, ref);

CREATE TABLE IF NOT EXISTS glossary_countries (
    org_id    TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    scope     TEXT NOT NULL CHECK (scope IN ('company', 'office')),
    ref       TEXT NOT NULL DEFAULT '',
    countries TEXT[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (org_id, scope, ref),
    CHECK ((scope = 'company' AND ref = '') OR (scope = 'office' AND ref <> ''))
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['glossary_terms', 'glossary_countries']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
                 USING      (org_id = app_current_org())
                 WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
        END IF;
    END LOOP;
END
$$;
