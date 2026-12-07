-- Conectores de la red interna: el programa que TI de la empresa corre dentro de su red y que abre una conexión SALIENTE
-- hacia aquí para que los agentes usen servidores MCP que no están en internet (internal/connectors).
--
-- Cada fila es un conector de UNA organización. Los códigos (el de enrolamiento de un solo uso y la credencial larga) se
-- guardan solo como SHA-256: nunca en claro. next_cred_hash existe solo mientras se rota la credencial (se aceptan las
-- dos hasta que el conector usa la nueva). La lista de direcciones internas permitidas NO está aquí: vive en el propio
-- conector.
--
-- Idempotente. Aislamiento por tenant como en 202_rls_policies.sql; además, una política de lectura (connector_lookup)
-- que muestra SOLO la fila cuyo hash anunció la transacción: el conector llega con el código y aún no se sabe su
-- organización (mismo patrón que data_inboxes).
-- Down: backend/migrations/down/987_network_connectors_down.sql.
CREATE TABLE IF NOT EXISTS network_connectors (
    org_id           TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id               TEXT NOT NULL,
    name             TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
    status           TEXT NOT NULL CHECK (status IN ('pending', 'active', 'revoked')),
    enrol_hash       TEXT NOT NULL DEFAULT '',
    enrol_expires_at TIMESTAMPTZ,
    cred_hash        TEXT NOT NULL DEFAULT '',
    next_cred_hash   TEXT NOT NULL DEFAULT '',
    cred_hint        TEXT NOT NULL DEFAULT '',
    version          TEXT NOT NULL DEFAULT '',
    platform         TEXT NOT NULL DEFAULT '',
    created_by       TEXT NOT NULL DEFAULT '',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    enrolled_at      TIMESTAMPTZ,
    last_seen_at     TIMESTAMPTZ,
    rotated_at       TIMESTAMPTZ,
    revoked_at       TIMESTAMPTZ,
    revoked_by       TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (org_id, id)
);

-- A hash identifies one connector in the whole system (the lookup has no organization yet).
CREATE UNIQUE INDEX IF NOT EXISTS network_connectors_id_idx     ON network_connectors (id);
CREATE UNIQUE INDEX IF NOT EXISTS network_connectors_enrol_idx  ON network_connectors (enrol_hash)    WHERE enrol_hash <> '';
CREATE UNIQUE INDEX IF NOT EXISTS network_connectors_cred_idx   ON network_connectors (cred_hash)     WHERE cred_hash <> '';
CREATE UNIQUE INDEX IF NOT EXISTS network_connectors_next_idx   ON network_connectors (next_cred_hash) WHERE next_cred_hash <> '';

DO $$
BEGIN
    ALTER TABLE network_connectors ENABLE ROW LEVEL SECURITY;
    ALTER TABLE network_connectors FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON network_connectors;
    CREATE POLICY tenant_isolation ON network_connectors
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    DROP POLICY IF EXISTS connector_lookup ON network_connectors;
    CREATE POLICY connector_lookup ON network_connectors FOR SELECT
        USING (
            NULLIF(current_setting('app.connector_hash', true), '') IS NOT NULL
            AND (   enrol_hash      = current_setting('app.connector_hash', true)
                 OR cred_hash       = current_setting('app.connector_hash', true)
                 OR next_cred_hash  = current_setting('app.connector_hash', true))
        );
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE ON network_connectors TO app_user;
        REVOKE DELETE ON network_connectors FROM app_user;
    END IF;
END
$$;
