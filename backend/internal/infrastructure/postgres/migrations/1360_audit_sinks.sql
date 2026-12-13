-- SIEM / OpenTelemetry export of the audit trail (internal/siem): the destinations of a company (OTLP/HTTP logs, syslog over TLS with CEF,
-- signed webhook) and, for each one, the CURSOR of the stream: the last chain entry (seq, hash) the receiver acknowledged. The streamer
-- reads the company's hash chain from that cursor, so a restart or a receiver that was down for hours loses nothing; the cursor moves only
-- by compare-and-set (cursor_seq = the value read), so two instances cannot move it backwards or skip a batch.
--
--   status   'new' | 'ok' | 'failing' | 'tampered' | 'paused'  ('tampered': the streamer found the chain broken and stopped; last_error
--            carries the reason and seq, e.g. chain_hash_mismatch@7)
--   secret_enc  the credentials of the destination (headers, signing secret, CA), sealed by the vault under the company's key; never read back
--
-- Additive and idempotent. Tenant isolation as in 840_academy.sql. Down: backend/migrations/down/1360_audit_sinks_down.sql.

CREATE TABLE IF NOT EXISTS audit_sinks (
    org_id       TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id           TEXT NOT NULL,
    kind         TEXT NOT NULL CHECK (kind IN ('otlp', 'syslog', 'webhook')),
    name         TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    url          TEXT NOT NULL CHECK (char_length(url) BETWEEN 1 AND 500),
    pii          TEXT NOT NULL DEFAULT 'mask' CHECK (pii IN ('mask', 'strict', 'allow')),
    enabled      BOOLEAN NOT NULL DEFAULT TRUE,
    secret_enc   BYTEA,
    cursor_seq   BIGINT NOT NULL DEFAULT 0,
    cursor_hash  TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'ok', 'failing', 'tampered', 'paused')),
    last_error   TEXT NOT NULL DEFAULT '',
    fail_streak  INTEGER NOT NULL DEFAULT 0,
    next_attempt TIMESTAMPTZ NOT NULL DEFAULT 'epoch',
    last_ok_at   TIMESTAMPTZ,
    delivered    BIGINT NOT NULL DEFAULT 0,
    created_by   TEXT NOT NULL DEFAULT '',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);

ALTER TABLE audit_sinks ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_sinks FORCE  ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON audit_sinks;
CREATE POLICY tenant_isolation ON audit_sinks
    USING      (org_id = app_current_org())
    WITH CHECK (org_id = app_current_org());

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON audit_sinks TO app_user;
    END IF;
END
$$;
