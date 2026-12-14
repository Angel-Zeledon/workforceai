-- Lectura estructurada (OCR) de las páginas de un archivo escaneado o de una imagen del archivo documental
-- (internal/drive/ocr.go): por cada página sin capa de texto, las líneas leídas con su posición en la página y las
-- tablas que contiene, para que una cita apunte a «página 7, esta zona» y no solo al archivo.
--
-- file_ocr_pages: una fila por (archivo, versión, página). `lines` y `tables` son JSON acotado por el backend
--   (líneas con su caja en fracciones de la página; tablas como filas de celdas). Es un dato DERIVADO del archivo:
--   se puede borrar y volver a leer, pero leer cuesta dinero, por eso se guarda y no se paga dos veces por una página.
--   No hay clave foránea a drive_files (las filas del archivo documental nunca se borran de verdad y sus migraciones
--   siguen siendo reversibles por separado), igual que doc_chunks.
--
-- Aditiva e idempotente. Aislamiento por empresa como 202_rls_policies.sql. Down: backend/migrations/down/1410_file_ocr_pages_down.sql.

CREATE TABLE IF NOT EXISTS file_ocr_pages (
    org_id     TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    file_id    TEXT NOT NULL CHECK (file_id <> ''),
    version    INT  NOT NULL CHECK (version >= 1),
    page       INT  NOT NULL CHECK (page >= 1 AND page <= 100000),
    lines      JSONB NOT NULL DEFAULT '[]'::jsonb,
    tables     JSONB NOT NULL DEFAULT '[]'::jsonb,
    blank      BOOLEAN NOT NULL DEFAULT false,
    chars      INT  NOT NULL DEFAULT 0 CHECK (chars >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, file_id, version, page)
);
CREATE INDEX IF NOT EXISTS file_ocr_pages_file_idx ON file_ocr_pages (org_id, file_id, version);

DO $$
BEGIN
    ALTER TABLE file_ocr_pages ENABLE ROW LEVEL SECURITY;
    ALTER TABLE file_ocr_pages FORCE  ROW LEVEL SECURITY;
    DROP POLICY IF EXISTS tenant_isolation ON file_ocr_pages;
    CREATE POLICY tenant_isolation ON file_ocr_pages
        USING      (org_id = app_current_org())
        WITH CHECK (org_id = app_current_org());
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON file_ocr_pages TO app_user;
    END IF;
END
$$;
