-- Thumb of usefulness on every answer of an agent (docs/competitive-review-2026-12-corporativo.md, point 4).
-- One vote per person and message (changeable, removable). No copy of the answer is kept; a down vote with a reason
-- keeps the clipped question it answered, only so the lead can turn it into a case of the employee test.
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql.

CREATE TABLE IF NOT EXISTS message_feedback (
    org_id          TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id              TEXT NOT NULL,
    message_id      TEXT NOT NULL,
    conversation_id TEXT NOT NULL DEFAULT '',
    agent_id        TEXT NOT NULL,
    office_id       TEXT NOT NULL DEFAULT '',
    user_id         TEXT NOT NULL,
    value           TEXT NOT NULL CHECK (value IN ('up', 'down')),
    reason          TEXT NOT NULL DEFAULT '' CHECK (reason IN ('', 'incorrect', 'incomplete', 'instructions', 'other')),
    comment         TEXT NOT NULL DEFAULT '' CHECK (char_length(comment) <= 600),
    prompt          TEXT NOT NULL DEFAULT '' CHECK (char_length(prompt) <= 1600),
    case_id         TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id),
    UNIQUE (org_id, user_id, message_id)
);
CREATE INDEX IF NOT EXISTS message_feedback_agent_idx ON message_feedback (org_id, agent_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS message_feedback_recent_idx ON message_feedback (org_id, updated_at DESC);

DO $$
BEGIN
    ALTER TABLE message_feedback ENABLE ROW LEVEL SECURITY;
    ALTER TABLE message_feedback FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON message_feedback;
    CREATE POLICY tenant_isolation ON message_feedback
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON message_feedback TO app_user;
    END IF;
END
$$;
