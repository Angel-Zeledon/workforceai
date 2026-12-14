-- Proof of consent: which version of the terms of use and of the privacy notice a person accepted, when, in which
-- language and by which way in (sign-up, trial account, invitation, joining by verified domain). One row per document
-- accepted; append-only (the app role can read and add, never change or delete: a later acceptance is a new row).
-- signup_intents keeps the version a person accepted while the verification link is pending, so the proof is written
-- under the organization they end up in.
-- No IP address or device is stored: the version, the date and the person are the evidence, nothing more (data minimization).
-- Additive and idempotent. Tenant isolation as in 840_academy.sql.
-- Down: backend/migrations/down/1650_legal_acceptances_down.sql.

CREATE TABLE IF NOT EXISTS legal_acceptances (
    id          TEXT PRIMARY KEY,
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id     TEXT NOT NULL,
    document    TEXT NOT NULL CHECK (document IN ('terms', 'privacy')),
    version     TEXT NOT NULL CHECK (char_length(version) BETWEEN 1 AND 40),
    locale      TEXT NOT NULL DEFAULT 'es',
    via         TEXT NOT NULL DEFAULT 'signup' CHECK (via IN ('signup', 'trial', 'invitation', 'domain')),
    accepted_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS legal_acceptances_person_idx ON legal_acceptances (org_id, user_id, accepted_at DESC);

ALTER TABLE signup_intents ADD COLUMN IF NOT EXISTS legal_version TEXT NOT NULL DEFAULT '';

ALTER TABLE legal_acceptances ENABLE ROW LEVEL SECURITY;
ALTER TABLE legal_acceptances FORCE  ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON legal_acceptances;
CREATE POLICY tenant_isolation ON legal_acceptances
    USING      (org_id = app_current_org())
    WITH CHECK (org_id = app_current_org());

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT ON legal_acceptances TO app_user;
        REVOKE UPDATE, DELETE ON legal_acceptances FROM app_user;
    END IF;
END
$$;
