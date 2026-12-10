# Security review: eupack (sv2-eupack, head ece4dfa3 vs main)

Scope: `git diff main...HEAD -- services packages apps/web/src`.

## External deployments ingestion (api/external_deployments.py, +14 lines)
- The diff only changes what the log row stores (honours inputs/outputs switches, masks columns). Auth (hashed key), per-deployment token bucket, 413 body cap (`monitor_ingest_max_body_bytes`), MAX_RECORDS, `require_log_bytes` quota and de-dupe by `(deployment_id, request_id)` are pre-existing and unchanged. Masking is applied before `db.add`, so clear values are not stored. OK.
- Probabilities/actual go in `meta` unmasked (not input columns). Acceptable.

## Compliance API (api/compliance.py)
- Every route loads the deployment by id then checks membership of `d.workspace_id` (`_require_access` / `require_workspace_writer` / `_require_admin`); no cross-tenant read path. External hidden deployments return 404.
- Read (card, JSON/PDF, compliance GET): any member incl. viewers; write text/risk: writer; record-keeping PUT and records export: workspace admin only. Matches the stated intent.
- Rate limits: model card/PDF 20 per 10 min per user, export 5 per 10 min per user. PDF capped at 2 MB; export capped at `record_export_max_rows` (default 100k, hard le 1M), streamed in chunks of 1000 with its own session; counts and queries filtered by `deployment_id`.
- Text fields capped (4000 / 300 chars). Risk answers validated against the questionnaire ids. Masked columns validated (<=50, <=128 chars).
- CSV: non-JSON cells go through `_cell` (formula-prefix neutralised); input/output are JSON strings (start with `[` or `{`), so no formula injection.
- Model card: all lookups keyed from the deployment's own trial/pipeline/model version; `_person` returns display name only (no email). No data from other tenants found.

## PII masking / retention
- Masking is applied at write time (`_log_sample`, ingest) AND again at export (so rows stored before a column was masked do not leak it). Case-insensitive exact column match; top-level keys only; masks inputs only (outputs unmasked). Irreversible `***`.
- Retention: admin sets days (>=1, <= min(setting, plan cap)); daily APScheduler sweep deletes in batches of 5000 per deployment, idempotent, own session, failure logged. Only deployments with a retention set are touched.

## SHOULD (not blocking)
1. `compliance/records.py` `export_stream`/`api/compliance.py` `export_records`: no audit-log entry for a record export (who/when/range/rows). Add one given the data sensitivity.
2. `mask_rows` matches exact top-level key names; nested objects and renamed columns (e.g. "e-mail") are not masked. Document it, or support dotted paths.
3. `_deployment()` rejects `status == "external"`, but ingestion consults `settings_for(ext.deployment_id)`; record keeping (masking, retention) therefore cannot be configured for external deployments and their logs stay unmasked/forever. Intended or not, say so in the UI/docs or expose a route.
4. Export `output` column is not masked; if a model echoes input fields in its response they are exposed to the admin (low).
5. `put_record_keeping` is a full replace of the fields (omitted flags reset to True); fine but easy to un-mask by accident.
6. Branch notes: the `_has_nonfinite` check in the ingest route is dead behind RequestHygieneMiddleware (harmless).

## MUST items
None.

VERDICT: SHIP
