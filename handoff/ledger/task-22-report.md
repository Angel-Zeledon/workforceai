# Task 22 report - Batch predictions (API)

Branch feat/studio-v2-t22, commit db75accd (single commit).

## Endpoints (new router `api/batch_predictions.py`, mounted in app.py)
- POST /api/v1/deployments/{id_or_slug}/batch  (multipart `file`, query `ignore_extra_columns`) -> 202 + batch job
  (415 unsupported type, 400 empty, 413 over cap, 409 inactive deployment, 404 unknown)
- GET  /api/v1/deployments/{id_or_slug}/batch-jobs
- GET  /api/v1/batch-jobs/{id}   (status, error, error_details {missing_columns, extra_columns, expected_columns}, download_url)
- GET  /api/v1/batch-jobs/{id}/download  (409 until succeeded; same format as the input: csv/xlsx/parquet)

## Design
- New table `batch_predictions` (model BatchPrediction, migration b9c0d1e2f3a4, down_revision a8b9c0d1e2f3, single head, dialect-neutral; upgrade verified on SQLite).
- Execution in `pycaret_server/batch_predictions.py`. A `jobs` row (kind `batch_predict_file`, max_attempts=1) is created per upload; redis backend enqueues it, in-process backend (default) runs on a 2-thread executor. Failures never raise; they land on the row (no retry loop).
- Input schema: pipeline `feature_names_in_` (pipeline, then first step) via new `DeploymentRegistry.input_columns`; fallback to the origin run's dataset columns (`_input_schema_for_run`); if neither is available validation is skipped.
- Missing columns always fail. Extra columns fail unless `ignore_extra_columns=true` (then passed through to the output, model sees only expected columns).
- Output = original columns + `prediction` (+ `probability_<class>` for classifiers); added `DeploymentRegistry.predict_frame` (vectorised, the row-dict path is too slow for 10k rows).
- Upload cap: new setting `batch_max_upload_bytes` (env PYCARET_BATCH_MAX_UPLOAD_BYTES, default 64 MB). Files stored under object-store keys `batch-predictions/<id>/input|output.*`.

## Edits to shared files (all additive)
- worker.py: registered handler `batch_predict_file` (8 lines, after existing batch_predict). Did NOT touch runs/dispatch.py, runs/orchestrator.py, api/data_sources.py.
- db/models.py (+model at end), db/__init__.py (export), app.py (mount), config.py (setting), serving.py (2 methods).
- Schemas are plain dicts in the router (like deployments.py), not added to api/schemas.py, to avoid conflicts.

## Tests
- services/api/tests/test_batch_predictions.py: 6 passed (10 000-row CSV with probabilities, parquet + excel regressor roundtrip, missing/extra column errors, extra-column flag, 415/400/404/413, auth). ruff check + format clean on touched files.
- Focused regression: tests/test_session21.py -> 12 passed (earlier note that it had not reported was stale).
- Full server suite NOT run, per controller ruling (it runs once on the integrated branch). One earlier full-suite attempt was killed by another agent's `taskkill /IM pytest.exe` and produced no result.

## Release-notes entry (for docs/revamp/release_notes_pycaret4.md, session block "Session 2026-11-11 - Studio v2")
- ADDED: Batch predictions - `POST /deployments/{id}/batch` takes a CSV / Excel / Parquet upload and runs a background job that validates columns against the model's input schema (clear missing / unexpected column errors), appends `prediction` and class probabilities, and stores the result file; `GET /batch-jobs/{id}` for status and `/download` for the result. New `batch_predictions` table (migration b9c0d1e2f3a4) and `batch_max_upload_bytes` setting.
- INTERNAL: `DeploymentRegistry.predict_frame` / `input_columns`; worker handler `batch_predict_file`.
- TESTS: test_batch_predictions.py (6 tests incl. 10 000 rows).

## Concerns
- Tests are slow on the saturated machine (~3.5 min for the file, mostly import time).
- Excel output requires openpyxl (present in the env; same as data-source readers).
- Existing `batch_predict` kind (data-source input, used by schedules) is left untouched; the new kind is separate.

## Fix round 1 (review)
Changes:
1. Download header: new `_content_disposition` (RFC 6266 ASCII `filename=` fallback + `filename*=UTF-8''<percent-encoded>`; control chars, quotes, backslash, slash stripped). Tests: non-ASCII upload name (数据.csv), hostile-character unit test.
2. Schema fallback no longer silent: extracted `_fallback_columns`; when columns cannot be determined (no `feature_names_in_` and no dataset schema, or the fallback raises) a warning-level log is written and a message is stored in the new `batch_predictions.warnings` JSON column (exposed as `warnings` in the job response; migration b9c0d1e2f3a4 amended in place, still single head, unmerged). Tests: no-schema path, fallback-raises path, fallback-schema-used-for-validation path.
3. Authorization tests: a user outside the workspace gets 403 on POST, status, download and list; inactive deployment 409; corrupt parquet/xlsx -> failed with "could not parse"; prediction exception -> failed with "prediction failed: ValueError: boom".
4. `.xls` dropped (415 test added); `.xlsx` only.
5. `serving.predict_frame`: predict_proba failure now logged at warning with traceback.
6. Job row mirrors the outcome: `execute_batch` returns (status, error); in-process path sets Job failed + error (also on unexpected crash); worker handler raises on failure so the Job ends failed (max_attempts=1, no retry). Redis-enqueue failure falls back to in-process, which now always moves the Job row out of `queued`.

Command: `uv run --package pycaret-server pytest services/api/tests/test_batch_predictions.py services/api/tests/test_session21.py -q`
Output: `28 passed, 116 warnings in 570.87s` (16 batch + 12 session21). ruff check + format clean on touched files. Full suite still not run (controller ruling).
