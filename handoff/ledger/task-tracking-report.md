# Task report: tracking (log runs from your own code)

Branch feat/studio-v2-tracking, worktree sv2-tracking. Commits: 5aecee90 (API), b589fb61 (web). Design: design-tracking.md.

## Built
- Migration d7a1c3e5b9f2 on b3e7c1a9d5f2 (checked by script: single head): runs.source, tracking_runs, tracking_kv, tracking_metrics, tracking_files. Reversible, batch ops for SQLite.
- Native REST `/api/v1/tracking`: get-or-create experiment, create run, params/tags/metrics/log-batch, metric history (thinned), finish, file upload (raw body, streamed, capped) / list / download (always attachment, octet-stream, nosniff), register ONNX file as workspace model (deployable via the existing `/pipelines/{id}/deployments`), compare (2 to 6 runs).
- Pickles: never loaded (serving unpickles with cloudpickle, so a user pickle would be code execution). Pickle/joblib files are downloads only; the register call refuses them (`tracking_pickle_not_deployable`). ONNX is checked with onnx (no external-data tensors) and onnxruntime, then wrapped in a server-made `OnnxPipeline` pickle, so deploy / predict / batch are unchanged.
- Compat layer `/api/2.0/mlflow`: experiments create/get-by-name/get, runs create/get/update/log-metric/log-parameter/set-tag/log-batch, metrics/get-history, protocol error bodies, `Authorization: Bearer pck_...` accepted on these routes only. Not supported (404): runs/search, delete/restore, experiments search/update/delete, registry, logged models, MLflow artifact API, basic auth.
- Auth: scope `track` (write implies it; read-only keys can read tracking, not write; a track key can do nothing outside tracking). Demo blocked on all writes of both surfaces. Caps and rate limits in `tracking_*` settings (params, tags, keys, values, metric keys/points, batch sizes, file size, files and bytes per run, plan storage via `_artifact_bytes`/`check_storage_left`, 1200 writes/min and 600 runs/h per user). 26 coded errors with en+es strings. Experiment/project/workspace delete removes tracking rows and files.
- UI (en+es, HelpTips): "From code" badge, name and last metric in the project runs list, checkbox compare (2 to 6); run page for code runs (metric line charts over steps with hover/keyboard readout, params and tags, files with download and ONNX register dialog, HTTP examples in curl/requests/fetch); compare page (params diff first, final metrics, overlayed charts); `track` option in API keys.

## Tests written
- services/api/tests/test_tracking.py (flow, list badge, caps, rate limits, files, pickles, ONNX end to end incl. deploy and predict, scopes, roles, bound key, demo, compare, cleanup with foreign keys on), test_tracking_compat.py (client flow with Bearer key, status mapping, error bodies, auth errors, caps, unsupported routes, ambiguous workspace).
- vitest: StepLineChart.test.tsx, TrackedRunPage.test.tsx, TrackingCompare.test.tsx, plus a case in ProjectRuns.test.tsx.

## Verified on the VPS (final commit d9f4c704)
- pytest: test_tracking.py 42 passed (incl. ONNX register + deploy + predict, nginx config test); test_tracking_compat.py 11 passed; test_error_codes.py 7 passed; test_public_api.py 653 passed (route/scope table with the new routes); test_demo.py 37 passed. Backend source did not change after the compat/error_codes/public_api/demo runs (only tests and nginx conf).
- web (vpsci ALL, trw10): tsc 0, eslint 0, vitest 208 files / 1865 tests passed.
- Earlier runs lost to SSH resets and memory-pressure reaping were rerun under new labels.
- nginx: `/api/2.0/` is already covered by `location /api/`; added a tracking file-upload location (110 MB body, unbuffered) in infra/docker/nginx.ui.conf, tested by reading the config.

## Owner decisions
- Brand: compat layer is described as "compatible with the open-source MLflow tracking REST protocol" only for the implemented subset (nominative use); UI says "log from your code". Please confirm wording.
- Tracking experiments use `experiments.task = "tracking"` (not a TaskType) and appear in the experiments list.
- Compat naming: `project/name`, plain names go to a project "Code runs" created on first use; unbound keys work only for users in exactly one workspace.
- No MCP tools for tracking; release notes/STATUS under docs/revamp not touched.
- Ingress: `/api/2.0/` already goes through `location /api/` in nginx.ui.conf; check any other ingress in front.

## Security-review fix round (task-tracking-review.md) - final commit bd83592e, main merged
- Merged main (upload gate, fairness, challengers, ...); migration re-parented onto main's head c5f1a8d3e7b2 (single head).
- M1: gate (`upload_gate.py`) now covers `/api/v1/tracking/*` and `/api/2.0/mlflow/*` for any content type (not in the public allowlist), caps: file = `tracking_max_file_bytes` (now 50 MB), JSON bodies 2 MB, accepts `Bearer pck_` keys, protocol-format errors on the compat prefix; nginx location 55m + client_body_timeout + limit_conn. The audit / request-hygiene half (never buffer or store upload bodies, never rewrite a file) DEPENDS ON THE AUDITFIX BRANCH: I did not touch those middlewares; two tests (`test_a_user_file_is_stored_byte_for_byte...`, `test_audit_rows_name_the_key...`) are xfail until it lands.
- M2/M3: upload authorises and checks ceilings from Content-Length, rolls the session back, streams to disk in a threadpool without a DB connection, then records in a new short session (access re-checked, workspace row locked); concurrent uploads capped per user (2) and in total (8) with coded 429.
- M4: per-workspace caps on experiments, runs, metric points (plan-aware: a tenth on hosted free), workspace file+model bytes ceiling that applies with billing off, points-based rate limit per key/user (blocks of 100), read rate limit.
- M5: static ONNX check (op allowlist, no external data anywhere incl. sparse/functions/attributes, no custom domains, node/tensor/dim caps, 25 MB) then load and every prediction in a separate process (`onnx_sandbox.py`/`onnx_worker.py`): RLIMIT_AS, CPU, no core, SessionOptions 1 thread, no mem arena, timeouts, killed on overrun; never an in-process session (tested).
- M6: model blobs counted in the run's bytes (so in plan storage and the workspace ceiling), dedupe by sha, versions per name capped (50), registrations rate limited (10/h/workspace) and limited in flight.
- Should-fix: registering needs `write`; generic protobuf walk; missing/unauthorised ids answer identically, compat does not reveal private project names; coded 422 for overflow / non-ASCII digits / NUL / control characters in names; history thinned in SQL; missing blob is 404; old object deleted after commit; audit key id (part of the AUDITFIX dependency, not changed here).

## Totals (VPS, final)
- pytest: test_tracking_hardening 40 passed + 2 xfailed (AUDITFIX); test_tracking 42; test_tracking_compat 11; test_upload_gate 21; test_error_codes 7; test_public_api 714; test_demo 37.
- vitest/tsc/eslint (trw12): tsc 0, eslint 0, 218 files / 1967 tests passed.
