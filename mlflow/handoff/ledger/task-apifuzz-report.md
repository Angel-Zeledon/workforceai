# APIFUZZ report (branch feat/studio-v2-apifuzz, worktree sv2-apifuzz)

Scope after the controller's change of plan: API part finished; the training / dataset-mismatch matrix moves to MISCONFIG (feat/studio-v2-misconfig). `feat/studio-v2` merged (ffb722c4, no conflicts). Nothing pushed.

Harness: `scripts/qa/api_fuzz.py` (opt-in). It builds a two-tenant world in process (real upload, run, promotion, deployment, batch job), then drives every OpenAPI route with bad ids, another tenant's ids (path and body), bad query values, one mutated field at a time, malformed JSON, 40 careless files per upload route and batch, and 6 simultaneous repeats of 18 creates. SQLite is laxer than the Postgres in production, so it raises where Postgres would (NUL, lone surrogate, text longer than its column, integer out of range, foreign keys). Network is blocked.

## API numbers

| | Before | After |
|---|---|---|
| Requests | 13,475 (routes up to approvals; the run was killed twice from outside) | 20,214 (all routes, uploads, concurrency) |
| 500 | 1,677 | 0 (11 counted were a coded 503 "email not configured") |
| Cross-tenant read leaks | 0 | 0 |
| Body ids of another tenant accepted | 3 found by the fuzz + alert rules, drift baseline and model owner found by reading | 0 (an approval of a free-form kind still stores any `target_id`; nothing reads it) |
| Read-only role writes | 2 (metrics, drift reports) | 0 |
| Validation errors without a code | all of them (about 6,000 answers) | 0 |

The count above includes 500s that need Postgres to show; 127 of them were one broken feature (saved analyses).

## Security / tenant (fixed)

1. `POST /projects/{id}/experiments` and `/analyses` accepted another workspace's `data_source_id`. The victim's dataset usage page and target suggestion read experiments by that id, so a tenant who knew the id could write into them. Now 404.
2. `POST /workspaces/{ws}/alert-rules` accepted any `deployment_id`: an alert on another workspace's deployment is an oracle on its metrics. Now 404.
3. `POST /registered-models` accepted another workspace's `project_id` and any user as owner. Now 404.
4. `POST /deployments/{id}/drift-reports` took any artifact id as baseline and, like `POST /deployments/{id}/metrics`, was writable by read-only roles (both raise alerts). Now 404 / 403.
5. No traceback or exception text leaves in a 500 any more (coded, with a reference that is in the log).

## Fixes a normal user meets (most likely first)

- **Classifiers answered 0 / 1 instead of the labels.** The target is encoded for training and the saved pipeline predicted the codes: a model trained on `yes`/`no`, `True`/`False` or the classes `1`/`2` returned `1`/`0` from the trial, the deployment, batch files and exports. Saved classifiers are now a `LabelPipeline` (`pycaret/core/label_pipeline.py`): `predict`, `classes_`, `score` speak labels; probability keys and batch columns too (`probability_yes`). Tune / bag / blend / stack and ONNX use the plain pipeline. BEHAVIOUR CHANGE for API clients, on newly trained models only; old artifacts keep answering codes until retrained. The class path is part of the artifact format. ONNX still answers codes.
- **Cohorts (slice the holdout) was a 500 for every text target.** Works, for old artifacts too.
- **Running a saved analysis failed for everyone** (it wrote `Run` columns that no longer exist). Results are kept as finished jobs; history works; a missing setting says which.
- **CSV from a Spanish / French Excel** (`;`, decimal comma, Windows-1252, UTF-16) failed or became one column `a;b`, in dataset upload and batch. It is rewritten once to UTF-8 / comma / point (`datasources/csv_text.py`); a plain CSV is untouched. A broken line anywhere in the file is found at upload and the message names the line. Batch failures are all coded.
- **NaN in JSON** (`json.dumps` of a DataFrame with gaps) is read as null; a NaN metric renders as null and no longer makes a page 500 or a Postgres write fail (`safe_json.py`, also the engine's JSON serializer).
- **Every refusal is coded** (`request_errors.py`): validation errors name the field in en/es, values the database refuses are 422, races are 409, anything else is a 500 with a reference. NUL is refused, half an emoji is repaired (`request_hygiene.py`).
- Untyped bodies (deployments, promote, notebooks, registry, git, alerts, metrics, approvals, schedules, connections, secrets, tune): checked with `body_fields.py`. Tune now has the Studio limits (n_iter had none: 10^9 was accepted).
- LLM "not configured", ONVO billing, Google sign-in and step preview errors were English only; coded. The web shows the server's reason next to catch-all codes (`bad_request`, `invalid_request`), which were hiding it.

## Engine: already fixed here, for MISCONFIG not to redo

- Encoded labels at predict (above); cohorts on text labels; R2 of a one-row cohort (NaN).
- Bug-bash harness changes (not run as a matrix): probes go through `serving.conform_input` / `predict_typed`, new probes `missing`, `extra`, `reordered`, `mistyped`, `onerow`; coded errors count as HANDLED; `has_code` is filled; a wrong label set is WRONG; new group `careless` (unicode / padded / emoji names, mixed, euro decimals, unique strings, 1-8 rows, tune / Bagging / Boosting on every target kind, irregular / bad / null / duplicated dates); `--every N` for a compact pass.
- The training matrix was NOT run; there are no new OK / HANDLED / CRASH numbers.

## Left over

- Profile, recommendations of a 3,000-column file take 33 to 52 s in the request (nginx cuts at 60 s). Needs a column cap or a background job.
- Double click creates duplicates: secrets, connections, notebooks, analyses, templates have no unique name; promote makes one version per click.
- Engine `predict_model` (library use) still returns encoded `prediction_label`.
- Old artifacts with text labels keep answering codes until retrained.
- `bad_request` with "Could not preview. See the server log" (connections) says nothing useful when the source cannot be reached.

## Release notes text

- `FIXED`, `CHANGED` Saved classifiers answer with the original target labels (`pycaret.core.label_pipeline.LabelPipeline`); probabilities are keyed by label. `FIXED` running a saved analysis; cohorts for text targets; CSV with semicolons, decimal commas, Windows-1252 or UTF-16 in uploads and batch files. `SECURITY` body ids of another workspace are refused (experiments, analyses, alert rules, registered models, drift reports); read-only roles cannot write metrics or drift reports. `CHANGED` every API failure carries `code` + `params`; unexpected errors are `unexpected_server_error` with a reference. `TESTS` `scripts/qa/api_fuzz.py`.
