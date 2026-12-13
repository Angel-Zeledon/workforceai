-- Aprobación como paso del flujo de la empresa (internal/extapproval): la decisión llega de su sistema (ERP, compras,
-- ServiceNow...) con una llamada FIRMADA y no se aplica dos veces.
--
-- ext_approval_signing: the signing secret of the organization, sealed under its data key (never plaintext), shown once
--   when it is created. While a row exists, an external decision without a valid signature is refused.
-- ext_approval_decisions: ledger of the external decisions already applied, keyed by the system's own reference (or its
--   Idempotency-Key): a repeated call (the system retried, or someone replayed the request) gets the first answer back and
--   changes nothing.
--
-- Additive and idempotent. Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1323_ext_approval_signed_down.sql.

CREATE TABLE IF NOT EXISTS ext_approval_signing (
    org_id     TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    secret_enc BYTEA NOT NULL,
    hint       TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ext_approval_decisions (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    approval_id TEXT NOT NULL,
    idem_key    TEXT NOT NULL CHECK (char_length(idem_key) BETWEEN 1 AND 200),
    decision    TEXT NOT NULL CHECK (decision IN ('approve','reject')),
    person_id   TEXT NOT NULL DEFAULT '',
    decided_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, approval_id, idem_key)
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['ext_approval_signing', 'ext_approval_decisions']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I
                            USING      (org_id = app_current_org())
                            WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
        END IF;
    END LOOP;
END
$$;
