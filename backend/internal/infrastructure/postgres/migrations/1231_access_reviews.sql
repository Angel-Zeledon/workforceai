-- Access reviews: periodic campaigns where each leader certifies who has access to their branch of the department
-- tree (people and their roles, agents shared with people, connectors the agents hold). Lines nobody certifies by the
-- deadline are revoked or escalated, as each campaign was configured; compliance follows the progress and exports the
-- evidence. A campaign freezes the snapshot it reviews (names and department paths are copied, so the evidence survives
-- a reorganization).
-- Additive and idempotent. Tenant isolation as in 840_academy.sql.
-- Down: backend/migrations/down/1231_access_reviews_down.sql.

CREATE TABLE IF NOT EXISTS access_review_campaigns (
    org_id          TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id              TEXT NOT NULL,
    name            TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 120),
    scope_office    TEXT NOT NULL DEFAULT '',
    scope_label     TEXT NOT NULL DEFAULT '',
    kinds           TEXT[] NOT NULL DEFAULT '{}',
    deadline        TIMESTAMPTZ NOT NULL,
    on_expire       TEXT NOT NULL CHECK (on_expire IN ('revoke', 'escalate')),
    escalation_days INTEGER NOT NULL DEFAULT 7 CHECK (escalation_days BETWEEN 1 AND 90),
    repeat_days     INTEGER NOT NULL DEFAULT 0 CHECK (repeat_days BETWEEN 0 AND 730),
    status          TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    created_by      TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_at       TIMESTAMPTZ,
    closed_by       TEXT NOT NULL DEFAULT '',
    next_id         TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS access_review_campaigns_open_idx ON access_review_campaigns (org_id, created_at DESC);

CREATE TABLE IF NOT EXISTS access_review_items (
    org_id         TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id             TEXT NOT NULL,
    campaign_id    TEXT NOT NULL,
    kind           TEXT NOT NULL CHECK (kind IN ('member', 'agent', 'connector')),
    office_id      TEXT NOT NULL DEFAULT '',
    office_label   TEXT NOT NULL DEFAULT '',
    subject_id     TEXT NOT NULL DEFAULT '',
    subject_label  TEXT NOT NULL DEFAULT '',
    agent_id       TEXT NOT NULL DEFAULT '',
    agent_label    TEXT NOT NULL DEFAULT '',
    connection_id  TEXT NOT NULL DEFAULT '',
    detail         TEXT NOT NULL DEFAULT '',
    reviewer_id    TEXT NOT NULL DEFAULT '',
    first_reviewer TEXT NOT NULL DEFAULT '',
    level          INTEGER NOT NULL DEFAULT 0,
    due_at         TIMESTAMPTZ NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'certified', 'revoked', 'expired')),
    decided_by     TEXT NOT NULL DEFAULT '',
    decided_at     TIMESTAMPTZ,
    comment        TEXT NOT NULL DEFAULT '',
    auto           BOOLEAN NOT NULL DEFAULT false,
    escalations    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (org_id, id),
    -- nobody certifies their own access: the database refuses a line a person reviews about themselves
    CHECK (kind = 'connector' OR reviewer_id = '' OR reviewer_id <> subject_id OR status <> 'certified')
);
CREATE INDEX IF NOT EXISTS access_review_items_campaign_idx ON access_review_items (org_id, campaign_id);
CREATE INDEX IF NOT EXISTS access_review_items_reviewer_idx ON access_review_items (org_id, reviewer_id) WHERE status = 'pending';

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['access_review_campaigns', 'access_review_items'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            -- the evidence is never deleted by the application
            EXECUTE format('GRANT SELECT, INSERT, UPDATE ON %I TO app_user', t);
            EXECUTE format('REVOKE DELETE ON %I FROM app_user', t);
        END IF;
    END LOOP;
END
$$;
