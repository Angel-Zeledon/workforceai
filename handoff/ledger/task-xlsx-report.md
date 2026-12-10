# task-xlsx report

Branch feat/studio-v2-xlsx. Design: every non-CSV upload is normalised to CSV at ingest and registered as `csv_upload`, so all downstream features (profile, versions, picker, wizard, training, batch, drift) work unchanged.

API
- New `datasources/normalize.py` (excel/parquet/json -> CSV, coded `NormalizeError`).
- `upload-excel` (sheet_name optional, default first non-empty), `upload-parquet`, new `upload-json` (.json/.jsonl), new `inspect-excel` (sheet list, nothing stored).
- Coded 422 en/es: excel_xls_not_supported (xlrd not added), excel_password_protected, excel_corrupt, excel_empty, excel_sheet_not_found, parquet_unreadable, json_unreadable, file_empty, file_unreadable. Removed old could_not_parse_excel/parquet 400 codes.
- openpyxl + pyarrow now runtime deps of pycaret-server (uv.lock updated, +4 lines).
- Existing excel_upload/parquet_upload rows still read via their drivers.

Web: Add data dialog accepts .json/.jsonl, shows sheet picker (rows/cols per sheet, default first non-empty), blocks upload on coded workbook error; Pipeline Studio CSV-only hint removed.

Tests
- API: test_upload_normalize.py 10 pass (single/multi sheet, dates, cached formulas, xls/protected/corrupt/empty, parquet, json x3, training run from xlsx). test_data_sources_uploads_api + test_security_file_handling updated and pass (22).
- test_error_codes: only failure is pre-existing `payment_provider_not_enabled` (not mine).
- Web AddDataDialog.test.tsx: 22/23; the 1 failure ("shows the server size-limit message") fails identically on the studio-v2 baseline.

Docs: en guides/data/add-data and release note (Studio v2 block, Added). es add-data page not updated.
