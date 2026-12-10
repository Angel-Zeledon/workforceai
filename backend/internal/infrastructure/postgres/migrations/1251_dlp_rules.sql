-- Data-protection rules (internal/dlp): what may not leave through a connector or tool call, or come in from it.
-- A rule belongs to a department (and every department below it), to one connection, or to one agent; the strictest rule
-- that applies to a call wins. detectors/keywords are lists; blocked and masked calls are audited, never the values.
-- Additive and idempotent. Tenant isolation as in 1180_office_pii_mode.sql.
-- Down: backend/migrations/down/1251_dlp_rules_down.sql.

CREATE TABLE IF NOT EXISTS dlp_rules (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id         TEXT NOT NULL CHECK (char_length(id) BETWEEN 1 AND 80),
    scope      TEXT NOT NULL CHECK (scope IN ('office', 'connection', 'agent')),
    target_id  TEXT NOT NULL CHECK (char_length(target_id) BETWEEN 1 AND 200),
    direction  TEXT NOT NULL CHECK (direction IN ('out', 'in', 'both')),
    detectors  JSONB NOT NULL DEFAULT '[]'::jsonb,
    keywords   JSONB NOT NULL DEFAULT '[]'::jsonb,
    action     TEXT NOT NULL CHECK (action IN ('mask', 'block')),
    note       TEXT NOT NULL DEFAULT '' CHECK (char_length(note) <= 500),
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS dlp_rules_target_idx ON dlp_rules (org_id, scope, target_id);

ALTER TABLE dlp_rules ENABLE ROW LEVEL SECURITY;
ALTER TABLE dlp_rules FORCE  ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON dlp_rules;
CREATE POLICY tenant_isolation ON dlp_rules
    USING      (org_id = app_current_org())
    WITH CHECK (org_id = app_current_org());

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON dlp_rules TO app_user;
    END IF;
END
$$;
