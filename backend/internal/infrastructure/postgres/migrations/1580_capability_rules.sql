-- Capability rules (internal/capkits): what a company, a department or an agent turned off or locked among the skills,
-- tools and connections its agents start with.
--
-- scope   'company' | 'office:<id>' | 'agent:<id>'. Rules are applied from the company down to the agent; a 'forbid' is a
--         lock nothing below can lift, 'off' is a default a scope below may turn back 'on' (never a locked item).
-- The agent's own rows are also recorded in the agent's configuration history (so they are a draft until promoted); this
-- table is where they live between versions.
-- Additive and idempotent. Down: backend/migrations/down/1580_capability_rules_down.sql.

CREATE TABLE IF NOT EXISTS capability_rules (
    org_id  TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    scope   TEXT NOT NULL CHECK (char_length(scope) BETWEEN 1 AND 160),
    kind    TEXT NOT NULL CHECK (kind IN ('skill', 'tool', 'connection')),
    item    TEXT NOT NULL CHECK (char_length(item) BETWEEN 1 AND 80),
    mode    TEXT NOT NULL CHECK (mode IN ('forbid', 'off', 'on')),
    reason  TEXT NOT NULL DEFAULT '' CHECK (char_length(reason) <= 300),
    set_by  TEXT NOT NULL DEFAULT '',
    set_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, scope, kind, item)
);
CREATE INDEX IF NOT EXISTS capability_rules_scope_idx ON capability_rules (org_id, scope);

DO $$
BEGIN
    EXECUTE 'ALTER TABLE capability_rules ENABLE ROW LEVEL SECURITY';
    EXECUTE 'ALTER TABLE capability_rules FORCE ROW LEVEL SECURITY';
    EXECUTE 'DROP POLICY IF EXISTS tenant_isolation ON capability_rules';
    EXECUTE 'CREATE POLICY tenant_isolation ON capability_rules USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org())';
END
$$;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON capability_rules TO app_user;
    END IF;
END
$$;
