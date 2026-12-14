-- On-premise license (docs/onprem/licencias.md, internal/license).
--
-- onprem_license  the license file last uploaded (one row for the whole installation, not per organization): the raw signed
--                 file. The signature is verified on every read, so editing this row grants nothing: it only makes the
--                 license invalid (read-only, no data touched).
-- onprem_clock    the latest instant this installation ever saw (never moves back). Setting the server clock back cannot
--                 extend a license because the product trusts max(system clock, this value).
--
-- Installation-wide tables: no organization column, so no row-level security. Idempotent.
CREATE TABLE IF NOT EXISTS onprem_license (
    id          SMALLINT PRIMARY KEY CHECK (id = 1),
    raw         TEXT NOT NULL,
    uploaded_by TEXT NOT NULL DEFAULT '',
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS onprem_clock (
    id         SMALLINT PRIMARY KEY CHECK (id = 1),
    high_water TIMESTAMPTZ NOT NULL,
    -- random id generated at the first start: what a license bound to one installation (bound_to) names
    install_id TEXT NOT NULL DEFAULT ''
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE ON onprem_license, onprem_clock TO app_user;
    END IF;
END
$$;
