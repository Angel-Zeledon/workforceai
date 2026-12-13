-- Shared durable job queue (internal/application/jobs.go): one row per request being run by some server instance.
--
-- owner        the instance that runs it; it renews lease_until every few seconds (heartbeat).
-- lease_until  when it passes, any other instance takes the job over (FOR UPDATE SKIP LOCKED: exactly one wins) and resumes
--              the request from its checkpoint. Times come from the database clock, so instances need no synchronized clocks.
-- attempts     how many times the job changed hands; a request that keeps killing its instance is failed with an explanation.
-- Platform coordination like scheduler_leases: it holds ids only, no company data, so it has no row-level security.
-- Side effects stay exactly-once through the execution ledger (approval_executions); the queue only decides who runs.
-- Additive and idempotent. Down: backend/migrations/down/1371_durable_jobs_down.sql.

CREATE TABLE IF NOT EXISTS durable_jobs (
    org_id       TEXT        NOT NULL,
    kind         TEXT        NOT NULL CHECK (char_length(kind) BETWEEN 1 AND 40),
    ref          TEXT        NOT NULL CHECK (char_length(ref) BETWEEN 1 AND 200),
    owner        TEXT        NOT NULL CHECK (char_length(owner) BETWEEN 1 AND 200),
    lease_until  TIMESTAMPTZ NOT NULL,
    heartbeat_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    attempts     INT         NOT NULL DEFAULT 1,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, kind, ref)
);
CREATE INDEX IF NOT EXISTS durable_jobs_lease_idx ON durable_jobs (lease_until);
CREATE INDEX IF NOT EXISTS durable_jobs_owner_idx ON durable_jobs (owner);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON durable_jobs TO app_user;
    END IF;
END
$$;
