-- Holding (internal/holding): a group of companies (organizations).
--
-- These tables are deliberately NOT under row-level security: they are read across companies by the holding's direction
-- (like users and memberships, 201_auth_tables.sql). What they hold is the group's own structure and the figures the code
-- builds from per-company counters; a company's files, memory and conversations are never read through them: nothing here
-- stores or points at such data, and the API of a company is always scoped by the caller's session, never by a holding.
--
--   holdings               the group
--   holding_companies      which companies belong to it (a company belongs to at most one holding). A company joins only by
--                          redeeming a single-use code that its OWN owner enters: nobody can pull a company in.
--   holding_directors      the people of the holding's direction (consolidated figures, templates, floor policy)
--   holding_join_codes     single-use, expiring, stored hashed
--   holding_templates      approved agent/department templates shared downward: a company RECEIVES a copy into its own library
--                          and decides whether to install it
--   holding_policy         the floor: what every company of the holding must at least apply (zero retention, regions)
--
-- Additive and idempotent. Down: backend/migrations/down/1281_holdings_down.sql.

CREATE TABLE IF NOT EXISTS holdings (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 120),
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS holding_companies (
    holding_id TEXT NOT NULL REFERENCES holdings(id) ON DELETE CASCADE,
    org_id     TEXT NOT NULL UNIQUE REFERENCES organizations(id) ON DELETE CASCADE,
    joined_by  TEXT NOT NULL DEFAULT '',
    joined_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (holding_id, org_id)
);

CREATE TABLE IF NOT EXISTS holding_directors (
    holding_id TEXT NOT NULL REFERENCES holdings(id) ON DELETE CASCADE,
    user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    added_by   TEXT NOT NULL DEFAULT '',
    added_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (holding_id, user_id)
);
CREATE INDEX IF NOT EXISTS holding_directors_user_idx ON holding_directors (user_id);

CREATE TABLE IF NOT EXISTS holding_join_codes (
    code_hash   TEXT PRIMARY KEY,
    holding_id  TEXT NOT NULL REFERENCES holdings(id) ON DELETE CASCADE,
    created_by  TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL,
    used_at     TIMESTAMPTZ,
    used_by_org TEXT
);

CREATE TABLE IF NOT EXISTS holding_templates (
    id         TEXT PRIMARY KEY,
    holding_id TEXT NOT NULL REFERENCES holdings(id) ON DELETE CASCADE,
    name       TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 120),
    body       JSONB NOT NULL,
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    retired_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS holding_templates_holding_idx ON holding_templates (holding_id, created_at DESC);

CREATE TABLE IF NOT EXISTS holding_policy (
    holding_id     TEXT PRIMARY KEY REFERENCES holdings(id) ON DELETE CASCADE,
    zero_retention BOOLEAN NOT NULL DEFAULT false,
    data_regions   JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_by     TEXT NOT NULL DEFAULT '',
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON holdings, holding_companies, holding_directors, holding_join_codes,
            holding_templates, holding_policy TO app_user;
    END IF;
END
$$;
