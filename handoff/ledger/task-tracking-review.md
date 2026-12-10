# Security review: experiment tracking API (feat/studio-v2-tracking)

Read-only static review of `git diff main...HEAD` in `.worktrees/sv2-tracking`. No tests run, no SSH, no live site. Design and report docs were not trusted. Paths are relative to `services/api/pycaret_server/`.

Verdict: CHANGES (6 must-fix, 8 should-fix).

## What holds up (checked)

- Authorization: every native route and every compat route resolves the run, experiment or project through `require_run_role` / `require_project_role` (`tracking/service.py:162-170`, `:186-193`). A non-member gets 404. Writes need `editor`. Read-only workspace roles are capped at `viewer`.
- Run, experiment and project ids from bodies, query strings and paths are always re-checked against the caller. Compat `runs/log-batch` and `runs/update` authorize the same `rid` they then write. `compare` authorizes each run.
- A workspace-bound key limits `WorkspaceMember` queries at session level (`auth/workspace_binding.py`). `workspace_for_user` (`service.py:196`) therefore sees one workspace for a bound key. An unbound key with 2 or more workspaces gets a 400 instead of a guess. No cross-workspace IDOR found through `project/name`, "Code runs" or run ids.
- Scopes: `required_scopes` (`auth/scopes.py:158-162`) gives `track` for writes and `read`/`track` for GETs under `/api/v1/tracking/` and `/api/2.0/mlflow/`. `predict`, `llm` and `admin` keys are refused. `write` implies `track`. `track` does not imply `read` elsewhere. Demo accounts: POST/PUT/PATCH/DELETE are blocked by `demo.py:199-203`, and the check runs in both auth paths before the body is read.
- File paths: `clean_path` (`service.py:129`) rejects `..`, empty segments, backslashes, a leading `/` and control characters. Storage keys are server-made (`tracking/{ws}/{run}/{uuid}`), so there is no path traversal and no symlink issue. `file_view` does not expose the URI.
- Download (`api/tracking.py:438-462`): always `attachment`, `application/octet-stream`, `nosniff`, ASCII-only filename. No stored XSS from the app origin. The UI only saves a blob (`TrackedRunPage.tsx:187`) and has no `dangerouslySetInnerHTML`, so names, params and tags are escaped by React.
- Pickle: `OnnxPipeline` state is `bytes`, `list[str]`, a JSON-typed `classes` list and a numpy array of str. The pickle is made by the server, and the user pickle is never loaded. Uploaded `.pkl` files are refused for registration.
- Metrics, params and tags have per-request caps (1000 / 100 / 100), per-run caps (100k points, 500 keys, 500 params, 100 tags), key and value length limits, finite-only values, and step and timestamp ranges. Counters are updated under a row lock.

## MUST-FIX

### M1. Whole-body buffering before auth on the new 110 MB upload route (RAM exhaustion, audit-log flooding, silent rewrite of user files)

- `audit.py:228` (`await request.body()` in `AuditLogMiddleware`) runs for every PUT/POST under `/api/v1`, with no size limit, before the route and before auth.
- `request_hygiene.py:98-111` buffers the full body of any request whose Content-Type contains `json`. It `json.loads` and re-dumps it if it finds a "suspect" pattern (`clean_body`, lines 63-78).
- The new nginx location (`nginx.ui.conf:44-54`) raises the unauthenticated body ceiling from 8 MB to 110 MB for any URL matching `/api/v1/tracking/runs/<x>/files/...`. `proxy_request_buffering off` passes it straight to the app.
- Exploit A (RAM): 15 concurrent `PUT /api/v1/tracking/runs/x/files/y` requests with 100 MB bodies, valid or not, put about 1.5 GB in Python memory, plus the spooled copy for valid ones. Unauthenticated requests are covered only if the prod upload gate matches `PUT /api/v1/tracking/...`. The gate is not in this repo, so confirm its patterns include this prefix and `/api/2.0/mlflow/`.
- Exploit B (audit flood): an authenticated user sends `PUT .../files/a.json` with `Content-Type: application/json` and a 100 MB JSON array. The body is parsed on the event loop, scrubbed and stored as `audit_logs.payload` (about 100 MB per row). 1200 writes per minute are allowed. The same applies to `log-batch` bodies of up to 8 MB per request, one audit row each.
- Exploit C (integrity): a user uploads a `.json` result file (Content-Type JSON) containing NaN or lone surrogates. `clean_body` rewrites it, so the stored bytes and sha256 differ from what the user sent.
- Fix: add `/api/v1/tracking/runs/*/files/` to the audit skip list and to the `RequestHygiene` bypass. Cap the audit payload size (store only `_body_bytes` above about 64 KB). Skip the body for `/api/2.0/mlflow/` and `/tracking/*/metrics` and `/log-batch` too. Put the prod gate before nginx streams. Add `limit_conn` for the files location.

### M2. A DB connection is held for the whole upload (pool exhaustion, full API outage)

- `api/tracking.py:326` calls `code_run`, which runs SELECTs. The session autobegins, and the connection stays checked out while `request.stream()` (line 335) is awaited. The pool is `pool_size=5, max_overflow=10` (`db/session.py:43-44`).
- Exploit: with one valid `track` key and one run, open 16 PUTs to `.../files/a` that send 1 byte per second. nginx keeps them for up to 300 s (`proxy_read_timeout`, with request buffering off). The pool is exhausted and every other request times out. The rate limit counts requests, not concurrency.
- Fix: `db.rollback()` (or close) after authorization and before streaming, then re-open and re-check after the body is read. Add `client_body_timeout 30s` and a minimum rate. Limit concurrent uploads per user.

### M3. Blocking I/O inside `async def upload_file` stalls the event loop

- `api/tracking.py:316-394`: DB calls, `buf.write`, `sha.update`, `store.put_file` (a synchronous S3 `upload_fileobj` of up to 100 MB, or a local write) and `db.commit` all run on the loop.
- Exploit: a few concurrent 100 MB uploads freeze every other request on the single worker for seconds.
- Fix: wrap the DB and store calls in `run_in_threadpool` (or split into an authorization step and a threadpool step), and hash while writing in a thread.

### M4. No workspace or global ceiling on tracking growth (DB and disk DoS on a small shared VPS)

- Per-run caps exist, but runs, experiments and total metric rows per workspace are unbounded. `max_runs_per_day` and the other plan checks (`billing/account_limits.py:352`) are not applied to code runs.
- Rate limits count requests: 1200 writes per minute and 600 new runs per hour per user (`config.py:617-620`). A request may carry 1000 metric points, so one account can write up to 1.2M rows per minute and about 60M rows per hour.
- Files rely on `check_storage_left`, which returns when `limits is None` (billing disabled) or `max_storage_bytes is None`. It is also checked only after the full body is spooled to `/tmp` (`tracking.py:366`), and it races across runs: parallel uploads to different runs each pass.
- Sign-up is open, so the attacker simply creates more accounts. Every write also adds an `audit_logs` row (see M1).
- Fix: per-workspace and per-user daily caps on runs, experiments, metric points and bytes, with plan limits. Rate-limit by points as well as by requests. Check storage before reading the body (use `Content-Length`) and reserve bytes under a workspace-level lock. Confirm prod runs with `billing_enabled` and a free-plan `max_storage_bytes`.

### M5. ONNX validation runs untrusted graphs in-process with default ORT options (memory and CPU DoS, at registration and at predict)

- `tracking/onnx_model.py:89` and `:148` call `ort.InferenceSession(data, providers=["CPUExecutionProvider"])` with no `SessionOptions`. There is no node, op, shape or size cap beyond the file size, no timeout, no subprocess and no memory limit.
- `api/tracking.py:510-518`: 100 MB read into memory, plus ORT copies, in an API worker thread. No concurrency limit.
- Exploit: a model of a few hundred bytes with `ConstantOfShape` on an initializer `[40000,40000]` produces a 6.4 GB float tensor, either at session init through constant folding or on the first predict (the shape is input-independent). The API or serving process is OOM-killed. A `Loop` or `Scan` with a huge trip count pins a serving thread forever, and no time limit applies at predict. Repeating the 100 MB registration also pins memory and every core, since ORT defaults to all cores.
- Fix: run `inspect_onnx` and a smoke inference in a subprocess with `RLIMIT_AS` and a wall-clock timeout. Set `SessionOptions` (`intra_op_num_threads=1`, `inter_op_num_threads=1`, `enable_cpu_mem_arena=False`, `graph_optimization_level=ORT_DISABLE_ALL` while validating). Allow-list ops and domains (reject `Loop`, `Scan`, `If` with large bodies, `ConstantOfShape` and `Expand` with large static shapes, any non-standard domain). Cap node count, initializer count and total tensor elements. Lower the model cap (for example 25 MB). Add a global semaphore on registrations. Apply the same limits and a per-call timeout and input-size cap in the serving path.

### M6. Model registration bypasses storage quota and is unmetered

- `api/tracking.py:543-565`: `pickle.dumps(model)` embeds the full ONNX bytes, up to 100 MB. `put_bytes` writes a new blob and a new `Pipeline` version on every call. There is no `check_storage_left`, and the blob is not counted in `_stored_bytes` (`billing/plans.py:309-313` counts datasets, trial artifacts and batches only).
- Exploit: upload one 100 MB `.onnx` file, then `POST /runs/{id}/models` in a loop, which the 1200 per minute limit allows. Each call writes 100 MB and adds a registry version, so the disk fills at about 120 GB per minute.
- Fix: count the model blobs in the storage quota and check it before writing. Dedupe by sha256. Rate-limit registrations per workspace (for example 10 per hour) and cap versions per name.

## SHOULD-FIX

- S1. Scope escalation. `track` is documented as "nothing else" (`auth/scopes.py:56`), yet `POST /api/v1/tracking/runs/{id}/models` needs only `track` and creates registry versions (a new version of an existing `family_id`, `tracking.py:546-564`). A leaked CI `track` key can add a version of a production model name. Add `("POST", "/api/v1/tracking/runs/{run_id}/models"): {"write"}` to `ROUTE_SCOPE_OVERRIDES`. Confirm deployments never follow "latest version" automatically (`deployments.py:862-890` switches explicitly, which looks fine).
- S2. `_external_data` (`onnx_model.py:58-74`) walks initializers and node attribute `t`/`tensors`/`g`/`graphs`. It does not check `graph.sparse_initializer`, attribute `sparse_tensor(s)` or `model.functions[*].node` attributes. A model that hides an `external_data` location there passes the check, and ORT loading from bytes resolves such paths relative to the server's cwd (path traversal is rejected only on recent ORT builds). Walk the protobuf generically (any `TensorProto` with `external_data` or `data_location == EXTERNAL`), and pin the ORT version.
- S3. Existence oracle. Native errors expose `code`. For a tracking run or experiment in another workspace the code is `not_found` (`project_access.py:227`), while for a missing or non-tracking id it is `run_not_found` / `tracking_experiment_not_found`. Valid UUIDs can be told apart, but ids are uuid4, so this is low risk. In compat, `project_by_name` answers "project X not found in this workspace" for a missing project but "project not found" for a private one that exists (`service.py:210-220` vs `project_access.py:253`). With `project_default_role=none`, a workspace member can enumerate private project names. Use one error for both.
- S4. Unhandled input gives 500s. `float(raw)` in `clean_metric` (`service.py:101`) catches only `TypeError` and `ValueError`. `{"key":"a","value":1e400-digit-int}` (a 400-digit JSON integer) raises `OverflowError`. In compat, `_metric` (`tracking_compat.py:214-215`) calls `int()` on unicode digit strings and on very long digit strings, which raises `ValueError` (for example `"²".isdigit()` is true). Run names are not control-character-checked (`service.py:267`, `tracking_compat.py:299,336`). Catch `OverflowError` and validate `.isascii()`.
- S5. Read-side cost. `metric_history` loads every row of the run (up to 100k, or 100k per key in compat `get-history`, `tracking_compat.py:372`) into Python before thinning. `compare` repeats this for 6 runs. Reads have no per-user limit, only the per-key 600 per minute. Thin in SQL (`step % n` or `ROW_NUMBER`) and add a read limit.
- S6. Download robustness. `get_object_store().open()` raising `ObjectStoreError` for a missing blob returns 500 (`tracking.py:454`). A mismatched `Content-Length` (line 458) can break the HTTP stream if the object shrank.
- S7. Overwrite ordering. The old object is deleted (`tracking.py:390`) before `db.commit()` (line 392). A failed commit leaves the row pointing at a deleted object. Delete after commit.
- S8. Audit and attribution. `audit_logs` stores `user_id` but not `request.state.api_key_id`, so a leaked key cannot be traced. Run params, tags and metric payloads (possibly secrets logged by users) are copied into the audit log. Compat paths (`/api/2.0/mlflow/...`) fall outside the `/api/v1` stripping in `_derive_action`, so action names are inconsistent. Store the key id and exclude or summarize tracking bodies.

## Notes

- nginx (`infra/docker/nginx.ui.conf:44-54`): the regex matches the route, 110m is above the 100 MB app cap (consistent), `/api/2.0/` falls under `/api/` with 8m (fine for `log-batch`). It does not set `client_body_timeout`, `limit_conn` or `limit_req`. The prod upload gate is not in this repo and could not be checked: confirm it covers `PUT /api/v1/tracking/runs/*/files/*` and `/api/2.0/mlflow/*`.
- Pickle claim holds as long as the object-store keys under `tracking/` stay server-chosen and no other route accepts a user-given `stored_path` or URI.
