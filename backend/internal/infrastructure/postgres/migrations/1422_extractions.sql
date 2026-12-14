-- Extraction to tables from a watched folder (internal/extractions): «cada factura que llegue a esta carpeta, extrae proveedor,
-- RFC, fecha, total e IVA». One extraction belongs to ONE department and watches a folder inside the department's own folder.
--
-- extractions       the configuration (schema of fields, folder, optional .xlsx target, confidence threshold, version).
-- extraction_runs   one row per file and version: queued -> running -> ok | review | failed | rejected, with each extracted value,
--                   its confidence and its citation (page + quote). The unique key makes the same file event count once.
-- extraction_rows   the rows of the table (one per run, unique: a retry cannot duplicate a row).
-- Additive and idempotent. Down: backend/migrations/down/1422_extractions_down.sql.
CREATE TABLE IF NOT EXISTS extractions (
    org_id         TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id             TEXT NOT NULL CHECK (char_length(id) BETWEEN 8 AND 80),
    office_id      TEXT NOT NULL CHECK (char_length(office_id) BETWEEN 1 AND 120),
    name           TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
    folder_path    TEXT NOT NULL,
    fields         JSONB NOT NULL DEFAULT '[]'::jsonb,
    xlsx_path      TEXT NOT NULL DEFAULT '',
    min_confidence DOUBLE PRECISION NOT NULL DEFAULT 0.8,
    enabled        BOOLEAN NOT NULL DEFAULT true,
    version        INT NOT NULL DEFAULT 1,
    created_by     TEXT NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);
CREATE INDEX IF NOT EXISTS extractions_office_idx ON extractions (org_id, office_id);

CREATE TABLE IF NOT EXISTS extraction_runs (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id            TEXT NOT NULL,
    extraction_id TEXT NOT NULL,
    office_id     TEXT NOT NULL,
    file_id       TEXT NOT NULL,
    path          TEXT NOT NULL,
    file_version  INT NOT NULL DEFAULT 1,
    status        TEXT NOT NULL CHECK (status IN ('queued', 'running', 'ok', 'review', 'failed', 'rejected')),
    reason        TEXT NOT NULL DEFAULT '',
    "values"      JSONB NOT NULL DEFAULT '[]'::jsonb,
    reviewed_by   TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    claimed_at    TIMESTAMPTZ,
    done_at       TIMESTAMPTZ,
    PRIMARY KEY (org_id, id),
    CONSTRAINT extraction_runs_file_once UNIQUE (org_id, extraction_id, file_id, file_version)
);
CREATE INDEX IF NOT EXISTS extraction_runs_queue_idx ON extraction_runs (org_id, status, created_at);
CREATE INDEX IF NOT EXISTS extraction_runs_ext_idx ON extraction_runs (org_id, extraction_id, created_at DESC);

CREATE TABLE IF NOT EXISTS extraction_rows (
    org_id        TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    extraction_id TEXT NOT NULL,
    run_id        TEXT NOT NULL,
    n             INT NOT NULL,
    cells         JSONB NOT NULL DEFAULT '{}'::jsonb,
    at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, run_id)
);
CREATE INDEX IF NOT EXISTS extraction_rows_ext_idx ON extraction_rows (org_id, extraction_id, n);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['extractions', 'extraction_runs', 'extraction_rows'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (org_id = app_current_org()) WITH CHECK (org_id = app_current_org())', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO app_user', t);
        END IF;
    END LOOP;
END
$$;
