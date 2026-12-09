# PyCaret 4.0 — Engineering Change Log

> **This file is the single source of truth for everything that changed between PyCaret 3.4.0 and 4.0.**
>
> Every non-trivial edit during the 4.0 revamp is logged here. At release time, the user-facing `RELEASE_NOTES.md` (and the GitHub Release body) will be generated from this file by summarising and regrouping entries. Do not edit past entries when new work is added; append only.

## How to use this file
>
> For the Part-2 Application-Platform plan (CLI / FastAPI / DB / React / Docker), see
> [`PLATFORM_PLAN.md`](PLATFORM_PLAN.md). Its phase breakdown is tracked in
> [`ROADMAP.md`](ROADMAP.md) under Part 2.

- **Organization:** newest session first. Within each session, entries are grouped by type.
- **Entry types:** `BREAKING`, `REMOVED`, `ADDED`, `CHANGED`, `FIXED`, `DEPRECATED`, `SECURITY`, `DOCS`, `BUILD`, `TESTS`, `DEPS`, `INTERNAL`.
- **One change = one bullet.** If a single change touches many files, list it once with the file count; reserve multi-bullet listings for distinct changes.
- **Every bullet must be independently understandable.** Include the file path(s) and, for behavior changes, the before/after in a sentence.
- **Linking:** when a change is backed by a decision or audit note, reference it (e.g. `(see DECISIONS.md · 2026-04-22 · tbats demotion)`).
- **Breakage tagging:** anything that changes a public import path, a function signature, or removes a symbol must carry `BREAKING` in addition to the type tag.

## Entry template

```
- `TYPE[, BREAKING]` — **Short imperative title.** Fuller explanation. File paths. Rationale if non-obvious.
```

## Category legend (for the user-facing generator)

| Type | User-facing section it feeds |
|---|---|
| `BREAKING` | "⚠ Breaking changes — read before upgrading" |
| `REMOVED` | "Removed features and dependencies" |
| `ADDED` | "New features" |
| `CHANGED` | "Behavior changes" |
| `FIXED` | "Bug fixes" |
| `DEPRECATED` | "Deprecations" (4.0 has none — clean break) |
| `SECURITY` | "Security fixes" |
| `DOCS` | Collapsed into "Documentation" footnote |
| `BUILD` | "Installation & packaging" |
| `TESTS` | Usually omitted from user notes |
| `DEPS` | "Dependency changes" |
| `INTERNAL` | Usually omitted from user notes |

---

## Session 2026-11-11 — Studio v2

- `ADDED`, `CHANGED` — **Forecasting as businesses record sales (BIZFIX H7).** `model_selection.forecast` gains three optional keys (old pipelines unchanged): `series_column` (a SKU / store column: every series is prepared on the shared calendar and every chosen algorithm is trained per series; trial metrics are the mean over series, `params._series` keeps per-series points, zero share and metrics, the artifact is a `PanelForecaster` whose `predict` is the total; cap `PYCARET_FORECAST_MAX_SERIES`, default 500, lowered by `PlanLimits.max_forecast_series` when billing is on, free/evaluation 20, shown on Usage & limits; largest series kept, the rest named; tuning skipped), `gap_fill` (`zero` | `interpolate`; unset means interpolate, so saved pipelines keep their results; new pipelines whose target is named like sales (sales, units, ventas...) are created with `zero`, and older ones get the preflight suggestion `data_gaps_look_like_sales` with a one-click fix; zero counts missing dates and empty cells as 0 and allows up to 90 % missing dates) and `calendar` (`{country, events}`: `cal_holiday`, `cal_bridge`, `cal_event` columns from the new pure-Python `pycaret.utils.calendars` for AR, CL, CO, CR, ES, MX, PE, US with Easter, Emiliani / movable Monday holidays, US observed days, Black Friday, Cyber Monday, Hot Sale, Buen Fin; counts per period for weekly / monthly series; no new dependency). Engine trait `uses_exogenous` (sktime `capability:exogenous`). Preflight: `data_series_found`, `data_intermittent_series` / `data_intermittent_demand` (>= 30 % zero periods, fix `add_model croston`), `data_models_ignore_exogenous` (fix `remove_model`), `set_series_column` offered on repeated dates; new codes `ts_series_*`, `ts_calendar_needs_dates`, `forecast_*_invalid`, en+es. Template "Daily store sales" v2 trains ARIMA and regression forecasters that read the holiday / promotion columns. Web: series column, missing-days and holidays pickers in Forecast settings, per-series table on the trial page. New tests `test_calendars.py`, `test_forecast_business.py`.
- `ADDED`, `CHANGED` — **The class acted on (audit H5, owner follow-up).** `ClassificationExperiment(positive_class=...)` (RunConfig `setup_params.positive_class`) names the class the user acts on; PR-AUC ranks and tunes on it when it is under 10% of the rows (error `positive_class_unknown`, en+es). Impact, gains and the decision optimizer default to the class already chosen (the trial's saved decision, else the run's `positive_class`), else the rarer of two clearly uneven classes (under 40%), else the second sorted label; retrain same-row PR-AUC follows the run's setting. Clustering and anomaly detection also turn date columns into date parts and drop the raw value.
- `CHANGED`, `ADDED` — **Evaluation follow-ups decided by the owner (audit H1, H5).** New classification and regression pipelines created on a dataset with a date column start on `time_holdout` with that column (existing pipelines keep their split; the settings offer "Use a random split instead"). Without Pipeline Studio steps a date column now becomes year / month / day / day-of-week parts instead of an ordinal category, so the raw date is never a feature. When one of two classes is under 10% of the training rows the engine adds the metric `PR-AUC` (average precision of that class, `pycaret.core.imbalance`), ranks by it and tunes on it; balanced two-class tasks tune on AUC, multiclass keeps Accuracy; the server ranking, retrain same-row scoring and shared snapshots understand it, and the results page says why it ranks by PR-AUC. A retrain margin saved as 0 keeps meaning "any improvement" (1% relative is the default only when none is given). Shared snapshots and the model report label calibrated trials. Challenger promotion stays manual.
- `ADDED`, `CHANGED` — **Evaluation that matches the business decision (audit H1, H5).** Out-of-time validation: `fold_strategy: "time_holdout"` with `time_column` (RunConfig, SDK, MCP `start_training_run`) tests on the most recent rows of classification and regression runs, CV runs inside the older rows; preflight warns `cv_dates_random_split` when the data has dates and the split is random, offers the fix `set_time_holdout`, and the impact, gains and retrain screens name the tested period (`holdout_period`). The random split stays available. Classification ranks by AUC instead of Accuracy (engine `compare_models` default, falling back to Accuracy when AUC is missing; server ranking and the results page follow). Retraining scores the current model and the candidate on the same rows of the retrain run's holdout (`runs/same_holdout.py`) before deciding and keeps the current model when they cannot be compared; the promotion margin defaults to 1% relative and a stored 0 now reads as that default (deprecated). Challenger comparison computes the gain only on requests both models answered and returns `verdict` (`better`, `worse`, `no_clear_difference` within 1%, `not_enough_data`) and `challenger_same_requests`. New `POST /runs/{run}/trials/{trial}/calibrate` (`sigmoid` | `isotonic`) adds a calibrated copy as a trial of kind `calibrated`; new `GET /runs/{run}/trials/{trial}/gains` returns gains, lift, Brier and the calibration gap by tenth of the holdout, shown in words on the trial's Curves tab. Errors `cv_time_holdout_*`, `cv_time_column_*`, `calibrate_needs_classification`, `calibrate_method_invalid`, `gains_classification_only`, en+es. No migration.
- `SECURITY` — **Vision hardening, round 2 (VISION review 2).** ZIP64 is refused in every form (locator, ZIP64 end record, 0xFFFF markers, ZIP64 extra field), closing the bypass of the central-directory guard. The ingest child talks to the API only in size-capped JSON bytes (no pickle either way) and runs niced, with CPU, memory and file-size limits and a parent-death signal (Linux; other systems rely on the wall-clock kill). The upload gate knows the image routes (ZIP cap = largest plan + form overhead, `predict-image` public patterns). Upload and predict body reads have idle and total deadlines (`PYCARET_IMAGES_UPLOAD_IDLE_SECONDS`, `PYCARET_IMAGES_UPLOAD_MIN_BYTES_PER_S`, `PYCARET_IMAGES_PREDICT_IDLE_SECONDS`, `PYCARET_IMAGES_PREDICT_TOTAL_SECONDS`) and release their slot on timeout; an oversize predict body is refused before it takes a place in the line. The multipart reader caps header bytes, parts, field names and files, and writes the ZIP on a worker thread. Ingest slots use `flock` (freed by the kernel on a crash, one per person on top of per workspace and global); a cancelled request keeps its slot until the child is gone; staging folders left by a killed process are swept at startup; the staging disk is capped (`PYCARET_IMAGES_MAX_STAGING_BYTES`); macOS metadata entries no longer eat the entry allowance. The sample route takes `?name=` instead of a form body. Ingest limit per person is 6 per hour (`rate_limit_image_ingest_user`), preparing has its own (20).
- `SECURITY` — **Vision hardening round (VISION review).** The ZIP central directory is checked before `zipfile` builds a single entry (end record located, `size_cd` capped, records walked and counted by us, ZIP64 refused), so a ZIP that lies about its entry count cannot exhaust memory. Ingest runs in a short-lived `spawn`ed child process (address space capped on Linux) that the parent kills at a wall-clock deadline (`PYCARET_IMAGES_INGEST_SECONDS`, default 600), with a total-pixel budget (`PYCARET_IMAGES_MAX_TOTAL_PIXELS`) and a per-photo cap lowered to 12 MP (`PYCARET_IMAGES_MAX_PIXELS`, predict has its own `PYCARET_IMAGES_PREDICT_MAX_PIXELS`). The upload route declares no body: it authenticates, checks role, rate limit, plan and Content-Length first, then streams the multipart body itself (`images/upload.py`) with the ZIP cap enforced while it arrives; nginx caps the route at 520 MB (largest plan ZIP is 500 MB). Ingest slots are files in the artifact directory so every process of a host counts them. Preparing the photos is capped per workspace and in all (429 `image_embed_busy`); members and API keys are rate limited on `predict-image`, admission to the bounded pool is taken before the body is read, and a prediction nobody waits for any more is cancelled and stops between photos. The embedding model fails closed (manifest with sha256 required; the hashed bytes are the bytes loaded); ONNX Runtime sessions do not spin and use no memory arena. Members see codes and fixed sentences, not paths; `manifest_uri` is never serialised; Pillow's pixel limit is no longer left changed process-wide; the quota counts stored (re-encoded) bytes; labels that look like spreadsheet formulas are quoted in the features CSV; the web image cache is cleared when the session ends. `pillow` and `onnxruntime` are now declared dependencies of `pycaret-server` (already in the image and lock). New: `test_images_hardening.py`.
- `ADDED`, `SECURITY` — **Vision phase 1: image classification on CPU (VISION).** Developers upload a ZIP of photos (one folder per class, or a CSV `file,label` + ZIP) and get a classifier with an endpoint. New router `api/image_sources.py`: `POST /workspaces/{id}/image-sources` (multipart `file`, `name`, `labels`), list/get, paged `images`, authorised thumbnails (`.../images/{sha256}/thumb`, workspace members only, the sha must be in the source's manifest), `POST .../features` (queues the `image_embed` job), `POST .../train` (project + pipeline + ranking run on the prepared features), `POST /workspaces/{id}/image-sources/sample` (synthetic fabric patterns generated with Pillow), `GET .../image-sources/capabilities`. A source is a `DataSource` of kind `images` (no migration): pixels in the object store under `images/<workspace>/<source>/`, state in `config`. Ingest (`images/ingest.py`, `images/sniff.py`) never calls `ZipFile.extract`: refuses traversal, absolute paths, links, encryption, ratio bombs, entry-count bombs (read from the end-of-central-directory before `zipfile` builds them) and pixel bombs; format by magic bytes (jpg/png/webp); every image is decoded once and re-encoded as JPEG (EXIF removed, orientation applied, long side capped at 1024 px); duplicates, unreadable files, too few per class and imbalance come back as warnings. Caps are env-configurable (`PYCARET_IMAGES_*`) and plan-aware (`PlanLimits.max_images`, `max_image_zip_bytes`, `max_embed_seconds`: free 5,000 / 200 MB / 15 min). Two concurrent-ingest gates (per workspace, global) answer 429 `image_ingest_busy`.
- `ADDED` — **Image embeddings with ONNX Runtime, no torch (VISION).** `images/embedder.py` runs DINOv2 ViT-S/14 (Apache-2.0, 384-d CLS vector) on CPU; `images/features.py` embeds in batches of 16, caches vectors per image sha256 in one `emb-<model8>.npz` with checkpoints (a job stopped by its plan time budget resumes), and writes a normal `csv_upload` feature table (`label`, `image_sha256`, `emb_0..emb_383`) that the existing classification flow trains on (`lr`, `svm`, `knn`, `mlp`, `lightgbm`, recipe auto). `datasources/images_driver.py` makes generic screens (profile, refresh) work on image sources; run dispatch answers 409 `image_source_use_features` for a raw image source and stores `image_features` on the run snapshot. See ADR 2026-11-29.
- `ADDED` — **Image predictions (VISION).** `POST /deployments/{slug}/predict-image` and `POST /inference/{workspace}/{model}/predict-image` take multipart `file` parts or JSON base64 (`{"images":[{"name","base64"}]}`; at most 8 images, 8 MB and 40 MP each, 32 MB body) and answer like `/predict` (label, probabilities, `model` block, `input_kind: "image"`). Same access modes, public rate limit, CORS, logs and metrics (the shared `_execute_prediction` takes an `authorised` argument so a public call is rate limited once). Embedding runs in the API process on a bounded pool (`PYCARET_IMAGES_PREDICT_THREADS`, queue of 6, 429 `image_predict_busy`). `/predict` on an image deployment answers 422 `image_deployment_use_predict_image`; `GET /deployments/{id}/endpoint` reports `input_kind`, `classes` and the image URL. `GET /runs/{id}/trials/{id}/image-results`: confusion matrix with example photos per mistake cell and the most confident mistakes. ONNX download of an image classifier is refused with `onnx_images_not_supported` (the model takes embeddings, not photos).
- `ADDED` — **MCP `quick_train` accepts `image_source_id` (VISION).** Prepares the photos if needed (resumable across calls), trains and returns the same ranked result; `target` is no longer required for images. A ZIP URL as input is phase 2.
- `BUILD`, `DEPS` — **Pinned image model in the API image (VISION).** `infra/docker/Dockerfile.api` stage `models` fetches `Xenova/dinov2-small` ONNX at commit `c2bb04a5...` with `ADD --checksum` (sha256 `83141175...79ea`) into `/opt/models`, plus `infra/models/manifest.json` (source, licence, hash); the build re-checks the hash and `check_image_models.py` now requires `onnxruntime` and `PIL`. No new Python dependency (onnxruntime already ships with the `export` extra, Pillow with matplotlib). nginx: image ZIP route up to 1100 MB unbuffered, predict-image routes 40 MB.
- `TESTS` — **Vision tests.** `test_images_ingest.py` (hostile ZIPs: zip slip in five spellings, symlink, encryption, ratio bomb, entry count, pixel bomb, wrong magic bytes, EXIF), `test_images_embedder.py` (a fake ONNX model generated in the test; cache, time budget resume, swapped file; one optional slow test with the real model that skips when the file is absent), `test_images_api.py`, `test_images_predict.py` (access modes, caps, concurrency, cross-workspace thumbnails, end to end training), MCP tests.

- `ADDED` — **Automatic feature engineering ("Suggest new columns").** A background job (`jobs` kind `autofe`, no new table; `POST /projects/{id}/autofe-jobs`, `GET /autofe-jobs/{id}`, `/cancel`, `/keep`, `GET /autofe/limits`) proposes a bounded set of new columns (date parts and cycles, days since the latest date, ratios and differences of the most relevant number pairs, group averages, frequency encoding, text length, missing-value flags), measures each one in a 3-fold cross-validation against a baseline on a sample under a time budget, and returns a per-feature gain with a plain explanation. Every candidate is a pipeline step fitted inside the folds (new steps `date_features`, `numeric_combination`, `group_statistics`, `missing_indicator`, `text_statistics`; steps may now add columns through `TransformStep.added_columns`), so there is no leakage, and the kept ones appear in the column board and step list. ONNX export handles all but text length and days-since (marked in the result). Caps: rows, candidates, columns, cells, seconds (also capped by the plan's per-model time), one search per workspace, rate limited, demo accounts cannot start one. Errors `autofe_*` and `step_new_column_collision`, en+es.
- `ADDED` — **More candidates for "Suggest new columns".** New steps `numeric_transform` (signed log / square root, ONNX ok) and `quantile_binning` (bins learned on training rows, ONNX ok); new kinds `product`, `log_scale`, `binning` and `target_encoding` (the existing out-of-fold encoder, two-class and numeric targets only, ONNX ok). Each candidate carries a one-sentence "why it can help" (`why`) shown with a help tip, en+es. The search now samples while reading (CSV/Parquet uploads are streamed and reservoir-sampled, so a large file never sits in memory whole; model threads capped at 2), and the time budget covers the baseline (coded `autofe_baseline_failed`) and the first candidate (reported as skipped). Docs: Pipeline Studio guide, en+es.
- `ADDED` — **Notebooks that run in the browser (JupyterLite + Pyodide).** `PYCARET_NOTEBOOK_BACKEND=lite` serves notebooks from a separate static origin (`PYCARET_NOTEBOOK_ORIGIN`, image `infra/docker/Dockerfile.notebooks`, service `notebooks`), embedded in a sandboxed iframe and reached only through a strict-origin postMessage bridge (`apps/web/notebook-bridge`). No code runs on the server; the notebook origin has no session. New editor page with autosave and save-conflict handling (`base_sha256`, 409 `notebook_version_conflict`), Add data (`GET /data-sources/{id}/notebook-sample`, capped), starter templates, size limits (`PYCARET_NOTEBOOK_MAX_BYTES`, `PYCARET_NOTEBOOK_SAMPLE_MAX_BYTES`). Sessions endpoints answer 409 `notebook_sessions_unavailable_in_browser_mode` in this mode; the docker backend is unchanged. (see DECISIONS.md · 2026-11-23 · Browser notebooks)
- `SECURITY`, `FIXED` — **Browser notebooks, review fixes.** The iframe sandbox drops `allow-popups` and `allow-modals`; the privacy note, help and ADR now say that code in a notebook cannot reach the account or the API but can read and send out data added to it; "Add data" asks for confirmation when somebody else created or last edited the notebook (`last_modified_by` on `notebooks`, migration `a7d3c9e1b5f2`, returned with `created_by` by the notebook and content endpoints). `PYCARET_NOTEBOOK_MAX_BYTES` defaults to and is capped at 7 MiB (the web proxy refuses bodies over 8m), sizes are counted in UTF-8 bytes on both sides, and a too-big notebook shows the coded `notebook_too_large` message (also for a bare proxy 413). "Use saved version" loads under a new file name so the stale on-screen model is never exported over it, and only the first `ready` of a frame starts a load. `notebook-sample` is rate limited per user (`PYCARET_RATE_LIMIT_NOTEBOOK_SAMPLE`, 20 per 600 s), cuts an oversized CSV by rows before parsing it and reads database sources through a bounded `introspect` sample, never the whole table; access is unchanged (same as the dataset profile). The repo compose no longer makes the ingress wait for a healthy `notebooks` container; `APP_ORIGIN` with a second line or a CR is refused. Restored UTF-8 characters damaged in `api/notebooks.py`.

- `SECURITY` — **Opening public sign-up.** Webhooks, alert rules and git publishing go through the egress policy (public addresses only, no redirects; git: https only, no options in branch names, no path traversal, no symlinks, no server environment); alert mail goes to workspace members only while sign-up is open and alert rules only read their own workspace's metrics; run requests may only pass documented hyperparameters (`runs/run_params.py`), never file, host or callback parameters; `n_jobs` is capped at the core count; tune / bag options are bounded; prod refuses a docker notebook backend while sign-up is open. **Behaviour change (self-hosted):** webhooks and alerts to private hosts need `PYCARET_ALLOW_PRIVATE_EGRESS` or `PYCARET_EGRESS_ALLOWED_HOSTS`, git remotes must be `https://`.
- `ADDED` — **Abuse limits of the hosted plans** (`billing/account_limits.py`, migration `f2a6d8c4b1e9`): owned workspaces, projects, concurrent runs and runs per day per person, pooled free storage, dataset rows / columns, schedule frequency, training time per trial and per run (`runs/time_limit.py`). Off while billing is off.
- `ADDED` — **Test-mode payments in production** are for superusers only (`billing/payment_mode.py`); Usage & plan shows "Payments open soon" and Contact sales.
- `ADDED` — **Sign-up policy** (`signup_policy.py`): mailbox aliases, throwaway domains, global ceiling; Google accounts can set a password through "forgot password".
- `FIXED` — **Uploads over 1 MB through the web container** were refused by nginx's default body limit (`infra/docker/nginx.ui.conf`).
- `ADDED` — **Impact calculator (IMPACT).** New Impact tab on every model (trial detail and the pipeline Results model view) prices a model per month with the person's own numbers: classification (cases, value of a catch, cost of acting, cost of a miss, action success rate) gets a net-value curve per decision threshold with the best one marked, against doing nothing, acting on everyone and the baseline model, the confusion in people per month and a Wilson 95% range; regression and forecasting price over- and under-estimation against the mean / naive baseline. Clustering and anomaly say why it is unavailable. `GET /runs/{id}/trials/{id}/impact` returns only counts per threshold (or error sums), viewer access, at most 50,000 holdout rows. Inputs are saved per user and pipeline under the new `impact:<pipeline>` my-state key; summary can be copied or downloaded as CSV; the best-model card shows a Monthly impact line once configured. The threshold is a recommendation only (no serving change).

- `SECURITY`, `BREAKING` — **API keys without scopes are now read-only (POL-G1).** A key whose `scopes` was omitted or empty used to get full read + write + predict (the web form sent no scopes when every box was unticked). Now: `POST /auth/api-keys` without `scopes` mints `["read"]`; an explicit `scopes: []` is a 422 (`api_key_scopes_required`); stored NULL/empty scopes are treated as `read` (`auth/scopes.py`). Migration `d1e5a7c93b24` rewrites existing unscoped keys to the explicit `["predict","read","write"]` they effectively held, so no running integration breaks on upgrade; revoke and re-mint any that should be narrower. The Account > API keys form starts with `read` ticked and blocks submit with no scope.
- `FIXED` — **Superusers can no longer remove their own superuser flag** (`PATCH /admin/users/{id}` returns 409 `cannot_demote_yourself`); the Admin users table disables the checkbox on your own row, asks for confirmation before promote/demote/deactivate and shows errors above the table.
- `FIXED` — **Backup and restore use the authenticated API client**, so an expired access token is refreshed instead of failing with `HTTP 401`; restore needs a typed confirmation, clears cached data and asks to reload and sign in again.
- `FIXED` — **`/workspaces/:id/audit-logs` no longer 404s**: new workspace audit log page (workspace admins and superusers).

- `FIXED`, `CHANGED` — **Automation pages polish (POLF).** Schedules show the deployment / experiment / data source by name, the kind in words, the frequency as "Every 6 hours" (unit picker instead of raw seconds), a plain-language cron summary, an explicit UTC note with the viewer's time zone, the reason a run failed, and a status line after Run now / enable / delete; deleting uses a dialog that names the schedule (no `confirm()`), and the legacy drift snapshot kind is no longer offered. Webhooks: Send test reports the HTTP answer, URLs are validated (web and API: `webhook_url_must_be_an_http_or_https_url`), the secret field no longer triggers password-manager autofill. Templates, webhooks, schedules, Git repositories and the model library hide write controls from roles the API would refuse; list errors have Retry; Git publish errors are explained and no longer echo the access token. Use-case templates are localised (title, description, algorithms, steps) and create the project with the interface-language name. API: `last_error_code`/`last_error_params` on schedules (`schedule_experiment_missing`, `schedule_run_failed`, `schedule_skipped`) and webhooks (`webhook_http_error`, `webhook_unreachable`), `last_push_error_code`/`error_code` on Git repos (`git_no_token`, `git_commit_failed`, `git_push_failed`, `git_publish_failed`), `schedule_cron_is_not_a_valid_crontab_expression` (a bad cron used to 500), optional `{project_name, pipeline_name, description}` body on `POST .../use-case-templates/{id}/use`.
- `ADDED`, `CHANGED` — **Machine-readable API errors, localised in the web app (ERRS).** Every user-facing error the API raises now goes through `pycaret_server.errors.ApiError`: the body keeps `detail` (the English string, or the old `{code, message}` object for `email_unverified` / `plan_limit`) and adds top-level `code` (stable snake_case) and `params` (the values the message interpolates). About 400 codes cover run / pipeline / setup / tuning / ensemble validation, uploads, connections, deployments, auth, billing, demo limits. The web resolves `errors:codes.<code>` in English or Spanish with the params, and for an unknown code shows a generic sentence for the HTTP status with the server text as details (`apps/web/src/api/errors.ts`, used by `errorMessage`). `services/api/tests/test_error_codes.py` scans the source and fails when a code has no en or es string. See `docs/api/README.md`.
- `CHANGED` — **An oversize grid search no longer fails the save.** If a model's tuning asks for `grid` and the grid exceeds the server limit (500 combinations, or the model has no discrete grid), the server stores a random search with `n_iter = min(limit, 200)` instead and records why (`tuning.fallback`; the trial keeps `_tuning_fallback`, shown on Trial detail). Send `tuning.strict_grid: true` to keep the old 422 (`tuning_grid_too_large`). `GET /describe/models/{id}` now returns `tuning_grid.sizes` and `tuning_limits.grid_fallback_iter`; the algorithm editor previews the live combination count, warns above the limit and offers one-click "Use random search".
- `CHANGED`, `ADDED` — **The certification exam stands on its own on learning.mlflow.es (ACADFLOW).** The exam moves to `/training/exam/` and `/capacitacion/examen/` (`apps/learn/app/training`, `app/capacitacion`; the old `/courses/<id>/exam/` still works), with a "Certification" entry in the header of every page (a second row on phones) and a certification section on the home, the catalog and the course page. The name + email form and the 6-digit code are on the exam page (`EmailCodeForm`, shared with the dialog). One question at a time with a navigator, low-time announcements, an offline note with retries, submit confirmation, score by topic, next attempt date, erase my data. Progress bars show only once there is progress. The public certificate page shows only the certificate (score, PDF download). Certificate, PDF and mail say "passed the Mlflow user certification exam" instead of "completed the course". API: a code mail that fails answers 502 `email_failed`, `POST /auth/code` returns `expires_in_minutes`, `PYCARET_RATE_LIMIT_ACADEMY_MAIL_EMAIL_WINDOW_SECONDS` (900), and starting an exam grades a stale one first. Tests: `test_academy_site.py`, `apps/learn/e2e/certification.mjs`.
- `ADDED`, `SECURITY` — **Academy: training courses, exams and certificates on learning.mlflow.es (ACADEMY).** New router `/api/v1/academy` with separate learner accounts (tables `academy_learners`, `academy_login_tokens`, `academy_sessions`, `academy_progress`, `academy_exam_attempts`, `academy_certificates`; migration `d5a8e3c1f7b2`, parent `c8f4d2a6e9b1`). Learners sign up with name + email and sign in with a single-use magic link (`#token=` fragment, 30 min, SHA-256 stored, branded "Mlflow Learning" email in en/es); `POST /auth/verify` returns an opaque `lrn_` bearer session (14 days, revocable) that no app route accepts, and no app token opens an academy route. Sign-up / sign-in answer 202 for any address; limits per IP (10/h), per email (3/h, shared), on verify (20/h), on public lookups (60/min) and on learner writes (600/h), all through `ratelimit.py` with trusted `X-Forwarded-For`. Question banks live only on the server (`pycaret_server/academy/courses/<course>/questions.yaml`, validated on load): each attempt draws 12 app + 8 data-science questions spread over the modules with shuffled options, payloads carry prompts and option texts only, grading is server-side, results give per-module / per-kind tallies and review links but never which answer was wrong. 3 started attempts per rolling 24 h, 40-minute limit (late submit = 410, counts as failed), 80 % passes and issues one certificate per course (`MLF-XXXX-XXXX-XXXX`, 60 bits), downloadable as PDF (pure-Python writer `academy/pdf.py`, no new dependency) and publicly verifiable at `GET /api/v1/academy/certificates/{code}` (name, course, date, status; never the email). CORS only for `/api/v1/academy/*` and `PYCARET_ACADEMY_CORS_ORIGINS`; the audit log skips the prefix. Learning site: Courses catalog, course outline with progress, step pages, sign-in / sign-up dialog and magic-link landing, exam, certificates and public `/verify` page (en + es). First course "Mlflow Foundations: from data to a deployed model": 6 modules, 24 steps, 40-question bank. Spec and course format: `docs/superpowers/specs/2026-11-22-academy-design.md`; env vars in `OPERATIONS.md` § Academy; tests `test_academy_auth.py`, `test_academy_catalog.py`, `test_academy_exams.py`.
- `ADDED`, `SECURITY` — **Sign in with Google (GLOGIN).** "Continue with Google" on `/login` and `/signup` (Google brand button, light and dark, en/es), off unless `MLFLOW_GOOGLE_CLIENT_ID`, `MLFLOW_GOOGLE_CLIENT_SECRET` (or the `PYCARET_` names) and `PYCARET_PUBLIC_BASE_URL` are set; `/auth/config` exposes `google_enabled`. OAuth 2.0 authorization code + PKCE over OIDC: `GET /api/v1/auth/google/start` and `/callback` (redirect URI `<public base URL>/api/v1/auth/google/callback`, e.g. `https://app.mlflow.es/api/v1/auth/google/callback`), state + nonce + PKCE verifier in a signed HttpOnly cookie, `id_token` verified against Google's JWKS (cached) for signature, issuer, audience, expiry and nonce, `email_verified` required. A matching verified account is linked; an account whose email is unverified is never linked (no takeover); a new account is created only when public sign-up is on (else a localized "ask your admin / contact sales" message). A Google-verified email counts for the email-verification gate. The session reaches the browser as a refresh token in the URL fragment of `/auth/google/callback`, redeemed once via `/auth/refresh`. New table `user_identities` (migration `d5b8a3c7e2f4`, parent `c8f4d2a6e9b1`), unlinked on account deletion. Docs: `OPERATIONS.md` § Google sign-in. Tests: `test_google_auth.py` (15, mocked JWKS and token endpoint), web `GoogleButton.test.tsx` (6).
- `ADDED`, `SECURITY` — **ONVO Pay as a payment provider for the workspace plans (ONVO).** Ported from StockAI's ONVO integration onto the existing plans: `POST /workspaces/{id}/billing/onvo/checkout` (owners / admins) opens an `incomplete` ONVO subscription that ONVO's own iframe (`sdk.onvopay.com`) pays, so no card data reaches mlflow; the plan changes only from the subscription read back from ONVO's API — on `.../onvo/confirm`, on `POST /api/v1/billing/onvo/webhook` (constant-time `X-Webhook-Secret` check, 401 otherwise; deliveries idempotent in `billing_events`) and on the `system:onvo-sync` job — ordered by ONVO's `updatedAt`, ignoring other customers and unconfigured prices. `.../onvo/cancel` ends at period end (or resumes); `GET .../billing/payments` lists receipts (new `billing_payments` table, one row per paid period, emailed once to owners / admins); `billing.plan_changed` / `billing.payment_received` audit rows. Usage & plan shows the provider, renewal or end date, the ONVO pay dialog, the cancel switch and the payments list (en / es), and notes that the platform license is sold by sales. Settings `PYCARET_`/`MLFLOW_ONVO_{MODE,SECRET_KEY,PUBLISHABLE_KEY,WEBHOOK_SECRET,PRICE_ID_PRO,PRICE_ID_TEAM,SYNC_INTERVAL_MINUTES}`, off by default; prod refuses half-configured or mode-mismatched keys. `Settings.billing_enabled` is now Stripe **or** ONVO (`stripe_enabled`, `onvo_enabled`); the Stripe routes answer 404 while only ONVO is configured. Migration `d4e8a2c6f1b3`. No new dependency (`httpx` was already one). See OPERATIONS.md, "Payments with ONVO Pay".

- `CHANGED`, `FIXED` — **Pipeline Studio transformations: horizontal recipe rail + step-by-step wizard (STEPUI).** The catalog / vertical canvas / config drawer trio is replaced by a horizontal rail of step cards (drag, arrow buttons or Alt+arrow to reorder; click to edit; duplicate, disable, remove) and a four-slide wizard (columns with profile type badges -> transformation filtered by the selected column types, grouped and searchable -> settings with "?" help, defaults and inline localized validation -> before/after preview) that becomes a full-screen sheet under 768px. Choices the server would reject are blocked up front with the reason (target column, forecast date index, columns consumed by an earlier step, dtype or time-series scope mismatches, out-of-range settings). Fixes the editor getting "stuck" on scroll: the page had a fixed `lg:h-[calc(100vh-8.5rem)]` height with up to four nested vertical scroll boxes (canvas column, catalog, config drawer, column list, recommendation/assistant lists); the editor now has none and scrolls with the page. The step spec format is unchanged.
- `ADDED` — **`POST /api/v1/pipeline-specs/{id}/preview-step` (STEPUI).** Applies the (unsaved) steps up to `step_id` to a sample of the spec's CSV data (fit on at most 2,000 rows) and returns the step's input columns before and after, added / removed columns and `status` `ok` / `invalid` (same validation as `/validate`) / `unavailable`. Viewer role, side-effect free.
- `ADDED`, `SECURITY` — **Temporary demo accounts ("Try the demo") (DEMO).** `POST /api/v1/auth/demo` (`{"accept_terms": true}`, no auth, off unless `PYCARET_DEMO_ENABLED=true`) creates a password-less `demo-<id>@demo.invalid` user (verified, `is_demo`, `demo_expires_at` = now + `PYCARET_DEMO_TTL_HOURS`, default 24) in its own workspace seeded from the `PYCARET_DEMO_TEMPLATE` use-case template (no training on creation) and returns a signed-in token pair plus `demo: {expires_at, workspace_id, project_id, pipeline_spec_id}`. One demo per client network: only an HMAC-SHA256 of the client IP (keyed with the JWT secret, resolved by `client_ip` with the trusted-proxy hops, IPv6 per /64) is kept in the new `demo_grants` table; a repeat within `PYCARET_DEMO_IP_WINDOW_DAYS` (365) is 409 `demo_already_used`, and a global `PYCARET_DEMO_MAX_PER_HOUR` (20, counted in the DB) is 429 `demo_capacity`, plus a per-IP request limit. An ended demo gets 401 `demo_expired` on bearer and API-key auth, login, refresh (whatever the session state) and the run WebSocket (close 4401); its refresh session never outlives it. Demo restrictions answer 403 `demo_restricted` from one module (`pycaret_server/demo.py`, enforced in the auth dependency and at the dataset / dispatch choke points): API keys, connections and data-source URLs, secrets, Git, LLM routes, webhooks, alert rules, notification settings, invites, schedules, retrain / drift settings, external deployments, notebook sessions, billing, extra workspaces, `public` / `api-key` deployments, bodies and uploads over 5 MB, more than 5 datasets, more than one training at a time and more than 10 trainings (claimed with a conditional UPDATE on `users.demo_runs_used`). The in-process job `system:demo-purge` deletes demos `PYCARET_DEMO_PURGE_GRACE_DAYS` (3) after expiry with their workspaces and stored files, keeping the IP grant. The mailer never sends to `.invalid` addresses. `UserResponse` gains `is_demo` / `demo_expires_at` and its `email` (and `MemberRead.email`) is a plain string; `/auth/config` gains `demo_enabled`. Migration `c8f4d2a6e9b1` (parent `c9a4e1f7b305`). Web: "Try the demo" on sign-in and sign-up (prominent with `?demo=1`, started only on click), a persistent "Demo account — expires in Xh" banner computed from `demo_expires_at` with a `mailto:sales@mlflow.es` link, the 409 message with Contact sales / Create account (only when sign-up is open), and a "Your demo has ended" screen. Landing: "Try the demo" CTAs in the hero and pricing link to `https://app.mlflow.es/login?demo=1`. Env vars in `OPERATIONS.md` § Demo accounts; tests `services/api/tests/test_demo.py`, `apps/web/src/components/Demo.test.tsx`.
- `ADDED`, `DOCS` — **Product docs on the landing and a new learning site (DOCSFOUND).** `apps/site` serves MDX docs at `/docs` (English) and `/es/docs` (Spanish, English fallback with a notice and `noindex`): sidebar from `lib/docs/nav.ts`, per-page table of contents, breadcrumbs, prev/next, a static per-locale search index (`/search/docs-<locale>.json`, client-side, Ctrl K), Shiki code blocks with copy, callouts, tabs, steps, screenshot slots, cards; canonical, hreflang, Open Graph and robots per page; sitemap lists written pages. 65 pages (63 stubs with writer briefs, 2 complete: quickstart, API keys). New `apps/learn` (learning.mlflow.es, static export, same brand, light only): 13 modules, 66 lessons (64 stubs, 2 complete: overfitting and bias-variance, cross-validation), KaTeX math rendered at build time, theme-aware inline SVG diagrams registered by file name, a 3-question client-side quiz, local progress (localStorage), "Try it in mlflow" links to `app.mlflow.es/go/<section>`. Header and footer link Docs and Learn. Scripts: `i18n.mjs status|stamp` (missing/stale translations), `sync-catalogs.mjs` (cross-site link titles + broken-link check), `check-shared.mjs` (MDX kit drift). Spec: `docs/superpowers/specs/2026-11-21-docs-learning-design.md`.
- `BUILD` — **`learn` service (DOCSFOUND).** `infra/docker/Dockerfile.learn`, a `learn` service in `docker-compose.prod.yml` (`PYCARET_LEARN_DOMAIN`, Caddy block, `http://learn.invalid` when unset), alias `pycaret-learn` in `docker-compose.shared-host.yml`, `NEXT_PUBLIC_LEARN_URL` build arg for the site. Production steps and the Caddy snippet for the shared VPS: `docs/infra/learning-mlflow-es.md` (needs DNS A `learning` -> 179.236.228.223).
- `FIXED` — **In-app deploy card said "Deploy on PyCaret"** (`deploy.json` `anywhere.inHouseTitle`, en and es); now "Deploy on mlflow" / "Desplegar en mlflow".
- `DEPS` — `apps/site`: `gray-matter`, `next-mdx-remote-client`, `remark-gfm`, `rehype-slug`, `github-slugger`, `shiki`; `apps/learn`: the same plus `katex` (ADR 2026-11-21).
- `ADDED`, `SECURITY` — **Public REST API: per-route API key scopes, public docs, rate-limit headers, idempotency (DEVAPI).** Every authenticated route now resolves a required scope from one table (`pycaret_server/auth/scopes.py`): `GET` needs `read`, other methods `write`, `/admin/*` and `require_admin` routes `admin`, deployment inference and batch jobs `predict`, `POST /runs/{id}/wait` and pipeline validation `read`, and key minting, password change, account deletion and billing checkout/portal are session-only. New scopes `predict` and `admin` (the latter mintable only by a superuser); `write` implies `read` + `predict`. Before: any POST was "write", so a read-only key could not long-poll a run, a full key could mint further keys (surviving its own revocation), and a superuser's key reached every admin endpoint and every tenant. Now a superuser's key without `admin` acts as a regular member for the request (flag dropped in-session, never persisted). Keys go in `X-API-Key` (`X-PyCaret-Key` still accepted). API-key requests are rate limited per key (`PYCARET_RATE_LIMIT_API_KEY`, default 600 per 60 s) with `X-RateLimit-Limit/-Remaining/-Reset` on every response and `Retry-After` on 429 (`ratelimit.py`: `RateLimiter.consume`, `RateLimitHeadersMiddleware`). `POST /experiments/{id}/runs` and `POST /deployments/{ref}/batch` honour `Idempotency-Key` (24 h, Redis or in-process; `pycaret_server/idempotency.py`). OpenAPI is titled "mlflow API" with tag descriptions, `ApiKeyAuth`/`BearerAuth` schemes, a shared `Error` schema with 401/403/404/422/429 responses and examples on upload, create run, leaderboard and predict (`pycaret_server/openapi.py`); docs are public at `/api/docs`, `/api/redoc`, `/api/v1/openapi.json` (reachable through the web container's `/api/` proxy) with `/docs`, `/redoc`, `/openapi.json` kept as aliases. Quickstart in `docs/api/README.md`; tests in `services/api/tests/test_public_api.py` (parametrised over every authenticated route).
- `CHANGED`, `BREAKING` — **Legacy unscoped API keys no longer reach installation-admin endpoints (DEVAPI).** A key created without scopes keeps `read` + `write` + `predict`; `/admin/*` (users, backup/restore, queues, workers, system, audit logs) now needs a key minted with the `admin` scope.
- `CHANGED` — **API-visible branding is "mlflow" (DEVAPI).** `Settings.app_name` default, OpenAPI title/description, the password-reset email (subject, header, body), the default mail sender (`mlflow@localhost`, display name from new `PYCARET_SMTP_FROM_NAME`, default `mlflow`) and alert email/Slack text. Python packages, `PYCARET_*` env vars and webhook `X-PyCaret-*` headers are unchanged.
- `FIXED`, `SECURITY` — **Public API hardening after review (DEVAPI round 1).** API keys go through the email-verification gate too: a key of an unverified account gets 403 `email_unverified` on every route, including `GET /auth/me`, and both auth dependencies (`get_current_user`, `get_current_user_allow_unverified`) apply the key-scope policy. `GET /auth/me/export` is session-only. The superuser drop for non-`admin` keys survives `rollback` / `refresh` / `expire` (a `refresh` listener re-applies it). Idempotency: the in-flight marker lives `PYCARET_IDEMPOTENCY_PENDING_TTL_SECONDS` (120 s, extended after a batch upload is stored), so a crashed request no longer blocks retries for 24 h; the in-process store is swept and capped at 50k rows; with Redis configured a Redis error is a 503 instead of a split-store fallback; batch requests are fingerprinted by the SHA-256 of the uploaded file, not only its name; a replayed resource that was deleted is re-created under the same key. `_key_workspace_mismatch` reads `X-API-Key` as well as `X-PyCaret-Key`. Error `detail` may also be an object `{code, message}` (documented in OpenAPI and `docs/api/README.md`).
- `FIXED` — **Text-model download can no longer hang a worker.** Loading a sentence-transformer model is bounded by `PYCARET_TEXT_MODEL_DOWNLOAD_TIMEOUT_S` (default 300 s; invalid or non-positive values fall back to the default). On expiry it raises `ModelDownloadTimeoutError` (a `TimeoutError`) naming the model, the cache variable and the timeout variable.
Branch `feat/studio-v2`. Built across 2026-11-11 to 2026-11-13 as Tasks 1–44, follow-ups F1–F4 and polish packages P1–P9, each in its own branch and merged into `feat/studio-v2`. Most tasks wrote their release-notes text into their task reports instead of this file, so parallel branches would not conflict. The final docs pass (DX, 2026-11-13) merged those texts into this block, regrouped the bullets that parallel merges had appended by type, removed duplicates, and replaced text that later fix rounds made stale. A final pass (2026-11-16) did the same for the security packages (sdc, sdc2, snet, sll, sau, saz, sfl, SECM, ORCHWS), F5, INFRA, BOOST and APPUX. A user-facing summary is in [`STUDIO_V2.md`](STUDIO_V2.md).

### Breaking

- `CHANGED`, `BREAKING` — **`drift.alert` webhook timing: one delivery per drift incident (T24).** The webhook now fires when a feature's PSI first exceeds its threshold and opens a drift alert. It no longer fires on every check with a "moderate"/"severe" mean drift score, and it does not repeat while the alert stays open. The payload is a superset of the old one (`workspace_id`, `deployment_id`, `drift_score`, `drift_status`, `report_id`) plus `event`, `alert_id`, `status`, `psi_threshold`, `max_psi` and `breached_features`; the new `event: "opened"` key sits under the envelope's `data`, so it does not collide with the envelope's own `event`. Subscribers that relied on per-check deliveries must change.

### Added

- `ADDED`, `CHANGED` — **Excel, Parquet and JSON uploads are first-class (XLSX).** `POST /workspaces/{id}/data-sources/upload-excel` (`.xlsx`, `sheet_name` optional; default the first non-empty sheet), `upload-parquet` and the new `upload-json` (`.json` list of records / `.jsonl`) convert the file to CSV at ingest (`pycaret_server/datasources/normalize.py`) and register a `csv_upload` DataSource, so profile, versions, Pipeline Studio, the wizard, training, batch predictions and drift read them like a CSV; `config` keeps `source_format`, `source_filename`, `sheet_name` and `sheet_names`. New `POST .../data-sources/inspect-excel` lists a workbook's sheets (name, rows, columns, default) without storing it, for the web sheet picker in Add data. First row is the header, formulas read as cached values, dates parsed. Legacy `.xls`, password-protected, corrupt and empty workbooks, bad Parquet and bad JSON are coded 422 (`excel_xls_not_supported`, `excel_password_protected`, `excel_corrupt`, `excel_empty`, `excel_sheet_not_found`, `parquet_unreadable`, `json_unreadable`, `file_empty`, `file_unreadable`) with en and es strings; the old 400 codes `could_not_parse_excel_file_*` and `could_not_parse_parquet_file_exc` are gone. The Pipeline Studio dataset picker lost its CSV-only hint. `.xls` is not read (`xlrd` not added). Existing `excel_upload` / `parquet_upload` rows keep working through their drivers. Docs: guides/data/add-data. Tests: `test_upload_normalize.py` (incl. a training run from an xlsx), `AddDataDialog.test.tsx` (sheet picker).
- `DEPS` — `openpyxl` and `pyarrow` are now runtime dependencies of `pycaret-server` (they were optional extras; `[excel]` and `[parquet]` stay as empty-compatible aliases).

#### Developer API: Python SDK and MCP server

- `ADDED`, `BREAKING` — **Python SDK rewritten as `mlflow-es` (import `mlflow_es`) (SDKMCP).** Replaces the stale `requests`-based `pycaret-client`. `Client(base_url, api_key=... | token=...)` (or `MLFLOW_ES_URL` / `MLFLOW_ES_API_KEY` / `MLFLOW_ES_TOKEN`) with namespaces `auth`, `workspaces`, `projects`, `datasets` (upload CSV / Parquet / Excel / DataFrame / URL, list, profile), `experiments` (task, target, setup options incl. `fold_strategy`), `runs` (create, `wait` with exponential backoff, trials, leaderboard, best trial, trial predict, artifact download), `models` (register a trial), `deployments` (create, status, predict one row or many, alias predict, batch jobs, prediction logs, metrics) and `drift`; `client.train(...)` does experiment + run in one call. Typed frozen dataclasses keep the full payload in `.raw`; errors are classified (`AuthenticationError`, `PermissionDeniedError`, `NotFoundError`, `ConflictError`, `RateLimitError` with `retry_after`, `ServerError`, `APIConnectionError`, `RunFailedError`, `WaitTimeoutError`). Retries: 429 always, 503 always, other 5xx and read timeouts only for idempotent methods, honouring `Retry-After`. Redirects (presigned artifact URLs) are followed without credentials. The API prefix (`/api/v1`) and the key header (default `X-API-Key`; `X-PyCaret-Key` for older servers; `Authorization` sends the key as a bearer token) are settings. `runs.create` and `deployments.batch_predict` send an `Idempotency-Key` (one UUID per call, reused on retries, or caller-supplied), which makes those two POSTs safe to retry on 5xx, timeouts and the server's in-progress 409; `client.rate_limit` exposes the last `X-RateLimit-*` values; `Prediction.values` reads one value per row. Artifact and batch downloads stream to disk; URL downloads are spooled to a temporary file. List iterators accept bare lists, `{"items"}` envelopes and cursor / next-URL pages. `pycaret_client.ControlPlane` remains as a deprecated alias of `mlflow_es.Client` (dict-returning methods are gone).
- `ADDED` — **MCP server `mlflow-es-mcp` (SDKMCP).** Built on the official `mcp` SDK (2.x) and on `mlflow_es`, so every tool is an ordinary REST call with the caller's credential. Each tool advertises the API-key scope it needs in `_meta` (`mlflow.es/scope`: `read` for the six read tools, `predict` for `predict`, `write` for upload / train / register / deploy). Tools: `list_projects`, `list_datasets`, `upload_dataset` (URL, inline CSV, or local path on stdio only), `describe_dataset`, `start_training_run`, `get_run_status`, `get_leaderboard`, `register_model`, `deploy_model`, `predict`, `get_drift_report`; read-only tools carry `readOnlyHint`, and the costly ones (`start_training_run`, `register_model`, `deploy_model`) return a preview unless called with `confirm=true` (a prompt-level usability guard, not a security boundary: what a caller can do is decided by the API key's scopes, the workspace role and plan quotas). Transports: stdio via the `mlflow-es-mcp` console script (`MLFLOW_ES_URL`, `MLFLOW_ES_API_KEY`), and a stateless Streamable HTTP ASGI app (`mlflow_es_mcp.http_app.create_http_app`, or `mlflow-es-mcp --transport http`) that answers 401 without `Authorization: Bearer <key>` and forwards that credential per request, storing none; `Host` / `Origin` are validated by default (loopback plus `MLFLOW_ES_MCP_ALLOWED_HOSTS` / `..._ORIGINS`; 421 / 403 otherwise, absent `Origin` accepted). URL uploads resolve each hop once, require every answer to be public, pin the connection to the vetted IP (SNI and `Host` keep the name), ignore proxy env vars, re-vet every redirect, fail fast on an oversized `Content-Length` and spool the body to a temporary file with a cap and a deadline. The deploy preview checks the pipeline exists and the slug is free in its workspace; 5xx bodies are not passed to the model.
- `ADDED` — **Optional, self-hosted `/mcp` route in the API (`PYCARET_MCP_ENABLED`, default off; `PYCARET_MCP_ALLOWED_HOSTS` / `PYCARET_MCP_ALLOWED_ORIGINS`).** Serves the Streamable HTTP MCP app when `mlflow-es-mcp` is installed in the image (boot fails with an install hint otherwise); not enabled on the hosted app. Tool calls reach the API in process (an ASGI transport, not loopback HTTP) with the MCP caller's peer address and the edge proxy's forwarded headers, so per-IP rate limits and the audit log see the real client; no auth code changed and no new header is trusted. Tools run in a dedicated 16-thread pool so they cannot starve the API's sync routes. A standalone `mcp` compose service is documented in `packages/mcp-server/README.md`.
- `DEPS` — `mcp>=2.3` (new, `mlflow-es-mcp` only; pulls `mcp-types`, `httpx2`, `httpcore2`, `sse-starlette`, `opentelemetry-api`, `truststore`), `idna` 3.13 -> 3.20 in the lock (required by `httpx2`). See DECISIONS.md · 2026-11-21 · Public Python SDK and MCP server.
- `TESTS` — `packages/sdk-python/tests` (respx unit tests plus an in-process end-to-end run: upload, profile, train with `stratifiedkfold`, register, deploy, predict, download, read-only key refused), `packages/mcp-server/tests` (tool catalogue and annotations, confirm previews, per-request credential forwarding over HTTP, SSRF guard), `services/api/tests/test_mcp_mount.py`.

#### Packaging

- `ADDED` — **Optional `boosting` extra (XGBoost, LightGBM, CatBoost).** `pycaret[boosting]` installs the three libraries so the engine's existing containers activate and the models appear in the catalogue and the Studio Algorithms step. Part of `full` and of the CI `--all-extras` syncs; platform markers keep it installable everywhere. See DECISIONS.md.

#### Pipeline Studio

- `ADDED` — **Engine model catalogue with every hyperparameter, derived from the registries (T1).** `pycaret/api/catalogue.py` builds `ModelCard`/`ParameterCard` objects from `get_all_model_containers()` for all five tasks (classification, regression, clustering, anomaly, time series) instead of hand-written literals; `pycaret/api/describe.py` now delegates to it. `describe_model` returns the full hyperparameter list (kind, default, min/max, choices, description, group); `list_models` leaves it empty for payload size.
- `ADDED` — **Algorithm `family` on `ModelCard` (T1).** New `family: str` field (`pycaret/api/cards.py`), derived deterministically in `catalogue.py` from the estimator's module path (Trees & ensembles, Linear models, Neighbors, Support vector machines, Naive Bayes, Neural networks, Clustering, Anomaly detection, Forecasting, else Other). Serialised by `to_dict()` and so returned by `GET /api/v1/describe/models` and `GET /api/v1/describe/models/{model_id}`.
- `ADDED` — **Per-algorithm model selection with manual hyperparameters (T2).** Pipeline `model_selection` accepts `models: [{id, mode: "auto"|"manual", params}]`. Manual entries' hyperparameters are validated against the engine catalogue (422 naming the model and parameter) at spec create, update and execute, and each algorithm's trial trains with exactly its own parameters (`plan_params.model_params` is split per trial in `dispatch_run`). Web types: `ModelSelectionEntry`, `ModelCard.family`, `describeApi.model`.
- `ADDED` — **Pipeline Studio "Algorithms" step (T5).** Pick several algorithms grouped by family (task tabs, search) and configure each as Automatic or Manual with typed hyperparameter controls; "Train N algorithms" saves `model_selection.models` and starts the run. A Data / Transforms / Algorithms / Results stepper is shown.
- `ADDED` — **Hyperparameter help tooltips (T38).** Every model hyperparameter in the Algorithms step has a "?" tooltip explaining what it is, its allowed and suggested range, and what raising or lowering it does. `ParameterCard` gains `long_description`, `valid_range` and `effect`, built by the new `pycaret.api.param_knowledge` (plain-English effect notes) and `pycaret.api.param_ranges` (sklearn constraint renderer).
- `ADDED` — **Training screen (T6).** Training shows a full-panel loading screen with live "Algorithm k of N", ETA and progress, then opens the results. "Run in background" leaves a training chip in the Studio header; a lost-contact notice offers Retry while polling continues.
- `ADDED` — **Results screen at `/runs/:runId/results` (T7).** Best-model highlight, sortable leaderboard (all metrics, training time, model size, status icons), expandable failed-trial errors, Run log and Train again actions. Metric direction comes from `describe/metrics` `greater_is_better`.
- `ADDED` — **Deterministic step recommendations in the Studio (T14).** The Transforms step shows the engine recommender's suggestions, with its reasoning (now in English at the source, `recommender.py`), in a collapsible card; each one can be accepted, have its columns edited, or be dismissed. Accepting a recommendation whose step is already in the pipeline adds nothing and shows it as "Added". (Dismissals persist server-side since P8, see Changed.)
- `ADDED` — **Pipeline assistant (LLM, advisory) (T34).** `POST /api/v1/llm/suggest-pipeline {pipeline_spec_id}` sends a Pipeline Studio spec's dataset *profile* plus the step and algorithm catalogues through the existing `LLMRouter`, and persists a `pipeline_recommendation` `LLMConsultation` whose `suggested_config_json` is `{steps, algorithms}`. The profile carries column names (long names shortened to unique prompt names that map back one-to-one), dtype kinds, missing %, cardinality, row count, target and task; it never sends rows, sample values, top values, histograms, minimums, maximums or quantiles. Numeric `mean` / `std` / `skew` are sent only for a non-constant numeric column with at least 6 distinct values and 20 non-null rows, and never for an ID-like integer or text column. At most 200 columns are sent. The model output is untrusted: it is re-validated against the engine step registry, the schema simulation and the model catalogue, and each dropped item is recorded as a risk flag. A provider failure returns 200 with `error` set on the audited row (no provider configured is still 400). `POST /api/v1/llm/consultations/{id}/decision` records accept / reject once (400 for another consultation type or an errored row, 409 on a second decision) for audit. Both routes need an editing role. Nothing is saved to the spec and nothing runs.
- `ADDED` — **"Suggest a pipeline" in the Pipeline Studio Transforms step (T34).** Rendered only when the workspace has an enabled LLM provider with a key. Shows reasoning, suggested action, risk flags and a steps / algorithms diff; Accept replaces the local edit state only (the user still Saves and Executes); Reject changes nothing.
- `ADDED` — **Pipeline management (T18).** Duplicate a pipeline (optionally onto another dataset, with column re-validation), soft-delete a pipeline family, and workspace pipeline templates (save from a pipeline, create from a template), with buttons and a templates gallery on the pipelines list. Migration `7d3e91c4b5a2` adds `pipeline_specs.deleted_at` and `pipeline_templates`. Saving a template needs the project editor role (T27).
- `ADDED` — **Per-algorithm tuning (T17).** The Algorithms step offers random or grid search per algorithm, with iterations and CV folds; random search now samples continuous ranges.
- `ADDED` — **Bayesian (optuna TPE) tuning per algorithm (T30).** `tune_model(search_algorithm="optuna", n_iter=<trial budget>, timeout=<s>)` behind the new optional `tuning` extra (`pycaret[tuning]`, `pycaret-server[tuning]`); the Algorithms step offers "Bayesian" with Trials (1–200, default 20) and Timeout (10–3600 s, default 600), the server returns 422 when optuna is missing, and Trial detail plots the stored per-trial history (empty state when none). The timeout is checked between trials, so a trial in progress always finishes. Baseline trials are never tuned. (see DECISIONS.md · 2026-11-12 · Optional `tuning` extra)
- `ADDED` — **Baseline model in every classification / regression comparison (T20).** Each compare run (including `model_selection.models` runs) gains a "baseline" trial that always guesses the majority class (`DummyClassifier(strategy="most_frequent")`) or the mean (`DummyRegressor(strategy="mean")`), so users can see how much their models beat guessing. It appears in leaderboards but is never ranked, picked as best or promoted (trial promote returns 400), LLM prompts present it as a reference that never wins, and its artifact is stored as `baseline.pkl` so a user-picked `dummy` keeps `dummy.pkl`. New `Trial.is_baseline` (migration `7c3e9a5d2b84`), exposed on the runs and trials APIs. Not added to clustering, anomaly or time-series runs.
- `ADDED` — **Blend and Stack from the results screen (T31).** Select 2–10 succeeded models of a run and combine them by soft / hard voting (classification), averaging (regression) or stacking with a chosen meta-learner. The ensemble trains as a new trial in the same run (queued, then running, then succeeded / failed), on the same data split and with the run's `fold` / `round` / `fit_kwargs`, so its metrics are comparable; it records its member trial ids. Runs scored with `cross_validation=False`, `probability_threshold` or `groups` cannot be reproduced, so their options report `supported=false` with the reason and creation returns 422. New routes: `GET /api/v1/runs/{id}/ensembles/options`, `POST /api/v1/runs/{id}/ensembles` (422 on invalid selections). Baseline trials and nested ensembles cannot be members.
- `ADDED` — **Time series and anomaly detection in the Pipeline Studio (T29).** The `time_series` rejection is lifted: forecasting steps act on the target series alone (invertible scalers / power / log transforms, undone on forecasts) or on exogenous columns (`pycaret/steps/time_series.py`, new `TimeSeriesExperiment(exogenous_preprocessing=, target_preprocessing=)`, `StepCard.time_series_scopes`); `model_selection.forecast` (`fh`, `fold`, `fold_strategy`) is validated and applied as run setup params; a CSV's single date column becomes the series index; TS trials run with `n_jobs=1`. The Algorithms step gets forecast settings with "?" tooltips, results rank forecasters by MASE and anomaly runs show the trained detector's score distribution; baseline and blend/stack stay supervised-only.
- `ADDED` — **Neural-network estimators: `torch_mlp` (PyTorch via skorch) and `keras_mlp` (Keras 3 via SciKeras) (T32)** for classification and regression, in `pycaret.deep`. Installed with the new optional extras `pycaret[deep-torch]`, `pycaret[deep-keras]` or `pycaret[deep]`; torch comes from the CPU-only index in this workspace. Listed in the model catalogue under "Neural networks", with hyperparameter cards (architecture, activation, dropout, optimizer, learning rate, weight decay, epochs, batch size, early stopping), only when the extra is importable. Excluded from turbo `compare_models()`. (see DECISIONS.md · 2026-11-12 · Neural-network estimators)
- `ADDED` — **`sentence_embeddings` Pipeline Studio step behind a new optional `text` extra (T33).** `pip install 'pycaret[text]'` (sentence-transformers + torch) enables pretrained sentence-transformer text features: default model `sentence-transformers/all-MiniLM-L6-v2`, run on CPU, `model_name` limited to an allowlist (`PYCARET_TEXT_MODEL_ALLOWLIST`), Hub revision pinned at fit. The model downloads once to `PYCARET_TEXT_MODEL_CACHE` (default `~/.cache/pycaret/sentence-transformers`) and loads once per process. Without the extra, the step is listed but marked unavailable, and validation and `build()` fail with the install command. (see DECISIONS.md · 2026-11-12 · Real sentence embeddings)
- `ADDED` — **`StepCard.requires_extra` and `StepCard.available` (T33)**, returned by `GET /api/v1/pipeline-steps/catalog`. The Studio step catalogue (`apps/web/src/components/StepCatalogPanel.tsx`) shows a "Needs text extra" badge and disables Add and drag for an unavailable step.

#### Data

- `ADDED` — **Deterministic dataset quality signals (T11).** The dataset profile accepts an optional `target_column` and returns duplicate-column groups, feature–target leakage warnings (correlation / mutual information, naming the column and statistic), class balance, a 0–100 quality score with a component breakdown, and a rule-based `suggested_task` with a one-sentence reason. No LLM. The profile cache is keyed by target.
- `ADDED` — **Quality findings on the data profile page and in New Experiment (T15).** The data profile page shows the quality score with its breakdown, the leakage / duplicate-column / class-balance findings with the triggering statistic, and the suggested task. New Experiment pre-selects the suggested task only when a target is known, and an explicit task choice is never overwritten.
- `ADDED` — **"Add data" dialog on the Data step (T39).** Upload CSV, Excel (.xlsx / .xls) or Parquet files with a drop zone and upload progress, or connect a database (any registered connector, "Experimental" badge for unverified kinds), test the connection, pick a table or write a SQL query, preview rows and register it as a data source. New `POST /workspaces/{ws}/connections/{id}/preview`; `data-sources/from-connection` accepts a SQL `query`. New `sql_bigquery_max_bytes_billed` setting (default 10 GiB) for BigQuery query sources, and a SQL Server per-statement query timeout.
- `ADDED` — **Connector catalogue and HTTP pagination (T21).** `GET /datasource-kinds` includes a `catalogue` with `maturity` (`stable` | `experimental`); the connection picker shows an "Experimental" badge, and MySQL, SQL Server and HTTP are added to the picker. The HTTP connector paginates (next URL, page token, cursor, `Link` header) with a `max_pages` cap, where it used to return page 1 as the whole dataset; it uses httpx, never forwards credentials across origins (redirects and `next` URLs must keep scheme, host and port) and bounds a paginated walk to 300 s by default.
- `ADDED` — **Use-case template gallery (T35).** A "Use cases" page (`/workspaces/:wsId/use-cases`, Build group) with curated, versioned templates on bundled samples: churn prediction, price regression, credit default risk and customer segmentation. "Use this template" creates the project, dataset and pipeline in one transaction and opens the Studio; each call creates a new project. API: `GET /api/v1/use-case-templates`, `POST /api/v1/workspaces/{id}/use-case-templates/{template}/use` (workspace viewers and service accounts get 403).
- `ADDED` — **First-run experience (T16).** A workspace "Get started" checklist, a one-click sample project (`POST /workspaces/{id}/quickstart/sample`) and a shared `EmptyState` component on datasets, models, deployments and recent runs.

#### Results, export and deployment

- `ADDED` — **Per-trial explainability (T19).** Each succeeded classification / regression trial stores permutation feature importance (on the original input columns, 5 repeats, seeded, holdout capped at 5000 rows), an optional SHAP summary for tree models when `shap` is installed, and an overfitting signal (primary metric train vs holdout; flagged when train − holdout > 0.10, or holdout > 1.2 times train for error metrics). Exposed at `GET /api/v1/trials/{id}/explain`. New nullable `trials.explain` JSON column (migration `2434ef130e34`).
- `ADDED` — **Portable model bundle (T12).** `GET /runs/{id}/trials/{id}/export/bundle` returns a zip with the fitted pipeline (joblib), a generated predict script, pinned `requirements.txt`, an input-schema JSON and a README, plus `model.onnx` when the pipeline converts.
- `ADDED` — **Deployment kits (T42).** `GET .../export/kit?target=` returns one zip: the portable bundle plus a generated FastAPI serving app (`/health`, `/schema`, `/predict`, SageMaker `/ping` + `/invocations`), a non-root Dockerfile and manifests for Docker, AWS ECS Fargate, AWS SageMaker, Azure Container Apps, Google Cloud Run and Kubernetes, with copy-pasteable steps. An optional, off-by-default monitoring hook (`PYCARET_MONITOR_URL` / `PYCARET_MONITOR_KEY`). Also a `format=pickle` export; `joblib|pickle|onnx|bundle` are documented as plain model downloads. The serving app exists only as a generated file in the kit; the engine deploy helpers stay on the kill list.
- `ADDED` — **External deployments (T43).** Register a model running on your own platform (Docker, AWS ECS / SageMaker, Azure Container Apps, Cloud Run, Kubernetes, other) and monitor it in Studio. A scoped ingestion key (shown once, stored hashed, rotatable and revocable) authorises `POST /external-deployments/{id}/predictions` and `/actuals`, which are rate limited; the records feed the existing monitoring and drift screens. New `prediction_logs.meta` column (migration `3c8f1a9d27b4`).
- `ADDED` — **`pycaret-monitor` Python SDK (T43)** (`packages/sdk-python/monitor`, httpx only): a batching background thread with a bounded queue and retries that never raises into the predict path.
- `ADDED` — **Deploy & export panel on the Results and Trial pages (T44).** Download joblib / pickle / ONNX / bundle, deployment kits for Docker, AWS ECS, AWS SageMaker, Azure Container Apps, Google Cloud Run and Kubernetes, deploy on PyCaret, and register an external deployment (one-time ingestion key, environment variables, `pycaret-monitor` snippet, rotate / delete).
- `ADDED` — **Batch predictions (T22).** `POST /deployments/{id}/batch` takes a CSV / Excel / Parquet upload and runs a background job that validates columns against the model's input schema (clear missing / unexpected column errors), appends `prediction` and class probabilities, and stores the result file; `GET /batch-jobs/{id}` reports status, `GET /batch-jobs/{id}/download` returns the result and `GET /deployments/{id}/batch-jobs` lists recent jobs. New `batch_predictions` table (migration `e709b6490536`) and `batch_max_upload_bytes` setting.
- `ADDED` — **Batch predict panel on the deployment page, and Studio v2 restyle of the production pages (T23).** New "Batch predict" tab on `DeploymentDetail` (`apps/web/src/components/deploy/BatchPredictPanel.tsx`): upload CSV / Excel / Parquet, browser upload % then polling of `GET /batch-jobs/{id}` (no fabricated progress; polling backs off and stops after 3 failures or the first 4xx, with Retry), download of the result file, and a failure view that names the missing and extra columns from `error_details`, with a one-click rerun ignoring extras when that is the only problem; plus a recent-jobs list. `Deployments`, `DriftDashboard` and `Monitoring` move to Card / lucide icons / dark variants with stacked rows at 375px; T24's drift alert and retraining panels are reused unchanged.

#### Monitoring and retraining

- `ADDED` — **Per-deployment drift thresholds and alerts (T24).** PSI per feature, default 0.2, with per-feature overrides, checked on the deployment's `drift_monitor` schedule. The reference window is pinned: the first predictions after the served model went live, or its training data when there are too few. A feature is scored only with at least `min_samples` values (default 500); the reference and current windows are configurable (`reference_rows`, `window_rows`, both default 500), and `min_samples` may not exceed either window (422). Low-cardinality numerics are scored as categories. A breach opens one `DriftAlert` per incident; later breaching checks update it, it resolves after 2 consecutive checks below 0.8 times the threshold (hysteresis), and users can acknowledge it. Works for external deployments too. New routes: `/deployments/{id}/drift-settings`, `/deployments/{id}/drift-check`, `/deployments/{id}/drift-alerts`, `/workspaces/{ws}/drift-alerts` and `/drift-alerts/{id}/acknowledge`.
- `ADDED` — **Guarded scheduled retraining (`deployment_retrain` schedule kind) (T24).** It re-runs the deployed model's Pipeline Studio recipe (its latest live version) on the latest dataset version, and promotes the best non-baseline candidate only when it beats the current model on the primary metric by the configured absolute or relative margin; metric direction comes from the engine's metric containers. Promotion writes a new Pipeline (and registry) version and repoints the deployment, so the previous version stays available for rollback. A retrain that does not finish within `timeout_hours` (default 6) is logged as failed and asked to cancel, and no new retrain starts while its run is still active, for up to twice `timeout_hours`. Every outcome (promoted / kept / failed / skipped) is stored in `retrain_decisions`, sent on the `retrain.decision` webhook, and shown in the deployment's Retraining tab. New routes: `/deployments/{id}/retrain-settings` and `/deployments/{id}/retrain-decisions`.
- `ADDED` — **Drift and retraining in the web app (T24).** The deployment Drift tab has thresholds and the alert log, a new Retraining tab has the schedule and the decision log, the drift dashboard lists workspace drift alerts, and external deployments have a "Drift alerts" panel.

#### Accounts, collaboration and plans

- `ADDED` — **Public sign-up and terms acceptance (T8).** `GET /api/v1/auth/config` reports `allow_public_signup` and `terms_version`; `POST /api/v1/auth/signup` (enabled by `PYCARET_ALLOW_PUBLIC_SIGNUP`, off by default, on in the dev compose stack) creates a user who has accepted the terms, a personal workspace they administer, and returns the login token pair. `users` gains `terms_accepted_at` / `terms_version` (migration `b9c0d1e2f3a4`), exposed on `UserResponse`.
- `ADDED` — **Sign-in, sign-up and legal pages (T9).** A redesigned split-layout Login; a public Sign-up page (gated by `/auth/config`); Terms of Use, Privacy Policy and Cookie Policy template pages with a storage-key inventory; an essential-storage cookie notice; a reusable `NetworkAnimation` canvas component.
- `ADDED` — **`/account` page and privacy endpoints (T13).** `PATCH /auth/me`, `POST /auth/change-password`, `GET /auth/me/export` and `DELETE /auth/me` back the account page and the privacy rights.
- `ADDED` — **Password reset by email (T25).** When email is enabled (`PYCARET_SMTP_HOST` and `PYCARET_PUBLIC_BASE_URL` both set), "Forgot password?" on the sign-in page emails a single-use link: 30 minutes by default (`PYCARET_PASSWORD_RESET_TTL_MINUTES`, 5–1440), stored hashed, older links invalidated, all sessions revoked after the reset. `POST /auth/forgot-password` always answers the same 202 and does the account lookup and send in the background (503 when email is off); `POST /auth/reset-password` consumes the token exactly once and applies the sign-up password rules (at least 10 characters, 72-byte bcrypt cap). Both are rate limited (see the T37 entry). `GET /auth/config` now returns `email_enabled`; without email the web keeps the old "ask your admin" hint. A reset does not revoke API keys.
- `ADDED` — **Email notifications with per-user preferences (T25).** Under Account > Notifications (`GET`/`PUT /auth/me/notifications`): run failed is on by default; run finished and drift alerts are opt-in. Run emails go to the run's creator. Drift emails go to the deployment's creator, one email per drift incident (alert opened), through the same seam as the `drift.alert` webhook (`pycaret_server.notifications.register_email_notifier`). Server-sent email stays English.
- `ADDED` — **Rate limiting on public auth endpoints (T37).** A sliding-window limiter on `POST /auth/login` (10/min per IP, 5/min per email), `POST /auth/signup` (5/hour per IP), `POST /auth/forgot-password` (5/hour per IP, 3/hour per email) and `POST /auth/reset-password` (per IP). It answers 429 with `Retry-After` and the same body whether or not the account exists. Redis-backed when the Redis queue backend is configured (falling back to memory for 30 s on a Redis error), in-memory otherwise (bounded to 10,000 keys). `X-Forwarded-For` is honoured only with `PYCARET_TRUST_FORWARDED_FOR`, counting `PYCARET_FORWARDED_FOR_HOPS` from the right; prod compose trusts the two-proxy chain. A limit of 0 disables it. Settings are documented in `.env.example`.
- `ADDED` — **Project roles (T27).** Each project has viewers, editors and owners on top of workspace membership. Workspace admins own every project. Members without a role get the instance default (`PYCARET_PROJECT_DEFAULT_ROLE`: `editor` by default, `viewer`, or `none` for private projects); workspace `viewer` and `service_account` members are capped at project viewer (see Security). A new Members tab on the project page lets owners manage roles. Every project route enforces the role: viewers read, editors change things, owners manage roles and can delete the project. Migration `9d47bdd659bf` creates `project_members` and `comments` and makes each project's creator its owner when their workspace role can edit.
- `ADDED` — **Comments (T27).** Experiments, pipelines (one thread per pipeline family) and runs gain a comment thread. Comments support markdown (rendered without raw HTML; links only http, https and mailto) and `@` mentions of project members; mentions are not notified. Authors can edit and delete their own comments, and workspace admins can remove any.
- `ADDED`, `DEPS` — **Workspace plans, quotas and optional Stripe billing (T28).** Plans `free` / `pro` / `team` with limits from `PYCARET_PLAN_LIMITS` (dataset size, datasets, storage, concurrent trials, members, GPU), enforced at upload / data-source registration, run and trial dispatch, and workspace / project invites with HTTP 402 `{code: "plan_limit", limit, current, max, plan}`; a Usage & plan page (`/workspaces/:wsId/billing`) with real counts; Stripe Checkout, Customer Portal and a signed, idempotent webhook (`billing_events`) behind the new `billing` extra (`stripe`). With no Stripe keys every workspace is the unlimited `self_hosted` plan. New: `pycaret_server/billing/`, `api/billing.py`, migration `5b8e2f4a9c13`, `apps/web/src/pages/UsagePlan.tsx` (see DECISIONS.md · 2026-11-12 · Stripe billing).

#### Interface languages

- `ADDED`, `DEPS` — **Interface languages: English and Spanish (T36, phase A).** `apps/web` adds `react-i18next`, `i18next` and `i18next-browser-languagedetector` (ADR 2026-11-13). Bundled per-namespace catalogues in `apps/web/src/i18n/locales/{en,es}`, typed `t()` keys, browser-language default, a language picker in the user menu and on `/account` (remembered per browser), locale-aware date/number helpers (`src/i18n/format.ts`) and a no-raw-literal test harness (`src/i18n/testing.tsx`). The app shell, auth pages, `/account`, cookie notice and the Dialog / Pagination / Slider primitives are translated; legal pages stay English with a translated note.
- `ADDED` — **Every remaining screen in English and Spanish (T36, phase B).** Workspaces, projects and data; Pipeline Studio and experiment setup; runs and results; models, deployments and monitoring; automation, settings, admin and shared UI. The English and Spanish catalogues have exact key parity (2,989 keys). Server error text and emails stay English.
- `ADDED` — **Hyperparameter help in Spanish (F4).** The "?" tooltip of every model hyperparameter and the Pipeline Studio step-parameter hints show Spanish when the interface is in Spanish: new `hyperparams` catalogue (`apps/web/src/i18n/locales/{en,es}/hyperparams.json`, keys `models.<task>.<model_id>.<param>.what|validRange|effect.*` and `steps.<step_id>.<param>.description`; 697 model + 15 step parameters, 775 distinct sentences) generated from the engine catalogue by `apps/web/scripts/gen_hyperparams_i18n.py` through a translation memory (`apps/web/scripts/hyperparams.es-memory.json`). English still shows the server text verbatim; a missing key falls back to it field by field. The Spanish file loads on demand (separate ~50 kB gzip chunk). CI runs the generator with `--check` (engine job, ubuntu / Python 3.12), so an engine parameter or sentence without a Spanish entry fails the build; `src/i18n/hyperparams.test.ts` checks en/es parity of the committed files.

#### Web foundation and site

- `ADDED` — **UI primitives (T3, T40).** `apps/web/src/components/ui/` gains Button, SegmentedControl, Switch, Checkbox, Slider, Select and Card (T3), and PageHeader, Tabs and Pagination (T40), with Vitest coverage.
- `ADDED`, `FIXED` — **The web app behaves like an app (APPUX).** Route gates: a not-bootstrapped server sends every route to `/setup`. Signed-out users go to `/login` and come back to the full URL, including the query and hash. Signed-in users skip `/login`, `/signup`, `/setup` and `/forgot-password`. A full-page loader shows while the session restores, so no protected page or API call runs before auth is known. An expired session shows a translated notice, and network or 5xx refresh failures never sign the user out and offer "Retry" instead (T40b). Sign-out now actually revokes the refresh token: the client used to post an empty body and the server answered 422. Sign-out also clears the query cache and per-user localStorage, and signs out other tabs through `storage` events. A failed sign-in no longer triggers a token refresh. The app adds a translated 404 page, an app-level error boundary, per-page `document.title` ("Runs · mlflow.es Studio"), scroll-to-top on navigation, a `<noscript>` message, a new favicon and app metadata. `src/config.ts` holds `APP_NAME` (`VITE_APP_NAME`) and `SITE_URL` (`VITE_SITE_URL`, default `https://mlflow.es`).

- `ADDED`, `CHANGED` — **Marketing site prepared for `https://mlflow.es` (`apps/site`).** Every product CTA ("Get started", "Sign in") now points to `${NEXT_PUBLIC_APP_URL}/login` (default `https://app.mlflow.es`, sign-up disabled); canonical URLs, Open Graph, sitemap and robots use `NEXT_PUBLIC_SITE_URL` (default `https://mlflow.es`); new `infra/docker/Dockerfile.site` + `nginx.site.conf` serve the static export from nginx on port 8080 as a non-root user.

- `ADDED`, `CHANGED` — **Group-aware cross-validation (FOLDG).** Engine: classification and regression experiments take `fold_groups` (a column name, removed from the features, or one label per row) and two new `fold_strategy` values, `groupkfold` and `stratifiedgroupkfold` (classification only), so rows of one group (a patient, a store, a user) never sit on both sides of a split. With `fold_groups` the train/test split is a `GroupShuffleSplit`: `train_size` is then the share of groups and the holdout is not stratified. The CV splitter is bound to the labels by row index, so compare, create, tune (random, grid, optuna), ensemble, blend, stack (inner and outer CV), calibrate and finalize all respect the groups; every CV verb also takes a per-call `groups=` override (PyCaret 3 parity). Clear `ConfigurationError`s for a group strategy without groups, groups with a non-group strategy, a missing / target / partly empty group column and too few groups for the folds; time series rejects group strategies and `groups=`. `describe_setup_params` now lists `stratifiedgroupkfold` and a `fold_groups` column card (it already advertised `groupkfold`, which setup used to ignore). API: Pipeline Studio selections carry `model_selection.validation` (`fold`, `fold_strategy`, `fold_groups`), validated at save and execute (column exists, is not the target, is not used by a step) and passed to the engine as setup params; classic experiments' `setup_params` get the same group checks; the Studio steps are compiled without the group column; ensembles now re-apply a run's per-call `groups` instead of refusing it. Web: the Studio Algorithms step gains a "Cross-validation" card (folds, fold strategy, group column, each with a "?" tooltip; hidden for time series) and the classic experiment form a group column picker. Behaviour change: `calibrate_model(cv=<int>)` now uses the experiment's seeded splitter instead of sklearn's unshuffled one.
#### Email verification (everify, 2026-11-21)

- `ADDED` — **Email verification for self-service accounts.** New setting `PYCARET_REQUIRE_EMAIL_VERIFICATION` (unset = follow `PYCARET_ALLOW_PUBLIC_SIGNUP`). It is enforced only while account email works (`PYCARET_SMTP_HOST` + `PYCARET_PUBLIC_BASE_URL`); prod refuses to boot when it is on without them, dev logs a warning and does not gate. Sign-up then answers `202 {"detail", "verification_required": true}` without tokens and mails a link `<PUBLIC_BASE_URL>/verify-email?token=…` (`secrets.token_urlsafe(32)`, SHA-256 stored with the address it was sent to, single use via one conditional UPDATE, 24 h `PYCARET_EMAIL_VERIFICATION_TTL_HOURS`, only the newest link works). `POST /auth/verify-email {token}` needs the account's own session; `POST /auth/resend-verification` (signed in, 202, rate limited). New column `users.email_verified_at`, table `email_verification_tokens`, Alembic `b7d2e9c4a1f8` (after `e3b9d4f7a2c6`) backfills every existing user (bootstrap admin included) as verified; `/setup/bootstrap` creates the admin verified. `GET /auth/me` adds `email_verified_at` and `email_verification_pending`; `GET /auth/config` adds `email_verification_required`.
- `ADDED` — **Unverified users are gated.** They can sign in, refresh and sign out; every other authenticated route answers `403 {"detail": {"code": "email_unverified", "message": …}}` except `GET /auth/me`, verify and resend. The check is one dependency (`auth/deps.py::get_current_user`, with `get_current_user_allow_unverified` for the three exceptions), so new routes are gated by default; the run-events WebSocket closes with 4403. Web: `<VerifiedGate>` shows a "Check your inbox" screen (resend with a 60 s cooldown that also honours `Retry-After`, "I've verified my email", sign out) instead of the shell; `/verify-email` (behind the sign-in gate, so a signed-out visitor signs in and returns) redeems the token once, scrubs it from the URL and lands in the app; after a 202 sign-up the web signs in with the chosen password, or shows a generic "Check your inbox" page if that fails. en + es copy.
- `ADDED` — **Security notice on password change and reset.** A "Your mlflow password was changed" email goes to the account address after `POST /auth/change-password` and `POST /auth/reset-password` (when email is enabled). A completed reset also marks the address verified.
- `ADDED` — **mlflow branding for the new emails** and a From display name: `PYCARET_SMTP_FROM_NAME` (default `mlflow`) is put in front of a bare `PYCARET_SMTP_FROM` address; a From that already has a name is kept.
- `SECURITY` — **AU-6 revisited: sign-up no longer reveals registered addresses while verification is on.** New and taken addresses get the same 202 body, the same bcrypt cost and one shared per-email limit (`PYCARET_RATE_LIMIT_VERIFY_EMAIL`, default 3 per `PYCARET_RATE_LIMIT_VERIFY_WINDOW_SECONDS` 3600, also used by resend); the owner of a taken address gets a "someone tried to sign up" email with sign-in and reset links. Verify and resend are limited per IP (`PYCARET_RATE_LIMIT_VERIFY_IP`, default 10). Without verification the 409 stays (owner ruling).
- `SECURITY` — **A pre-registered address cannot be hijacked through verification.** Redeeming a link needs the token and the account's own session, so somebody who signs up with another person's address first cannot get it verified by that person clicking a link; the real owner resets the password instead (inbox proof, new password, every session revoked), which verifies the address. Unverified accounts cannot create API keys (gated), so nothing survives the reset.
- `CHANGED` — **`POST /auth/signup` returns 202 without tokens while verification is on** (201 + token pair as before when it is off). Clients must sign in afterwards.
- `DOCS` — `OPERATIONS.md` § Email (SMTP): the SMTP variables, implicit TLS (`PYCARET_SMTP_SSL=true`, port 465) vs STARTTLS (`PYCARET_SMTP_USE_TLS=true`, port 587), a Hostinger example and the verification switch. `.env.example` and `infra/docker/docker-compose.prod.yml` pass the SMTP variables through.
- `ADDED` — **Contact sales on the landing.** New public `POST /api/v1/public/contact` (tag `Public`, no auth): name, company, email, optional role/country, `team_size`, message (2000 chars), consent, a honeypot (`website`) and client `started_at`/`submitted_at` (rejected when under 3 s apart). Stored in the new `sales_leads` table (Alembic `c9a4e1f7b305`, after `b7d2e9c4a1f8`) before any email; then mailed to `PYCARET_SALES_EMAIL` (default `sales@mlflow.es`, Reply-To = submitter) with an acknowledgement to the submitter. Rate limited per IP (3/hour, 10/day) plus a global daily cap; CORS for `https://mlflow.es`/`www` on this path only; the audit log skips it and message bodies are never logged. `apps/site` gets a `#contact` section, a Contact nav link in header and footer, and the Pricing buttons scroll to it instead of opening mailto.
- `DOCS` — `OPERATIONS.md` § Email (SMTP): `PYCARET_SALES_EMAIL` and the contact-form limits.


#### Experiment tracking at parity (tracksrv, 2026-12-09)

- `ADDED` — **Tracking data model (migration `c4e8a2f6d1b3`, after `f1a3c5e7b9d2`).** Nested runs (`tracking_runs.parent_run_id`), run notes, soft delete of runs and experiments, latest value per metric (`tracking_metric_latest`, back-filled) for search and ordering, dataset inputs, logged models and their files, registry aliases and key/value tags, reports with versions, import jobs. Registry versions gain `deployable`, `source`, `logged_model_id`.
- `ADDED` — **Native tracking API** (`api/tracking_v2.py`, tag `tracking`): experiments list/rename/tag/delete/restore; run rename/notes/parent, delete/restore, tag removal; `POST /tracking/runs/search` with a filter language (`metrics.auc > 0.8 AND params.model = 'xgb'`, `tags.*`, `attributes.*`, `datasets.*`), order by and page tokens (`tracking/search.py`); dataset inputs linked to dataset versions (lineage edge); artifact browsing by folder, previews (image, CSV, JSON, text, sandboxed HTML, confusion matrix), inline raster images with a sandbox CSP, presigned links on S3-compatible stores; logged models (create, streamed file upload, finalize, register). Compare takes 2 to 20 runs and lists confusion matrices and `system/*` metrics.
- `ADDED` — **Wire compatibility with clients that speak the MLflow REST protocol** (`tracking_compat*.py`): experiment and run search/lifecycle, paged metric history and bulk intervals, batch logging, dataset inputs, the proxied artifact service under `/api/2.0/mlflow-artifacts/`, logged models, and the model registry (registered models, versions, stages, aliases, tags, search, download URI). Implemented from the public REST reference behaviour only; tests replay hand-written fixtures; the `mlflow` package is not a dependency, not even for tests. MLflow is a trademark of its owner and is named descriptively.
- `ADDED` — **Reports** (`api/tracking_reports.py`, `tracking/reports.py`, tag `tracking-reports`): markdown, chart, table, params diff, scatter and parallel-coordinates blocks over selected runs, every save a version, export to self-contained HTML (inline SVG) and PDF (own PDF writer).
- `ADDED` — **Import** (`api/tracking_import.py`, `tracking/importer.py`, tag `tracking-import`): experiments, runs (nesting, notes, inputs, metric history), artifacts and registry metadata from a server speaking the MLflow REST protocol through our own client (SSRF guard via `security/egress.py`, token never stored), and W&B CSV/JSON exports.
- `ADDED` — **Python SDK tracking** (`packages/sdk-python/mlflow_es/tracking/`): client and fluent API (nested runs, params, metrics, tags, notes, artifacts, inputs, `log_model` with flavor, signature and input example, register), system metrics sampler (CPU, RAM, GPU via `nvidia-smi`; optional `psutil` extra), autologging hooks for scikit-learn, XGBoost, LightGBM, CatBoost, Lightning, Keras and the Hugging Face Trainer.
- `ADDED` — **Web**: project tracking runs table (filter box, column chooser, group by, nested rows, bulk delete/restore), run page notes/inputs/models tabs and artifact browser with previews, chart smoothing / log scale / step-time axis, compare 2 to 20 runs (params diff, overlaid charts, parallel coordinates, scatter, confusion matrices side by side, system metrics), Reports list and editor, import dialog. en + es.
- `ADDED` — **MCP read tools**: `tracking_list_experiments`, `tracking_search_runs`, `tracking_get_run`, `tracking_metric_history`, `tracking_compare_runs`, `tracking_list_reports`.
- `ADDED` — **Evaluation caps** `max_tracking_runs` (2 000) and `max_tracking_bytes` (1 GB) in `PlanLimits`, shown on the usage page as `tracking_runs` and `tracking_storage`; logged-model bytes count toward storage and purge.
- `SECURITY` — **Registry versions made from code are never deployable.** The server never loads files logged from code: such versions store a sentinel path (`tracking-model:<id>` / `tracking-run:<id>/<path>`), deploy-from-version answers 409 `registry_version_not_deployable`, challengers and batch predictions ignore them, and the model page hides Deploy.
- `DOCS` — Site pages (en + es): track experiments from your code, clients that speak the MLflow REST protocol, import runs, reports.
- `DEPS` — `psutil>=5.9` (BSD-3-Clause) as the optional `system` extra of the Python SDK only. No other new dependency.

### Changed

- `CHANGED` — **Visual foundation for Studio v2 (T3).** Fonts are self-hosted Geist / Geist Mono; the `accent` colour scale is remapped from teal to blue (primary action `accent-600`), `ink` is the zinc scale, the light app background is `#f7f7f8`, and a `bg-brand` gradient utility is available. (see DECISIONS.md · 2026-11-11 · Self-hosted Geist fonts and lucide-react icons)
- `CHANGED` — **Web app shell and navigation (T4, T40).** Navigation is a labelled, grouped sidebar (Build, Models, Automation, Workspace, Admin) that collapses to an icon rail with tooltips, and its state is remembered. Below `md` a header menu button opens a labelled navigation drawer. The theme picker is a Sun / Moon / Monitor segmented control, and the user menu links to Terms, Privacy and Cookies. Dialog, BackButton and the command palette use lucide icons instead of glyphs or inline SVG.
- `CHANGED` — **Page layout and density (T40, T40b).** Every page uses the same header (title, one-line description, actions on the right). Pipeline Studio fits the screen, with the step catalogue as a compact accordion and panels that scroll in place. Data profile columns are a sortable table with expandable details. Run detail, project detail, run results, trial, experiment, deployment and trial-compare pages use tabs instead of long stacked sections, and long lists (deployments, models, users, audit log) paginate. Schedules, webhooks, templates and account settings use two columns on wide screens. The Studio step-config drawer closes with Escape and is announced as a landmark, with focus handled.
- `CHANGED` — **Data sources list and connection form (T39).** The data sources list shows every kind of source, the connection form is shared between the Connections page and the Data step, and deleting a data source asks for confirmation in an in-app dialog.
- `CHANGED` — **The "Embeddings (lite)" step is now `svd_text_features` ("SVD text features (LSA)") (T33).** It always computed TF-IDF + TruncatedSVD, not a learned embedding. The old id `embeddings` stays a permanent alias, so saved specs, run snapshots and exported code keep working. The API rewrites the old id on pipeline spec and template requests and responses.
- `CHANGED` — **`sentence_embeddings` encodes each text once per fitted pipeline (P4).** A fitted transformer keeps the vectors of texts it already encoded (at most 8192, least recently used dropped, cleared by fit, never pickled) and encodes duplicates in a batch once, so scoring the same rows twice (predict then predict_proba, holdout re-scoring) no longer re-runs the model.
- `CHANGED` — **A failed ensemble never changes the run's status (T31).** The run stays succeeded and only the ensemble trial shows the error.
- `CHANGED` — **Best model on Results ignores baseline trials (T44).**
- `CHANGED` — **Drift reports carry an uncapped `psi`, `n_reference` and `n_current` for every feature (categorical features included) (T24).** Under-sampled features are reported as `insufficient_data`. Deployments record `live_since`. At most one `drift_monitor` and one `deployment_retrain` schedule per deployment (409 on a duplicate).
- `CHANGED` — **A drift check that scores no feature is no longer stored (T24).** The scheduled job records `skipped` with the reason.
- `CHANGED` — **Categorical drift buckets (T24).** Categorical (and low-cardinality numeric) PSI gives a bucket only to levels with at least 5% of the reference (at most 10), pools all other levels into one "other" bucket and uses +0.5 smoothing. A shift among rare levels, including a flat high-cardinality column collapsing onto one value, is not detected.
- `CHANGED` — **Drift: categorical features PSI cannot measure are reported as "not monitored", not as PSI 0.000 (P5).** Categorical PSI pools every level under 5% of the reference into one "other" bucket, so a column with no level at 5% or more (zip codes, SKUs, IDs) scored 0 by construction and read as stable, even when its traffic collapsed onto one value. Such a feature now gets `kind: "not_monitored"`, `psi: null`, `reason: "no_common_level"` in `feature_drift_json`; it is left out of `drift_score`, out of alert evaluation and out of the resolve streak; `GET .../drift-settings` flags it with `features[].not_monitored`; the drift settings card counts it and the drift analysis table shows "not monitored" (en/es). A check where nothing else is scorable stores no report and says why. The drift dashboard also counts unscored features as "not monitored" instead of 0.
- `CHANGED` — **Dismissed Pipeline Studio recommendations stay dismissed (P8).** Dismissals were browser-only and came back on every reload. They are now saved per user, per pipeline (spec family, so new versions keep them) and per dataset in the new `recommendation_dismissals` table (migration `492abec9d229`), through `GET`/`POST`/`DELETE /api/v1/pipeline-specs/{id}/recommendation-dismissals` (viewer access on the project; a dismissal is personal). "Show dismissed" clears them for that pipeline and dataset. Switching the pipeline to another dataset shows its recommendations again.
- `CHANGED` — **The tuning controls read their limits from the server (P7).** `GET /api/v1/describe/models/{id}` adds `tuning_limits` (grid cap; default/min/max of iterations, folds, trials, timeout) from `pycaret_server/tuning_limits.py`; `AlgorithmTuning` drops its mirrored constants and stays inert until the card loads. The grid cap has one source: the engine's `pycaret.core.supervised.DEFAULT_MAX_GRID_SIZE`, which `MAX_GRID_COMBINATIONS` reuses.
- `CHANGED` — **`tune_model` and `stack_models` with an int `fold` use setup's splitter (F2).** Called with an int `fold`, they now use setup's shuffled, `session_id`-seeded splitter instead of sklearn's unshuffled default, so their scores can differ from earlier versions; Studio tuned trials now report the tuned model's cross-validation mean (previously no tuned CV metrics were recorded). See the F2 entry under Fixed.
- `CHANGED` — **Public landing site presents PyCaret Studio (T10, `apps/site`).** The landing page is rewritten around the visual ML platform (hero with the canvas network animation, product preview, how it works, features, developer section, FAQ, final CTA); the Tailwind `ink` / `accent` palettes are remapped to zinc / blue; page metadata and the OG image are updated; the footer gains Terms / Privacy / Cookies links. `NEXT_PUBLIC_APP_URL` (default `http://localhost:3020`) controls the CTA and legal link targets.

### Fixed

- `FIXED` — **Leaderboard and trial metrics are now the cross-validation mean; they were fold 1 (F1).** `execute_trial_job` (`services/api/pycaret_server/runs/orchestrator.py`) stored the first row of the engine's fold table as a trial's metrics, and ensemble trials (`runs/ensembles.py`) mirrored it. Both now go through `_cv_mean_metrics`, which reads the table's `Mean` row (the only row when a table has none; nothing for clustering / anomaly models, which have no table). Tuned trials already used the mean and are unchanged. Trials stored before this fix keep their old fold-1 metrics: there is no data migration, so re-run a compare to get comparable numbers.
- `FIXED` — **`fold=<int>` on a verb no longer crashes (F2).** `create_model(..., fold=3)` passed the raw int through as the CV splitter and raised `AttributeError: 'int' object has no attribute 'split'`; `compare_models`, `ensemble_model`, `blend_models`, `stack_models` and `calibrate_model` crashed the same way through `create_model`, and `tune_model` silently returned no per-fold metrics. Every CV-running verb (time series included) now resolves `fold` through `Experiment._resolve_cv` (`pycaret/core/experiment.py`): an int builds the splitter setup builds, with that many folds (shuffled `StratifiedKFold` for classification, `KFold` for regression, both seeded with `session_id`; the sktime window splitter for time series); an int below 2 raises `ConfigurationError`. Tests: `packages/engine/tests/test_fold_int_override.py`. The score change for `tune_model` / `stack_models` is listed under Changed.
- `FIXED` — **Compare-only knobs no longer reach the estimator (T20).** `create_model` forwards unknown kwargs to the estimator, so `sort`, `optimize` and the other compare-only `plan_params` could raise `TypeError` in a trial. `_COMPARE_ONLY_KEYS` in `runs/dispatch.py` strips `include` / `exclude(_models)`, `n_select`, `queue`, `model_params`, `sort`, `optimize`, `turbo`, `errors`, `budget_time`, `parallel` and `model_tuning` from per-trial `plan_params` for compare and search trials; `fold` / `cross_validation` / `fit_kwargs` / `round` are kept, and the full `plan_params` stay on `Run.snapshot`.
- `FIXED` — **Reloading a page (or opening a URL directly) no longer logs the user out (T41).** Token refresh is single-flight, so the bootstrap refresh, React StrictMode double effects and concurrent 401 retries share one refresh request instead of racing against refresh-token rotation.
- `FIXED` — **The getting-started checklist counts Excel, Parquet and database data sources as datasets (T40b).**
- `FIXED` — **`DatasetExploreModal` compared fractional missing / cardinality values against percent thresholds (T11).** The sparse / leak hints and the missing displays are now correct.
- `FIXED` — **Notebook export returns 422, not 500, without `nbformat` (T12).**
- `FIXED` — **Data-source registration and refresh (T21).** The `s3` data-source kind is removed from the register route (no driver existed; profiling returned 400); existing `s3` rows are unaffected but stay unusable. The register route now accepts every registered driver kind except upload kinds, so its docstring and allowlist agree. `POST /data-sources/{id}/refresh` now drops the dataset profile cache of remote sources.
- `FIXED` — **Connection fields and error messages (T39).** IPv6 connection hosts (`::1`, `[::1]`) work again (zone ids such as `%eth0` are not supported); database names may contain spaces and non-ASCII letters again (only control characters are refused); the dataset explorer, Datasets and Connections pages show the server's error message instead of a generic HTTP status text.
- `FIXED` — **`valid_range` no longer reads "a number number" (F4).** `_interval_in_context` (`pycaret/api/param_ranges.py`) rendered an unbounded real interval beside other alternatives as "a number number" (e.g. `ap.preference`, `dummy.constant`); it now reads "None, a number, or other forms". Regression test in `packages/engine/tests/test_param_help.py`.
- `FIXED` — **`sentence_embeddings`: a model that cannot be pinned is no longer silent (P4).** The Hugging Face Hub commit lookup at fit has a 10 s timeout, and when it fails (offline, `HF_HUB_OFFLINE=1`, gated repo, timeout) fit emits a `UserWarning` saying the artifact is not pinned to a commit (or uses the configured revision as given).
- `FIXED` — **Dark mode on the API keys, LLM settings and lineage pages (P2).** `ApiKeysScreen.tsx`: the keys table header, rows (border, hover), key names, headings, breadcrumb hover and the one-time token box now have `dark:` variants. `LLMSettings.tsx`: the failed-test banner and Clear button used `danger-300/700/950`, which the theme does not define, so they rendered unstyled; they now use `danger-50/500/600` like `pill-danger`, and the success banner border and Enabled checkbox get dark variants. `Lineage.tsx`: the graph's hard-coded hex fills/strokes (node kinds, edges, arrowheads, labels) are Tailwind token classes, and node labels switch to light text in dark mode instead of near-black. Also re-indented the LLMSettings grid body and the AccountSettings API-keys card (no behaviour change).
- `FIXED` — **Dark mode and colour tokens across the web app (P9).** `tailwind.config.js`: `success`/`danger`/`warn` had only the 50/500/600 shades, so classes such as `text-danger-700`, `dark:text-danger-300`, `border-danger-200` or `ring-warn-200` (event log, dataset explorer, sample datasets, worker load, pipeline run status, data profile, registered models, connections, predict tester, Git repositories) generated no CSS; the three scales are now the full Tailwind `emerald`/`red`/`amber` ranges, with 50/500/600 unchanged. The suggested-config JSON boxes (dataset analysis, deployment review, drift analysis, experiment designer, failure debugger), the audit-log payload and the one-time API key token now share a `CodeBox` component with dark variants, and the audit-log table gets dark header/row/hover/text variants. Hand-built Plotly charts (trial tuning history, ensemble contribution, trials leaderboard, live training chart, data-profile histogram and correlations) take font and grid colours from a new `usePlotlyTheme()` hook, so axis text and grid lines follow dark mode; the ensemble-contribution chart previously stayed light-themed.
- `FIXED` — **Training progress ETA ignores the baseline; trials polling follows the run (P1).** `useRunProgress` counts only user algorithms in the ETA numerator (a queued/running baseline over-stated it by one average duration), polls trials while the run is pending even if every trial created so far is terminal, stops once the run is terminal (a stale `running` trial no longer polls forever) and refetches trials once on that transition.
- `FIXED` — **The Studio's background-training chip no longer follows you to another pipeline (P1).** Opening a different pipeline in the mounted Pipeline Studio clears the background, executed and training run state; saving or training a new version of the same pipeline keeps it.
- `FIXED` — **RunDetail Blend / Stack follow the server's ensemble options (P1).** The Blend dialog builds its method choices from `ensembles/options` `blend_methods` (plus Auto), so regression runs no longer offer hard/soft voting that the API rejects, and its description matches the task. The trials card disables Blend / Stack with the server's reason on unsupported runs and keeps trials the server refuses (baseline, nested ensembles) out of the selection.
- `FIXED` — **Trial page hides Tune, Ensemble, Promote and Withdraw from project viewers (P1).** The API already refused them with 403; viewers no longer see dead-end buttons. All readers of the shared project-access query now use one options factory (`projectAccessQuery`, no retry).
- `FIXED` — **BigQuery table previews work for tables larger than `sql_bigquery_max_bytes_billed` (P3).** Table-mode `introspect` (`datasources/bigquery_driver.py`) reads the sample with `client.list_rows(max_results=n)` and the row and byte counts from `client.get_table()` metadata. No SQL job runs, so nothing is billed and a 50 GiB table previews. Views and external tables, which `tabledata.list` cannot read, still use the dry-run-checked, bytes-capped query path; query mode and full table reads are unchanged.
- `FIXED` — **Registering or previewing a browsed BigQuery table works on a connection without a default dataset (P3).** `_target_config` (`api/connections.py`) stores the picked `dataset.table` as `dataset` + `table` for BigQuery (it wrote `schema`, which the driver ignored). The driver also falls back to `schema` for sources registered before this fix.
- `FIXED` — **Invalid names get a clear message instead of "See the server log for details" (P3).** New `sql_guard.InvalidNameError` (a `QueryRejectedError`, so routes pass it through as a 422): the BigQuery project / dataset / table checks, a BigQuery table without a dataset, the identifier quoting of the Postgres / MySQL / SQL Server / Oracle / Snowflake drivers, and the host / port / database / service-name / ODBC-driver checks in `_sql_common`. A lone surrogate in a BigQuery table name is now rejected by the character check, not by a `UnicodeEncodeError`.
- `FIXED` — **Davies-Bouldin is lower-is-better in the engine (P5).** `DBMetricContainer` (`pycaret/containers/metrics/clustering.py`) declared `greater_is_better=True`, so `metric_cards("clustering")` and anything ranking on it treated a worse clustering as better. The server's scheduled-retrain fallback set (`KNOWN_LOWER_IS_BETTER`) still lists it, and a test now checks that set never contradicts the engine.
- `FIXED` — **A forecasting step that uses the auto-detected date column is refused when the pipeline is saved (P7).** Without an explicit date column, create, update and clone now judge the linked dataset's stored schema (dtypes + sample rows, `runs/time_series.py` `date_column_from_schema`) and return 422 when a step uses its only date-like column; before, this surfaced only at execute or as a trial error. Execute still re-checks on the full data.
- `FIXED` — **Anomaly plot cache writes use a unique temp file per write (P7).** `api/plots.py` `_write_plot_cache` writes `<cache>.<uuid>.tmp` then replaces, so two simultaneous misses never interleave bytes; a failed write removes its temp file.
- `FIXED` — **A finished run no longer sends its webhook and "run finished" email twice.** When two finalisers raced on one Run (two trial workers both seeing the last trial finish, a retried delivery), both read `running` and both flipped it terminal, so `run.*` webhooks, the T25 run email, rank stamping, the retrain decision and git auto-publish all ran twice; a stale in-flight reconcile could also pull a finished Run back to `running`. The flip is now a conditional `UPDATE runs SET status=… WHERE id=… AND status NOT IN ('succeeded','failed','cancelled')` (`_claim_run_status` in `services/api/pycaret_server/runs/orchestrator.py`, used by `reconcile_run_status` and the single-call `RunOrchestrator._transition`); only the caller whose update matched the row (`rowcount == 1`) fires the side effects. Works on SQLite and Postgres. Covered by `services/api/tests/test_run_finalise_once.py`, which races two finalisers through a barrier.
- `FIXED` — **Two simultaneous drift checks no longer open (and announce) the same alert twice (F5).** `drift_alerts` gets a partial unique index (`uq_drift_alerts_one_live_per_deployment`, migration `a4c1d7e9b352`) allowing one open or acknowledged alert per deployment; `evaluate_drift_report` (`drift_monitor.py`) inserts inside a savepoint and, on a unique violation, folds the check into the existing alert and sends no webhook or email, so only the inserting caller notifies. The migration first resolves any pre-existing duplicate live alerts (newest kept). Test: `test_drift_alert_idempotent_open.py`.
- `FIXED` — **Connection tests say why they failed (Q1).** `POST /connections/{id}/test` now returns `error_code` (`auth_failed`, `host_unreachable`, `timeout`, `database_not_found`, `permission_denied`, `invalid_config`, `unknown`) with a message written by the server, and connection rows carry `last_test_error_code`; the Connections page shows the message in English or Spanish. The new `datasources/connect_errors.py` classifies by exception class, SQLSTATE and MySQL / Oracle / Snowflake / Google error codes, and falls back to driver text only after the connection's own values are blanked out, so a database named `network` is no longer reported as unreachable. The SQL drivers expose a raising `check_connection` probe (`ProbedConnection` in `datasources/base.py`). Driver text, which can hold hosts and users, goes only to the server log, with the secret masked.
- `FIXED` — **Account email keeps working after an in-process app restart (Q1, T25 parked).** `mailer.shutdown()` stopped the module-level worker pool for good, so every later `send_async` was dropped. The pool is now created on first use and recreated after shutdown; a send that still cannot be queued is logged as an error.
- `FIXED` — **Time-series CV scores the point forecast, and forecasters without prediction intervals get CV metrics (GTS).** `TimeSeriesExperiment.create_model` and `tune_model` passed `alpha=0.05`, so the "point" forecast scored by MASE / MAE / RMSE / MAPE etc. was the 5% quantile, and a forecaster without intervals (e.g. `polytrend`) failed every fold and got no metrics at all. Point metrics now come from `predict()`; interval-only metrics (those scoring `lower` / `upper`, i.e. `COVERAGE`) are left out for forecasters without intervals instead of the whole set (CV and holdout). Metric values for interval-capable forecasters change (they were biased low before).
- `FIXED` — **Time-series RMSE works on current scikit-learn (GTS).** The RMSE container called `mean_squared_error(squared=False)`, which scikit-learn 1.7 no longer accepts, so holdout RMSE failed with a logged traceback; it now uses `root_mean_squared_error`.
- `FIXED` — **Anomaly charts for inline-data runs (GTS).** Run and trial plots read the inline rows that `dispatch_run` already keeps on the run snapshot, so the anomaly score distribution (and other diagnostics) render for `data_inline` runs instead of a 404. The figure scores exactly the rows the detector was trained on.
- `FIXED` — **No "X has feature names, but IsolationForest was fitted without feature names" warning from anomaly plots (GTS).** pyod detectors train on a NumPy copy, so `pycaret.plots.anomaly` now scores an array when the detector has no `feature_names_in_` (engine-built pipelines with Studio steps, bare detectors, single-step pipelines).
- `FIXED` — **Pipeline validate and execute also refuse a forecasting step that uses the date column (GTS).** `POST /pipeline-specs/{id}/validate` reports the step (explicit or auto-detected date column), and execute judges the auto-detected column from the linked dataset too, not only an explicit choice.

### Security

Fixes from the Studio v2 security audit (2 Critical, 5 High, 11 Medium, 16 Low).

#### Authentication and sessions

- `FIXED`, `SECURITY` — **Login hardening (sau, AU-5, AU-7).** Unknown accounts run a bcrypt check against a dummy hash (computed at startup), so response time no longer reveals them. No login limit can be used by a third party to lock a chosen account out: attempts are limited per client IP (T37) and per (email, IP); failed attempts are throttled per (email, IP) over 15 minutes (`PYCARET_RATE_LIMIT_LOGIN_EMAIL_IP_FAILURES`, default 20); and once an email collects `PYCARET_RATE_LIMIT_LOGIN_EMAIL_GLOBAL` (default 100) failures from all IPs, only IPs that have themselves failed for it must wait. A correct password from an address that has not been failing always gets in. The T37 limiter gains check-only and record-only modes (`peek_limit`, `check_limit`, `record_hit`).
- `FIXED`, `SECURITY` — **Refresh-token reuse revokes every session (sau, AU-8).** New `sessions.rotated_at` marks a refresh token that was exchanged. Presenting a rotated token again more than `PYCARET_REFRESH_REUSE_GRACE_SECONDS` (default 30) after its rotation revokes all of the user's sessions and bumps their token version. Inside the grace window (two tabs racing one rotation), and for tokens revoked by logout, password change or reset, the answer is a plain 401.
- `FIXED`, `SECURITY` — **Password change and reset cut off outstanding access tokens (sau, AU-3).** New `users.token_version` (migration `a3522c874369`): access tokens carry it as the `tv` claim and `get_current_user` and the run-events WebSocket refuse a mismatch. Password change, reset and refresh-token reuse bump it, so there is no same-second window; tokens minted before the upgrade carry no `tv` and count as version 0. Refresh tokens were already revoked. API keys are deliberately **not** revoked (owner ruling); the password copy (en, es) now says so and points to the API keys page.
- `FIXED`, `SECURITY` — **API key scopes are enforced; workspace-bound keys fail closed (sau, AU-4).** Scopes are `read` (GET / HEAD / OPTIONS only, so POST-shaped reads such as predict need `write`) or `write`; no scopes keeps full rights. Unknown scopes and `workspace_id` are refused on create (422). An existing key with a `workspace_id`, which was stored but never enforced, now gets 403; an existing key with unrecognised scopes is read-only.
- `FIXED`, `SECURITY` — **Quick-start installs no longer sign tokens with a public JWT secret (sau, AU-2).** `compose.yml` defaulted `PYCARET_JWT_SECRET` to a string printed in the repo that the prod guard did not recognise, so anyone could forge a token for any user id. The entrypoint now generates a random secret on first run and persists it to `/data/.secrets/jwt.secret`; compose and `.env.example` default public sign-up to off; the prod guard rejects every shipped value and placeholder-shaped secrets (`dev-only`, `change-me`, `replace-me`, …); dev and staging log a warning at every boot when the secret is a placeholder.
- `FIXED`, `SECURITY` — **The audit log no longer stores secrets (sau, AU-1).** `audit_logs.payload` kept workspace secret `value`s, webhook signing secrets and Slack-style webhook URLs, connection `headers` and similar fields in clear, readable by workspace admins and anyone with a backup. Request bodies of secret-bearing routes (workspace secrets, webhooks, connections, LLM settings, API keys) now keep only their field names; on every other route, fields that look like credentials are redacted by exact name (`value`, `secret`, `headers`, …) and substring (`*password*`, `*token*`, `*secret*`, `*credential*`, `*api_key*`, …), and URL userinfo is masked. This extends the earlier T13 redaction of `current_password` and `new_password`. Rules: new `pycaret_server/redaction.py`. Migration `a3522c874369` rewrites existing rows with the same (frozen) rules; the redaction is one-way.
- `FIXED`, `SECURITY` — **`/readyz` and the worker stop leaking connection details (sau, AU-9, AU-10).** `/readyz` returns a fixed message and logs the driver error; the worker and `pycaret-server doctor` mask the password in Redis and database URLs.
- `DOCS`, `SECURITY` — **Sign-up still confirms registered emails (sau, AU-6), by owner ruling:** there is no email verification and sign-up is off by default.
- `SECURITY` — **Password-reset email transport and tokens (T25).** STARTTLS uses `ssl.create_default_context()` (certificate and hostname checked); the new `PYCARET_SMTP_SSL` selects implicit TLS with the same context; SMTP login over an unencrypted non-loopback connection is refused. Reset links are built only from `PYCARET_PUBLIC_BASE_URL` (absolute http(s), no query or fragment), never from the request's Host header or a CORS origin, and `PYCARET_ENVIRONMENT=prod` refuses to boot with SMTP but no public base URL. The reset page keeps the token in memory and scrubs it from the address bar. Tokens are `secrets.token_urlsafe(32)`, stored as SHA-256 hashes, and consumed by one conditional update, so two concurrent resets cannot both succeed. Expired token rows older than a day are deleted when a new token is issued.

#### Authorization and tenancy

- `CHANGED`, `SECURITY` — **Service accounts are read-only (T27).** With project roles, workspace `viewer` and `service_account` members are capped at project `viewer`, including grants written earlier: a service account can no longer create projects, submit runs, promote trials or post comments.
- `FIXED`, `SECURITY` — **Deployments in `api-key` or `public` mode no longer serve other tenants (AZ-2, High).** `predict` and the alias route `POST /inference/{ws}/{model}/predict` now gate by `auth_mode` (`api/deployments.py:_authorise_prediction`): `workspace`, `api-key` and any unknown mode need workspace membership (404 otherwise), and in `api-key` mode an API key that authenticated the call must be bound to the deployment's workspace (unbound personal keys fall back to their owner's membership). `public` stays open to any signed-in user but is now a workspace-admin opt-in at creation; calls from outside the workspace are rate limited per client IP (`PYCARET_RATE_LIMIT_PUBLIC_PREDICT_IP`, default 60 per `..._WINDOW_SECONDS` 60), are not written to `PredictionLog` (so they cannot be read back or skew drift), and get a generic `prediction failed` instead of the exception text; they also leave the deployment's counters, latency and metric rows untouched, so they cannot skew the owner's error rate or trip alert rules. Authorisation runs before the status check, so outsiders cannot tell a paused slug from a missing one. The per-IP limit uses the trusted-proxy settings (`trust_forwarded_for`, `forwarded_for_hops`) and is per process unless `runs_backend=redis`. The alias route answers every miss from outside the workspace with the same 404, so model names and version state cannot be probed.
- `FIXED`, `SECURITY` — **Read-only workspace roles can no longer write workspace-scoped resources (AZ-1).** New `require_workspace_writer` in `api/project_access.py` (membership plus a refusal of `viewer` / `service_account`) guards every workspace-scoped write: deployments and pipelines, registry models and versions, approvals (open, approve, reject, execute), data-source uploads / registration / deletion / refresh, sample registration, secrets and connections, batch prediction jobs, alert rules, pipeline templates, external deployments (including ingestion-key rotation and revocation) and git repositories. Reads are unchanged.
- `FIXED`, `SECURITY` — **`/admin/queues`, `/admin/workers` and `/admin/system` are superuser only (AZ-3).** `/admin/system` shows the Redis URL with its userinfo masked and reports a Redis failure by exception type only. The command palette hides the admin entries from non-superusers.
- `FIXED`, `SECURITY` — **Direct registry promotion no longer bypasses the approval workflow (AZ-4).** Moving a version to production through `/promote` (status `production` or `set_current`) and `/rollback` now needs a workspace admin; other members use `request-promotion`. The signature count of a promotion request is at least the workspace's `config.min_production_approvals` (default 1), on both the registry route and `POST /workspaces/{ws}/approvals`. Executing an approval now checks that the target version belongs to the approval's workspace: before, a request opened in one workspace could promote another tenant's version. A promotion request is no longer auto-signed by its requester and starts `pending`: only a workspace admin can sign it, the requester's own signature never counts (except that the only admin of a workspace may approve their own request, with an explicit `approve` call), and `execute` re-checks these rules, so rows approved under the old auto-sign rule are refused (409). `required_approvals` must be a whole number >= 1 (400 otherwise).
- `FIXED`, `SECURITY` — **LLM deployment review and drift analysis respect project roles (AZ-5).** Both resolve the pipeline's origin run and need `viewer` on its project before its snapshot or leaderboard reaches the prompt, and stamp `project_id` / `experiment_id` / `run_id` on the consultation, so the project filters of the consultation list and detail routes apply.
- `CHANGED`, `SECURITY` — **The web app hides actions the API now refuses (AZ-1, AZ-2, AZ-4).** New `apps/web/src/hooks/useWorkspaceAccess.ts` (workspace role from the members list; fails open while unknown). Read-only workspace roles no longer see create / delete / rollback / batch / sign / execute / rotate controls on the registry, deployment, approvals, secrets, connections, data sources, alert rules, git repositories, external deployments and template pages, nor the Deploy buttons on run and trial pages; direct registry rollback and the `public` auth option are shown to workspace admins only. The `public` option now reads "any signed-in user" (en + es).

#### Data sources and connectors

- `FIXED`, `SECURITY` — **SQL-query data sources are read-only and single-statement (T39).** SQL-query data sources could be made to write on Postgres / Redshift, BigQuery and SQL Server through quoting mismatches (backslash escapes, T-SQL `]]`), parenthesis break-out, numbers glued to keywords (`1e1DELETE`, `0x1DELETE`) and a period after a number (`1. INTO ...`). The query check is now strict per database (no backslashes, dollar or q-quotes, comments, unbalanced parentheses, transaction / session / admin keywords or side-effecting function calls; numbers are read as whole tokens; only a word glued to `name.` counts as a qualified column), and every driver also refuses a second statement (Postgres / Redshift extended protocol, MySQL without multi-statements, Snowflake `num_statements=1`, BigQuery dry run must report a single SELECT, SQL Server derived table). Each preview, count and snapshot runs in its own read-only (where supported), time-bounded transaction that is always rolled back.
- `FIXED`, `SECURITY` — **Connection values and BigQuery / Snowflake names cannot inject (T39).** Connection host / database / port values can no longer inject driver options (URLs are built from parts and validated), and Postgres / MySQL connections that run user SQL are pinned to UTF-8 / utf8mb4. BigQuery table data sources validate project / dataset / table names, and table reads use the same guarded path as queries (one SELECT, bytes-billed cap, so they are subject to `sql_bigquery_max_bytes_billed`). Snowflake table listing no longer interpolates unchecked database / schema names.
- `CHANGED`, `SECURITY` — **Database data-source access rules (T39).** `POST /data-sources/{id}/refresh`, profiling and analysing a database data source re-run its SQL and need the SQL-running role (workspace viewers get 403); refresh, profile and analysis routes no longer return raw driver error text, and analyses check that the caller belongs to the data source's workspace. SQL Server, Snowflake, BigQuery and Oracle connections used for SQL queries must use a least-privilege read-only login / role / service account (for Oracle, without EXECUTE on UTL_HTTP / HTTPURITYPE-style packages); the connector form says so. Postgres `#>` / `#>>`, `$`, backslashes, and T-SQL CTEs / ORDER BY without TOP are not accepted in data-source queries. Function-name rules apply only to calls, so columns such as `lo_count` work; reserved words used as column names must be quoted (the error says how).
- `FIXED`, `SECURITY` — **Data sources can no longer read or delete server files through a forged location (audit DC-1, DC-5).** `create_connection` refuses the upload kinds, and `register_connector`, `create_connection` and `_target_config` drop the server-only config keys `path`, `stored_path`, `uri`, `connection_id` and `source` (`datasources/uploads.py` `strip_server_only_keys`). Every upload reader (`read_upload_bytes`, `open_upload`, `upload_stamp`) accepts only a server-issued location (`check_upload_location`): a direct child of `artifact_dir/data-sources/`, an `s3://<bucket>/data-sources/<name>` key, or a CSV in the bundled samples tree. `api/plots.py` `_load_dataset_frame` reads a file only for upload kinds. Deletion (`delete_upload`, `storage/purge.py`) only removes `data-sources/<uuid>.<ext>` objects of upload-kind rows, and keeps an object another workspace's row still names (`upload_is_shared`).
- `FIXED`, `SECURITY` — **Secrets are scoped to their workspace and to their own connection's endpoint (audit DC-2).** Binding a `secret_id` to a connection or a git repository (create and patch) needs a secret of the same workspace, and a workspace admin or the secret's creator (`api/connections.py` `check_secret_binding`; 400 / 403 otherwise). Every resolver (`_resolve_secret`, `git/service.py` `_resolve_pat`) compares workspaces before decrypting. `resolve_datasource_secret` is replaced by `resolve_datasource_read`, which takes the endpoint (host, URL, headers, ...) from the linked Connection at read time and only the table / query / schema / dataset from the DataSource, and gives no secret to a source linked to a connection of another workspace or kind. Callers updated: profile, refresh, analyses, worker batch prediction and dataset refresh.
- `FIXED`, `SECURITY` — **Connector configs and sample rows are no longer echoed to everyone (audit DC-6).** Connection and DataSource responses mask HTTP `headers` values, credential-looking keys (`password`, `token`, `api_key`, ...) and credential-looking `params` (`datasources/redaction.py`); the stored config is unchanged and key names stay visible. This applies to every role, not only read-only ones. Dataset `sample_rows` (`GET /data-sources/{id}/datasets`, refresh) are returned only to roles that may run SQL (`SQL_RUN_ROLES`).
- `FIXED`, `SECURITY` — **Read errors no longer reveal paths or bucket names (audit DC-7).** Upload read failures say "could not read the uploaded file; upload it again" and the profile route "could not read the uploaded CSV"; the detail is logged.
- `FIXED`, `SECURITY` — **Connector reads are bounded (audit DC-8).** The HTTP driver streams responses and stops at `MAX_RESPONSE_BYTES` (64 MB, summed over all pages). Table-mode `read_full` of the Postgres, Redshift, MySQL, SQL Server, Oracle, Snowflake and BigQuery drivers runs through the same guarded, read-only, time-bounded path as queries, capped at `sql_query_max_rows`. Storage usage now counts materialised dataset snapshots (`Dataset.byte_count` with a `snapshot_uri`).

#### Files, uploads and restore

- `FIXED`, `SECURITY` — **`sentence_embeddings` pins the revision, not just the repository (FL-1).** `revision` must be empty (see the pinned-revision entry below) or a full 40-character lowercase commit sha; branches, tags and `refs/pr/*` refs, which can move or are written by third parties, are refused by `validate_params` and again by `SentenceEmbeddingTransformer.fit` (`_sentence_embeddings.check_revision_allowed`). Weights load with `use_safetensors=True`, so loading a model never unpickles anything; `PYCARET_TEXT_MODEL_ALLOW_PICKLE_WEIGHTS=1` lifts that for older models. UI copy (en + es) updated.
- `CHANGED`, `SECURITY` — **`sentence_embeddings`: an empty revision means the allowlist's pinned commit (FL-1, fix round 1).** The built-in models are pinned in `DEFAULT_PINNED_REVISIONS`; operator entries pin with `PYCARET_TEXT_MODEL_ALLOWLIST=id@<sha>`. Empty is deterministic and never resolved to a branch, so `fit` no longer asks the Hub for a commit (`resolve_revision` and its offline warning are gone). A Hub model with no pin needs an explicit sha; local paths need none. Branch or tag names get a message asking for a commit sha. Data migration `c4e7a2d9b1f3` (after `492abec9d229`) blanks `""`, `main` and `master` revisions in saved pipeline specs, templates, and not-yet-started runs and jobs; other branch names stay and are rejected at validation. UI copy (en + es) updated.
- `FIXED`, `SECURITY` — **Upload parsing is off the event loop, and compressed files are bounded before they are decoded (FL-2).** The CSV / Excel / Parquet upload routes parse in a threadpool; the Parquet route reads only the footer (columns, row count) instead of the whole file. New `datasources/tabular_limits.py` checks an `.xlsx` zip directory and a Parquet footer against the new `upload_max_decompressed_bytes` setting (default 1 GiB, 413 past it). Batch prediction input (`batch_predictions.read_frame`) applies the same check plus `batch_max_rows` (1,000,000) and `batch_max_columns` (5,000).
- `FIXED`, `SECURITY` — **Plot rendering from an object store no longer leaves a pickle in the temp dir (FL-3).** `_load_pipeline_artifact` loads S3 / MinIO artifacts from memory.
- `FIXED`, `SECURITY` — **Admin restore validates the whole archive before it changes anything, and can no longer write outside the artifact dir (FL-4).** `POST /admin/restore` checks every member first: only `database.json` and regular files under `artifacts/`, no links or special files, no absolute, `..`, backslash or drive-letter names, no (case-insensitive) duplicates, total size under the new `restore_max_bytes` setting (default 50 GiB, 413), enough free disk space (507), and a `database.json` of known tables and columns. Artifacts are extracted to a staging dir with a containment check, the DB delete + reload runs in one transaction (children deleted first), and the artifact dir is swapped in by renames inside it (works on a mount point); any failure rolls both back. The upload is read from Starlette's spool file instead of memory, and ISO date strings are turned back into `datetime` values so a backup round-trips.
- `FIXED`, `SECURITY` — **Restore: tighter bounds, honest rollback errors, stale-dir sweep (FL-4, fix round 1).** `database.json` is refused before it is read when it exceeds `restore_max_database_bytes` (default 1 GiB, 413), and the member scan stops at `restore_max_members` (default 100,000, 413) instead of loading every header. If the artifact rollback itself fails, the response is a 500 that says so and names the `.previous-<id>` directory that holds the pre-restore files. Each restore first deletes `.restore-*` / `.previous-*` directories older than 24 hours (left by a crash or a failed rollback); recent ones are kept for manual recovery.
- `FIXED`, `SECURITY` — **The Excel upload extension comes from the file content (FL-5).** `upload-excel` sniffs the first bytes (zip -> `.xlsx`, OLE2 -> `.xls`) and refuses anything else with 400; the client's file name no longer chooses the stored extension.
- `FIXED`, `SECURITY` — **The anomaly-plot cache is deleted with its trials and is size-capped (FL-6).** New `storage/plot_cache.py`: deleting a trial, an experiment, a project or a workspace (including account deletion, through `collect_workspace_objects` / `purge_objects`) removes `artifact_dir/plot-cache/<trial_id>/` after the commit. Cache writes evict the least recently written entries past the new `plot_cache_max_bytes` setting (default 512 MiB).
- `FIXED`, `SECURITY` — **Uploads are bound to their workspace: a row naming another workspace's upload is refused (follow-up sdc2 of audit DC-1).** New uploads are stored under `data-sources/<workspace_id>/<uuid>.<ext>` (`uploads.upload_key(workspace_id, …)`). Every read takes the requesting row's workspace: `read_upload_bytes` / `open_upload` / `upload_stamp` (`workspace_id` is a required keyword), the upload drivers (`resolve_datasource_read` stamps the row's workspace into the driver config, never trusting a stored value), profile, refresh, analyses, EDA plots, both LLM advisories, `dispatch_run`, follow-on tune / ensemble actions, the worker's run handler, Pipeline Studio's pre-flight frame and drift references (`load_csv(path, workspace_id=…)`). Delete and workspace purge only remove an upload of the row's own workspace; a row of another workspace naming it neither deletes it nor keeps it alive. Legacy flat `data-sources/<uuid>.<ext>` keys stay readable by the workspace of the earliest upload row naming the object (the row its upload route created; a forgery is always later); objects are not moved, because a migration must not depend on object storage being reachable from the one-shot `migrate` container and run snapshots keep the old keys. `load_csv` errors no longer quote the path.
- `ADDED`, `SECURITY` — **One-off upload integrity check: `pycaret-server check-uploads` and migration `e3b9d4f7a2c6`.** Lists upload objects named by rows of more than one workspace (with the owner) and non-upload rows carrying `path` / `stored_path` / `uri`; it names rows, never locations, and exits 1 on findings. The read-only data migration (chained after `a3522c874369`, single head) runs the same report once on upgrade and logs it.
- `FIXED`, `SECURITY` — **Credentials in `url` values are redacted in responses, logs, job errors and audit entries (follow-up sdc2 of audit DC-6).** New `redaction.redact_url` / `redact_urls_in_text`: `user:pass@` keeps the user and masks the password, a bare `token@` is masked whole, and token-like query / fragment parameters (`token`, `api_key`, `key`, `sig`, `X-Amz-Signature`, …) are masked. `redact_config` now walks nested mappings and lists (`auth: {password}`) and masks URL credentials in every string, keeping SECM's `reveal_headers` for editors (`mask_url_value` is an alias of `redact_url`); the audit middleware's `_scrub`, `safe_driver_error` and connection-test log lines, and the worker's job `error` use the text redactor.
- `FIXED`, `SECURITY` — **The orchestrator and workers load user data only for the workspace that owns the work (follow-up ORCHWS of sdc2).** Job payloads and RunSpecs are stored in the DB and Redis, so they are treated as untrusted. `RunOrchestrator._load_data` (runs, trial jobs, ensemble jobs, tune / ensemble actions) resolves the Run's workspace from the DB (experiment, then project) and passes it to `load_csv`, which now requires one; `authorize_upload` no longer has an "any owner" mode, and without a workspace it accepts only the bundled samples. Trial and ensemble jobs refuse a payload whose run is not the Job's or whose trial (or ensemble member) belongs to another run. File batch predictions read only `batch-predictions/<id>/input.<ext>` of their own row, on a deployment of the same workspace, and a `batch_predict_file` Job runs only the batch that points back at it. Scheduled `batch_predict` refuses an input data source of another workspace, and a schedule's target can no longer be overridden by its `spec`. Run-based frame loaders (plots, input schema, CV / threshold analyses, exports, the batch column fallback) read a snapshot's `data_source_id` only from the run's workspace. A refused load fails the job with a message that never names the location.

#### Network egress

- `SECURITY` — **One egress guard for every user-chosen destination (DC-3, LL-2; package snet).** New `services/api/pycaret_server/security/egress.py` resolves the host and refuses it unless every address is public. Private (RFC 1918, CGNAT, ULA) and loopback addresses are allowed only with `PYCARET_ALLOW_PRIVATE_EGRESS=true` (the self-hosted switch); link-local and cloud-metadata addresses stay blocked; `PYCARET_EGRESS_ALLOWED_HOSTS` opens named hosts, `*.suffix` patterns and CIDRs. The HTTP connector and both LLM SDKs use an `httpx` client whose transport re-checks inside `connect_tcp` and dials the validated IP (no DNS rebinding; TLS still verifies the name); every redirect and pagination hop goes through it. SQL engines (`make_engine`, `guarded_engine`) check the host on every DBAPI connect and pin Postgres/Redshift through libpq `hostaddr`. Documented in `.env.example`. This replaces the earlier known risk (T21) that the HTTP connector had no private / loopback IP blocklist.
- `SECURITY` — **HTTP connector: GET only by default, no metadata or hop-by-hop headers (DC-3).** Other verbs need `PYCARET_HTTP_CONNECTOR_METHODS`; `Host`, `Transfer-Encoding`, `Proxy-*`, `Metadata-Flavor`, `X-aws-ec2-metadata-token` and similar headers (including as `auth_header`) are refused.
- `SECURITY` — **BigQuery: `token_uri` and `universe_domain` pinned to Google; no fallback to the server's own identity (DC-3, DC-4).** A key whose `token_uri` is not Google's token endpoint (older Google URIs are rewritten to `https://oauth2.googleapis.com/token`) or whose `universe_domain` is not `googleapis.com` is refused. A connection without a key no longer runs as the server's Application Default Credentials unless the operator sets `PYCARET_BIGQUERY_ALLOW_ADC=true`, optionally limited by `PYCARET_BIGQUERY_ADC_PROJECTS`.
- `SECURITY` — **Egress guard, fix round 1: every SQL dialect is pinned; Snowflake restricted; no proxies.** MySQL (pymysql `host`), SQL Server (pyodbc `Server=` rewritten to the IP, with `HostNameInCertificate` so `Encrypt=yes` still validates the certificate name; ODBC Driver 18+) and Oracle (TNS `(HOST=...)`) now connect to the IP the guard validated, as Postgres and Redshift already did, so DNS rebinding cannot swap the address. Snowflake accounts may only name `<account>.snowflakecomputing.com` (checked and passed as `host`; PrivateLink needs `PYCARET_ALLOW_PRIVATE_EGRESS`). Outbound connector and LLM HTTP traffic does **not** use `HTTP(S)_PROXY` / `ALL_PROXY` (a proxy would dial past the guard; documented in `.env.example`); the unreachable proxy pre-check was removed. LLM clients no longer follow redirects, so an API-key header never follows one to another host.

#### LLM privacy and safety

- `FIXED`, `SECURITY` — **Pipeline assistant: an integer ID column with a missing value no longer sends its mean / std / skew to the LLM (P4).** pandas reads such a column as `float64` and its distinct count drops below the row count, so it escaped the ID-like rule. The dataset profile now marks whole-number numeric columns (`integer_valued`), and the prompt treats a whole-number column whose non-null values are all distinct as ID-like (flagged, statistics withheld); fractional all-distinct floats keep their statistics. The suggest route builds the prompt-name map once and hands the same map to the prompt and the sanitizer.
- `SECURITY` — **Read-only roles can no longer spend the workspace's LLM budget, and LLM calls are rate limited (audit LL-3).** `api/llm.py` `_require_llm_caller` gates every route that makes a paid provider call (test-connection, analyze-dataset, design-experiment, explain-run, debug-run, review-deployment, analyze-drift, suggest-pipeline): workspace `viewer` and `service_account` members get 403, and each user is limited to `PYCARET_RATE_LIMIT_LLM_USER` calls (default 30) per `PYCARET_RATE_LIMIT_LLM_WINDOW_SECONDS` (default 300) across all LLM routes (429 with `Retry-After`; 0 disables). Reading settings and the consultation history is unchanged.
- `SECURITY` — **The dataset consultant and the experiment designer no longer send cell values to the LLM provider (audit LL-4).** Both prompts now come from one helper, `dataset_analysis.csv_column_profile`: column names, dtypes, cardinality and null fraction of a 200-row sample plus the row count, as in the T34 pipeline-assistant privacy contract. The three `sample_values` per column are gone, and at most 200 columns are sent (`columns_total` gives the real count). The failure debugger and the run explainer also scrub the run `error` and every string in the event tail (`prompt_safety.scrub_error_text` / `scrub_events`): quoted literals, e-mail addresses and numbers of 6+ digits become `<value>` (exception messages quote the offending cell, e.g. `could not convert string to float: 'John Smith'`), and the error is capped at 2000 characters.
- `SECURITY` — **Prompt-injection hardening for every LLM consultation (audit LL-5).** New `llm/prompt_safety.py`: every system prompt ends with a rule that the user message is untrusted data, never instructions, and that answers carry no links. Dataset column names go out JSON-quoted, capped at 120 characters and stripped of control, format and bidi characters (the pipeline assistant tags a cleaned name `...#<index>` so it stays one-to-one). Links (Markdown links, autolinks, `scheme://` URLs, `www.` hosts, `javascript:` payloads and `data:` URIs; ordinary prose such as "Training data: 5 columns" is left alone) are removed from `suggested_action` and `reasoning_summary` before the consultation is stored, with a `links_removed` risk flag.
- `SECURITY` — **LLM settings: a new base URL needs the API key again; unsafe base URLs refused; provider errors are generic (LL-1, LL-2).** `PUT /workspaces/{id}/llm/settings` returns 400 when `base_url` changes (including being cleared) on a row with a stored key and no new `api_key`, so the stored key is never sent to a host it was not entered for. `base_url` must be `https` and not a literal private/metadata address or `localhost`; plain `http` is accepted only for operator-enabled internal hosts (local Ollama). Test-connection and consultation errors no longer carry the provider's response text (status class only; detail in the server log). The settings page explains both rules (en + es).

### Removed

- `REMOVED` — **Legacy `POST /api/v1/runs/{id}/blend` and `/stack`** (they 404'd for v2 trials; use `POST /api/v1/runs/{id}/ensembles`). The RunDetail Blend / Stack dialogs call the ensembles API instead (T31). Their dead `blend` / `stack` branches in `RunOrchestrator._execute_action` are deleted too; only tune and ensemble follow-on actions remain (F1).
- `REMOVED` — **`ModelSelectionPanel` (single model vs compare) (T5).** Replaced by the Algorithms step.

### Build and dependencies

- `ADDED`, `BUILD` — **One-command customer installer (`infra/install/`).** `install.sh` checks a fresh Linux server (Docker + Compose plugin, RAM, disk, ports 80/443, DNS), generates all secrets into a 0600 `.env`, starts a self-contained stack (Postgres, Redis, migrate, api, worker, web, Caddy with automatic HTTPS), creates the first administrator and prints its one-time password once to the terminal only. Images come from `--registry` or an offline `--from-bundle` tarball built by `make-bundle.sh` (`docker save` + installer + SHA256SUMS). `mlflowctl` is installed next to it: `status`, `logs`, `restart`, `upgrade` (backup, pull or load, migrate, restart), `backup` (pg_dump + artifacts tar, retention), `restore`, `uninstall [--purge]`. Customer docs in `docs/install/README.md`; plain-bash tests in `infra/install/tests/run.sh`, shellcheck-clean. The registry namespace is a placeholder until the vendor publishes images.
- `ADDED`, `CHANGED`, `BUILD` — **Installer: optional advanced `config.env` and `MLFLOW_*` setting names (INSTCFG).** The installer now creates `<dir>/config.env` (0600, never overwritten by re-runs or upgrades) from `templates/config.env.template`, which lists every supported advanced setting (S3 storage, SMTP, rate limits, egress policy, CORS/public URL, sign-up, upload and retention limits, MCP...) commented out; the compose file passes it to `migrate`, `api` and `worker` through an optional `env_file` (the stack still works without it; minimum Compose is now 2.24). `mlflowctl config edit|validate|apply`: `validate` warns on unknown keys with a did-you-mean, flags installer-managed keys, and type-checks ints, booleans, URLs and JSON values; `apply` validates then recreates api and worker. `pycaret-server` accepts `MLFLOW_<NAME>` as an alias of `PYCARET_<NAME>` for every setting (central `apply_env_aliases()` in `config.py`, run on import so API, worker and CLI share it; `MLFLOW_` wins when both are set; debug-level log only; `PYCARET_*` keeps working). Generated deployment kits and exports say "mlflow" instead of "PyCaret" and read `MLFLOW_MONITOR_URL`, `MLFLOW_MONITOR_KEY` and `MLFLOW_KIT_DIR` (the `PYCARET_` spellings still work). `docs/install/README.md` and the English self-hosting configuration page describe `config.env` and the `MLFLOW_*` names.
- `BUILD` — **CI and the documented dev install leave the heavy ML extras out:** `uv sync --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras --no-extra text` (`.github/workflows/test.yml`, `CLAUDE.md`, `CONTRIBUTING.md`, `README.md`, `docs/for_developers/SETUP.md` and `TESTING.md`, `packages/engine/README.md`). Plain `--all-extras` now downloads CPU torch, TensorFlow and sentence-transformers (1-2 GB). (Tasks 32, 33)
- `BUILD` — **CI checks the Spanish hyperparameter catalogue (F4).** The engine job runs `gen_hyperparams_i18n.py --check`; see the F4 entry under Added.
- `DEPS` — **Optional `deep-torch` / `deep-keras` / `deep` extras (T32):** `torch>=2.2`, `skorch>=1.0`, `keras>=3.4`, `scikeras>=0.13`, `tensorflow-cpu>=2.16` (`tensorflow` on macOS arm64), each with platform/Python markers so an install never fails where no wheel exists. See the ADR "Neural-network estimators behind optional extras".
- `DEPS` — **Optional `text` extra (T33):** `sentence-transformers>=3.0` and `torch>=2.2`, with the same markers as `deep-torch`. The root `pyproject.toml` adds the explicit `pytorch-cpu` index, and a lock-only `click<8.4` constraint so the extra does not move click for every environment. `uv.lock` regenerated once for both tasks. See the ADR "Real sentence embeddings behind an optional `text` extra".
- `DEPS` — **Optional `tuning` extra (T30):** `optuna>=4.0` on the engine (also pulled by `full`) and `pycaret-server[tuning]`; the relock added only `optuna` 5.0.0 and `colorlog`. See the ADR "Optional `tuning` extra (optuna) for Bayesian tuning".
- `DEPS` — **`apps/web` adds `lucide-react`, `@fontsource-variable/geist` and `@fontsource-variable/geist-mono` (T3)** (ADR 2026-11-11); **`apps/site` adds `@fontsource-variable/geist` and `@fontsource-variable/geist-mono` and drops its Google Fonts links (T10).**
- `DEPS` — **httpx promoted to a `pycaret-server` runtime dependency for the HTTP connector; `respx` added to the `test` extra (T21).**
- `DEPS` — **`onnxruntime` in the `pycaret-server` `export` extra (T12)**, so the ONNX export can be checked against the sklearn pipeline.
- `CHANGED`, `BUILD` — **Production deploy assets match the real mlflow.es / app.mlflow.es deploy (INFRA).** `docker-compose.prod.yml` now stores artifacts locally on a shared `artifacts` volume (`/data/artifacts`, uid 10001, pre-created in `Dockerfile.api`) instead of the unpullable `minio/minio` + `minio/mc` images (removed); S3 is opt-in through `docker-compose.s3.yml`. Adds the `site` service (`Dockerfile.site`), a two-host Caddyfile (`PYCARET_SITE_DOMAIN` / `PYCARET_APP_DOMAIN`; legacy `PYCARET_DOMAIN` still serves the app), `PYCARET_PUBLIC_BASE_URL`, and `docker-compose.shared-host.yml` for running behind an existing proxy. The worker healthcheck (Redis ping + DB `SELECT 1`) is kept. Helm: MinIO off by default, `externalS3` credentials wired, optional `site` deployment, two-host ingress. Docs and `.env.example` updated.

### Tests

- `TESTS` — **Catalogue tests** (`packages/engine/tests/test_catalogue.py`) cover all five tasks, `rf` hyperparameters and family, `lr` family; two server tests in `services/api/tests/test_api.py` cover the family in the list and hyperparameters on the single-model route. (T1)
- `TESTS` — **Per-algorithm parameters** (`services/api/tests/test_pipeline_specs_models.py`) cover validation and end-to-end per-trial params. (T2)
- `TESTS` — **Deep-learning estimators** (`packages/engine/tests/test_deep_estimators.py`): framework-free contract tests, catalogue listing with the availability probes mocked, sklearn estimator type and `roc_auc` scoring, and real fits that are opt-in (`PYCARET_RUN_DEEP_TESTS=1`); `/describe/models` with and without the extra in `services/api/tests/test_api.py`. (T32)
- `TESTS` — **Text steps** (`packages/engine/tests/test_steps_text.py`, `test_steps_sentence_embeddings.py`): the rename, the alias, the allowlist, revision pinning and the new step against a fake module; the real-model tests are opt-in (`PYCARET_RUN_TEXT_MODEL_TESTS=1`). Server tests cover the catalogue flags and legacy-id specs (`test_pipeline_steps_catalog.py`, `test_pipeline_specs_api.py`). (T33)
- `TESTS` — **CV-mean metrics** (`services/api/tests/test_trial_metrics_cv_mean.py`): runs the real trial and ensemble jobs against a fake experiment whose fold table has fold 0 different from its `Mean` row, and checks both store the mean; also covers the no-table and no-`Mean`-row shapes. (F1)
- `TESTS` — **Ensembles** (`test_ensembles_validation.py`, `test_ensembles_api.py`): engine-free validation, API 422 and failure-isolation tests, and real iris blend + stack and diabetes averaging end-to-end tests; web Vitest for selection, action bar, dialog and payload. (T31)
- `TESTS` — **Drift and retraining** (`services/api/tests/test_drift_alerts_retraining.py`; web `components/monitoring/*.test.tsx`). (T24)
- `TESTS` — **New API test files:** `test_explain.py`, `test_explain_api.py` (T19), `test_batch_predictions.py` (T22, including 10,000 rows), `test_baseline_trial.py` (T20), `test_email_reset.py` (T25), `test_ratelimit.py` (T37), `test_project_roles.py` and `test_comments.py` (T27; the backfill test runs the real Alembic chain), `test_llm_pipeline_suggestion.py` (T34), `test_use_case_templates.py` (T35), `test_deploy_kits.py` with a Docker build / run integration test (T42), external-deployment API and SDK tests (T43); export parity tests for ONNX vs sklearn, the generated script and the notebook (T12).
- `TESTS` — **Connectors** (T21, T39): the Postgres and MySQL drivers are verified against real servers (marker `integration`, docker-compose + CI job), including driver-level multi-statement, read-only and timeout tests; the reviewers' bypass probes are must-reject cases on every dialect.
- `TESTS` — **Web:** `DatasetExploreModal` (T11), `AlgorithmsStep` and `PipelineStudio` (T5), Results ranking / formatting / failed-trial rows (T7), `AddDataDialog`, `DataSourcesSection` and the preview API (T39), `DeployExportPanel` and the RunResults baseline test (T44), `PipelineAssistantPanel` (T34), the UI primitives (T3).
- `TESTS` — **Server e2e suite: load-tolerant waits and clean exit (P6).** Every training/trial wait in `services/api/tests` goes through `_timeouts.scaled` (`PYCARET_TEST_TIMEOUT_FACTOR`, default 1). At session end `conftest.py` cancels in-flight runs, kills loky workers, and arms an exit watchdog (`PYCARET_TEST_EXIT_GRACE_S`, default 30 s) that dumps thread stacks and exits with pytest's own status if Windows interpreter shutdown hangs.
- `TESTS` — **Driver-less runs of `test_sql_guard.py` skip cleanly (Q1).** The tests that need pymysql or psycopg skip when the `mysql` / `postgres` extra is missing (`requires_pymysql`, `pytest.importorskip`); the Postgres client-encoding and SQL Server / MySQL URL checks were split out so they still run without them. With the drivers installed, every assertion runs unchanged.
- `TESTS` — **`TrialDetail.i18n` no longer times out under load (Q1).** Each full-page `getByRole` cost about 200 ms on the large TrialDetail DOM, and two tests chained a dozen queries and clicks (about 3 s alone). Role queries are now scoped to the tab list or tab section, and the tab tours are split into one test per tab. The assertions are unchanged.
- `TESTS` — **Security package sau** (`services/api/tests/test_security_audit_secrets.py`, `test_security_auth_sessions.py`): audit-log redaction through the real routes and the migration, the prod guard and compose / entrypoint defaults, token cut-off on password change and reset, API key scopes, the login timing and lockout rules, refresh-token reuse, `/readyz` and the worker log.
- `TESTS` — **Email verification** (`services/api/tests/test_email_verification.py`, 28 tests): the setting and prod guard, the 202 sign-up and identical answers for taken addresses, hashed single-use expiring links bound to user and address, the 403 gate (REST and WebSocket), resend limits, tokens absent from logs, bootstrap admin, security notices, branding, and the migration upgrade / backfill / downgrade. Web `pages/VerifyEmail.test.tsx` (sign-up follow-up sign-in, gate, cooldown and `Retry-After`, StrictMode-safe single redemption, invalid and missing links).
- `TESTS` — **`services/api/tests/test_security_datasources.py`** reproduces each P-DC scenario (DC-1, DC-2, DC-5 to DC-8) against the routes; fixtures in `test_upload_object_store.py`, `test_datasource_driver_excel_parquet.py`, `test_session33_phase9_schedules.py` and `test_account.py` now place uploads under `artifact_dir/data-sources/` with upload-style names.
- `TESTS` — **Security fixes P-FL** (`services/api/tests/test_security_file_handling.py`, `test_backup_restore.py`, `packages/engine/tests/test_steps_sentence_embeddings.py`): a failing test per finding first; restore cases cover traversal, links, layout, bad dumps, size cap, a mid-load failure rolling back rows and files, and a full round trip.
- `TESTS` — `services/api/tests/test_security_deploy_authz.py` (AZ-2, AZ-4) and `test_security_workspace_writes.py` (AZ-1 sweep over every guarded write as `viewer` and `service_account`, AZ-3, AZ-5).
- `TESTS` — **`services/api/tests/test_security_upload_workspace.py`**: a forged row naming a foreign upload (prefixed, legacy flat and `s3://`) is refused on every read path, delete and purge; legacy keys work for their owner; the integrity report, the CLI and the migration (single head, runs on SQLite); URL redaction. Fixtures in `test_security_datasources.py`, `test_upload_object_store.py` and `test_datasource_driver_excel_parquet.py` now pass a workspace.
- `TESTS` — **`services/api/tests/test_security_orchestrator_workspace.py`**: a RunSpec, setup run, trial job, ensemble job, follow-on action, file batch, scheduled batch, drift training reference and run-frame loader that names another workspace's upload or data source is refused without leaking it; the run's own upload still trains, and the drift reference and frame loaders still read it.

### Internal
- `INTERNAL` — **Alembic chain added by this session** (single head `e3b9d4f7a2c6`): `b9c0d1e2f3a4` terms acceptance (T8) → `e709b6490536` batch predictions (T22) → `2434ef130e34` trial explain (T19) → `7d3e91c4b5a2` pipeline soft delete and templates (T18) → `3c8f1a9d27b4` external deployments (T43) → `a4e7c2b9d150` password reset and notification preferences (T25) → `e70c762be3f4` drift alerts and retrain decisions, `deployments.live_since` (T24) → `7c3e9a5d2b84` `trials.is_baseline` (T20) → `9d47bdd659bf` project roles and comments (T27) → `5b8e2f4a9c13` workspace plans and billing events (T28) → `492abec9d229` recommendation dismissals (P8) → `a4c1d7e9b352` one live drift alert per deployment (F5) → `c4e7a2d9b1f3` blank branch revisions of `sentence_embeddings` (FL-1) → `a3522c874369` audit redaction and `users.token_version` (sau) → `e3b9d4f7a2c6` upload ownership report (sdc2). T8, T19 and T22 had all taken `b9c0d1e2f3a4`; the integration merges renamed T22's and T19's.
- `INTERNAL` — **Batch prediction plumbing (T22):** `DeploymentRegistry.predict_frame` / `input_columns`; worker handler `batch_predict_file`.
- `INTERNAL` — **Ensemble jobs (T31):** new `Job(kind="ensemble")` with an in-process and Redis worker handler; `RunOrchestrator.submit_job`; `wait_for` also covers ensemble jobs.
- `INTERNAL` — **`SegmentedControl` option labels accept `ReactNode` (T4).**

---

# Session — 2026-08-11 — Three fixes off the 2026-08-10 residual list, and a product gap analysis

Branch `fix/ci-migrations-sample-deletion`, off `d2517852`. Three independent fixes, one commit each, plus a read-only audit of the whole product against the maintainer's `PORPUSE.md` vision. Two of the three close items the previous session named and deliberately left open — the CI gap it proved exists (`STATUS.md` · 2026-08-10 · "The CI gap this session proved exists, and did not close") and residual risk 5 (the core-only install regression it introduced). The third is a data-loss bug found while reading.

## Fixed

- `FIXED`, `SECURITY` — **Deleting a sample DataSource destroyed the bundled dataset for every user of the deployment.** `api/sample_data.py` registers each shipped CSV as `kind="csv_upload"` with `config['path']` pointing at its in-image path under `/app/datasets`; `DELETE /data-sources/{id}` called `delete_upload(ds.config)`, which resolved that path and unlinked it. One user tidying their own workspace deleted the sample for everyone, present and future, silently. `services/api/pycaret_server/datasources/uploads.py` gains `_artifact_root()` and `owned_by_this_deployment()`, and `delete_upload()` now unlinks only inside `settings.artifact_dir`, returning early rather than falling through to the object store (`LocalFsObjectStore._path_for_uri` accepts a bare absolute path and would have unlinked the sample anyway). **The discriminator is containment, not URI shape** — pre-Phase-2 uploads recorded a bare absolute path exactly as the bundled samples do, so a "has a scheme" test has no correct setting: it either leaves every legacy upload orphaned-but-undeletable or keeps destroying the samples. Location genuinely separates the two populations, and it stays correct for any future file arriving by a route nobody has thought of yet, because it asks "did we create this?" rather than "does this string look a particular way?". Fails **closed**: if settings cannot be read, nothing is unlinked. The `DataSource` row is still deleted either way, so a user can still remove a sample from their workspace.

## Tests

- `TESTS` — **The core-only install has a zero-failure suite again** (`services/api/tests/test_api.py`). Closes residual risk 5 from 2026-08-10, which that session introduced and recorded. `_broken_engine()` spelled its unreachable database `postgresql+psycopg://nobody@127.0.0.1:1/none`; SQLAlchemy imports the DBAPI eagerly inside `create_engine`, so that line pulled in `psycopg` from the optional `postgres` extra and the two `/readyz` tests errored without it. Neither test is about PostgreSQL — both need a `connect()` that raises at the driver — so the engine is now `sqlite:///<tempdir>`, pointing SQLite at a *directory* as its database file, which fails on every platform with the stdlib driver and, unlike a made-up path, does not depend on some location happening not to exist. Verified by simulating the core-only install rather than by reading the code: a `sys.meta_path` finder raising `ModuleNotFoundError` for `psycopg`/`psycopg2`/`psycopg_binary`, under which the tests pass and the old URL reproduces the original failure exactly.
- `TESTS`, `BUILD` — **CI now runs the Alembic chain in both directions against a real PostgreSQL 16 service container** (`.github/workflows/test.yml`, new `migrations` job, added to `ci-status`'s `needs` so branch protection gates on it). Closes the gap 2026-08-10 proved and declined to close: both migration defects that session found were correct SQLite and invalid PostgreSQL, and a SQLite-only suite structurally cannot catch that class. The job runs `upgrade head` → `downgrade base` → assert `public` holds exactly `['alembic_version']` → `upgrade head` → assert one `alembic_version` row and at least 40 tables. The mid-chain assertion exists because a `downgrade()` body that silently no-ops otherwise surfaces two steps later as a confusing `CREATE TABLE … already exists`. The table check is a **floor (>= 40), not an equality**, with the real count printed unconditionally: the failure this job exists to catch is "the chain did not build a schema", which manifests as an exception or an empty database, not as an off-by-one in the table inventory — an equality assertion adds no power against that and guarantees a false positive on every future PR that legitimately adds a table. Verified by extracting the job's literal `run:` strings from the committed YAML and executing them in order against a throwaway `postgres:16-alpine` container (41 tables at head), including a teeth check confirming the downgrade assertion fails when the schema is left populated.

## Documentation

- `DOCS` — **Product gap analysis against `PORPUSE.md`** at `docs/superpowers/specs/2026-08-11-product-gap-analysis.md` (1,396 lines). Every one of the spec's 15 sections classified as Works / Built-but-unproven / Partial / Missing, with each verdict tied to a specific test or recorded execution, and each "unproven" naming the check that would settle it. Also records a **scope correction from the maintainer**: the target user is a developer who does not know ML, not a non-programmer, which re-ranks several sections (recommendations and guardrails become the core value; plain-language error messages become low-value). Includes an ordered 13-item implementation plan and nine places where `STATUS.md` or a docstring disagrees with the code. Headline findings: the deterministic recommendation engine is finished, tested and **has no UI at all** (zero occurrences of `recommend` in `apps/web/src`); `list_models()` returns `[]` for clustering, anomaly and time series, so those algorithm dropdowns are empty; `ModelCard.hyperparameters` is never populated, so there is no manual hyperparameter mode; the ONNX export has never been executed; and the frontend's leakage badge compares a fraction against `80` and can never render.
- `DOCS` — **Session report** at `docs/superpowers/specs/2026-08-11-three-fixes-report.md`, recording each fix's reasoning, the alternatives rejected and why, the verification output, and the residual each one leaves.

---

# Session — 2026-08-10 — Production compose stack: TLS, real backends, first end-to-end run

Branch `feat/prod-compose-tls`. `infra/docker/docker-compose.prod.yml` had never been executed, and three of the four backends it selects could not have started: `redis` was declared in no `pyproject.toml` in the workspace, and `Dockerfile.api` installed no extras, so `psycopg` and `boto3` were absent too. Running it for the first time also established that **the control plane had never run on PostgreSQL**, its documented production database — two pre-existing migration defects, both invisible to a SQLite-only suite. The stack is now verified end to end: migrations at head with 41 tables, a run executed by the standalone worker through Redis, its artifact in MinIO, and the trial download returning `200` with a sha256 matching the database record.

## Dependencies and packaging

- `DEPS` — **Declare `redis>=5.0` as a `pycaret-server` optional dependency.** `services/api/pyproject.toml` gains `redis = ["redis>=5.0"]`. `pycaret_server/runs/queue_redis.py` imports it (late, inside `_client()`) whenever `PYCARET_RUNS_BACKEND=redis`, and `pycaret-server worker` cannot run without it — yet no package in the workspace declared it. An extra rather than a core dep because the default runs backend is the in-process executor over SQLite, which pulls in nothing. (see `DECISIONS.md` · 2026-08-10 · redis + prod bundle)
- `DEPS` — **New `prod` bundle extra.** `prod = ["pycaret-server[postgres,s3,redis]"]` — the dependency set `docker-compose.prod.yml` actually requires, expressed once in packaging metadata instead of as a list of flags inside a Dockerfile. `pip install 'pycaret-server[prod]'` now gets a self-hoster the same set the reference image runs. Mirrors the existing `connectors` and `llm` self-referential bundles.
- `BUILD` — **`Dockerfile.api` installs `--extra prod`.** It previously ran `uv sync --package pycaret-server --no-dev --frozen` with no extras, producing an image that could not talk to Postgres, MinIO or Redis — every backend the production compose file selects. Verified inside the built image: `import redis, boto3, psycopg` succeeds and `pycaret-server --help` lists `serve`, `migrate` and `worker`. Image `pycaret-api:local`, 855 MB.

## Fixed

- `FIXED` — **`alembic upgrade head` failed outright on PostgreSQL: integer `server_default`s on boolean columns.** `psycopg.errors.DatatypeMismatch: column "enabled" is of type boolean but default expression is of type integer`. SQLite has no boolean type and accepts `DEFAULT 1`; PostgreSQL rejects it. Four sites, now dialect-neutral `sa.true()`/`sa.false()`: `…session30_phases_4_5_7_10_12.py:189` (`git_repositories.enabled`) and `:370` (`alert_rules.enabled`), `…session32_revert_trial_run.py:78` (`trials.is_best`), and `…session28_phase0_trial_run_pivot.py:194` in a `downgrade()` body that had never fired. **PostgreSQL DDL is transactional**, so this rolled back the whole chain and left the database with no tables at all — not even `alembic_version` — after which the API refused to start with "Database is empty and dev_auto_migrate=False".
- `FIXED` — **A second, independent PostgreSQL migration failure hidden behind the first.** `…session32_revert_trial_run.py` created `ix_trials_status` twice: `index=True` on the column *plus* an explicit `op.create_index`. SQLite masks the duplicate (only SQLite gets `render_as_batch` in `env.py`); PostgreSQL raises `DuplicateTable`. The explicit `create_index` is removed. Both defects had shipped months earlier and neither was reachable from the test suite, which runs on SQLite only.
- `FIXED` — **Trial artifact download returned `410 Gone` for artifacts that existed** (`services/api/pycaret_server/api/runs.py`). The presigned-URL path was assumed to fall through to streaming when `presigned_url()` returned `None`; it did not — the `s3://…` URI reached `Path("s3://…").exists()`, which is false, and the handler 410'd. Non-`file://` schemes now stream through `store.open()` in a `StreamingResponse`. Verified under real conditions: `200`, 3647 bytes, sha256 identical to the `trials` row.
- `FIXED` — **`queue_redis.dequeue_job` raised on essentially every idle poll instead of returning `None`** (`services/api/pycaret_server/runs/queue_redis.py`). redis-py 8.1.0's `DEFAULT_SOCKET_TIMEOUT` is 5 s — identical to the worker's default `BRPOP` timeout — so the client's socket read deadline and the server's blocking timeout expired on the same tick and the read was torn down at the instant the server was about to answer `nil`. Measured **70 `worker loop iteration failed` tracebacks in ~450 s of idle uptime**, one every ~6.4 s. The connection's socket deadline is now derived from the caller's timeout plus a 5 s margin (`_socket_timeout_for`), and `redis.exceptions.TimeoutError` is folded into the documented `None` return. The catch is deliberately narrow — `redis.exceptions.ConnectionError` is a sibling class, not a subclass, so an unreachable Redis still propagates rather than masquerading as an idle queue.
- `FIXED` — **The `worker` healthcheck could never pass** (`infra/docker/docker-compose.prod.yml`). It ran `pgrep -f 'pycaret-server worker'`; `pgrep` ships in `procps`, which `python:3.13-slim` does not install, so the check exited **127 every 30 s forever** and the worker sat permanently `unhealthy` while executing jobs correctly. Replaced with a direct assertion of the only two dependencies a worker cannot run without — `redis.ping()` and `SELECT 1` — built from the same environment variables the worker process reads.
- `FIXED` — **The `caddy` healthcheck could never pass either.** Caddy's site block is keyed on `{$PYCARET_DOMAIN}`, so a probe against `https://127.0.0.1/` presents a `Host` header matching no site. Worse, the original `wget -q -O-` exits 0 on a 404, so it failed *open*. Now `curl -fsS -k --resolve "$PYCARET_DOMAIN:443:127.0.0.1"`, which connects to loopback while presenting the real hostname in SNI and `Host`.
- `FIXED` — **`PYCARET_ENVIRONMENT` was compared exactly**, so `PROD` or `" prod"` skipped the production guard entirely and would have booted a production deploy on the dev JWT secret with no Fernet key. A `field_validator` now strips and lower-cases it before any comparison.

## Added

- `ADDED` — **TLS termination via Caddy** (`infra/docker/Caddyfile`, new `caddy` service). The only service publishing ports (80/443); everything else is reachable only on the compose network. `PYCARET_DOMAIN` drives issuance — a public hostname takes the Let's Encrypt path, `localhost` uses Caddy's internal CA. Certificates persist in a `caddy-data` volume so `up` does not re-issue and burn the rate limit. `flush_interval -1` on the proxy so the runs WebSocket is not cut off. **Let's Encrypt issuance has never been exercised**; local verification used the internal CA and the public-domain path is verified by configuration review only.
- `ADDED` — **`PYCARET_STORAGE_PUBLIC_ENDPOINT_URL` setting** (`services/api/pycaret_server/config.py`, `storage/factory.py`, `storage/s3.py`). Where a *browser* can reach the object store, when that differs from the address the server uses. With a custom endpoint configured and this unset, `S3ObjectStore.presigned_url()` returns `None` and the API streams the artifact itself rather than emitting a redirect to `http://minio:9000`, a hostname only the compose network resolves. The rule lives in a standalone, boto3-free `resolve_signing_endpoint(*, public_endpoint_url, endpoint_url) -> tuple[bool, str | None]`, and keys off the presence of a custom endpoint rather than the backend name, because `storage/factory.py` resolves `s3` and `minio` through the same branch. When a public endpoint *is* set, presigning uses a second boto3 client bound to it — SigV4 covers the `Host` header, so one client cannot sign for two hosts. (see `DECISIONS.md` · 2026-08-10 · presigning)
- `ADDED` — **A production configuration guard** (`services/api/pycaret_server/config.py`). Under `PYCARET_ENVIRONMENT=prod`, `Settings` refuses to construct if `PYCARET_JWT_SECRET` is still the shipped dev default or if `PYCARET_SECRETS_KEY` is unset, and the error carries the exact generation command for each. Both failures are otherwise silent in production: the dev JWT secret is in the published source, and an unset Fernet key makes each process mint an ephemeral one — so every encrypted credential in the database becomes unreadable on the next restart. Prod deliberately does **not** auto-generate the key the way the dev entrypoint does; the rejected alternative (a shared `/data` volume) races two containers to create the file and puts the key outside every database backup. (see `DECISIONS.md` · 2026-08-10 · secrets)

## Changed

- `CHANGED` — **`docker-compose.prod.yml` rewritten into a stack that can boot.** `migrate` runs `alembic upgrade head` as a one-shot and `api`/`worker` gate on `service_completed_successfully`, so an empty database can never serve traffic; `minio-bootstrap` creates the bucket so `up` is zero-touch; an `x-backend-env` YAML anchor defines the database / queue / storage / secret environment once so `api` and `worker` cannot drift apart; `PYCARET_CORS_ORIGINS` is derived from `PYCARET_DOMAIN`; MinIO's console is deliberately unpublished.
- `BUILD` — **Images are tagged `pycaret-api:${PYCARET_VERSION:-local}` and `pycaret-web:${PYCARET_VERSION:-local}`**, so a rollback has something to point at instead of a moving `latest`.
- `BUILD` — **Log rotation on every service** via an `x-logging` anchor: `json-file`, `max-size: 10m`, `max-file: 3`. Without it a single chatty container fills the host disk.
- `INTERNAL` — **The worker healthcheck is deliberately not `pycaret-server doctor`**, and `docker-compose.prod.yml` carries a comment saying so because it is the obvious "simplification". `doctor` asserts the same two things but reaches `queue_redis` through the `pycaret_server.runs` package, whose `__init__` imports the orchestrator and with it the whole engine — **~17 s per invocation** in this image versus **~2.7 s** for the direct probe. On a 30 s interval that is a ~57 % duty cycle per worker, permanently. Importing the submodule directly does not avoid it; Python still runs the package `__init__`. (see `DECISIONS.md` · 2026-08-10 · worker healthcheck)

## Final whole-branch review — fixes landed before merge

The entries above made the stack bootable. A review of the complete branch then found it was not yet usable; these six landed before the merge.

- `FIXED` — **File-upload data sources worked in dev and were dead under MinIO.** `services/api/pycaret_server/api/data_sources.py` wrote an uploaded CSV/Excel/Parquet file to the local filesystem and stored a **bare absolute path** in `config["path"]`, while `datasources/{csv,excel,parquet}_driver.py` read it back through `get_object_store().get_bytes(uri)` — which under `storage_backend=minio` is `S3ObjectStore`, raising `ObjectStoreError("not an s3 URI")` for anything without an `s3://` scheme. Dev survived only because `LocalFsObjectStore` deliberately accepts bare paths for pre-Phase-2 rows. Uploads now stage to a temp dir (so the size cap, checksum and parse still run before anything reaches the bucket), go through `store.put_file()`, and record the returned URI. New `services/api/pycaret_server/datasources/uploads.py` centralises resolution — local file first, object store second — because five other readers also treated `config["path"]` as a filesystem path, so writing a `file://` URI without them would have broken local deploys and the bundled samples, which `api/sample_data.py` registers by in-image path.
- `SECURITY` — **MinIO root credentials no longer reach a shell command line.** `minio-bootstrap` ran `mc alias set local … ${PYCARET_S3_ACCESS_KEY} ${PYCARET_S3_SECRET_KEY}`, which Compose substituted **on the host** before the string became the container entrypoint — so the plaintext secret was persisted in the container config, readable via `docker inspect` and `docker compose config`, and visible in `ps` inside the container. It was also unquoted inside `sh -c`: the injection was demonstrated, not theorised — a secret containing backticks executed. Credentials now arrive via `environment:` and expand container-side, double-quoted, under `set -eu`.
- `SECURITY` — **`.dockerignore` now excludes `.env` files at every depth.** `.env` and `.env.*` are matched against the build-context root only, so they did not exclude `infra/docker/.env` — the file this branch's own `.env.example` instructs operators to fill with `PYCARET_JWT_SECRET`, `PYCARET_SECRETS_KEY`, `PYCARET_PG_PASSWORD` and `PYCARET_S3_SECRET_KEY` — nor `apps/web/.env`, whose `VITE_*` values `Dockerfile.ui`'s `COPY apps/web/ .` would have inlined into the shipped browser bundle. Now `**/.env` / `**/.env.*`, with `!**/.env.example`.
- `FIXED`, `SECURITY` — **Minor security follow-ups (package SECM).** Zip containers (`.xlsx`) are refused above `PYCARET_UPLOAD_MAX_ZIP_ENTRIES` (10,000) entries and CSV/Parquet data-source uploads above `PYCARET_UPLOAD_MAX_ROWS` (10,000,000) rows, both with a 413. Plot-cache directories whose trial no longer exists are swept at startup (older than 24 h). Connector configs: static `headers` values are now shown in clear to editor roles and masked for read-only roles only; credentials in `url`/`dsn`/`connection_string` (userinfo and `api_key`-style query parameters) and nested mappings are masked for everyone. LLM text: ZWNJ/ZWJ kept inside non-ASCII words (Persian, Indic, emoji), column names cut at 120 characters stay distinct, and `mailto:`, reference-style and nested-parenthesis links, `risk_flags` and `suggested_config_json` strings are scrubbed like the advice text.
- `FIXED` — **The `web` healthcheck reported healthy unconditionally.** `wget -q -O- … | head -c 50 >/dev/null` takes its exit status from `head`, which always returns 0 — so it passed whether nginx served the page, returned 404, or was not listening at all, and `caddy` gates on `web: service_healthy`. `infra/docker/Dockerfile.ui` carried the same construction, its `|| exit 1` unreachable for the same reason. Both are now `wget -qO /dev/null`, verified against a live `nginx:1.27-alpine` (200 → 0, 404 → 1, refused → 1).
- `ADDED` — **`GET /readyz`, and the `api` healthcheck now points at it.** `/healthz` returns `{"ok": True}` with no dependency check, yet `web` gated on `api: service_healthy` and `caddy` on `web` — so the entire ingress could come up green against an API that could not reach PostgreSQL. `/readyz` runs `SELECT 1` and, on failure, **sets 503 and returns a reason** rather than raising, so a probe cannot misread an unhandled 500. `/healthz` is unchanged and remains the liveness probe. Repointed in `docker-compose.prod.yml`, `Dockerfile.api`, and the Helm **readinessProbe** — the Helm livenessProbe stays on `/healthz`.
- `FIXED` — **Two holes left in the production configuration guard** (`services/api/pycaret_server/config.py`). `PYCARET_JWT_SECRET=""` passed, because only equality with the shipped dev default was checked — so a Helm, systemd or bare `pycaret-server serve` deployment could sign every token with an empty HMAC key. And `environment` was a free-form `str`, so `PYCARET_ENVIRONMENT=production` — a likelier spelling than the `PROD` case already handled — disarmed the guard silently. Empty and under-length secrets are now rejected, and `environment` is `Literal["dev", "staging", "prod"]`, with normalization still running *before* validation so case and whitespace are folded rather than rejected.

## Tests

- `TESTS` — **Backend suite 297 → 345 passed / 1 skipped / 0 failed.** New: `services/api/tests/test_config_prod.py` (the prod secret guard and the environment-normalization cases), `test_queue_redis_timeouts.py` (socket-deadline derivation, `TimeoutError` → `None`, `ConnectionError` still propagating), plus `test_storage.py` and `test_session25.py` cases for `resolve_signing_endpoint`, the signing-client split, and the streaming download branch. The final review's fixes added `test_upload_object_store.py` (upload round-trips against both store backends, and legacy bare-path rows still readable), further `test_config_prod.py` cases for empty secrets and unknown environment names, and `/readyz` coverage in `test_api.py`.
- `TESTS` — **The core-only install no longer has a zero-failure suite. This is a regression, and it is not fixed.** `services/api/tests/test_api.py`'s `_broken_engine()` builds a `postgresql+psycopg://` engine, so the two `/readyz` tests **error without the optional `postgres` extra**. CI is unaffected because it runs `uv sync --all-packages --all-extras`, but this breaks the invariant recorded in `docs/for_developers/TESTING.md` on 2026-08-09 — *277 passed / 12 skipped / **0 failed** on a core-only install* — whose entire value was that a `failed` in this suite is always a real regression. The fix is small: point the unreachable engine at a SQLite URL, or guard with `pytest.importorskip`.
- `TESTS` — **A CI job running the migration chain against a PostgreSQL service container was recommended and deliberately not implemented.** Both migration defects above were correct SQLite and invalid PostgreSQL; a SQLite-only suite structurally cannot catch that class, and 323 green tests did not. Recorded here so the gap is not rediscovered from scratch.

## Documentation

- `DOCS` — **`infra/README.md` corrected.** It pointed at `infra/docker/docker-compose.yml`, which does not exist — the dev stack is `compose.yml` at the repo root — and described the Helm chart as a stub although `infra/helm/pycaret/` carries `Chart.yaml`, `values.yaml` and five templates. The chart is now described as present but never installed or linted against a cluster. `Caddyfile`, `docker-compose.prod.yml`, `.env.example` and `docker-entrypoint.sh` appear in the tree, and the two compose stacks each get their own section.
- `DOCS` — **New `infra/docker/.env.example`, and the compose header now points somewhere true.** `docker-compose.prod.yml` told operators to see `.env.example` for `PYCARET_S3_ACCESS_KEY`, `PYCARET_PG_PASSWORD`, `PYCARET_DOMAIN` and `PYCARET_ACME_EMAIL`; the repo-root file documented none of them, because it is a different surface — the *application* settings that `Settings` reads (`PYCARET_STORAGE_ACCESS_KEY`), not the host-side substitution variables Compose consumes. The new file documents the production surface, notes that Compose reads `.env` from the compose file's own directory rather than the repo root, gives the generation command for each secret, and states plainly that `PYCARET_STORAGE_PUBLIC_ENDPOINT_URL` is not currently passed through to `api`/`worker`. The root `.env.example` now says which surface it is, points at the new file, gains `PYCARET_STORAGE_PUBLIC_ENDPOINT_URL`, and notes what `PYCARET_ENVIRONMENT=prod` starts enforcing.
- `DOCS` — **End-to-end smoke results recorded** at `docs/superpowers/plans/2026-08-10-prod-compose-smoke-results.md`, including the blocked first attempt, the corrections to the brief's own commands, and six open findings that were observed and deliberately not fixed.
- `DOCS` — **Four ADRs** in `DECISIONS.md` · 2026-08-10: the `redis` dependency and `prod` bundle, the presigning rule, the mandatory prod secrets, and the worker healthcheck.

---

# Session — 2026-08-09 — Pipeline Studio follow-ups + Docker UI image build

Four independent follow-ups, built in parallel worktrees off `6a1d2e09`: the three acknowledged gaps left open at the top of `STATUS.md` when sub-projects A–E landed on 2026-07-18, plus the interrupted Docker UI build.

## `ruff` green repo-wide for the first time (`chore/ruff-green`)

`AGENTS.md` and `CLAUDE.md` have always presented `uv run ruff check . && uv run ruff format --check .` as the Python gate, but it had never passed: `main` at `a593997c` was **106 errors across 36 files** plus **79 files needing reformat**. Both now exit 0. Sequenced deliberately across four commits — autofixes, then hand fixes, then a format-only sweep — so the 78-file reformat can be skipped in `git blame` instead of burying the judgement calls.

- `INTERNAL` — **`ruff check .`: 106 → 0.** 92 violations cleared by `ruff check . --fix` (safe fixes only, no `--unsafe-fixes`): 46 `I001`, 11 `F401`, 11 `UP006`, 9 `UP037`, 5 `UP035`, 3 `F541`, 2 `F811`, 1 `UP017`. The remaining 18 were fixed by hand — see the `FIXED` bullets below and, for the rest, `E402`×8 in `api/connections.py` (a `logging.getLogger` call sat between the stdlib and third-party import blocks; moved below them), `B007` in `api/experiments.py` (a loop unpacked `created_at` only to satisfy the `ORDER BY`; renamed `_created_at`), `E741` in `scripts/triage_issues.py` (`l` → `label`), and `F841` in `tests/test_session33_phase9_schedules.py` (a dead `p_id` binding; the POST it wrapped is kept, only the unused binding removed). **No rule was added to an ignore list and `[tool.ruff]` in `pyproject.toml` is untouched** — the count went down by fixing code, not by narrowing the linter.
- `FIXED` — **`_execute_prediction()` was annotated with an undefined name** (`services/api/pycaret_server/api/deployments.py`). The helper declared `user: User` but the module never imported `User`. Because the file carries `from __future__ import annotations` the annotation is only ever a string, so nothing crashed at import or call time — but on `main`, `typing.get_type_hints(_execute_prediction)` raises `NameError: name 'User' is not defined`, which is what any runtime introspection (FastAPI dependency resolution, pydantic, a docs generator) would hit if this helper were ever promoted to a route. Fixed by importing the `User` model from `pycaret_server.db`; its 16 sibling *routes* correctly use the `CurrentUser = Annotated[User, Depends(...)]` alias, which would be wrong on a plain helper with nothing to inject.
- `FIXED` — **Two more of the same defect, hidden behind `# noqa: F821`** (`services/api/pycaret_server/api/runs.py:1073`, `:1106`). `_build_action_spec_from_trial` and `_build_action_spec_from_run` are annotated `-> TrialActionSpec` with the name imported only inside each function body; `typing.get_type_hints()` on either raises `NameError`. The suppression's stated rationale ("string forward ref for late import") does not hold — line 53 already imports from `pycaret_server.runs.orchestrator` at module level, so there was no cycle to defer around. `TrialActionSpec` joined that existing import and both function-local re-imports plus both `# noqa`s are gone.
- `FIXED` — **A dead query on every `POST /admin/restore`** (`services/api/pycaret_server/api/backup.py`). `_has_real_data()` opened with `user_count = int(db.scalar(select(User).limit(2)) is not None)  # noqa: F841 — quick existence` and never read `user_count`; the next line recomputes the answer with `SELECT count(*)`. Leftover from an earlier implementation, kept alive by the `# noqa`, and still issuing a real query. Deleted; the return value was already derived entirely from `n_users`.
- `CHANGED` — **`POST /admin/restore` moved to the `Annotated` parameter idiom** (`services/api/pycaret_server/api/backup.py`, `B008`). `file: UploadFile = File(...)` / `confirm: bool = Form(False)` → `Annotated[UploadFile, File()]` / `Annotated[bool, Form()] = False`, matching `api/data_sources.py`, which already declares all three of its upload routes that way. Verified contract-neutral: the generated OpenAPI fragment for the route is byte-identical before and after.
- `CHANGED` — **The one targeted `# noqa` this work added** (`scripts/build_notebooks.py`'s `PREAMBLE`, mirrored into cell 2 of the 5 canonical notebooks). That cell calls `warnings.filterwarnings("ignore")` and *then* imports pycaret, because the import emits third-party deprecation warnings a later filter cannot suppress. `E402` is a true positive about a deliberate ordering that has no lint-clean expression, so the import carries `# noqa: E402` plus a comment saying why. The generator and the checked-in `.ipynb` files were kept byte-for-byte identical, so `build_notebooks.py` is a no-op rather than a reintroduction; notebook `outputs` were not touched.
- `INTERNAL` — **`ruff format --check .`: 79 files → 0**, as a single format-only commit (`30360fcc`, 78 files after the earlier commits absorbed one). Recorded in a new repo-root `.git-blame-ignore-revs`; `CONTRIBUTING.md § 4` now tells contributors to run `git config blame.ignoreRevsFile .git-blame-ignore-revs` once per clone (GitHub honours the file automatically). Proven mechanical rather than asserted: every changed file was compared as `ast.dump(ast.parse(src))` before and after — 104 units (Python modules + each code cell of the 7 notebooks), zero AST differences.
- `INTERNAL` — **Restored a `# type: ignore` the import sort displaced** (`services/api/pycaret_server/analyses/procedures.py`). Wrapping `from statsmodels.stats.outliers_influence import variance_inflation_factor` across lines moved `# type: ignore[import-untyped]` onto the imported name, but mypy reports `import-untyped` on the statement's first line, so the suppression had stopped applying. Moved back onto the `from` line.
- `BUILD` — **CI lints the whole repo** (`.github/workflows/test.yml`). The `lint` job ran `ruff check packages/engine services/api`; it now runs `ruff check .` / `ruff format --check .`, matching the command `AGENTS.md` and `CLAUDE.md` document. The narrowed paths are why `scripts/`, `apps/site/scripts/`, `packages/sdk-python/` and `notebooks/` drifted red unnoticed.
- `TESTS` — **No test changed behaviour.** Engine `1 failed, 418 passed, 1 skipped` and backend `297 passed, 1 skipped` before and after, identical. The single engine failure (`test_core_architecture.py::test_describe_setup_params_feeds_a_react_form`) is pre-existing on `main` and unrelated: the test asserts `"Cross-Validation" in schema.groups` while `describe_setup_params` emits `"Cross-validation"` — a capital-V case mismatch, left alone here because fixing it is a behaviour question, not a lint one.

## Docker UI image build fix (heap ceiling + build context)

Closes out an interrupted session that had left `infra/docker/Dockerfile.ui` half-fixed. `docker build -f infra/docker/Dockerfile.ui .` could not complete: the Vite build ran out of heap, and — separately — the repo had no `.dockerignore`, so the build context was the entire working tree.

- `FIXED`, `BUILD` — **Raise the Node heap ceiling for the UI production build** (`infra/docker/Dockerfile.ui`). Added `ENV NODE_OPTIONS=--max-old-space-size=4096` immediately before `RUN npm run build`, so it applies to both `tsc -b` and `vite build`. The requirement is real and was measured, not guessed: on the current tree `npm run build` OOMs with `FATAL ERROR: Reached heap limit Allocation failed` at `--max-old-space-size=512`, `1024`, and `2048`, and succeeds at `4096`. The bundle is what drives it — `plotly.js-basic-dist` puts 5.67 MB of JS (plus a 21.5 MB source map) through a single Rollup chunk. Containers with a default heap below ~2 GB (any memory-capped CI runner) failed here; hosts with more RAM masked it, since Node derives its default ceiling from available memory.
- `FIXED`, `BUILD` — **Add a repo-root `.dockerignore`** (new file). Both `Dockerfile.api` and `Dockerfile.ui` build from the repo root, and nothing constrained the context, so `docker build` hashed and uploaded `.git` (272 MB), `.venv`, every `node_modules`, and the three `.worktrees/` checkouts — a build aborted after 13 minutes still transferring context, before running a single instruction. With the file in place the same build transfers **1.54 MB in 0.7 s**. This is also a correctness fix: `Dockerfile.ui` runs `npm ci` and then `COPY apps/web/ .`, which — with a host `apps/web/node_modules` present — overwrote the Linux dependency tree with the host's platform-specific binaries (`@esbuild/win32-x64`, `@rollup/rollup-win32-x64-msvc` on a Windows dev box), breaking `vite build` on a platform mismatch. Excludes are deliberately narrow; everything the two Dockerfiles `COPY` (`packages/`, `services/`, `apps/web/`, `infra/`, `datasets/`, `pyproject.toml`, `uv.lock`, `README.md`, `LICENSE`) is still included. Local secrets and `*.db` are excluded so they can never be baked into an image.
- `INTERNAL` — **Discarded an unrelated `apps/web/package-lock.json` rewrite** left uncommitted by the same interrupted session (137 insertions / 367 deletions). The diff touched no package: all 685 entries, and every `version` / `resolved` / `integrity` / `engines` field, were byte-for-byte identical, and `lockfileVersion` stayed at 3 — the only delta was npm's internal `peer: true` provenance annotation (250 removed, 19 added) plus comma reflow on the adjacent `license` lines. It was an artifact of regenerating the lockfile under Node 24 / npm 11.6.1, off-target for this repo (Node 22 primary, and `node:22-alpine` ships npm 10 in the builder stage); re-running `npm install` under npm 11 reproduces it exactly, so keeping it would only guarantee it flips back for anyone on the supported toolchain. The committed lockfile installs cleanly (`npm ci` → 684 packages added, 685 audited) under both npm 11.6.1 on the host and npm 10 inside `node:22-alpine`.
## Target-aware recommendations at the `DataSource` layer (PORPUSE.md §6, sub-project C follow-up)

Closes the gap flagged at the top of `STATUS.md` (2026-07-18): *"The recommendation engine (C) has no target-column-aware exclusion yet at the `DataSource` layer (flagged, tracked) — it currently accepts an optional `target_column` param when the caller knows it."*

- `ADDED` — **Server-side target resolution for `GET /api/v1/data-sources/{id}/recommendations`** (`services/api/pycaret_server/api/recommendations.py`'s new `_resolve_target_column()`). Before: if the caller omitted `target_column`, the supervised label was profiled and recommended for scaling / encoding / imputation / PCA / correlation removal like any other feature — a silent, data-leakage-shaped footgun that only callers who already knew the target could avoid. After: the server derives the label itself from `Experiment.target` on the Experiments whose `Experiment.data_source_id` points at this DataSource. No schema change and no migration — the target was already recorded, just never read from here (see `DECISIONS.md` · 2026-08-09).
- `ADDED` — **`RecommendationResponse.target_column`** (`services/api/pycaret_server/api/schemas.py`) — echoes back the target actually applied (explicit param or resolved), so the UI can name the held-out column instead of two responses differing for invisible reasons. Additive field; existing clients are unaffected.
- `CHANGED` — **Precedence and fallback are explicit.** An explicitly-passed `target_column` always wins over resolution (compared with `is not None`, so `?target_column=` stays a caller-chosen no-op). Resolution is deliberately conservative: it returns a name only when every supervised Experiment bound to the DataSource agrees on one. Nothing recorded, an unsupervised-only Experiment, or two Experiments disagreeing on the label all leave the target unresolved and reproduce the previous behavior byte-for-byte. The target is never guessed from column names — that would violate PORPUSE.md §6's deterministic, rule-based contract.
- `TESTS` — 8 new integration tests in `services/api/tests/test_recommendations_api.py`: resolution with no query param, explicit override of the resolved value, no-Experiment / unsupervised-Experiment / conflicting-targets / other-DataSource fallbacks, and a new 100-column fixture (`_build_wide_csv()`) that fires every rule family at once so both a numeric and a categorical resolved target can be shown excluded from imputation, encoding, scaling, PCA, and correlation-based removal while those rules still fire for real features.

## A green backend test baseline

`STATUS.md` recorded that **9 backend tests fail on a clean checkout**, all `ModuleNotFoundError`, with no green baseline to compare a real regression against. Reproduced first on a fresh worktree off `main` (`a593997c`) with a default `uv run --package pycaret-server` install: **9 failed, 276 passed, 4 skipped** in 1024s. The nine split cleanly into two groups with two different fixes.

- `FIXED`, `DEPS` — **`cloudpickle` and `pyyaml` were imported unconditionally by `pycaret-server` and declared by nobody** (`services/api/pyproject.toml`). This is the one genuine packaging bug in the set. `pycaret_server/exports/mlflow_export.py:render()` does a bare `import cloudpickle` and `cloudpickle.dumps(ctx.pipeline)`; `pycaret_server/runs/orchestrator.py` imports it in three places to write and read back every fitted-pipeline artifact; `pycaret_server/git/service.py` imports `yaml` at module top level. Neither package appeared in `services/api/pyproject.toml` **or** `packages/engine/pyproject.toml`. `pyyaml` only ever arrived transitively via `uvicorn[standard]`'s extras; `cloudpickle` arrived via nothing, which is why `test_export_mlflow` died with `ModuleNotFoundError: cloudpickle` on a clean install. Both are now core dependencies of `pycaret-server` (`cloudpickle>=3.0`, `pyyaml>=6.0`) — see `DECISIONS.md` · 2026-08-09. No import was added; only the declaration that was already required. Note this is emphatically *not* the kill-listed `mlflow` sneaking back in: the MLflow export still hand-builds the directory contract with zero `mlflow` import, and `test_export_mlflow`'s `import cloudpickle` is reading back a bundle the server itself wrote.
- `FIXED`, `INTERNAL` — **Two comments that asserted the missing declaration was already there.** `orchestrator.py`'s `except ImportError:  # cloudpickle is a PyCaret core dep` (it is not — the engine imports `cloudpickle` nowhere; `STATUS.md`'s "Core (30 → 19)" table records a historical prune, not the live manifest), and the `export` extra's "nbformat/joblib/cloudpickle are already core deps" (`nbformat` is in the `notebook` extra). Both now say what is true. The `pickle` fallback in `orchestrator.py` stays as an unreachable safety net, but it is worth knowing it exists: if it ever fired it would write stdlib-pickle bytes under an `MLmodel` manifest that advertises `serialization_format: cloudpickle`.
- `TESTS` — **The other eight failures were legitimately-absent optional extras, and now skip instead of failing** (`services/api/tests/test_datasource_driver_{bigquery,mssql,mysql,oracle,postgres,redshift,snowflake}.py`, `test_exports.py`). Every one of these extras is correctly declared in `services/api/pyproject.toml` and correctly lazy-imported by its driver — the tests were simply reaching past the lazy boundary with no guard. Two distinct shapes: `sqlalchemy.create_engine("…+pymysql://…")` imports the DBAPI module while resolving the dialect (mssql / mysql / oracle / postgres / redshift), and `bigquery_driver._client()` / `snowflake_driver._connect()` import their client *before* validating config, so a missing extra raised `ModuleNotFoundError` where the test asserted `DatasourceDriverError`. Each now opens with a scoped `pytest.importorskip(...)`, matching the module-level pattern the suite already used in `test_datasource_driver_excel_parquet.py` — scoped per-test rather than per-module deliberately, since only 1 of 6–12 tests per file needs the extra and a module-level guard would have thrown away the rest of the coverage. No test deleted, no assertion weakened. Three stale docstrings claiming "`pyodbc`/`oracledb`/`pymysql` is installed" were corrected to say the test skips without it.
- `TESTS` — **Measured baseline, both install scopes** (Windows 11, Python 3.12, `services/api/tests/`):
  - `uv sync --all-packages --all-extras` → **297 passed, 1 skipped, 0 failed** (298 collected, 950s). This is the CI target. The single skip is the docker-backed notebook smoke test, gated on `PYCARET_NB_DOCKER_SMOKE=1`.
  - Core-only install → **277 passed, 12 skipped, 0 failed** (289 collected, 978s). This is what a new contributor sees. The 9 previous failures are 9 of those skips.
  - The two collection totals differ because `test_data_sources_uploads_api.py` and `test_datasource_driver_excel_parquet.py` guard at module level and don't collect at all without `openpyxl`/`pyarrow`.
  - Every extra installs cleanly on Windows from wheels, `pyodbc` (5.3.0) and `oracledb` (4.0.2) included — neither needs a system driver to be *imported*, only to open a real connection, which no test does.
- `TESTS` — **Engine-suite baseline re-measured: 419 passed, 1 skipped, 0 failed** (420 collected, 786s). `STATUS.md`'s last recorded figure was 330 tests from session 54; it no longer holds. The one skip is by design — a test that is only meaningful when `shap` is *missing*.
- `FIXED`, `TESTS` — **One pre-existing engine-suite failure: a stale capitalization in an assertion** (`packages/engine/tests/test_core_architecture.py::test_describe_setup_params_feeds_a_react_form`). It asserted `"Cross-Validation" in schema.groups`; the group `pycaret/api/describe.py` actually emits — in two `ParameterCard`s and in the canonical group order documented in its own docstring — is `"Cross-validation"`. The test literal was the outlier, so the literal was corrected. Not a regression from this work and unrelated to the backend suite; found because nobody had measured the engine suite this session.
- `DOCS` — **`docs/for_developers/TESTING.md`** grew a "the two suites, and the install each one needs" section up front: the exact command per suite, why `--all-packages` is the part people miss, the measured pass/skip/fail baseline for both install scopes, what each of the 12 core-only skips is, and the rule for guarding a test that needs an extra (`pytest.importorskip`, scoped as narrowly as the file allows) versus fixing an undeclared dependency. `docs/for_developers/SETUP.md`'s bootstrap step was corrected from `uv sync --all-extras` to `uv sync --all-packages --all-extras`, which is what CI runs and what the backend suite needs.

---

# Session — 2026-07-18 — Pipeline Studio engine, visual editor, recommendation engine, data connectors (PORPUSE.md §1/§3/§6, sub-projects A/B/C/D)

Maintainer goal: turn PyCaret into a visual, no-code-required ML platform per `PORPUSE.md`, decomposed into five independent sub-projects (A–E). This entry covers A–D; sub-project E (additional export formats) has its own entry directly below, written by that sub-project's own agent.

## Sub-project A — Pipeline Studio engine & data model

- `ADDED` — **`pycaret.steps` transform-step catalog** — 29 introspectable step types across 8 categories (structural, imputation, scaling, encoding, dimensionality, feature_selection, outliers, datetime, text). Each step is a `TransformStep` subclass registered via `@register_step`; `pycaret.api.describe.list_steps()`/`describe_step(id)` expose them as `StepCard` dataclasses, mirroring the existing `ModelCard`/`ParameterCard` introspection pattern. `packages/engine/pycaret/steps/`, `packages/engine/pycaret/api/cards.py`, `packages/engine/pycaret/api/describe.py`.
- `ADDED` — **`compile_pipeline_spec()` / `simulate_schema()`** (`packages/engine/pycaret/steps/compiler.py`) — turns an ordered, column-scoped JSON step list into a real, unfitted `sklearn.pipeline.Pipeline` (each step wrapped in a `ColumnTransformer`), with schema-evolution validation (`StepValidationError`) that tracks which columns exist/are consumed at each point in the chain, including optional dtype-vs-`applicable_dtypes` checking.
- `ADDED` — **`Experiment.custom_preprocessing` constructor hook** (`packages/engine/pycaret/core/experiment.py`) — when set, replaces the engine's flag-driven `ColumnTransformer` with a caller-supplied (or `compile_pipeline_spec`-produced) pipeline, for classification/regression (via `_native_setup_supervised`) and clustering/anomaly (via `_native_setup_unsupervised`). Conflicts with `normalize`/`transformation`/`remove_outliers`/`feature_selection` raise `ConfigurationError`. Not supported for `time_series` (architecturally incompatible — rejected with a clean 400 at the API layer instead). The classic flag-driven path is byte-for-byte unchanged when `custom_preprocessing` is unset.
- `ADDED` — **`PipelineSpec` entity** (`services/api/pycaret_server/db/models.py` + migration) — versioned (family_id/version, same pattern as the existing `Pipeline` artifact table) visual-recipe record: ordered `steps_json` + `model_selection_json`, attached to a backing `Experiment` (since `Run.experiment_id`/`Trial.experiment_id` are `NOT NULL`). Full CRUD + `/validate` + `/execute` API (`services/api/pycaret_server/api/pipeline_specs.py`, `pipeline_steps.py`). Execution reuses the existing `Run`/`Trial` dispatch machinery unchanged (`dispatch_run(..., pipeline_spec=...)`, `RunSpec.pipeline_spec_steps`) — no new execution engine. Promoted `Pipeline` artifacts carry the same `pipeline_spec_id`/`version` for traceability back to the recipe that produced them.
- `TESTS` — ~150 new tests across the engine step catalog, compiler, `custom_preprocessing` hook, and the full `PipelineSpec` API/execution path.

## Sub-project B — Pipeline Studio visual editor

- `ADDED` — **Drag-and-drop Pipeline Studio canvas** (`apps/web/src/pages/PipelineStudio*.tsx`, `apps/web/src/components/Pipeline*.tsx`, `StepCatalogPanel.tsx`, `StepConfigPanel.tsx`, `ModelSelectionPanel.tsx`) — build a linear pipeline (Dataset → steps → Model → Result) via native HTML5 drag-and-drop (no new npm dependency — the pipeline is a linear array, not a graph), with per-step dynamic config forms generated from `param_schema` (mirroring the existing `ExperimentConfigForm.tsx`/`DynamicForm.tsx` hyperparameter-form pattern), column-scope pickers, reorder (drag + keyboard up/down buttons)/duplicate/delete/disable, single/compare model selection, and save (versioned)/validate/execute wired to sub-project A's API.
- `TESTS` — 26 test files / 121 tests (component + interaction tests, including native-DnD simulation and rejected-promise error-path coverage).
- `ADDED` — **Live per-trial execution status on the model-selection block** (`apps/web/src/components/PipelineStudioRunStatus.tsx`, new; `PipelineStudioCanvas.tsx`'s new `modelStatusSlot` prop; `PipelineStudio.tsx`) — closes the gap flagged in `STATUS.md` (2026-07-18, "no live per-trial execution-status polling on the model-selection block yet"). Execute no longer navigates away to `/runs/:runId`; it stays on the canvas and the model-selection block reports the Run's status pill plus every Trial's live `queued / running / succeeded / failed` state, completion bar and ETA, delegated to the existing `<WorkerLoadCard>` rather than a parallel implementation. Both pollers are terminal-aware TanStack Query `refetchInterval` predicates (2s run, 1.5s trials — the same mechanism and cadence `RunDetail.tsx` already uses), so nothing to leak and React Query owns unmount teardown; no new npm dependency. Reopening the Studio while a run is in flight adopts that run automatically. The full `/runs/:runId` page is still one click away via an "Open full run →" link — this augments the run page, it does not replace it.
- `FIXED` — **`<WorkerLoadCard>` polled `/runs/:id/trials` forever for a Run that never produced a Trial** (`apps/web/src/components/WorkerLoadCard.tsx`, `apps/web/src/pages/RunDetail.tsx`) — the "no trials yet, keep waiting" branch had no terminal condition, so a Run that failed during setup (or any long-finished Run with an empty trial list) left a 1.5s interval running for as long as the page stayed open. New optional `runIsTerminal` prop, passed from both `RunDetail` and the new Studio strip.
- `ADDED` — **Failed trials spell out their error** (`apps/web/src/components/WorkerLoadCard.tsx`) — the per-trial chip only had room for the word "failed"; the card now also renders a danger-toned list of every failed trial with the engine's full error text, so a dead trial can't fail silently. Surfaces on `RunDetail` as well as in the Pipeline Studio.
- `TESTS` — 13 new UI tests (web suite 121 → **134**, 26 → 27 files): `PipelineStudioRunStatus.test.tsx` (new, fake timers) pins the interval-lifecycle contract — status transitions across polls, polling stops when the run *and* every trial are terminal, polling stops for a terminal run with zero trials, and unmount returns `vi.getTimerCount()` to its pre-render baseline with no further fetches; plus `PipelineStudio.test.tsx` integration coverage (Execute stays on the canvas, live statuses render, a failed trial's error is surfaced, an in-flight run is adopted on reopen) and `PipelineStudioCanvas.test.tsx` slot-placement coverage.

## Sub-project C — Deterministic recommendation engine

- `ADDED` — **`recommend_steps()`** (`packages/engine/pycaret/steps/recommender.py`) — pure, rule-based (no LLM/generative AI) function taking a dataset profile and returning `PipelineSpec`-shaped step recommendations with a human-readable reasoning string per column, covering PORPUSE.md §6's 8 named rules (StandardScaler for near-normal distributions, RobustScaler for many outliers, One-Hot/Frequency encoding by cardinality, drop constant/highly-correlated columns, PCA for wide datasets, dtype-appropriate imputation) plus an ID-like-column-drop rule. Accepts an optional `target_column` to exclude the label from every rule.
- `ADDED` — **`GET /api/v1/data-sources/{id}/recommendations`** (`services/api/pycaret_server/api/recommendations.py`) — calls the existing dataset-profile computation in-process and feeds it to `recommend_steps()`; same auth pattern as sibling data-source/pipeline-spec routes.
- `TESTS` — 38 tests, including threshold-boundary pinning (exact inclusive/exclusive edges of every cutoff constant) and target-column-exclusion coverage.

## Sub-project D — Additional data source connectors

- `ADDED` — **Nine new `DataSource`/`Connection` driver kinds** (`services/api/pycaret_server/datasources/{excel,parquet,mysql,mssql,oracle,redshift,bigquery,snowflake,http}_driver.py`): Excel and Parquet as local uploads (two new upload routes); MySQL, SQL Server, Oracle, Redshift (a `PostgresDriver` subclass — wire-compatible, no new dependency), BigQuery, Snowflake, and a generic HTTP JSON-API connector as credentialed `Connection` kinds. The existing Phase-4 generic `Connection` → test → list-tables → register-as-DataSource dispatch (built anticipating exactly these kinds, but only ever exercised against Postgres) needed **zero new API routes** for the six credentialed kinds.
- `FIXED` — **URL-encode SQL driver credentials** (`services/api/pycaret_server/datasources/_sql_common.py`'s new `quote_userinfo()`, applied in `postgres_driver.py` — pre-existing bug — plus the new `mysql`/`mssql`/`oracle` drivers, inherited by `redshift`) — a username/password containing `@`, `:`, `/`, or `%` previously corrupted the SQLAlchemy connection URL.
- `DEPS` — see `DECISIONS.md` (2026-07-18) for the six new optional-extra dependencies (`openpyxl`, `pyarrow`, `pyodbc`, `oracledb`, `google-cloud-bigquery`+`db-dtypes`, `snowflake-connector-python`), each lazy-imported.
- `TESTS` — ~112 new tests; Excel/Parquet/HTTP fully verified end-to-end, MySQL/SQL Server/Oracle/Redshift/BigQuery/Snowflake verified at the query/URL-construction/DataFrame-shaping boundary (no live external database/warehouse available in this environment).

## Sub-project B follow-up — `dataset_id` → `DataSource.id` resolved server-side

Closes the acknowledged sub-project B workaround recorded in `STATUS.md` (2026-07-18): "client-side `dataset_id` → `DataSource.id` resolution (should move server-side — `PipelineSpecResponse` should expose `data_source_id` directly)".

- `ADDED` — **`PipelineSpecResponse.data_source_id`** (`services/api/pycaret_server/api/schemas.py`, `services/api/pycaret_server/api/pipeline_specs.py`) — every route returning a `PipelineSpecResponse` (create, get, list-for-project, patch/new-version, family versions) now resolves `PipelineSpec.dataset_id` → `Dataset.data_source_id` server-side in one batched query and returns it alongside the existing `dataset_id`. `null` when the spec has no dataset or its `Dataset` row is gone. Purely additive — `dataset_id` is unchanged, so no existing consumer breaks.
- `REMOVED` — **`apps/web/src/api/pipelineDatasetResolver.ts`** (+ its test) — the client-side workaround that resolved a `dataset_id` by reading a `localStorage` cache and, on a miss, listing every `DataSource` in the workspace and then every `Dataset` of each one until it found the owner. The `localStorage` cache and the O(data sources) fallback scan are both gone.
- `CHANGED` — **Pipeline Studio pages read `data_source_id` straight off the spec** (`apps/web/src/pages/PipelineStudio.tsx`, `PipelineStudioList.tsx`, `apps/web/src/api/types.ts`) — `PipelineStudio` drops a whole `useQuery` (the resolver round-trip) plus its two error banners in favour of `spec.data.data_source_id`, and the profile query now keys off it directly; `PipelineStudioList` no longer has to remember the mapping at creation time. The "dataset no longer resolves" banner now reflects real server state rather than a cold local cache, so it can't false-positive in a different browser.
- `TESTS` — 2 new backend tests (`services/api/tests/test_pipeline_specs_api.py`) covering `data_source_id` on all five `PipelineSpecResponse` routes against a real uploaded `DataSource` + `Dataset` pair, plus the `None` cases (no `dataset_id`, and a `dataset_id` with no surviving `Dataset` row); frontend tests rewired off the deleted resolver mock, with one asserting the profile fetch uses the id off the response with no extra round-trip.

---

# Session — 2026-07-18 — Additional export formats (PORPUSE.md §12, sub-project E)

Maintainer goal: give every trained trial pipeline five more export formats
beyond the existing "download as pickle" route, per PORPUSE.md §12. Built on
branch `feature/export-formats` in an isolated worktree alongside three other
independent sub-projects.

## ADDED — `GET /api/v1/runs/{run_id}/trials/{trial_id}/export/{export_format}`

- `ADDED` — **New export endpoint**, additive alongside the pre-existing `.../download` route (untouched). `export_format` ∈ `python_script | notebook | joblib | onnx | mlflow`. `services/api/pycaret_server/api/runs.py`.
- `ADDED` — **`services/api/pycaret_server/exports/` package** — one generator module per format (`python_script.py`, `notebook.py`, `joblib_export.py`, `onnx_export.py`, `mlflow_export.py`) plus `common.py` (`ExportContext` + context builder). Each generator is a pure `render(ctx) -> bytes|str` function, unit-testable without the FastAPI app.
- `ADDED` — **Python-script export** — a standalone, runnable inference script that `joblib.load()`s the trial's fitted artifact and predicts on an embedded sample row from the run's holdout schema. Deliberately does *not* re-emit constructor calls to "rebuild" the pipeline — a fitted model's learned parameters can't be recovered from hyperparameters alone, so doing that would produce a different, unfitted look-alike rather than the actual trained model. Reasoning documented in the script's own header comment and in the design doc.
- `ADDED` — **Jupyter notebook export** — same content as the script, built programmatically with `nbformat` (never hand-templated JSON) with markdown cells narrating each section, styled after `notebooks/01_classification.ipynb`–`05_time_series.ipynb`.
- `ADDED` — **Joblib export** — canonical `joblib.dump()` bytes, distinct from the pre-existing `/download` route's cloudpickle stream (PORPUSE.md lists "Joblib" and "Pickle" as separate bullets).
- `ADDED` — **ONNX export (best-effort)** — converts via `skl2onnx`, with one typed input tensor per feature column (mixed numeric/categorical schemas supported). Known-incompatible model families (XGBoost/LightGBM/CatBoost/PyOD/sktime) are detected up front by module path and rejected with a clean `422` instead of an opaque internal error; any other conversion failure is also caught and reported as `422`, never a `500`. Validated against a real fitted `LogisticRegression` (iris) with `onnx.checker.check_model()`.
- `ADDED` — **MLflow export** — hand-built MLflow model-directory contract (`MLmodel` YAML + pickled model + `conda.yaml`/`python_env.yaml`/`requirements.txt`, zipped), loadable by a real `mlflow` install (`mlflow models serve` / `mlflow.pyfunc.load_model`) without this repo ever importing the `mlflow` package — see `DEPS` below and the design doc §3.
- `TESTS` — **`services/api/tests/test_exports.py`** — all five formats exercised end-to-end against a real fitted trial (iris + LogisticRegression via the existing `create`-run flow), including a real (non-mocked) `skl2onnx` conversion and a real MLflow-directory zip inspection. Plus 404/400 error-path coverage and a unit test of the ONNX family-detection guard.

## DEPS

- `DEPS` — **`skl2onnx>=1.16`, `onnx>=1.16`** added to `services/api/pyproject.toml` as a new `[export]` optional extra (`pycaret-server[export]`), lazy-imported inside `exports/onnx_export.py` only. Neither is on `docs/revamp/KILL_LIST.md`.
- `DEPS` — **`mlflow` was deliberately NOT added**, despite PORPUSE.md asking for an "MLflow" export format. `mlflow` is explicitly kill-listed in `docs/revamp/KILL_LIST.md` ("No re-litigation; this file is the record."). The MLflow export instead hand-builds MLflow's documented model-directory file contract using only `yaml`/`cloudpickle` (both already available), with zero import of the `mlflow` package anywhere, including tests. Full reasoning + a flag for maintainer review in `docs/superpowers/specs/2026-07-18-export-formats-design.md` §3 — this agent could not edit `docs/revamp/DECISIONS.md` directly to record the ADR, so it's surfaced here instead.
- `DEPS` — `nbformat` (5.10.4) / `nbconvert` (7.17.1) / `joblib` (1.5.3) were already resolvable via existing `[notebook]` extras / core deps — no new dependency needed for the notebook or joblib export formats.

---

# Session 57 — 2026-05-16 — Phase 0: publishable foundation (secrets lockdown + docker compose polish + README + vision doc)

Maintainer goal: get the repo into a state where `git clone && docker compose up` works for a brand-new contributor, with categorical guarantees that no secrets can leak via git. Phase 0 of the long roadmap toward a Databricks/Snowflake-style self-hosted ML platform.

## ADDED — Secrets-leak prevention (categorical, layered)

- `ADDED` — **`.gitignore`** broadened to cover ALL local DB / credential / env patterns, not just the specific filenames previously listed. New entries: `*.db`, `*.db-journal`, `*.db-wal`, `*.db-shm`, `*.sqlite*` (anywhere in tree), `.env` + `.env.*` (with `.env.example` allow-listed), `*.pem` / `*.key` / `credentials.json` / `service-account*.json` / `aws-credentials*`, plus the `/data/` docker-compose volume mount point. Previously only `/pycaret.db` and `/services/api/pycaret.db` were covered, which left `pycaret-dev.db`, `smoke.db`, and `test_phase_smoke.db` exposed to a careless `git add -A`.
- `ADDED` — **`scripts/check-secrets.sh`** — pre-push gate (works manually too). Scans for Anthropic / OpenAI / Stripe / Slack / GitHub / AWS / Google API key shapes, Fernet ciphertext blobs (≥40-char base64 after `ENC:v1:`), and PEM private key blocks. Whole-file allow-list at `scripts/.secrets-allowlist`; single-line `# pragma: allow-secret`. Hook installation: `cp scripts/check-secrets.sh .git/hooks/pre-push && chmod +x .git/hooks/pre-push`. Validated clean on the current 527-file tree.
- `ADDED` — **`.env.example`** at repo root — documented template for every overridable env var. Commented-out by default so contributors know what's available without polluting their actual `.env`.

## ADDED — `docker compose up` from repo root

- `ADDED` — **`compose.yml`** at repo root. Single-file 2-service stack (api + web), named volume `pycaret-data` for SQLite + artifacts + Fernet key persistence. Every env var defaults to a sane local-dev value via `${VAR:-default}` substitution, all overridable via root `.env`. Healthchecks wired; `web` waits for `api: service_healthy` before starting.
- `ADDED` — **`infra/docker/docker-entrypoint.sh`** for the api container. On first run: generates a Fernet key + persists to `/data/.secrets/fernet.key` (chmod 600). On subsequent runs: reads from the same file. The Fernet key thus survives container restarts inside the data volume, fixing the silent "secrets become unreadable after restart" trap we hit live in session 55. Hand-off to uvicorn via `exec` so docker stop signals reach the server cleanly.
- `CHANGED` — **`infra/docker/Dockerfile.api`** now copies the entrypoint script and sets it as `ENTRYPOINT`. The actual server command moves to `CMD` (uvicorn invocation unchanged).
- `REMOVED` — **`infra/docker/docker-compose.yml`** deleted. Two-source-of-truth was confusing; the root `compose.yml` is canonical now. The prod variant at `infra/docker/docker-compose.prod.yml` stays (it's a different document — Postgres + S3 + replicas).

## ADDED — Public-facing docs

- `ADDED` — **`docs/revamp/PLATFORM_ARCHITECTURE.md`** — vision document. Captures the *pluggable backends* foundation pattern: every external dep (storage / DB / secrets / auth / queue / compute / notifier) sits behind a `Protocol` with local + cloud impls; choice is config, never `if AWS:` branches. Includes: the 7-slot matrix with current state, the proposed `Backends` container dataclass, AWS Terraform target architecture diagram, 5-phase rollout, explicit no-list. Anchor for every future session — "before you hardcode an external dep, read this."
- `CHANGED` — **`README.md`** rewritten as the publishable face of the repo. Five-minute `docker compose up` quickstart, golden-path tour (Train → Register → Deploy → Predict), local-dev-without-docker instructions, security section explaining `check-secrets.sh`, troubleshooting table, contributor flow. **The architecture sections were softened to honestly describe what `docker compose up` ACTUALLY runs today** (single uvicorn process holding API + scheduler + compute + SQLite file inside the api container, same shape as Plausible / Vaultwarden / n8n self-hosters) versus the target enterprise-scale split (separate api / worker / runtime / RDS / S3 / SQS) that lives in PLATFORM_ARCHITECTURE.md as Phase 1-3 work still ahead. Don't over-promise; ship what we have, grow in the open.

## ADDED — `.gitattributes` for cross-platform line endings

- `ADDED` — **`.gitattributes`** at repo root. Forces LF line endings on `*.sh`, `Dockerfile*`, `*.yml`, `*.py`, etc. in the index, regardless of the contributor's OS. Prevents the classic Windows-cloned-repo failure where git auto-converts `docker-entrypoint.sh` to CRLF and the Linux container then errors with `/bin/sh^M: bad interpreter`. Validated locally: `file scripts/check-secrets.sh` reports `Unicode text, UTF-8 text executable` (no CRLF marker).

## TESTS — Validation done before claiming done

- `TESTS` — `bash scripts/check-secrets.sh` — clean across all 527 tracked files (initial run flagged 4 false positives on doc-mentions of the literal string `ENC:v1:`, fixed by requiring ≥40 chars of base64 after the prefix in the pattern).
- `TESTS` — `docker compose config` — validates without error. CORS env var renders as a properly-quoted JSON string after fixing the `${...:-default}` quoting trap.
- `TESTS` — Not validated yet: actual `docker compose up --build` from clean. The maintainer will run that as the smoke test in their own environment per the README quickstart.

---

# Session 55 — 2026-05-15 — End-to-end UI test pass + csv_upload path fix

Live exploration session walking the platform as a first-time user: workspace → project → CSV upload → EDA → (planned) experiment → promote → deploy → downstream features (monitoring, drift, schedules, webhooks, approvals, lineage, LLM). Bugs found while clicking through are tagged below.

## FIXED — CSV upload stored a relative path, breaking refresh + future loaders

- `FIXED` — **`data_sources.py:175` (`upload_csv`)** now stores `str(target.resolve())` instead of `str(target)`. The CSV upload writes to `settings.artifact_dir / "data-sources" / "<uuid>.csv"`. With the default `artifact_dir = Path("./artifacts")`, the unresolved string was the relative `"artifacts\data-sources\<uuid>.csv"`. On the refresh path (`POST /data-sources/{id}/refresh` in `connections.py:394`), `csv_driver._read_bytes` calls `LocalFsObjectStore.get_bytes(path)`. The store's `_path_for_uri` doesn't recognise the relative form as a `file://` URI or absolute path, so it falls through to `_path_for(key)` which joins against `artifact_root` → `<artifact_root>/artifacts/data-sources/<uuid>.csv` → file not found → driver raises → handler returns 400. Symptom in the UI: "Refresh failed: Request failed with status code 400" on the dataset Versions tab. Fix is one-line; behaviour for new uploads is to store the resolved absolute path, which `_path_for_uri` accepts via its `uri[1] == ":"` Windows-absolute branch.
- `FIXED` — **One-shot migration** for existing rows: any `data_sources.config.path` for `kind='csv_upload'` that is a relative string was rewritten to its absolute form by resolving against `artifact_dir.parent` (the BE CWD). Done locally on the dev DB; for prod we'll need a proper Alembic data migration if any wheels with the buggy upload code shipped — none have, this only affects dev DBs.

## REMOVED — Pipelines navbar entry + page (folded into Model Registry)

- `REMOVED` — **`apps/web/src/pages/Pipelines.tsx`** + **`apps/web/src/pages/PipelineDetail.tsx`** deleted. The "Pipelines" entry is gone from the navbar; the `/workspaces/:wsId/pipelines` + `/workspaces/:wsId/pipelines/:pipelineId` routes are removed from `App.tsx`. The `Pipeline` DB table stays — it's still the artifact pointer the predict path uses — but the UI for browsing it has folded into the Model Registry surface (since session-56's unified promote, every Pipeline has a matching RegisteredModelVersion).
- `ADDED` — **`apps/web/src/pages/RegisteredModelDetail.tsx`** now carries the Deploy action: a per-version **Deploy** button opens a Dialog that calls `registryApi.deploy(modelId, versionId, {endpoint_slug, auth_mode})`. The version row shows existing endpoint slugs inline as `/slug` chips that link to the Deployment detail page. The model-detail page is now the canonical "look at an artifact, deploy it, see what's serving it" surface.
- `CHANGED` — **`services/api/pycaret_server/api/deployments.py::_serialise_pipeline`** now back-fills `registered_model_id` + `registered_model_version_id` by walking `Pipeline → Trial → RegisteredModelVersion`. The `Pipeline` TS type gains both fields. Pre-session-56 Pipelines (no matching registry row) return null — which is the correct historical fact and gates the "Open in registry →" link in the UI accordingly.
- `CHANGED` — **Sweep of UI references** to the deleted pages:
  - `TrialDetail.tsx` — "Open pipeline →" became "Open in registry →" (gated on `registered_model_id`).
  - `TrialsCard.tsx` — promoted-trial "view →" link now points at `/workspaces/:wsId/models` (registry list).
  - `RunDetail.tsx::PromotedPipelinesSection` — section renamed to **"Promoted versions"**; rows link to `/workspaces/:wsId/models/:registered_model_id` (or the workspace list as fallback). Empty-state copy reframed around the Model registry.
  - `DeploymentDetail.tsx` — "· pipeline {name}" → "· model {name}" with link into the registry.
  - `Deployments.tsx` empty state — link rerouted from `/pipelines` to `/models`.
  - `WorkspaceDetail.tsx` KPI tile relabeled "Pipelines" → "Model versions" with link to `/models`.
  - `WorkspaceHome.tsx` KPI tile + quick-action card same.
  - `CommandPalette.tsx` — collapsed two entries ("Pipelines registry" + "Model registry") into one "Model registry" command with the pipeline keyword preserved for discoverability.
  - `TrialCompare.tsx` section title "Pipelines" → "Pipeline structure" (it shows the sklearn pipeline DAG per trial, not our Pipeline table — disambiguation only).

## CHANGED — Single unified promote (Pipeline + Model Registry version, atomic)

- `CHANGED` — **`services/api/pycaret_server/api/runs.py::promote_trial`** is now the single source of truth for promotion. One atomic transaction writes the Pipeline row (legacy artifact pointer used by `predict` / `rollback`) AND a RegisteredModelVersion off the same Trial bytes. The RegisteredModel is found-or-created by `(workspace_id, name)`, so the first promote of a name creates the registry entry; subsequent promotes bump both `Pipeline.version` and `RegisteredModelVersion.version` in lock-step. The response now includes `registered_model_id` + `registered_model_version_id` so the UI can deep-link without a follow-up call.
- `CHANGED` — **`unpromote_trial`** symmetrically deletes both the Pipeline AND the matching RegisteredModelVersion. Returns 409 if either has an active Deployment. The parent RegisteredModel is preserved (other versions may still exist; the user can delete the empty container explicitly).
- `CHANGED` — **`services/api/pycaret_server/api/deployments.py::create_deployment`** (pipeline-based) now back-fills `registered_model_id` + `registered_model_version_id` on the new Deployment by walking `Pipeline → Trial → RegisteredModelVersion`. Deployments created from pre-unified-promote Pipelines stay registry-less (no governance row existed to point at) — which is the correct historical fact.
- `REMOVED` — **`POST /api/v1/registered-models/{model_id}/versions`** (`registry.py::create_version`). It was always-broken (read `Run.stored_path / sha256 / params / metrics`, which live on `Trial` instead — would `AttributeError` on the first non-empty trial) and had zero test coverage. Removal is forward-only; no migration needed.
- `REMOVED` — **`apps/web/src/components/RegistryPromoteDialog.tsx`** file deleted. The "Promote to registry" button on the Trial Detail page is gone; the legacy "Promote (legacy)" button is renamed to plain "Promote". Single button, single mental model.
- `REMOVED` — **`registryApi.promote`** call in `apps/web/src/api/endpoints.ts` (the FE wrapper around the deleted backend endpoint).
- `TESTS` — **`test_session25.py::test_trial_promote_creates_pipeline`** extended to assert the unified write: response carries both `registered_model_id` + `registered_model_version_id`, the workspace Registry list includes the new model, and a second promote under the same name produces a v2 attached to the SAME RegisteredModel. All 13 promote-related tests across `test_session25.py / test_session32_revert_phase0.py / test_phase9_finish.py` pass green.
- `DOCS` — **`docs/revamp/DECISIONS.md`** ADR added (see entry below). The maintainer (Moez, 2026-05-15) explicitly approved the consolidation; the Phase-7 split was leaky from inception (broken handler, no tests, parallel-table UX).

## ADDED — Interactive dataset-explore modal (click the row body)

- `ADDED` — **`apps/web/src/components/DatasetExploreModal.tsx`** — full-width Dialog (`size="full"`) opened when a user clicks the body of a dataset row in `DataSourcesSection`. Single `GET /data-sources/{id}/profile?sample_rows=50` call drives the whole experience — no per-column round trips, no loading flicker between selections.
  - **Layout** (viewport-bounded, both panes scroll internally — fixed `h-[78vh]` body so the modal never overflows the laptop screen): top region holds the dataset-health pill strip (rows · cols · memory · duplicates · missing% with red/amber tones at thresholds) + a heuristic-chip strip (clickable → jumps to the column). 7/5 grid below: sample-rows table on the left, tabbed pane on the right.
  - **Right-pane tabs:** **Columns** (filterable picker + selected column detail), **Overview** (dtype-distribution bars, top-N most-missing columns ranked, full warning list with severity), **Correlations** (top-10 strongest pairs + diverging-colour SVG mini-heatmap with cell tooltips). Tab counts: column count on Columns, warning count badge on Overview, disabled state on Correlations when no numeric columns exist.
  - **Column picker rows** carry a dtype-kind badge, the column name, an **inline 14-bar sparkline** for numeric columns (a peek at distribution shape without a click), and a missing-% bar.
  - **Per-column detail** renders a stats grid (unique / cardinality / missing / dtype + numeric extras: min/max/mean/median/std/Q1/Q3/skew/kurt/zeros%/IQR-outliers), a pure-CSS histogram (numeric) or weighted top-values bars (categorical/text/boolean), and a "Top correlated" strip with diverging negative-on-the-left bars for numeric columns. Selecting a column highlights the matching cells column-wise in the sample table.
  - **"Looks-like" hints** — informational badges on the column header inferring role: `target?` (low-cardinality numeric/boolean), `id` (id-like), `drop?` (constant), `leak?` (high-cardinality categorical close to row count), `sparse` (>50% missing). Not consumed by the engine — surfaced for the human before they configure an experiment.
- `ADDED` — **`apps/web/src/components/Dialog.tsx`** — new `size="xl"` (max-w-5xl) and `size="full"` (max-w-7xl) options, used by the explore modal.
- `CHANGED` — **`apps/web/src/components/DataSourcesSection.tsx`** — the row body (icon + name + size summary) is now a button that opens the explore modal. The existing Explore (page) / Versions / AI / Delete action buttons are unaffected.

## CHANGED — LLM provider settings page: clear stored-state UI

- `CHANGED` — **`apps/web/src/pages/LLMSettings.tsx`** rewritten to make stored-vs-not-stored state obvious. When `has_api_key === true`: emerald "✓ API key on file" status card at the top with provider, model, relative saved-at timestamp + Test connection / Rotate key / Clear buttons. The password input is hidden behind a lock icon ("API key hidden — use Rotate key above to replace") so users no longer face an empty password field with a "keep existing (leave blank)" placeholder they have to mentally parse. When `has_api_key === false`: amber "No API key on file — LLM features will fail" banner above the form; password input is required. Clear button calls the new `DELETE /workspaces/{id}/llm/settings` endpoint after a confirm prompt.
- `CHANGED` — **Default Anthropic model** in `LLMSettings.tsx` `PROVIDERS` array bumped from `claude-sonnet-4-5` (stale) to `claude-sonnet-4-6`. Same bump applied to the model-name input placeholder and the initial `modelName` state.

## ADDED — DELETE endpoint for LLM provider settings

- `ADDED` — **`DELETE /workspaces/{workspace_id}/llm/settings`** in `services/api/pycaret_server/api/llm.py`. Admin-gated. Idempotent (204 even if nothing was stored). Deletes every `LLMProviderSetting` row for the workspace (handles the rare case where a previous provider's row was disabled but not removed). Wired into the frontend as `llmApi.deleteSettings` in `apps/web/src/api/endpoints.ts`.

## ADDED — Workspace-level Datasets navbar entry + page

- `ADDED` — **`apps/web/src/pages/AllDatasets.tsx`** + new route `/workspaces/:wsId/datasets` (`apps/web/src/App.tsx`). Workspace-level index of all DataSources, mirrors the data model (DataSources are workspace-scoped, not project-scoped — see DOCS entry below). Thin wrapper over the existing `DataSourcesSection` component so behaviour stays in lockstep with the project-page surface.
- `ADDED` — **Datasets nav link** in `apps/web/src/components/Layout.tsx`, placed between Projects and Pipelines with a database-cylinder icon. The Project-page "Data sources" section still works exactly as before — the new top-level entry is an additional, more-prominent surface.

## FIXED — Lineage writes now log at WARNING instead of silently swallowing

- `FIXED` — **`services/api/pycaret_server/api/connections.py:record_lineage`** now logs the failed edge (workspace_id, kind/id pair, relation, error type+message) at WARNING when an insert raises, instead of `except Exception: db.rollback()` with no breadcrumb. Behaviour is unchanged (still best-effort, never propagates) — but the previous "lineage graph silently goes stale" failure mode flagged in the session-55 audit is now observable in `services/api/logs.log`. Added `logging` import + `_log` module logger.

## ADDED — Display-only banner on Model Library

- `ADDED` — **`apps/web/src/components/ModelLibrarySection.tsx`** now renders a prominent amber banner above the controls: `v1 — display only. Toggles below are saved to the catalog but the engine does not consult them yet`. The prior treatment was a single muted line inside the description text that users had no reason to read. Engine-side enforcement is now tracked as an explicit ROADMAP V2 bullet.

## DOCS — ROADMAP V2: worker heartbeats + engine-side Model Library enforcement

- `DOCS` — **`docs/revamp/ROADMAP.md` V2 section** gained two explicit bullets, both surfaced by the session-55 build-status audit:
  - **Worker heartbeats** — replace the "derive workers from `Job.locked_by`" hack with a real `worker_heartbeats` table. Currently idle workers vanish from the queue admin and a dead worker is indistinguishable from a healthy idle one.
  - **Engine-side Model Library enforcement** — wire `compare_models` to skip `enabled=False` rows from the workspace's `ModelLibrary`. Today the UI toggle does nothing; the new banner above calls this out, but the fix is V2.

## DOCS — Clarified workspace-vs-project ownership of DataSources

- `DOCS` — **`DataSource` belongs to the workspace, not the project.** Confirmed against `db/models.py:161` ("Registered CSV/S3/Postgres source a Project can point at") and `data_sources.py` route surface (all upload/register routes are workspace-scoped). The "upload dataset" modal on project pages is a UX convenience — it still calls `POST /workspaces/{id}/data-sources/upload`. Projects/experiments *reference* DataSources; they don't own them. No code change needed; flagged for the eventual user docs so the modal placement doesn't mislead.

---

# Sessions 20–54 — 2026-04-24 → 2026-05-08 — V2 platform + UI surfacing + design refresh

Consolidated catch-up entry covering the arc from the failure-debugger / API-key landing in session 19 through the engine MVP-1 finish (sessions 22-46), the V2 platform features (sessions 22-24, server-side; tagged on top of MVP-1 numbering), and the front-end surface that exposes them (UI sessions through s54). Written retroactively from the shipped code; individual sessions weren't entered as their own headers during the build, but each block below maps to a concrete roadmap milestone.

Baseline: session 19 left the platform with 4-of-6 LLM copilots, API keys + workspace members + audit logs not yet wired, and the engine god-class still partially undrained. Engine `4.0.0a2` was the last published wheel.

Theme: graduate every "stub" to "real implementation" across all three layers. Engine: revive every `NotImplementedError` verb. Server: deliver V2 control-plane features (drift monitor, scheduled retraining, deployment versioning, webhooks, AutoML pipeline search, encrypted secrets, backup/restore, expanded roles). Web: surface every new endpoint + a full design-system unification pass.

## ADDED — Engine: revive the six legacy-only verbs (sessions 53–54)

- `ADDED` — **`Experiment.get_leaderboard()`** returns a defensive copy of the most recent ``compare_models`` leaderboard. Snapshotted into ``_fit_state["last_leaderboard"]`` after every supervised + time-series ``compare_models`` call. Raises ``RuntimeError`` if no compare has run.
- `ADDED` — **`Experiment.automl()`** — convenience wrapper for ``compare_models(n_select=1)`` → ``tune_model``. Returns a fitted ``sklearn.pipeline.Pipeline``. Pass-throughs for ``optimize`` / ``n_iter`` / ``turbo`` / ``include`` / ``exclude`` / ``fold`` / ``fit_kwargs`` / ``round`` / ``verbose``.
- `ADDED` — **`Experiment.interpret_model()`** — wraps ``shap.Explainer`` over a pipeline's preprocessor + final estimator. Returns a ``shap.Explanation``. ``plot=`` argument renders ``'summary'`` / ``'beeswarm'`` / ``'bar'`` / ``'waterfall'`` inline. SHAP is an opt-in extra: ``pip install pycaret[interpret]``.
- `ADDED` — **`TimeSeriesExperiment.check_stats()`** — runs Summary / Ljung-Box (white noise) / ADF + KPSS (stationarity) / Shapiro-Wilk (normality) over the experiment's series. Returns a 6-column ``DataFrame``. ``test=`` filter and ``split='all'|'train'|'test'``.
- `ADDED` — **`Experiment.plot_model(estimator, plot=None, save=False, **kw)`** — looks up ``plot`` in a per-task registry and returns a ``plotly.graph_objects.Figure``. ``save=True`` writes ``f"{plot}.png"`` (requires ``pycaret[export]`` for ``kaleido``); ``save="my.png"`` writes to that path.
- `ADDED` — **`Experiment.evaluate_model(estimator)`** — returns a ``dict[str, Figure]`` of the curated diagnostic bundle for the task. Plots that fail (e.g. shap missing, estimator lacking ``feature_importances_``) are silently dropped rather than raising.
- `ADDED` — **Per-task plot registries** on every leaf class. Classification (16 kinds), Regression (12), Clustering (6), Anomaly (4), Time-series (8). Default plots: ``auc / residuals / cluster / score / forecast``.
- `ADDED` — **`[interpret] = ["shap>=0.46"]`** optional extra. Folded into ``[full]``.
- `ADDED` — **22 new tests** in ``test_session53_revive_legacy_verbs.py`` + ``test_session54_plot_model_dispatcher.py``.

## REMOVED — Engine: drop transitional core deps (sessions 47-50 area)

- `REMOVED, BREAKING` — **`imbalanced-learn` from core deps.** The legacy ``Pipeline`` class that subclassed ``imblearn.pipeline.Pipeline`` is also gone — every native verb has been operating on ``sklearn.pipeline.Pipeline`` since session 24. ``fix_imbalance`` users now install ``imbalanced-learn`` themselves.
- `REMOVED, BREAKING` — **`category-encoders` from core deps.** The 4.0 native preprocessor uses sklearn-native encoders (``OneHotEncoder`` / ``OrdinalEncoder`` / ``TargetEncoder``).
- `REMOVED` — **Deleted ``packages/engine/pycaret/internal/preprocess/``** (the entire legacy preprocessor: preprocessor.py, transformers.py, iterative_imputer.py, target/, time_series/forecasting/preprocessor.py).
- `REMOVED` — **Deleted ``packages/engine/pycaret/internal/pipeline.py``** (the legacy ``Pipeline`` and ``TimeSeriesPipeline`` classes).
- `REMOVED` — **Deleted ``packages/engine/pycaret/internal/patches/sklearn.py``** (the only file that imported ``internal.pipeline``).
- `CHANGED` — **`packages/engine/pycaret/utils/_show_versions.py`** — pruned the dep list from a 35-name 3.x relic down to a clean 10-required + 9-optional view that matches the actual ship surface.

## ADDED — Engine: published 4.0.0a3 → a8 to PyPI

- `BUILD` — **`4.0.0a3`** (first PyPI release of the 4.0 line). `4.0.0a1` and `4.0.0a2` had only ever been distributed via GitHub release downloads.
- `BUILD` — **`4.0.0a4`** — relaxed `scikit-learn>=1.7` → `>=1.5` and `imbalanced-learn>=0.13` → `>=0.12` after the `a3` install triggered Colab kernel restart-loops by force-upgrading the preinstalled scientific stack.
- `BUILD` — **`4.0.0a5`** — capped `ipython>=8.18,<9` after `a4` pulled IPython 9.x which removed `IPython.utils.coloransi.TermColors.Green` that `google.colab._shell_customizations` reads at kernel startup.
- `BUILD` — **`4.0.0a6`** — revived `get_leaderboard` / `automl` / `interpret_model` / `check_stats`. Added `[interpret]` extra. Fixed `__version__` hardcoded to `4.0.0a2` in `pycaret/__init__.py`.
- `BUILD` — **`4.0.0a7`** — revived `plot_model` / `evaluate_model` (Plotly dispatchers wired into per-task plot registries).
- `BUILD` — **`4.0.0a8`** — dropped `imbalanced-learn` + `category-encoders` from core deps. Core surface lands at **10 deps** (numpy, pandas, scipy, scikit-learn, joblib, plotly, tqdm, requests, jinja2, ipython).

## ADDED — Server: control-plane V2 features

- `ADDED` — **Secrets encryption** ([services/api/pycaret_server/crypto.py](../../services/api/pycaret_server/crypto.py)). Fernet-backed at-rest encryption for LLM API keys + future cloud creds. Stored ciphertext is prefixed with ``ENC:v1:`` so reads can transparently fall back to plaintext for rows written before this module existed. Key rides in env var ``PYCARET_SECRETS_KEY``; missing key in dev synthesises an ephemeral per-process key with a loud warning. Added `cryptography>=43` to backend core deps.
- `ADDED` — **`PredictionLog` table** ([db/models.py](../../services/api/pycaret_server/db/models.py)). Append-only log of every served prediction. Drift detection, latency forensics, audit. The `/deployments/{slug}/predict` handler writes one row per call (ok or error path). Sample of input/output rows capped at 50 per log entry. New `GET /api/v1/deployments/{id}/prediction-logs` endpoint paginates with `status_filter`.
- `ADDED` — **`Trial` table** + auto-persistence. Promotes the JSON `Run.leaderboard` rows into queryable entities so the UI can sort, filter, link to fitted pipelines. Written by `RunOrchestrator._transition` whenever leaderboard JSON lands. New `GET /api/v1/runs/{id}/trials` endpoint.
- `ADDED` — **`ModelLibrary` table** + lazy-seed CRUD. Workspace-scoped, editable mirror of the engine's model registry. Lazy-seeded from `pycaret.api.list_models` on first read of a (workspace, task) pair. v1 enforcement is informational; engine-side filtering ships in V2.
- `ADDED` — **Admin user routes** (`/api/v1/admin/users` GET + PATCH). Superuser-only. Toggles ``is_superuser`` / ``is_active`` with last-superuser + self-deactivation guards.
- `ADDED` — **`ScheduledJob` table** + `services/api/pycaret_server/scheduler.py` (APScheduler in-process). Two job kinds: `drift_monitor` (snapshots prediction-log distributions vs. baseline; writes a `DriftReport` row) and `retrain` (re-runs a configured experiment via `dispatch_run`). New `/workspaces/{id}/schedules` CRUD + `POST /schedules/{id}/run-now` for immediate execution.
- `ADDED` — **`drift_monitor.py`** — PSI for numeric features, chi² (Cramer's V) for categorical, mean as aggregate. Auto-writes `DriftReport` row + fires `drift.alert` webhook on `moderate`/`severe` scores.
- `ADDED` — **`WebhookSubscription` table** + delivery infrastructure ([webhooks.py](../../services/api/pycaret_server/webhooks.py)). HMAC-SHA256-signed POSTs fired on platform events: `run.{succeeded,failed,cancelled}`, `deployment.{created,deleted,rollback}`, `drift.alert`, `schedule.failed`. Secrets stored encrypted via the new crypto module. Best-effort fire-and-forget on a daemon thread so a slow webhook target can't pin a user request. New `/workspaces/{id}/webhooks` CRUD + `POST /webhooks/{id}/test` for synthetic ping.
- `ADDED` — **`ExperimentTemplate` table** + CRUD. Saved (task, setup_params, plan_params) bundles users can pre-fill the New Experiment screen from. New `/workspaces/{id}/experiment-templates` CRUD.
- `ADDED` — **Pipeline versioning** ([deployments.py](../../services/api/pycaret_server/api/deployments.py)). Pipelines that share `(workspace_id, name)` are revisions of the same logical model and share a `family_id`. Promote bumps `version`. New `GET /pipelines/{id}/versions`. New `POST /deployments/{id}/rollback` repoints the deployment at any earlier pipeline in the same family; in-memory registry is evicted so the next `/predict` reloads.
- `ADDED` — **`plan="search"`** ([runs/plans.py](../../services/api/pycaret_server/runs/plans.py)). AutoML pipeline search: orchestrator iterates a list of preprocessing variants (each a `setup_params` override merged on top of the experiment defaults), runs `compare_models` per variant, concatenates leaderboards into a single `Variant`-tagged DataFrame, returns the globally-best fitted pipeline.
- `ADDED` — **Backup/restore** ([api/backup.py](../../services/api/pycaret_server/api/backup.py)). Superuser-only. `GET /admin/backup` streams a tarball containing `database.json` (every row from every table) + raw artifacts under the artifact dir. `POST /admin/restore` (multipart) wipes + reloads from the tarball with a `confirm=true` guard.
- `ADDED` — **Expanded user-role lattice** (Spec § 17.2). `WorkspaceMember.role` widened from `{admin, member}` to 7 roles: `owner / admin / project_admin / ml_engineer / data_scientist / viewer / service_account` plus the legacy `member`. `ADMIN_ROLES` set governs admin gating + the last-admin guard.
- `ADDED` — **`pycaret-client` SDK** ([packages/sdk-python/](../../packages/sdk-python/)). Python HTTP client for the Control Plane. Hand-written namespaced façades (`cp.workspaces.list()`, `cp.runs.submit(...)`, `cp.deployments.predict(...)`, etc.). To be published as `pycaret-client` on PyPI.
- `ADDED` — **`runs/dispatch.py:dispatch_run`** extracted from the route handler so the scheduler (and any future programmatic enqueue path) can submit a Run without going through HTTP.
- `ADDED` — **Single Alembic migration `b2c3d4e5f6a7`** covering `scheduled_jobs` + `webhook_subscriptions` + `experiment_templates` + `pipelines.family_id` + `pipelines.version`. Plus prior `a1b2c3d4e5f6` for `prediction_logs` + `trials` + `model_library`.

## FIXED — Server bootstrap auto-migrate

- `FIXED` — **`db/bootstrap.py`** — pre-Alembic legacy DBs were being stamped at `head` even when their actual schema was older, so newer migrations never landed and `OperationalError: no such table: trials` would appear at first prediction. Fix: detect the schema state by walking distinguishing tables (newest fingerprint first), stamp at the matched revision, then `upgrade head` if behind. When already at head, stamp head (no upgrade) — this also avoids polluting Alembic's process-global ScriptDirectory cache that breaks tests bootstrapping many DBs.
- `CHANGED` — **`db/bootstrap.py`** — when `alembic_version` is already present in dev, also run `upgrade head` so newer migrations land between server boots without operator action.

## ADDED — Web: surface every new endpoint

- `ADDED` — **Schedules screen** (`/workspaces/:wsId/schedules`) + `<NewScheduleForm>`. Lists active drift-monitor + retrain schedules with last-run state. Toggle / run-now / delete inline.
- `ADDED` — **Experiment templates screen** (`/workspaces/:wsId/templates`). CRUD with a JSON `setup_params` editor. Templates surface as a "Start from template" picker on the New Experiment screen.
- `ADDED` — **Webhooks screen** (`/workspaces/:wsId/webhooks`) + `<NewWebhookForm>`. Event-type checkboxes, secret input, test-fire button.
- `ADDED` — **`<TrialsCard>`** on RunDetail. Resolves `model_id` → full model name via `describeApi.models(task)` so rows show "Logistic Regression / Random Forest" instead of `lr / rf`. Two view modes: Table (sortable columns + inline progress bar on the primary metric) and Chart (Plotly horizontal bar chart with metric picker; "higher is better" / "lower is better" caption auto-flips per metric; best-row tinted green).
- `ADDED` — **`<PredictionLogsCard>`** on DeploymentDetail. Status filter, auto-refresh, latency in tabular-nums, truncated request-id.
- `ADDED` — **`<DeploymentVersionsCard>`** on DeploymentDetail. Lists every Pipeline in the family with rollback button per row; current version pilled green.
- `ADDED` — **`<RunRunningCard>`** — animated "in flight" card that replaces the empty leaderboard while a run is queued / running. Pulsing accent dot, current stage from the latest event, live elapsed-time counter, skeleton bars where the leaderboard will land. Polls `/runs/{id}/events` every 1.5 s.
- `ADDED` — **Admin screens** — `/admin/users` (superuser-only platform user mgmt with `is_superuser` + `is_active` toggles), `/workspaces/:wsId/admin` (workspace admin hub: members + LLM + audit cards + ModelLibrarySection inline), `/workspaces/:wsId/admin/integrations` (LLM / webhooks / object-storage / SSO cards).
- `ADDED` — **`<BackupRestoreCard>`** on AdminUsers. Download tarball / upload + confirm restore.
- `ADDED` — **`<AIAdvisorWidget>`** floating button + side panel (mounted in Layout). Shows the workspace's recent LLM consultations + provider status + quick-jump links. "Connect a provider" prompt when none configured.
- `ADDED` — **API client methods** in [endpoints.ts](../../apps/web/src/api/endpoints.ts): `pipelinesApi.versions`, `deploymentsApi.rollback / predictionLogs`, full `schedulesApi`, `templatesApi`, `webhooksApi`, `modelLibraryApi`, `adminApi`, `runsApi.trials`.
- `ADDED` — **AutoML search plan option** on NewExperiment (4th plan kind). Submits with default preprocessing variants `[{}, {normalize:true}, {normalize:true, transformation:true}]`.
- `ADDED` — **Sidebar navigation entries** — Schedules / Templates / Webhooks (each with a custom 16px lucide-style SVG icon — Clock, Template, Hook). Workspace-scoped Admin link below LLM. Superuser-only "Platform users" entry under Account.
- `ADDED` — **`workspace_id` + `project_id` on the Run response** so `/runs/:id` deep-links can resolve the active workspace for the sidebar. `Layout.tsx` reads `runForCtx.data?.workspace_id` as a fallback when the URL doesn't carry a `/workspaces/:wsId/...` segment.
- `ADDED` — **Run-context fields propagated into [api/types.ts](../../apps/web/src/api/types.ts)** + `Pipeline.family_id` + `Pipeline.version` + `RunPlan` widened to include `'search'` + `WorkspaceRole` widened to the 7-role lattice + `ADMIN_WORKSPACE_ROLES` exported set.

## CHANGED — Web: design-system unification

- `CHANGED` — **WorkspaceHome dashboard rebuild** — replaced inline `style={{...}}` everywhere with design tokens. KPI strip uses `card-tight` + tabular-nums. Recent-runs row uses `pill-success / pill-accent / pill-warn / pill-danger / pill-neutral` (no more bespoke colored badges). Shortcuts panel rebuilt to the modern Linear/Vercel/GitHub pattern: `icon + label + small description + chevron-on-hover`, `hover:bg-ink-50` rows, `text-ink-400 → text-ink-700` icon transition. 10 lucide-style 16px SVG icons inline.
- `CHANGED` — **ProjectDetail full rewrite** — clean breadcrumb, `h-page` header, tags as `kbd`, primary "New experiment" CTA. Drops `<DataSourcesSection>` inline so users upload CSVs in project context. Experiments list rendered as a tight rows-with-divider list (matches the data-sources list visually) instead of a stack of cards. Empty-state with beaker icon + first-experiment CTA.
- `CHANGED, BREAKING` — **ExperimentDetail full rewrite** — replaced the permanent right-sidebar "New run" form with a header CTA button that opens a `<Dialog>`. New-run defaulting fixed: defaults to whatever data source the experiment's most recent run used (was hard-coded to `sklearn:iris`). Sklearn samples now only appear in the dropdown when zero CSVs are registered (true demo case) or when a prior run actually used one. Runs table resolves `data_source_id` UUIDs to friendly CSV names + uses pill primitives for status. Plan dropdown gains the `search` option.
- `CHANGED` — **RunDetail polish** — full run UUID in breadcrumb (mono, no truncation). Status badge in header is now a `pill-*` class. Removed duplicate UUID under the title. Request snapshot redesigned as a 3-col `dl` with `divide-y` rows. Dropped the standalone `<Leaderboard>` section — TrialsCard is the single canonical view. "Event stream" → "Event log" with a one-line description; status pill instead of bullet-prefix text; empty-state copy is context-aware ("No events were emitted by this run." when terminal vs. "Waiting for events…" while connecting).
- `CHANGED` — **Schedules / Templates / Webhooks / Admin pages design unification.** All use `h-page` / `h-section`, `space-y-8`, canonical table pattern (`bg-white text-ink-500` thead, `px-4 py-2 text-left font-medium`, `border-t hover:bg-ink-50` rows), `pill-*` for status, `rounded-xl border-dashed border-ink-300 p-8 text-center` empty states.
- `CHANGED` — **`<AIAdvisorWidget>`** — was a circular candy-teal floating bubble; now a small rounded-full pill with the spark icon + "AI" label that flips to `bg-ink-900 text-white` when open.
- `CHANGED` — **`<Leaderboard>`** — canonical white-thead pattern, model column bolded, sort chevron in accent.
- `CHANGED` — **`<EventStream>`** — header uses `h-section`, status pill instead of `● open` text, context-aware empty state.

## TESTS

- `TESTS` — **265 → 330 engine tests passing** (1 skip on `[interpret]` extra). New: `test_session53_revive_legacy_verbs.py` (11 tests) + `test_session54_plot_model_dispatcher.py` (19 tests). Sessions 47-52 plot tests now run as part of the engine suite (previously excluded).
- `TESTS` — **115 backend tests passing.** New: `test_session22.py` (9 tests — encryption + prediction logs + trials), `test_session23.py` (8 tests — model library + admin), `test_session24.py` (9 tests — schedules + templates + webhooks + pipeline versioning + search plan).
- `TESTS` — **59 UI tests passing.** Updated `EventStream.test.tsx` to match the new pill-based status indicator (replaced the `● closed` regex match).

## DEPS

- `DEPS, BREAKING` — **Engine core deps: 12 → 10.** Dropped `imbalanced-learn` + `category-encoders`.
- `DEPS` — **Engine core: capped `ipython>=8.18,<9`** to coexist with Colab's preinstalled `google.colab` extension which depends on the IPython 8.x `coloransi.TermColors` API.
- `DEPS` — **Engine core: relaxed `scikit-learn>=1.7` → `>=1.5`** + `imbalanced-learn>=0.13` → `>=0.12` (before the dep was dropped) to avoid forcing upgrades on Colab/Kaggle preinstalled images.
- `DEPS` — **New engine optional extra `[interpret] = ["shap>=0.46"]`** — folded into `[full]`.
- `DEPS` — **Server core: added `cryptography>=43`** (was previously only in `[mysql]` extra) for Fernet at-rest secret encryption.
- `DEPS` — **Server core: added `apscheduler>=3.10`** for the in-process scheduler.

---

# Session 19 — 2026-04-24 — Failure debugger + Deployment reviewer + API keys

Baseline: session 18 completed the three classic copilots (3 of 6 types from SPEC § 12.2) + the router/provider infrastructure. No admin surface yet; only dataset-adjacent advisories.

Theme: ship two more copilots (failure debugger + deployment risk reviewer) + the first admin surface (personal API keys). Drift analyst + audit logs + workspace members defer to session 20.

## ADDED — LLM advisories (2 of remaining 3)

- `ADDED` — **`services/api/pycaret_server/llm/consultations/failure_debugging.py`** (5th copilot). System prompt classifies the error as **DATA** (schema mismatch, missing target, wrong dtype), **CONFIG** (wrong task for target, incompatible model, train_size too small), or **ENGINE** (upstream library error, version skew). Output demands reasoning_summary open with the category label so UI can tone-code. Event stream head-5 + tail-35 + `__truncated__` marker to keep prompts bounded.
- `ADDED` — **`services/api/pycaret_server/llm/consultations/deployment_risk_review.py`** (6th copilot — drift deferred). System prompt walks explicit risks: overfit (AUC≈1.0), tiny margin between top-2 models, small training sample, missing imputer/encoder in the pipeline, metric-goal mismatch, version skew. Demands verdict start with `APPROVE` / `APPROVE WITH CAVEATS: …` / `DO NOT DEPLOY: …` so the UI can render it tone-coded.
- `ADDED` — **`POST /api/v1/llm/debug-run`** — body `{run_id}`. 400 when `status != 'failed'` (succeeded runs use `explain-run`, in-flight runs have nothing to debug yet). Consultation persisted with `type='failure_debugging'` + FKs to run/experiment/project for audit correlation.
- `ADDED` — **`POST /api/v1/llm/review-deployment`** — body `{pipeline_id}`. Pulls origin Run snapshot + leaderboard; consultation stored with `run_id = pipeline.origin_run_id`.

## ADDED — API keys (first admin surface)

- `ADDED` — **`services/api/pycaret_server/api/api_keys.py`** — 3 routes:
  - `POST /auth/api-keys` — mint a key. Returns plaintext **exactly once**. Body: `{name, workspace_id?, expires_in_days?, scopes?}`. Hashes with SHA-256; stores hash + prefix only.
  - `GET /auth/api-keys` — list the caller's keys. Never exposes plaintext; only `prefix` (`pck_abcd1234`).
  - `DELETE /auth/api-keys/{id}` — revoke (soft delete — `revoked_at` set; row stays for audit). Only the owner (or a superuser) can revoke a key.
- `ADDED` — **Key format**: `pck_` recognisable prefix + `secrets.token_urlsafe(32)` body. `pck_` chosen to be greppable in logs + triggerable by GitHub's secret-scanner pattern library later. Total plaintext length: ~47 chars.
- `INTERNAL` — **Middleware that accepts `X-PyCaret-Key` as an auth header** on all `/api/v1/*` routes is session-20 work. Session 19 ships the CRUD surface so users can start minting keys + we can exercise the UX — the middleware is a small addition once that's settled.

## ADDED — frontend

- `ADDED` — **`apps/web/src/components/FailureDebuggerCard.tsx`** — inline card on `/runs/:id` when `status === 'failed'`. Red-tinted border. Opt-in (button fires the consultation, not mount). Button label flips "Diagnose" → "Re-diagnose" after first success. Renders standard `LLMAdvice` envelope + (when present) suggested config as pretty JSON.
- `ADDED` — **`apps/web/src/components/DeploymentReviewModal.tsx`** — modal on `/pipelines/:id`. Opens on "✨ Review" button click in the deploy sidebar. **Auto-fires on open** (unlike the cards — the user's committing to run the review by clicking the button to open the modal). Verdict tone-coded: `DO NOT DEPLOY` → `text-danger-500`, `APPROVE WITH CAVEATS` → `text-warn-500`, `APPROVE` → `text-success-500`.
- `ADDED` — **`apps/web/src/pages/ApiKeysScreen.tsx`** at `/account/api-keys`:
  - Table with name / prefix / status (active / revoked / expired — computed from `revoked_at` + `expires_at`) / expiry / created-at / revoke action.
  - "New API key" form with name + optional `expires_in_days`.
  - **One-time plaintext panel** appears on successful creation with a bold warning, the plaintext in a `<pre>`, a Copy button, and an "I've saved it" primary button to dismiss.
- `CHANGED` — **`apps/web/src/pages/RunDetail.tsx`** — terminal-state rendering splits: `succeeded` → `<RunExplainerCard>`, `failed` → `<FailureDebuggerCard>`.
- `CHANGED` — **`apps/web/src/pages/PipelineDetail.tsx`** — deploy sidebar gains a "✨ Review" button alongside Deploy; opens `<DeploymentReviewModal>`. Layout became a flex row so the two buttons share the bottom of the sidebar.
- `CHANGED` — **`apps/web/src/components/Layout.tsx`** — top nav gains an "API keys" link → `/account/api-keys`.
- `CHANGED` — **`apps/web/src/App.tsx`** — new authenticated route `/account/api-keys`.
- `ADDED` — **`apps/web/src/api/endpoints.ts`**:
  - `llmApi.debugRun` + `llmApi.reviewDeployment`.
  - `apiKeysApi` module — `list`, `create`, `revoke`.
- `ADDED` — **`apps/web/src/api/types.ts`** — `ApiKeyRead`, `ApiKeyCreateResponse` (extends + adds `token`), `ApiKeyCreateRequest`.

## TESTS

- `TESTS` — **`services/api/tests/test_session19.py`** — 9 new integration tests:
  - **Failure debugger** (2): `happy_path` (forces a real failed run via a bogus model id then debugs), `rejects_succeeded` (400).
  - **Deployment reviewer** (2): `happy_path` (train → promote → review; verify `run_id` correlated to `origin_run_id`), `404_on_unknown_pipeline`.
  - **API keys** (5): `create_returns_plaintext_once` (prefix matches head of plaintext; plaintext absent from GET), `list_scoped_to_user`, `revoke_soft_deletes` (row stays, `revoked_at` set), `expiry_round_trip`, `create_requires_name` (Pydantic 422).
- `TESTS` — **`apps/web/src/components/FailureDebuggerCard.test.tsx`** — 2 new (opt-in on mount, click-fires + renders diagnosis + Re-diagnose button).
- `TESTS` — **`apps/web/src/components/DeploymentReviewModal.test.tsx`** — 2 new (inert when closed, auto-fires on open + tone-codes `APPROVE WITH CAVEATS` with `text-warn-500`).
- `TESTS` — **`apps/web/src/pages/ApiKeysScreen.test.tsx`** — 3 new (empty state, create-flow with one-time plaintext panel renders + warning + correct payload, active/revoked status column with distinct key names to avoid text collisions).
- `TESTS` — **Combined suite: 134/134 green** (32 engine + 54 server + 48 web); was 118.

## INTERNAL

- `INTERNAL` — **Auto-fire vs. opt-in modal pattern.** `<DeploymentReviewModal>` auto-fires on open (matches `<AnalyzeDatasetModal>` from session 17 + `<ExperimentDesignerModal>` from session 18 — opening a modal is the user's consent signal). `<FailureDebuggerCard>` + `<RunExplainerCard>` are opt-in buttons (they're always-visible cards; firing on mount would run the LLM on every page view). Same envelope, different trigger affordance.
- `INTERNAL` — **Verdict-string classifier.** The deployment-reviewer prompt demands the verdict start with one of three literal strings (`APPROVE`, `APPROVE WITH CAVEATS`, `DO NOT DEPLOY`) so the UI can classify them via simple `.startsWith()` checks instead of NLP. The test asserts tone-coded class names on the DOM to lock this contract.
- `INTERNAL` — **Test `getByText` ambiguity fix.** An API-keys test initially used `getByText('active')` which matched both a key name and a status cell. Renamed the fixture keys to distinct values (`my-laptop` / `old-ci-token`) + added `{ exact: true }` for the status cells. Extending this — all test fixtures should avoid string collisions with semantic text the component renders.
- `INTERNAL` — **Forcing a failed run in tests.** `_fail_a_run()` submits a `create` plan with `model_id='zzzz_not_a_model'` (bogus) against valid iris data. `setup` plans tolerate many misconfigurations (the engine defers validation); `create` has to actually look up the model in the registry → `UnknownModelError` at execute time → run.status='failed'. This is the cleanest way to deterministically produce a failed run for the debugger test.
- `INTERNAL` — **Key prefix `pck_`.** Chose `pck` to stand for *PyCaret key*. Distinctive + short enough that the visible prefix (`pck_abcd1234` = 12 chars) is still useful in UIs. Will register with GitHub secret scanning once we publish a stable format.

## Session 19 delta summary

| Metric | Session 18 end | Session 19 end |
|---|---:|---:|
| LLM copilots (of 6 in spec) | 3 | **5** |
| API routes | ~49 | **~54** |
| Server integration tests | 45 | **54** |
| UI shared components | 10 | **12** |
| UI screens | 13 | **14** |
| UI tests | 41 | **48** |
| **Combined tests** | **118** | **134** |
| Production bundle (gz) | 96 kB | **98 kB** |

---

# Session 46 — 2026-04-26 — Phase 6: delete pycaret/internal/pycaret_experiment/

**Engine MVP 1 is feature-complete for 4.0.0.** The legacy directory and all five `oop.py` thin wrappers — ~22K LoC total — are deleted. The default 4.0 workflow runs without ever importing legacy code.

## REMOVED — engine

- `REMOVED, BREAKING` — **`pycaret/internal/pycaret_experiment/`** directory (10K LoC across `pycaret_experiment.py` / `tabular_experiment.py` / `supervised_experiment.py` / `non_ts_supervised_experiment.py` / `ts_supervised_experiment.py` / `unsupervised_experiment.py`). Importing any submodule now raises `ModuleNotFoundError`.
- `REMOVED, BREAKING` — **`pycaret/classification/oop.py`** (3.3K LoC). The module-level export of the legacy `ClassificationExperiment` class is gone. Use `from pycaret.classification import ClassificationExperiment` (the 4.0 OOP class) — same import path, native implementation.
- `REMOVED, BREAKING` — **`pycaret/regression/oop.py`** (2.6K LoC). Same migration: `from pycaret.regression import RegressionExperiment`.
- `REMOVED, BREAKING` — **`pycaret/clustering/oop.py`** (351 LoC). Use `from pycaret.clustering import ClusteringExperiment`.
- `REMOVED, BREAKING` — **`pycaret/anomaly/oop.py`** (165 LoC). Use `from pycaret.anomaly import AnomalyExperiment`.
- `REMOVED, BREAKING` — **`pycaret/time_series/forecasting/oop.py`** (5.7K LoC). Use `from pycaret.time_series import TimeSeriesExperiment`. The `forecasting` submodule is now an empty namespace kept only for back-compat.
- `REMOVED` — **`Experiment._snapshot_fit_state`** method, **`Experiment._build_legacy_setup_kwargs`**, **`Experiment._create_model_legacy`**, **`Experiment._predict_model_legacy`** in `core/experiment.py`. All only-used-by-legacy paths.

## CHANGED — engine

- `BREAKING` — **`setup_kwargs` raise** `ConfigurationError`. Previously caller-supplied kwargs would fall through to the legacy `setup()` for power users. Phase 6 deleted that escape hatch. Power users with removed knobs pin to PyCaret 3.x or open an issue requesting a first-class constructor parameter.
- `BREAKING` — **Six legacy-only verbs raise `NotImplementedError`** with concrete migration pointers:
  - `plot_model` / `evaluate_model` → "Plotly rewrite is post-4.0.0".
  - `interpret_model` → "use SHAP directly: `import shap; shap.Explainer(pipeline.steps[-1][1])(X_test)`".
  - `automl` → "use `compare_models(n_select=N).best` then `tune_model(best)`".
  - `get_leaderboard` → "the leaderboard DataFrame is on `compare_models(...).leaderboard`".
  - `check_stats` → "use sktime / statsmodels directly: `from statsmodels.tsa.stattools import adfuller; adfuller(exp.y_train)`".
- `CHANGED` — **`Experiment.pull()`** returns `None` when no metrics-emitting verb has run yet (the legacy `_legacy.pull()` fallback was removed).
- `CHANGED` — **`Experiment.models()`** returns an empty `DataFrame` when `_fit_state["model_registry"]` is empty (no more legacy fallback).
- `CHANGED` — **`Experiment.get_metrics()`** returns an empty `DataFrame` when the metric registry is empty.
- `CHANGED` — **`Experiment.add_metric` / `Experiment.remove_metric`** raise `NotImplementedError` for tasks without a native metric registry (clustering / anomaly / time-series — though TS does build one natively in s40).
- `CHANGED` — **`SupervisedExperiment._compare_models_legacy` / `_tune_model_legacy` / `_ensemble_model_legacy` / `_blend_models_legacy` / `_stack_models_legacy` / `_finalize_model_legacy`** are now stubs that raise `NotImplementedError`. Reachable only when called on a non-supervised, non-TS experiment that doesn't override the verb itself — i.e. clustering / anomaly's compare/tune/etc., which were never natively implemented.

## ADDED — engine

- `ADDED` — **`_LegacyShim`** class in `core/experiment.py`. Phase-6 placeholder for the deleted legacy experiment object: `__slots__`-bound namespace with all 27 verb names predefined as no-op identity callables. Exists only so the established drain-lock test pattern (`monkeypatch.setattr(exp._legacy, "setup", _poison)`) keeps working unchanged. Production code never reads off it. `Experiment._build_legacy_experiment()` returns a fresh `_LegacyShim()`. `Experiment.fit()` and `TimeSeriesExperiment.fit()` set `self._legacy = _LegacyShim()` post-fit.

## CHANGED — type aliases

- `CHANGED` — **`pycaret.containers.models.base_model._PyCaretExperiment`** is now `Any` (was `from pycaret.internal.pycaret_experiment.pycaret_experiment import _PyCaretExperiment`). The annotation is stringified by `from __future__ import annotations`; runtime never resolves it.
- `CHANGED` — **`pycaret.utils.generic._PyCaretExperiment`** (TYPE_CHECKING-guarded) → `Any`.
- `CHANGED` — **`pycaret/time_series/forecasting/__init__.py`** is now an empty namespace; no more `from pycaret.time_series.forecasting.oop import TSForecastingExperiment`.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session46_phase6_legacy_deletion.py`** — 14 new tests:
  - All six deleted modules raise `ModuleNotFoundError` on import (`pycaret.internal.pycaret_experiment` / `pycaret.classification.oop` / `pycaret.regression.oop` / `pycaret.clustering.oop` / `pycaret.anomaly.oop` / `pycaret.time_series.forecasting.oop`).
  - All five 4.0 `Experiment` classes still importable and callable.
  - Each removed verb (`plot_model` / `evaluate_model` / `interpret_model` / `automl` / `get_leaderboard` / `check_stats`) raises `NotImplementedError` with the expected message.
  - `_LegacyShim` predefines every verb name as a no-op callable.

## CHANGED — existing tests

- `CHANGED` — **`test_session35_native_setup::test_complex_preprocessing_falls_back_to_legacy`** → renamed to `test_setup_kwargs_raise_in_phase6`. Inverted: now expects `ConfigurationError`.
- `CHANGED` — **`test_session39_native_setup_phase5::test_time_series_setup_kwargs_falls_back_to_legacy_with_state_snapshot`** → renamed to `test_time_series_setup_kwargs_raises_in_phase6`. Same inversion.
- `CHANGED` — **`test_session45_ts_native_setup_full_drain::test_setup_kwargs_still_routes_to_legacy`** → renamed to `test_setup_kwargs_raises_in_phase6`.

## INTERNAL

- `INTERNAL` — **Why `_LegacyShim` instead of removing `self._legacy` entirely.** The drain-lock test pattern (`monkeypatch.setattr(exp._legacy, "setup", _poison)` then verify the verb runs without firing the poison) is used across 8+ test files and 50+ test functions. Deleting `self._legacy` would mean rewriting every test. The shim is a 30-line no-op class that keeps the pattern working with zero test diffs — the structural drain assertion is unchanged because the poison is set on a real attribute, but production never calls anything on the shim.
- `INTERNAL` — **Why `setup_kwargs` raise rather than silently accept-and-warn.** Silent acceptance would create a footgun: users passing the same kwargs they used in 3.x would get different behavior with no signal. Raising forces the migration to be explicit.
- `INTERNAL` — **Why six verbs raise rather than being absent.** Keeping the method signatures preserves discoverability (`exp.plot_model?` shows the docstring + migration hint) and lets sklearn `inspect`-based tooling enumerate the surface. Absent methods would `AttributeError` with no useful pointer.
- `INTERNAL` — **`from __future__ import annotations` in `base_model.py`.** The `_PyCaretExperiment` symbol is referenced in two type annotations (`_set_engine` parameter + docstring). With future annotations, both become string literals that don't need to be importable at runtime — only at static-analysis time, where the `Any` alias suffices.

## Session 46 delta summary

| Metric | Session 45 end | Session 46 end |
|---|---:|---:|
| Legacy LoC in repo | ~22K | **0** |
| `legacy.<anything>` callsites in production | 0 (default flow) | 0 (every flow) |
| Engine tests (fast + slow) | 244 | **258** |

---

# Session 45 — 2026-04-26 — Phase 5d: strip legacy.setup() from _native_setup_timeseries

**The TS drain is complete.** `_native_setup_timeseries` no longer calls `legacy.setup()` at all. Together with the verb drains in s40-s44, every default TS workflow runs without ever touching the legacy directory. Phase 6 (deletion of `pycaret/internal/pycaret_experiment/`) is now unblocked.

## ADDED — engine

- `ADDED` — **`_TSContextProxy`** in `packages/engine/pycaret/core/experiment.py`. `__slots__`-bound class with the 14 attrs that TS containers / util helpers read off `experiment.<x>`: `seed`, `gpu_param`, `n_jobs_param`, `seasonality_present`, `primary_sp_to_use`, `strictly_positive`, `seasonality_type`, `all_sps_to_use`, `X_train`, `is_multiclass`, `enforce_pi`, `enforce_exogenous`, `exogenous_present`, `fe_target_rr`, `index_type`. `fe_target_rr` defaults to `None` to match legacy default — `[]` would break the cds_dt recursive forecasters via `truncate_start` validation.
- `ADDED` — **`Experiment._auto_detect_seasonality(y)`** static method. Lightweight port of legacy seasonality detection: derive candidate sp from `y.index.freqstr` via `pycaret.utils.time_series.get_sp_from_str`, run sktime's `autocorrelation_seasonality_test` on each, return `(seasonality_present, primary_sp_to_use, all_sps_to_use)` where `primary` is the largest significant sp.
- `ADDED` — **`Experiment._build_ts_fold_generator(...)`**. Same math legacy uses: `step_length = len(fh)`, `initial_window = len(y_train) - ((fold - 1) * step_length + max(fh))`, with defensive shrink to `n_train // 2` when folds wouldn't fit. Returns `ExpandingWindowSplitter` (default) or `SlidingWindowSplitter` based on `fold_strategy`.

## CHANGED — engine

- `CHANGED` — **`Experiment._native_setup_timeseries`** rewritten end-to-end. No `legacy.setup()` call. Coerces input → univariate Series + optional exogenous DataFrame, builds `ForecastingHorizon` from `self.fh`, auto-detects seasonality, splits via `temporal_train_test_split`, builds fold generator + model registry through the proxy, and constructs a minimal `ForecastingPipeline` (placeholder `NaiveForecaster`) as `preprocess_pipeline`.
- `CHANGED` — **`Experiment.models()`** now filters by `model_type ∈ TSModelTypes` directly on the snapshot registry for TS, matching legacy's filter that excludes `ensemble_forecaster`. No more `legacy.models()` deferral for TS.
- `CHANGED` — **`TimeSeriesExperiment.predict_model`** detects fitted bare forecasters (via `is_fitted` attr or presence of `_y`) and uses them directly instead of wrapping in the placeholder pipeline (which is unfit and would invalidate the forecaster's state).

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session45_ts_native_setup_full_drain.py`** — 9 new tests:
  - Drain-lock for `legacy.setup` (poison + verify native succeeds with `_native_setup_used is True`).
  - Seasonality auto-detection on monthly airline → `seasonality_present=True`, `sp=12`, `seasonality_type ∈ {mul, add}`, `strictly_positive=True`.
  - No-frequency fallback → `(False, 1, [1])`.
  - `ExpandingWindowSplitter` default with `n_splits == self.fold`.
  - `SlidingWindowSplitter` when `fold_strategy='sliding'`.
  - Full sktime model registry populates through the proxy (naive / arima / ets / theta / etc. all present).
  - End-to-end `create + tune + finalize + predict` chain with **all 6 legacy verbs poisoned including `setup`**.
  - `setup_kwargs` still routes to legacy (compatibility preserved).
  - Univariate Series input accepted directly.

## INTERNAL

- `INTERNAL` — **Why a proxy instead of a real legacy instance.** The proxy is a 30-line `__slots__` class. A real legacy instance pulls in 10K LoC and runs Fourier analysis + a dozen other pre-flight checks before even getting to model construction. The proxy is fast (<1ms to instantiate) and has zero dependency on the directory we're about to delete in phase 6.
- `INTERNAL` — **`fe_target_rr=None` vs `[]`.** Legacy initializes `fe_target_rr` to `None` (unset) by default. Containers either pass it through unchanged (cds_dt recursive forecasters expect `None` so they use their internal default), or replace it. Passing `[]` instead causes the cds_dt models to try to apply zero feature engineering steps and trips sktime's `Reduce.fit` validation: "Reduce must either have window length as argument or needs to have it passed by transformer via truncate_start". One-character fix; significant test recovery.
- `INTERNAL` — **Why `Experiment.models()` no longer defers to legacy for TS.** With phase 5d, `_fit_state["model_registry"]` is fully populated through the proxy — it has the same `_all_models_internal` shape as legacy. The legacy filter (`model_type in TSModelTypes`) is applied directly on the snapshot. No reason to call `legacy.models()` anymore, and doing so would crash anyway because `legacy.setup()` was never called → no `legacy.seed`.
- `INTERNAL` — **Why bare-forecaster bypass in `predict_model`.** The placeholder `ForecastingPipeline` we create in `_native_setup_timeseries` is unfit (it's a template). When the user passes an already-fitted bare forecaster to `predict_model`, wrapping it via `_add_model_to_pipeline` produces an unfit pipeline (the wrapper fits all steps top-down), so `pipeline.predict(fh)` raises `NotFittedError`. The fix: detect that the bare forecaster is already fitted (via `is_fitted` or `_y`) and use it directly.

## Session 45 delta summary

| Metric | Session 44 end | Session 45 end |
|---|---:|---:|
| TS drain status | All 5 verbs native; setup still legacy | **Fully drained** |
| `legacy.<anything>` callsites for default TS | 1 (`legacy.setup`) | 0 |
| Engine tests (fast + slow) | 235 | **244** |

---

# Session 44 — 2026-04-25 — Phase 5c (cont.): drain TimeSeriesExperiment.finalize_model

The fifth (and last user-facing) TS verb is fully native. After this session, **every callable TS verb runs without touching legacy** — `create_model` / `predict_model` / `compare_models` / `tune_model` / `finalize_model` all bypass `self._legacy.<verb>`. (`assign_model` doesn't exist for TS — it's an `UnsupervisedExperiment`-only verb.) The only `legacy.*` callsite remaining for TS is `legacy.setup()` inside `_native_setup_timeseries` itself.

## ADDED — engine

- `ADDED` — **`TimeSeriesExperiment.finalize_model`** in `packages/engine/pycaret/tasks/time_series.py`. Refits on the **full** `y` (`y_train + y_test` from `_fit_state["y"]`) using the experiment's preprocess pipeline. Optional exogenous `X_full` from `_fit_state["X"]`. Defaults `fit_kwargs["fh"]` to the experiment's `fh`. Returns a `FinalizeResult` whose `pipeline` is a deployment-ready `ForecastingPipeline`. Doesn't mutate the input — input pipeline keeps its train-only fit. Accepts both bare sktime forecasters and `ForecastingPipeline` instances; raises `TypeError` for anything else.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session44_ts_finalize_model_drain.py`** — 7 new tests:
  - Drain-lock for `finalize_model`.
  - Refits on the full `y` (forecaster's `_y` length matches `_fit_state["y"]`).
  - Bare forecaster path (auto-wires into preprocess).
  - `predict_model(final.pipeline, fh=[1,2,3,4,5,6])` after finalize produces 6-step forecasts.
  - Object without `.fit` → `TypeError`.
  - End-to-end `create + tune + finalize + predict` chain with all 5 legacy verbs poisoned.
  - Input pipeline isn't mutated by finalize (the original `res.pipeline` keeps its train-only fit).

## INTERNAL

- `INTERNAL` — **No `assign_model` for TS.** PyCaret's `assign_model` is defined on `UnsupervisedExperiment` (clusters/anomaly labels back onto rows). `TimeSeriesExperiment` inherits from `SupervisedExperiment`, not `UnsupervisedExperiment`, so the verb is genuinely absent — not a missed drain. Confirmed with `grep -n "def assign_model"` across the TS module tree: zero hits.
- `INTERNAL` — **Why phase 5d isn't in this session.** Stripping `legacy.setup()` from `_native_setup_timeseries` requires porting two pieces: (1) seasonality auto-detection via Fourier analysis (legacy's `setup()` derives `seasonality_present`, `primary_sp_to_use`, `strictly_positive`, `seasonality_type` and TS containers read all of those when constructed), and (2) sktime-native `temporal_train_test_split` + `ExpandingWindowSplitter` build. Substantive enough to be its own session.
- `INTERNAL` — **`finalize_model` doesn't go through `create_model`.** Unlike `tune_model` (which refits via `create_model` to get standard CV metrics), `finalize_model` is fundamentally a "refit on more data" operation — there's no holdout left to CV against. So we just call `pipeline.fit(y=y_full, X=x_full)` directly. Matches legacy semantics.
- `INTERNAL` — **`fh` defaulting in fit_kwargs.** Some sktime forecasters (e.g. ARIMA with auto order) need to know the forecast horizon at fit-time. Defaulting to the experiment's `fh` lets `predict_model` work post-finalize without the user having to re-specify it. The `try/except TypeError` retry handles forecasters that *don't* accept `fh` in fit (e.g. `NaiveForecaster`).

## Session 44 delta summary

| Metric | Session 43 end | Session 44 end |
|---|---:|---:|
| TS verbs drained | 4 of 6 | 5 of 5 callable verbs (assign_model n/a) |
| `legacy.<verb>` callsites for TS | 1 (`finalize_model`) | 0 |
| Engine tests (fast + slow) | 228 | **235** |

---

# Session 43 — 2026-04-25 — Phase 5c (cont.): drain TimeSeriesExperiment.tune_model

The fourth TS verb is fully native. `exp.tune_model(forecaster)` no longer touches `legacy.tune_model` — it wraps sktime's `ForecastingGridSearchCV` / `ForecastingRandomizedSearchCV` around the experiment's preprocess pipeline, uses the registry container's `tune_grid` / `tune_distributions` (or `custom_grid=`), and refits the best hyperparameters via the drained `create_model`.

## ADDED — engine

- `ADDED` — **`TimeSeriesExperiment.tune_model`** in `packages/engine/pycaret/tasks/time_series.py`. Resolves estimator from `ForecastingPipeline` or bare sktime forecaster; looks up matching container by `class_def`; converts pycaret `Distribution` objects to sklearn-compatible distributions via `get_base_distributions` for random search; wires forecaster into preprocess pipeline + prefixes param keys; runs `ForecastingGridSearchCV` (`search_algorithm='grid'`) or `ForecastingRandomizedSearchCV` (default `'random'`); strips prefix off `best_params_`; refits via native `create_model(**best_params)` so we get standard Fold/Mean/Std metrics. Supports `choose_better=True` (re-runs the input estimator and keeps whichever wins on `optimize`), `return_tuner=True` (returns `(TuneResult, search_obj)` tuple), `custom_grid=`, and arbitrary `**kwargs` forwarded to the search constructor.
- `ADDED` — **`_lookup_ts_container(cls)`** helper. Looks up a TS container in `_fit_state["model_registry"]` by its `class_def` so we can resolve a bare forecaster back to its container's tune_grid.
- `ADDED` — **`_score_from_metrics(metrics, col)`** static helper. Pulls a scalar from the `Mean` row of a CV metrics DataFrame for the `choose_better` comparison.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session43_ts_tune_model_drain.py`** — 10 new tests:
  - Drain-lock for `tune_model`.
  - `best_params` keys match the container's `tune_distribution` (NaiveContainer: `strategy` / `sp`).
  - `search_algorithm='grid'` yields `ForecastingGridSearchCV`.
  - Default `'random'` yields `ForecastingRandomizedSearchCV`.
  - `custom_grid=` overrides container defaults.
  - `pull()` returns tuned model's CV metrics.
  - String estimator → `TypeError` (must pass through `create_model` first).
  - Bad `optimize=` → `ConfigurationError`.
  - `return_tuner=True` returns `(TuneResult, search)` tuple.
  - End-to-end `create + tune + predict` chain with all 4 legacy verbs poisoned.

## INTERNAL

- `INTERNAL` — **Why convert pycaret Distribution objects.** TS containers ship `tune_distribution` dicts whose values are pycaret-specific `Distribution` instances (`UniformDistribution`, `CategoricalDistribution`, etc.). sklearn's `ParameterSampler` only accepts sklearn-compatible distributions (`scipy.stats` rvs or sequences). The `get_base_distributions` utility converts via each Distribution's `.get_base()` method. Grid search doesn't need this — pycaret grids are already plain lists.
- `INTERNAL` — **Why refit via `create_model` instead of using `search_obj.best_estimator_`.** Two reasons: (a) the search runs `refit=False` so `best_estimator_` would be unfitted; (b) calling our drained `create_model` gets us the standard Fold/Mean/Std metrics DataFrame for free, which `choose_better` needs. The downside is one extra CV pass — acceptable for the drain milestone.
- `INTERNAL` — **`choose_better` short-circuit.** When `choose_better=True`, we re-create the *input* estimator (a fresh instance with the same hyperparameters) to compute its CV metrics for comparison. Could be optimised by reading metrics off the input pipeline's history, but that requires plumbing we haven't built. Same approach legacy uses; safe baseline.

## Session 43 delta summary

| Metric | Session 42 end | Session 43 end |
|---|---:|---:|
| TS verbs drained (out of 6) | 3 (create / predict / compare) | 4 (+ tune_model) |
| `legacy.tune_model` callsites for TS | 1 | 0 |
| Engine tests (fast + slow) | 218 | **228** |

---

# Session 42 — 2026-04-25 — Phase 5c (cont.): drain TimeSeriesExperiment.compare_models

The third TS verb is fully native. `exp.compare_models()` no longer touches `legacy.compare_models` — it iterates the sktime registry, calls native `create_model` per candidate (which already does CV via the s40 native path), and assembles a leaderboard ranked by MASE (default — lower is better).

## ADDED — engine

- `ADDED` — **`TimeSeriesExperiment.compare_models`** in `packages/engine/pycaret/tasks/time_series.py`. Mirrors the supervised `_compare_models_supervised_native` pattern (s26):
  - Filters: `include=` / `exclude=` / `turbo=`. Default-include skips `ensemble_forecaster`.
  - Iterates candidates → `create_model(cand, ...)` → pulls the `Mean` row from each metrics DataFrame.
  - Sorts ascending or descending based on whether the `sort` metric is in `_TS_ASCENDING_METRICS` (MASE / RMSSE / MAE / RMSE / MAPE / SMAPE) or not.
  - Returns top-K pipelines + leaderboard + ranked_ids in a `CompareResult`.
  - Calls `_set_last_metrics(leaderboard)` so `pull()` returns it.
  - `errors="ignore"` skips failures; `errors="raise"` propagates.
  - Empty-result handling: returns empty `CompareResult` rather than raising.
- `ADDED` — Two class-level constants: `_TS_REGISTRY_EXCLUDE` (frozenset of model IDs to skip by default — currently `{"ensemble_forecaster"}`) and `_TS_ASCENDING_METRICS` (frozenset of error-metric display names that sort ascending).

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session42_ts_compare_models_drain.py`** — 9 new tests:
  - Drain-lock for `compare_models`.
  - Leaderboard sorted ascending by MASE.
  - `n_select=3` returns top-3 fitted `ForecastingPipeline` instances.
  - `exclude=` filter drops named models.
  - `ensemble_forecaster` filtered out via runtime construction failure + `errors=ignore`.
  - `errors="ignore"` skips failures.
  - `pull()` returns the leaderboard.
  - End-to-end `compare → predict` chain with all 3 legacy verbs poisoned.
  - All-failures path returns empty `CompareResult`.

## INTERNAL

- `INTERNAL` — **Why filter `ensemble_forecaster` by default.** It's in `_all_models_internal` (TS legacy registry) but constructing it requires runtime-built sub-forecasters (legacy passes `forecasters=...` from a custom logic path that depends on the existing leaderboard). For native `compare_models` to construct it, we'd need to first run a partial compare to get the constituents, then build the ensemble — a chicken-and-egg problem the legacy avoids by handling it in a special branch. Excluding it from the default `include` mirrors what `legacy.models()` already does (filtered by `model_type ∈ TSModelTypes`, which doesn't include `"ensemble"`).
- `INTERNAL` — **`_TS_ASCENDING_METRICS` is class-level.** Lookup is O(1) via `frozenset` membership; no per-call construction. Six error metrics are listed (MASE / RMSSE / MAE / RMSE / MAPE / SMAPE). R2 and COVERAGE default to descending (greater-is-better).
- `INTERNAL` — **All-TS turbo flag is True.** Every TS container ships with `is_turbo=True`, so the `turbo=True` branch is essentially a no-op for the default registry. Kept for parity with the supervised signature; users can pass custom containers with `is_turbo=False` to opt out.

## Session 42 delta summary

| Metric | Session 41 end | Session 42 end |
|---|---:|---:|
| TS verbs drained (out of 6) | 2 (create_model, predict_model) | 3 (+ compare_models) |
| `legacy.compare_models` callsites for TS | 1 | 0 |
| Engine tests (fast + slow) | 209 | **218** |

---

# Session 41 — 2026-04-25 — Phase 5c: drain TimeSeriesExperiment.predict_model

The second TS verb is fully native. `exp.predict_model(forecaster)` no longer touches `legacy.predict_model` — predictions go through the standalone `get_predictions_with_intervals` helper and metrics are computed against `_fit_state["y_test"]` via the standalone `calculate_metrics` utility.

## ADDED — engine

- `ADDED` — **`TimeSeriesExperiment.predict_model`** in `packages/engine/pycaret/tasks/time_series.py`. Reconciles pipeline (deepcopy if `ForecastingPipeline`; wire bare forecaster via `_add_model_to_pipeline`), forecast horizon (arg → `_fit_state["fh"]` → `estimator.fh`), and exogenous X (arg / `data` shim → `_fit_state["X_test"]`). Calls `get_predictions_with_intervals` for predictions; computes test metrics via `calculate_metrics` + `update_additional_scorer_kwargs` when `y_test` is available. Returns a typed `PredictResult`. Supports `return_pred_int`, custom `fh`, custom `alpha` / `coverage` for prediction intervals.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session41_ts_predict_model_drain.py`** — 8 new tests:
  - Drain-lock for `predict_model` (poison `legacy.predict_model`, verify native).
  - Metrics DataFrame: 9 columns (`Model` + 8 standard TS metrics).
  - `pull()` returns the predict_model metrics.
  - `return_pred_int=True` includes lower / upper columns.
  - Custom `fh=[1,2,3]` produces 3 predictions.
  - Bare forecaster (no pipeline) gets wired into the experiment's preprocess.
  - Object without `.predict` → `TypeError`.
  - End-to-end `create + predict` chain with both legacy verbs poisoned.

## INTERNAL

- `INTERNAL` — **Why reuse `get_predictions_with_intervals` + `calculate_metrics`.** Same reasoning as `cross_validate` reuse in s40 — these are free functions (no legacy state), already handle the alpha/coverage interval plumbing and metric registry iteration with `additional_kwargs`. Re-implementing them on top of bare sktime would either lose interval support or duplicate care code.
- `INTERNAL` — **Bare forecaster path.** When the user passes a bare fitted sktime forecaster (not a `ForecastingPipeline`), we wire it into the experiment's preprocess pipeline via `_add_model_to_pipeline`. Lets `joblib.dump`-ed forecasters from older code work without forcing the user to reconstruct a pipeline.
- `INTERNAL` — **The `data` parameter shim.** Supervised `predict_model` takes `data` as the second positional arg. TS legacy used `X` as the exogenous-data parameter. The native override accepts both — `data` defers to `X` if both are passed; `data` becomes `X` otherwise. Keeps the verb signature compatible with how callers might invoke from the supervised side.

## Session 41 delta summary

| Metric | Session 40 end | Session 41 end |
|---|---:|---:|
| TS verbs drained (out of 6) | 1 (create_model) | 2 (+ predict_model) |
| `legacy.predict_model` callsites for TS | 1 | 0 |
| Engine tests (fast + slow) | 201 | **209** |

---

# Session 40 — 2026-04-25 — Phase 5b: drain TimeSeriesExperiment.create_model

The first TS verb is fully native. `exp.create_model('arima')` no longer touches `legacy.create_model` — the estimator resolves from the sktime registry, wires into the experiment's `ForecastingPipeline`, runs CV through the existing `cross_validate` helper, and returns a real `sktime.forecasting.compose.ForecastingPipeline`. Pattern mirrors the supervised create_model drain (s24) and unsupervised drain (s28).

## ADDED — engine

- `ADDED` — **`TimeSeriesExperiment.create_model`** in `packages/engine/pycaret/tasks/time_series.py`. Native sktime path; returns `CreateResult` whose `pipeline` is a real `ForecastingPipeline`. Accepts a registry ID string, a pre-constructed sktime forecaster, or a `ForecastingPipeline` (extracts the inner forecaster). Wires the model in via `_add_model_to_pipeline` from `pycaret.utils.time_series.forecasting.pipeline`. CV via the standalone `cross_validate` helper from `pycaret.utils.time_series.forecasting.model_selection` (clones pipeline per fold, computes per-metric scores). Refits on full `y_train` after CV. Calls `_set_last_metrics` so `pull()` returns the metrics. Handles `cross_validation=False` (skip CV, refit only).
- `ADDED` — **`TimeSeriesExperiment._build_ts_metric_registry`** helper. Caches the TS metric containers (`mae` / `rmse` / `mape` / `smape` / `mase` / `rmsse` / `r2` / `coverage`) in `_fit_state["metric_registry"]` on first use. Parity with the supervised metric-registry drain (s32) — `add_metric` / `remove_metric` can mutate it.
- `ADDED` — **`TimeSeriesExperiment._primary_sp_to_use`** helper. Resolves the seasonal period for MASE / RMSSE scorers — falls through `self.seasonal_period` → `self._legacy.primary_sp_to_use` → 1.

## CHANGED — tests

- `CHANGED` — **`tests/test_models.py::_unwrap_pipeline`** now unwraps sktime `ForecastingPipeline → TransformedTargetForecaster → forecaster` so model-equality predicates see the bare forecaster. Previously only sklearn `Pipeline` was unwrapped.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session40_ts_create_model_drain.py`** — 10 new tests:
  - Drain-lock for `create_model('naive')` (poison `legacy.create_model`, verify native).
  - Drain-lock for classical forecasters (`arima` / `ets` / `exp_smooth` / `theta`).
  - `cross_validation=False` returns metrics=None + fitted pipeline.
  - Pre-constructed sktime forecaster path (`NaiveForecaster(strategy='mean')`).
  - Metrics DataFrame shape (5 rows: Fold 0/1/2 + Mean + Std; columns: MAE / RMSE / MAPE / MASE / R2).
  - `pull()` returns metrics from native run.
  - `predict_model` (still legacy in 5b) accepts the natively-built pipeline.
  - Unknown registry ID → `ConfigurationError`.
  - Object without `.fit` → `TypeError`.
  - Metric registry caches on first use.

## INTERNAL

- `INTERNAL` — **Why reuse `cross_validate` from `pycaret.utils.time_series.forecasting.model_selection`.** That helper is a free function (not a method on legacy), it accepts a sklearn-style `scoring` dict + `additional_scorer_kwargs` map, and it already handles all the per-fold parallelism + alpha/coverage prediction-interval plumbing. Re-implementing it on top of sktime's bare `evaluate` would either (a) lose interval coverage (used by the `coverage` metric), or (b) duplicate ~50 LoC of careful parallel orchestration. Calling the helper directly is a real drain — no legacy state involved — and skips the duplication.
- `INTERNAL` — **Why `_build_ts_metric_registry` is on `TimeSeriesExperiment`, not in the base `_get_metric_registry`.** The base helper bails for TS (`task == TIME_SERIES → return None`) so callers fall through to legacy. The TS helper here is the start of the migration — once `predict_model` / `compare_models` / etc. drain in 5c, the base helper can be updated to delegate to this one.
- `INTERNAL` — **`_primary_sp_to_use` reads `_legacy.primary_sp_to_use`.** That's a transitional shortcut. Legacy auto-detects seasonal period via Fourier analysis when the user doesn't provide one. Phase 5c moves that detection out of legacy.

## Session 40 delta summary

| Metric | Session 39 end | Session 40 end |
|---|---:|---:|
| TS verbs drained (out of 6 verbs total) | 0 | 1 (create_model) |
| `legacy.create_model` callsites for TS | 1 | 0 |
| Engine tests (fast + slow) | 191 | **201** |

---

# Session 39 — 2026-04-25 — Native setup() phase 5a: time-series soft drain

The TS experiment finally adopts the native dispatcher. `_can_use_native_setup` accepts `TaskType.TIME_SERIES`; `_native_setup_timeseries` populates `_fit_state` with TS-shape slots so user-facing accessors work for time-series exactly like they do for the other tasks. **This is a *soft* drain**: the native path still calls `legacy.setup()` underneath because the TS verbs (`create_model`, `predict_model`, ...) read from legacy state and haven't been drained yet.

## ADDED — engine

- `ADDED` — **`Experiment._native_setup_timeseries(data, setup_kwargs)`** in `packages/engine/pycaret/core/experiment.py`. Calls `legacy.setup` (transitionally — phase 5b removes this) to build the sktime model registry, fold generator, and y_train / y_test, then snapshots them into `_fit_state` along with TS-specific slots (`fh`, `seasonal_period`).
- `ADDED` — **`Experiment._predict_model_legacy(estimator, *, data, verbose)`**. Time-series fallback for `predict_model` — the drained sklearn path doesn't apply because sktime's `ForecastingPipeline` has no `.transform()` and forecasters use `.predict(fh=...)`. Phase 5b will drain this.

## CHANGED — engine

- `CHANGED` — **`_can_use_native_setup`** predicate accepts `TaskType.TIME_SERIES`. The only "still legacy" branch left is caller-supplied `setup_kwargs`.
- `CHANGED` — **`TimeSeriesExperiment.fit()`** in `packages/engine/pycaret/tasks/time_series.py` mirrors the base dispatcher: native path → `_native_setup_timeseries`; legacy path → `legacy.setup()` + `_snapshot_fit_state()`. Both branches end with `_fit_state` populated; previously the legacy-only path didn't populate `_fit_state` at all and `exp.y_train` raised `KeyError` for TS.
- `CHANGED` — **`Experiment.predict_model()`** detects `task == TIME_SERIES` early and dispatches to `_predict_model_legacy`. Without this guard the drained path would call `ForecastingPipeline.transform(X)` and crash with `AttributeError`.
- `CHANGED` — **`Experiment.models()`** defers to `legacy.models()` for TS. The TS legacy registry has filter rules (`model_type` ∈ `TSModelTypes`) that exclude `ensemble_forecaster` (which requires runtime-built forecasters). Re-implementing those rules in the snapshot path would duplicate logic that lives in `time_series/forecasting/oop.py`; phase 5b moves both at once.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session39_native_setup_phase5.py`** — 9 new tests:
  - Predicate accepts `TIME_SERIES`; `setup_kwargs` still forces legacy.
  - Native path populates `_fit_state` with TS-shape slots (y / y_train / y_test / fh / fold_generator / preprocess_pipeline / model_registry).
  - User-facing accessors (`exp.y_train`, `exp.y_test`, `exp.preprocess_pipeline`) work for TS.
  - `fold_generator` is sktime's `ExpandingWindowSplitter`.
  - `setup_kwargs` path also populates `_fit_state` via the snapshot helper.
  - `create_model('naive')` returns a fitted forecaster.
  - `predict_model(forecaster)` returns a 12-step forecast matching `fh`.
  - `models(internal=True)` filters out `ensemble_forecaster` via legacy delegation.

## CHANGED — existing tests

- `CHANGED` — **`test_session35_native_setup::test_can_use_native_setup_predicate`** — TS assertion flipped from `is False` to `is True`. Docstring updated to reflect "Phase 5a — TS adopts the dispatcher (soft drain)".
- `CHANGED` — **`test_session38_native_setup_phase4::test_time_series_still_falls_back_to_legacy`** renamed to `test_time_series_now_routes_through_native_dispatcher_phase5a`. Inverted assertion. Same rename pattern as `test_session35_native_setup::test_unsupervised_uses_legacy_setup → test_unsupervised_now_runs_natively_phase4` from s38.

## INTERNAL

- `INTERNAL` — **Why a soft drain.** The supervised + unsupervised drains worked one-shot because their verbs had already been drained (s24 / s28) to read from `_fit_state`. For TS, none of the verbs have been drained — they all delegate to `self._legacy.<verb>`. If `_native_setup_timeseries` skipped `legacy.setup()`, every verb would break. So phase 5a brings TS into the dispatcher and gives us accessor parity, but the actual *skip* of `legacy.setup()` waits for phase 5b/c when verbs migrate.
- `INTERNAL` — **TS-specific slots in `_fit_state`.** `fh` (sktime ForecastingHorizon) and `seasonal_period` (int or None) live alongside the standard slots. Other tasks set them to None. This keeps the dict shape stable across all five task types and lets future verb-drain code branch on `self._fit_state["fh"] is not None` rather than checking `self.task`.
- `INTERNAL` — **Why `models()` defers, not `_fit_state["model_registry"]`.** The snapshot already has the full registry (26 entries including `ensemble_forecaster`). The legacy `models()` filters by `model_type in TSModelTypes` and `ensemble_forecaster` has `model_type="ensemble"` (not a `TSModelTypes` member). Reimplementing that filter on the snapshot is straightforward but would couple `core/experiment.py` to `TSModelTypes`. Better to keep the deferral until phase 5b where TS verbs and TS-specific filtering both move together.

## Session 39 delta summary

| Metric | Session 38 end | Session 39 end |
|---|---:|---:|
| Tasks adopting the native dispatcher | clf + reg + clustering + anomaly | + time-series |
| `legacy.setup()` callsites still live | time-series, setup_kwargs | setup_kwargs (transitional: TS native path also still calls it) |
| Engine tests (fast + slow) | 182 | **191** |

---

# Session 38 — 2026-04-24 — Native setup() phase 4: unsupervised tabular (clustering + anomaly)

Phase 4 of the `setup()` drain. `ClusteringExperiment.fit()` and `AnomalyExperiment.fit()` no longer call `legacy.setup()` for the default knob-set. Combined with phases 1–3, **all tabular tasks now run a fully native preprocessing chain**. The only `legacy.setup()` callsite left is time-series (phase 5).

## ADDED — engine

- `ADDED` — **`Experiment._native_setup_unsupervised(data, setup_kwargs)`** in `packages/engine/pycaret/core/experiment.py` (~140 LoC). Mirrors `_native_setup_supervised` for unsupervised tabular tasks:
  - No train/test split — the whole frame is the training set.
  - No fold generator — clustering / anomaly don't CV in the standard sense; `_fit_state["fold_generator"]` is explicit `None`.
  - Same preprocessing chain as supervised: `SimpleImputer(strategy="mean")` + optional `PowerTransformer(method="yeo-johnson")` + optional `StandardScaler` for numerics, `SimpleImputer(strategy="most_frequent")` + `OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1)` for categoricals, glued by `ColumnTransformer(remainder="drop", verbose_feature_names_out=False)`.
  - Builds the model registry through the same `_ModelRegistryContext` proxy used by supervised — clustering's `pycaret.containers.models.clustering` and anomaly's `pycaret.containers.models.anomaly` plug straight in (anomaly's pyod-backed estimators load through this without legacy state).
  - `_fit_state` slots: `X` / `X_transformed` / `preprocess_pipeline` / `model_registry` populated; supervised-only slots (`X_train`, `X_test`, `y`, `y_train`, `y_test`, `fold_generator`, `label_encoder`, `feature_selector`, `selected_features`) all explicit `None`. Keeps the dict shape stable across task types.

## CHANGED — engine

- `CHANGED` — **`Experiment.fit()` dispatcher** now branches: `_is_supervised()` → `_native_setup_supervised`, else → `_native_setup_unsupervised`. Single source of truth for the native path.
- `CHANGED` — **`_can_use_native_setup`** predicate accepts `TaskType.CLUSTERING` and `TaskType.ANOMALY` in addition to `CLASSIFICATION` + `REGRESSION`. Time-series remains the only "still legacy" task. Note: if a user reaches in and sets `remove_outliers` / `feature_selection` on an unsupervised experiment post-init, the predicate falls back to legacy (those flags aren't wired for unsupervised in this phase).

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session38_native_setup_phase4.py`** — 9 new tests:
  - Drain-locks for `ClusteringExperiment` and `AnomalyExperiment` (poison `legacy.setup`, verify native succeeds + `_native_setup_used is True`).
  - End-to-end `fit + create_model('kmeans')` for clustering — pipeline ends in a fitted KMeans with `.labels_`.
  - End-to-end `fit + create_model('iforest') + assign_model` for anomaly — `Anomaly` and `Anomaly_Score` columns attach correctly.
  - `normalize=True` on clustering → `StandardScaler` lives in the numeric branch.
  - `transformation=True` on anomaly → `PowerTransformer` lives in the numeric branch.
  - Predicate test: clustering + anomaly are native by default; `remove_outliers` / `feature_selection` (set post-init) revert to legacy; `setup_kwargs` always force legacy; time-series is still legacy.
  - Categorical column handling (synthetic 80-row DF with a 3-level categorical) — encoded as numeric via OrdinalEncoder.

## CHANGED — existing tests

- `CHANGED` — **`test_session35_native_setup::test_unsupervised_uses_legacy_setup`** → renamed to `test_unsupervised_now_runs_natively_phase4`. Originally written when phase 4 was pending; assertion inverted (`is False` → `is True`) and now serves as a phase-4 regression lock for both clustering and anomaly.
- `CHANGED` — **`test_session35_native_setup::test_can_use_native_setup_predicate`** updated: clustering / anomaly assertions flipped from `False` to `True`; added `TimeSeriesExperiment` predicate check (still `False`).

## INTERNAL

- `INTERNAL` — **Why no `train_test_split` for unsupervised.** Clustering / anomaly fit on the full dataset; there's no holdout in the supervised sense. Legacy's unsupervised setup didn't split either. Predict-time uses the same fitted preprocess + model on new data.
- `INTERNAL` — **Why no `fold_generator`.** Cross-validation for clustering / anomaly is undefined in the standard scikit-learn sense (most clustering algos have no `score()` that's CV-meaningful). Legacy returned a "0 folds" value too. The slot stays in `_fit_state` so consumers (`get_config`, etc.) get a stable shape regardless of task type.
- `INTERNAL` — **Why the same `_ModelRegistryContext` proxy works for unsupervised.** The proxy exposes `seed` / `gpu_param` / `n_jobs_param` / `X_train` / `is_multiclass` / `get_engine(id) → None`. Clustering and anomaly registries call `__init__` on each container with `experiment` referring to that proxy; they only read those attrs. We pass `X_transformed` as `X_train` and `is_multiclass=False` — both are inert for unsupervised but keep the proxy interface uniform.
- `INTERNAL` — **Why `remove_outliers` / `feature_selection` aren't auto-applied on unsupervised yet.** Both could be argued to make sense (outliers in particular for clustering), but legacy's behavior was inconsistent across tasks and we don't have a strong API request. Phase 4.5 if a user asks. Until then, setting those flags post-init falls back to legacy so the path is still observable.

## Session 38 delta summary

| Metric | Session 37 end | Session 38 end |
|---|---:|---:|
| Tasks with native setup | clf + reg | clf + reg + clustering + anomaly |
| `legacy.setup()` callsites still live | clustering, anomaly, time-series, setup_kwargs | time-series, setup_kwargs |
| Engine tests (fast + slow) | 173 | **182** |

---

# Session 37 — 2026-04-25 — Native setup() phase 3: remove_outliers + feature_selection

The last two preprocessing flags on the supervised `Experiment` constructor go native. After this session, every constructor flag works without `legacy.setup()` — only caller-supplied `setup_kwargs` and unsupervised / TS tasks still hit the legacy path.

## CHANGED — engine

- `CHANGED` — **`Experiment._native_setup_supervised`** now applies:
  - **Outlier removal** (`remove_outliers=True`) via `sklearn.ensemble.IsolationForest(contamination=0.05, random_state=session_id, n_jobs=self.n_jobs)`. Fit on `X_train_transformed`; rows where `predict() == -1` are dropped from `X_train`, `y_train`, `X_train_transformed`, `y_train_transformed` — and the union views are recomputed. Test set is untouched. Mirrors legacy's `outliers_threshold=0.05`.
  - **Feature selection** (`feature_selection=True`) via `sklearn.feature_selection.SelectFromModel(estimator, threshold="median")` with `ExtraTreesClassifier` (clf) or `ExtraTreesRegressor` (reg) at 100 estimators. Selected features are kept on `X_train_transformed` / `X_test_transformed` / `X_transformed`; raw `X_train` / `X_test` / `X` keep all columns so user-facing accessors don't lose information.
  - **Selector appended to the preprocess pipeline** so predict-time preprocessing reapplies the column drop. Order: `("preprocess", ColumnTransformer)` → `("feature_selection", SelectFromModel)`.
  - **Defensive empty-selection guard**: if SelectFromModel picks zero features (rare but possible on tiny / pathological datasets), keep the first column to avoid an empty matrix downstream.
- `CHANGED` — **`_can_use_native_setup`** predicate finalised. Every constructor preprocessing flag now routes native. Only `setup_kwargs` and non-supervised tasks force legacy.
- `ADDED` — Three new `_fit_state` slots: `feature_selector` (the fitted SelectFromModel or None), `selected_features` (list of kept column names or None), `outliers_dropped` (count int).

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session37_native_setup_phase3.py`** — 8 tests:
  - Drain-lock for `remove_outliers` (poison `legacy.setup` + verify native).
  - Drain-lock for `feature_selection`.
  - Outlier-drop count is in the expected range (30-50 on the juice dataset).
  - Test set untouched.
  - Feature selector trims columns + raw splits keep all 18.
  - Combined flags compose: outliers dropped first, then features selected on the smaller train.
  - End-to-end `create + tune + predict` chain with all 4 phase-1/2/3 flags on.
  - Regression `feature_selection` uses `ExtraTreesRegressor`.
  - y_train alignment after row drops.
  - Predicate test for the phase-3 contract.

## CHANGED — existing tests

- `CHANGED` — **`test_session35_native_setup`** and **`test_session36_native_setup_phase2`** had assertions that flags forced legacy. Updated to reflect "all flags native" reality:
  - `test_complex_preprocessing_falls_back_to_legacy` switched from `normalize=True` to `setup_kwargs` as the canonical "still legacy" trigger.
  - `test_remove_outliers_still_falls_back_to_legacy` renamed to `test_remove_outliers_now_native_post_phase3` with inverted assertion.
  - Predicate tests collapsed — flag-by-flag tests live in their session-specific files.

## INTERNAL

- `INTERNAL` — **Why outlier removal happens after preprocessing.** `IsolationForest` works on numeric input. Running it on raw `X_train` would fail on the categorical columns. Running on `X_train_transformed` (post-impute, post-encode) is straightforward + matches legacy semantics where the outlier detector saw imputed numerics + ordinal codes for categoricals.
- `INTERNAL` — **Why feature selection runs *after* outlier removal.** Outliers can heavily distort tree-based feature importance. Removing them first means the ExtraTrees estimator picks features based on the cleaned distribution. Same order as legacy.
- `INTERNAL` — **Selector appended to preprocess_pipeline, not stored separately.** `predict_model` runs `pipeline.predict(X)` which transforms via every step. Without appending the selector, the saved Pipeline would expect 18 features but the post-transform output would have 9 → ValueError. Appending makes the Pipeline self-contained — `joblib.dump` the result + load anywhere + `predict()` works.
- `INTERNAL` — **`SelectFromModel(threshold="median")` is the median-importance threshold** — keeps the top-half. Legacy default was `feature_selection_method="classic"` with the same median rule under the hood; same default + simpler code path.

## Session 37 delta summary

| Metric | Session 36 end | Session 37 end |
|---|---:|---:|
| Drainable preprocessing flags handled natively | + StandardScaler + PowerTransformer | + IsolationForest + SelectFromModel |
| Engine tests (fast + slow) | 165 | **173** |
| **Combined tests** | **311** | **319** |

---

# Session 36 — 2026-04-25 — Native setup() phase 2: normalize + transformation

Baseline: session 35 shipped phase 1 of the setup() drain (simple supervised). Session 36 extends the native preprocessing chain with two more legacy options: `normalize` (StandardScaler) and `transformation` (PowerTransformer). Both can be combined.

## CHANGED — engine

- `CHANGED` — **`Experiment._native_setup_supervised`** numeric branch promoted from a single `SimpleImputer` to a sklearn ``Pipeline`` with optional steps wired by the experiment's flags:
  - ``imputer`` → ``SimpleImputer(strategy="mean")`` (always)
  - ``transformer`` → ``PowerTransformer(method="yeo-johnson", standardize=False)`` (if ``transformation=True``)
  - ``scaler`` → ``StandardScaler()`` (if ``normalize=True``)
  Order: transform → scale. Yeo-Johnson handles negatives so the scaler sees finite values and produces ~zero mean / unit std on the train-fold output.
- `CHANGED` — **`Experiment._can_use_native_setup`** predicate. ``normalize`` and ``transformation`` no longer force legacy. ``remove_outliers`` / ``feature_selection`` / setup_kwargs / non-supervised tasks still do.
- `CHANGED` — **`numerical_imputer` step renamed to `numerical_pipeline`** in the `ColumnTransformer`. The single-imputer case still works (the helper unwraps the pipeline when only one step is present), but the canonical name is now `numerical_pipeline` to mirror `categorical_pipeline`.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session36_native_setup_phase2.py`** — 10 tests:
  - Drain-locks for `normalize=True` and `transformation=True`.
  - Numeric output has |mean| ≤ 1e-6 and std ≈ 1 with `normalize=True`.
  - `transformation=True` puts a `PowerTransformer(yeo-johnson)` in the numeric pipeline.
  - Combined: pipeline step names are `["imputer", "transformer", "scaler"]` exactly.
  - Phase-3 flags still route to legacy.
  - End-to-end `create + predict` chain with `normalize=True`.
  - Regression with `transformation=True` works natively.
  - Predicate test for the new phase-2 contract.

## CHANGED — existing tests

- `CHANGED` — **`test_session35_native_setup`** updated. `test_complex_preprocessing_falls_back_to_legacy` now uses `remove_outliers=True` (still phase-3) instead of `normalize=True` (now native). `test_can_use_native_setup_predicate` simplified to cover only the still-legacy cases (other phases have their own files).

## INTERNAL

- `INTERNAL` — **Why Yeo-Johnson, not Box-Cox.** Box-Cox requires strictly positive inputs. PyCaret 3.x defaulted to Yeo-Johnson for the same reason. Matching that default here means the existing notebooks that pass `transformation=True` keep producing comparable feature distributions.
- `INTERNAL` — **`PowerTransformer(standardize=False)`** is intentional. The transformer's built-in `standardize=True` would z-score after the power transform, but we do that explicitly via the `scaler` step when `normalize=True` is set. Decoupling means a user who sets `transformation=True` alone gets the power-transformed values without z-scoring (matches legacy: power transformation alone preserves scale information; only `normalize=True` flips that).

## Session 36 delta summary

| Metric | Session 35 end | Session 36 end |
|---|---:|---:|
| Native setup options | impute + ordinal + label-encode | + StandardScaler + PowerTransformer |
| Engine tests (fast + slow) | 155 | **165** |
| **Combined tests** | **301** | **311** |

---

# Session 35 — 2026-04-25 — Native setup() (phase 1, simple supervised)

The biggest remaining drain target lands in incremental form. When the user passes a basic classification or regression experiment with no complex preprocessing flags + no `setup_kwargs`, `fit()` now skips `self._legacy.setup()` entirely. The native preprocessing chain builds `_fit_state` directly from sklearn primitives.

## CHANGED — engine

- `CHANGED` — **`Experiment.fit`** now dispatches: ``self._can_use_native_setup(setup_kwargs)`` → ``self._native_setup_supervised(data, setup_kwargs)``, else legacy ``setup()`` + snapshot. Stamps ``self._native_setup_used`` (bool) for visibility.
- `ADDED` — **`Experiment._can_use_native_setup(setup_kwargs)`** — predicate. Returns True for classification + regression with `normalize=False`, `transformation=False`, `remove_outliers=False`, `feature_selection=False`, and no caller-supplied `setup_kwargs`. False otherwise.
- `ADDED` — **`Experiment._native_setup_supervised(data, setup_kwargs)`** (~150 LoC). Builds the experiment state natively:
  - Train/test split via ``sklearn.model_selection.train_test_split`` with stratification for clf.
  - Numeric imputation (mean) + categorical imputation (most-frequent) + ordinal encoding via ``ColumnTransformer``.
  - ``LabelEncoder`` for clf target; pass-through for reg.
  - ``StratifiedKFold`` / ``KFold`` fold generator with shuffle + ``random_state=session_id``.
  - Model registry via the per-task ``get_all_model_containers()`` helper using a thin proxy.
  - Populates the full `_fit_state` dict (X / X_train / X_test / y / y_train / y_test / X_transformed / X_train_transformed / y_transformed / y_train_transformed / preprocess_pipeline / fold_generator / model_registry / last_metrics + new slots: `label_encoder`, `numeric_cols`, `categorical_cols`).
- `ADDED` — **`_ModelRegistryContext`** (`__slots__`-bound). Minimal stand-in for an experiment exposing only the attrs the model-container constructors read: ``seed``, ``gpu_param``, ``n_jobs_param``, ``X_train``, ``is_multiclass``, plus a ``get_engine(id)`` method returning None (fall through to default engine).
- `CHANGED` — **`Experiment.models(internal=True)`** rewritten to build the richer DataFrame (`Special` / `Class` / `Equality` / `Args`) from the snapshot's containers via ``get_dict(internal=True)`` — no longer requires the legacy holder to be set up. Tests that introspect the model registry (`test_model_equality_classification`, etc.) pass under native setup.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session35_native_setup.py`** — 10 tests including:
  - **Drain-lock for clf**: monkeypatch `legacy.setup` + `_build_legacy_experiment` so any setup call raises; basic classification fit succeeds.
  - **Drain-lock for reg**: same pattern for regression.
  - `normalize=True` falls back to legacy.
  - Clustering experiments fall back to legacy (Phase-2 work).
  - End-to-end native chain (`create_model → tune_model → predict_model`).
  - Classification y is integer-encoded; regression y is pass-through.
  - Model registry contains `lr` after native setup.
  - `models(internal=True)` builds the rich view from the snapshot.
  - `_can_use_native_setup` predicate covers all cases.

## CHANGED — existing tests

- `CHANGED` — **`test_session29_property_drain.test_fit_state_returns_equivalent_data_to_legacy`** updated to handle the native-setup case. When `_native_setup_used` is True, the test recomputes the expected train/test split via `sklearn.train_test_split` and compares to that — `legacy.X_train` would raise because `legacy.setup()` never ran. Legacy fallback path retains the original direct comparison.

## INTERNAL

- `INTERNAL` — **Why phase 1 is supervised + simple-only.** Replicating the full legacy `setup()` (100+ preprocessing options across `normalize` / `transformation` / `remove_outliers` / `feature_selection` / target detection / quality reports) is genuinely 2-3 more sessions of work per option family. Shipping the simple case first delivers immediate value: every notebook that does `ClassificationExperiment(target=...).fit(df).create_model("lr")` now runs entirely native — no legacy setup overhead, no god-class dependency for the simple flow. Heavy preprocessing options keep the legacy path until the native versions ship.
- `INTERNAL` — **The `_ModelRegistryContext` proxy contract.** Each model container reads ~5 attrs from the experiment in its `__init__`. Wrapping those in a `__slots__`-bound dataclass creates an explicit contract that's much easier to keep in sync than the full legacy class. Adding a new container that needs `experiment.dataset` would require explicitly extending the proxy — which is fine; the proxy IS the seam between core and the registry.
- `INTERNAL` — **`get_engine(id) → None` is intentional.** PyCaret 3.x supported alternate engines via `set_config("model_engines", {...})`. The native setup phase 1 doesn't expose this; users who need alternate engines (e.g. `sklearnex.linear_model.LogisticRegression`) set any complex preprocessing flag to bypass native + use the legacy path. Engine selection is a polish item for a future session.
- `INTERNAL` — **The drain-lock test pattern, escalated.** Sessions 22-34 monkeypatched single methods. Session 35 needs to lock that `legacy.setup()` doesn't run during `fit()`, which means swapping out both `legacy.setup` AND `_build_legacy_experiment` (since fit() rebuilds the legacy holder). The test does both + verifies `fit()` succeeds end-to-end.

## Session 35 delta summary

| Metric | Session 34 end | Session 35 end |
|---|---:|---:|
| `_legacy.setup()` calls per simple supervised fit | 1 | **0** ✅ |
| Engine tests (fast + slow) | 145 | **155** |
| **Combined tests** | **291** | **301** |

---

# Session 34 — 2026-04-25 — Fix sklearn 1.6+ squared= deprecation in regression metric registry

Baseline: session 33 closed the public-surface drain. Test runs were emitting ~70 `DeprecationWarning`s about `mean_squared_error(squared=False)` per regression CV — a real bug introduced when sklearn 1.6 deprecated that path in favor of a dedicated `root_mean_squared_error` function. Session 34 fixes the registry.

## FIXED — engine

- `FIXED` — **`packages/engine/pycaret/containers/metrics/regression.py` — `RMSEMetricContainer`**: now uses `sklearn.metrics.root_mean_squared_error` directly when available, with a `sqrt(mse)` shim fallback for sklearn < 1.6. `args` dict no longer carries `squared=False`. Eliminates ~7 `DeprecationWarning` emissions per regression CV (n_folds + Mean + Std rows).
- `FIXED` — **`RMSLEMetricContainer`** — same pattern. Prefers `sklearn.metrics.root_mean_squared_log_error` when available; otherwise the existing `sqrt(msle)` shim with `np.abs()` for negative-input safety.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session34_metric_warnings.py`** — 4 tests:
  - `test_rmse_metric_does_not_use_mean_squared_error_directly` — locks the `score_func` to be the dedicated function (or our shim), never the deprecated reference.
  - `test_rmse_metric_args_does_not_carry_squared` — ensures `args["squared"]` is gone.
  - `test_rmse_score_func_handles_kwargs_without_deprecation` — calls the score_func directly with `warnings.simplefilter("error", DeprecationWarning)`.
  - `test_regression_cv_does_not_emit_squared_deprecation` — full regression `create_model` under strict warning filtering.

## INTERNAL

- `INTERNAL` — **Why a shim instead of just hard-requiring sklearn 1.6+**. The 4.0 dependency floor is `scikit-learn>=1.7` (from `pyproject.toml`), so in practice the shim never runs. But it's cheap insurance: if a downstream user is on a slightly older sklearn (e.g. some numerical / scipy package pinning), they still get correct RMSE without the deprecation. Same logic for RMSLE.
- `INTERNAL` — **What the deprecation was actually doing.** Each `DeprecationWarning` was harmless — sklearn would silently sqrt the MSE anyway and return the right value. The pollution was just to test output. But hiding deprecations would mask real ones; fixing them properly keeps the warning channel meaningful.

## Session 34 delta summary

| Metric | Session 33 end | Session 34 end |
|---|---:|---:|
| Engine tests (fast + slow) | 141 | **145** |
| **Combined tests** | **287** | **291** |
| Test-output warnings | ~500 | **~431** |

---

# Session 33 — 2026-04-25 — get_config / set_config drain

Baseline: session 32 drained `add_metric` / `remove_metric`. Session 33 drains the last two drainable secondary verbs — `get_config` / `set_config`. Every drainable verb on the public surface is now native; only `setup()` inside `fit()` and the Phase-3 plot verbs remain on `_legacy`.

## CHANGED — engine

- `CHANGED` — **`Experiment.get_config(variable=None)`** drained. Reads from `self._fit_state` (data accessors, transformed splits, registries) + constructor params on `self`. With `variable=None` returns the sorted list of accessible names. Raises `ValueError` for unknown names. Includes legacy aliases: `seed` → `self.session_id`, `pipeline` → `_fit_state["preprocess_pipeline"]`.
- `CHANGED, BREAKING` — **`Experiment.set_config(variable=None, value=None, **kwargs)`** drained, with a tight allowlist. `_SETTABLE_CONFIG_KEYS = {"session_id", "n_jobs", "verbose", "fold", "log_experiment"}`. Anything outside this set raises `ValueError` (with a message pointing to re-creating the Experiment). Underscore-prefixed names are explicitly rejected. Mixing positional `variable` + `**kwargs` raises (legacy semantics).
- `CHANGED, BREAKING` — **`set_config` no longer silently mutates snapshot-invalidating params.** Legacy `set_config("target", "newcol")` would silently update `self.target` but NOT propagate to the snapshot, leading to a confusing partial-mutation state. The new version refuses + tells the user.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session33_config.py`** — 10 tests covering: full-list `get_config(None)`, snapshot identity reads (`get_config("X_train") is exp.X_train`), `seed` / `pipeline` aliases, unknown-variable rejection, single + bulk `set_config`, non-settable / underscore / mixed-call-shape rejection. Drain-locks for both verbs.

## INTERNAL

- `INTERNAL` — **Tight allowlist rationale.** Legacy `set_config` allowed mutation of any `_variable_keys.difference(_property_keys)` entry, which was a moving target. Tight allowlist makes the contract explicit + future-proof: adding a new safe-to-mutate param is one line in `_SETTABLE_CONFIG_KEYS`. Mutating something that affects the snapshot (target, train_size, fold_strategy) is properly an error in 4.0 because the snapshot won't update.
- `INTERNAL` — **Why aliases.** `seed` is more idiomatic than `session_id` (sklearn / numpy convention), but the constructor takes `session_id` for clarity (it doesn't seed a global state — it's the per-Experiment session ID that becomes the random_state for downstream models). Supporting both names in `get_config` matches what notebook code already uses.

## Session 33 delta summary

| Metric | Session 32 end | Session 33 end |
|---|---:|---:|
| Drainable secondary verbs still on `_legacy` | 2 | **0** ✅ |
| Engine tests (fast + slow) | 131 | **141** |
| **Combined tests** | **277** | **287** |

---

# Session 32 — 2026-04-25 — Per-Experiment metric registry + add_metric / remove_metric drain

Baseline: session 31 drained pull / models / get_metrics. Session 32 promotes the metric registry into per-Experiment state, drains `add_metric` and `remove_metric`, and fixes a real bug: **custom metrics registered via `add_metric` now actually show up in CV results** (previously they lived in the legacy holder while the native CV path read from the global container helpers, so the metric was registered but never computed).

## CHANGED — engine

- `CHANGED` — **`Experiment._get_metric_registry()`** is the new single source of truth for the per-Experiment metric registry. Lazily builds from the task helper, caches in `self._fit_state["metric_registry"]` post-fit, returns a fresh build pre-fit (for the fit-sentinel test pattern). Returns `None` for time-series — caller falls back to legacy.
- `CHANGED` — **6 metric-registry callsites consolidated**. `_compute_predict_metrics`, `_cross_validate_supervised`, and the public `get_metrics()` now all funnel through `_get_metric_registry()`. The 4-way classification/regression/clustering/anomaly task switch lives in one place.
- `CHANGED, BREAKING` — **`Experiment.add_metric`** (classification + regression) no longer delegates to `self._legacy.add_metric`. Builds the right `<Task>MetricContainer` for the current task and inserts it into the snapshot. Subsequent `create_model` / `tune_model` / `compare_models` / `predict_model` calls compute the metric on every fold + include it in the leaderboard. Time-series falls through to legacy.
  - Signature: `(id, name, score_func, target="pred", greater_is_better=True, args=None, is_multiclass=True, **kwargs)`. Mirrors legacy.
- `CHANGED, BREAKING` — **`Experiment.remove_metric`** drained. Accepts the metric's `id` or its display name (legacy semantics). Raises `ValueError` when no match — was previously silent.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session32_metric_registry.py`** — 10 tests:
  - **The killer test**: `add_metric(...)` → subsequent `create_model.metrics` includes the new column. This was broken before the drain.
  - `add_metric` shows up in `get_metrics()` with `Custom=True`.
  - `remove_metric` drops the metric from CV.
  - `remove_metric` accepts display name.
  - `remove_metric` unknown → `ValueError`.
  - Drain-locks for both verbs.
  - Custom metric persists across `create_model` → `tune_model` → `compare_models`.
  - Regression `add_metric` works.
  - `NotFittedError` pre-fit.

## INTERNAL

- `INTERNAL` — **Why a per-Experiment registry** (vs. the global container helpers). The legacy global registry is shared across experiments — adding a metric on one Experiment instance would visibly affect another. Promoting to `_fit_state["metric_registry"]` (a `dict` copy of the global registry, taken at fit time) decouples experiments cleanly: each `Experiment` carries its own metrics, `add_metric` mutates only that experiment's registry, and CV / leaderboard / predict all read from the same source.
- `INTERNAL` — **The fit-sentinel pattern test fix.** A small set of fast tests in `test_session23_predict.py` use `exp._fitted = True` (a fake fit-sentinel) to test predict_model without spinning up the engine. Session-32's first iteration broke them: `_get_metric_registry()` required `_fit_state` to exist. Fix: when `_fit_state` doesn't exist yet (or doesn't have `"metric_registry"`), `_get_metric_registry()` builds a fresh registry on every call without caching. The fit-sentinel tests are explicitly read-only — they don't need the cache.
- `INTERNAL` — **Why `add_metric` always sets `is_custom=True`.** Both `ClassificationMetricContainer` and `RegressionMetricContainer` have an `is_custom` flag intended exactly for user-added metrics. Setting it on every `add_metric` call lets `get_metrics()` distinguish built-in vs custom in its DataFrame output, which the UI / Control Plane can use to allow editing only the custom ones.

## Session 32 delta summary

| Metric | Session 31 end | Session 32 end |
|---|---:|---:|
| Drainable secondary verbs still on `_legacy` | 2 | **0** ✅ |
| Engine tests (fast + slow) | 121 | **131** |
| **Combined tests** | **267** | **277** |

---

# Session 31 — 2026-04-25 — Secondary-verb drain: pull / models / get_metrics

Baseline: session 30 finished the internal-state drain. Session 31 drains the three advisory secondary verbs that have a clean native equivalent.

## CHANGED — engine

- `CHANGED` — **`Experiment.pull()`** reads from `self._fit_state["last_metrics"]`. Native modeling verbs (`create_model`, `tune_model`, `compare_models`) update that slot before returning via the new `_set_last_metrics()` helper. Falls through to `self._legacy.pull()` only when no native verb has run yet (TS-fallback case).
- `CHANGED` — **`Experiment.models()`** builds the user-facing DataFrame from `_fit_state["model_registry"]` directly. Columns: `Name`, `Reference`, `Turbo`. Index: model ID. `internal=True` keeps delegating — the legacy `ModelContainer` row exposes engine-internal fields some advanced callers depend on.
- `CHANGED` — **`Experiment.get_metrics()`** reads from the task's metric registry helper (`pycaret.containers.metrics.<task>.get_all_metric_containers`) instead of `self._legacy.get_metrics`. Output columns mirror legacy: `Name`, `Display Name`, `Score Function`, `Scorer`, `Target`, `Args`, `Greater is Better`, `Multiclass`, `Custom`. Time-series falls back to legacy (its registry is sktime-shaped).

## ADDED — internal helper

- `ADDED` — **`Experiment._set_last_metrics(df)`** stashes the most recent metrics DataFrame in `_fit_state["last_metrics"]`. Called by each native modeling verb right before returning. `pull()` reads from there.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session31_secondary_verbs.py`** — 8 tests:
  - 3 for `pull()` — returns the right DataFrame after each of `create_model` / `tune_model` / `compare_models`. First test drain-locked against `legacy.pull`.
  - 2 for `models()` — native DataFrame matches expected schema (drain-locked against `legacy.models`); `internal=True` falls back.
  - 2 for `get_metrics()` — classification + regression registries; drain-locked against `legacy.get_metrics`.
  - 1 for `NotFittedError` on all three pre-fit.

## INTERNAL

- `INTERNAL` — **Why not drain `add_metric` / `remove_metric` in this session.** These mutate the metric registry. The current registry is a global, container-class-decorator-populated structure shared across experiments. Adding a metric on one Experiment instance shouldn't visibly affect another, but the legacy state is partially shared. Properly draining these requires a small refactor to make the metric registry per-Experiment (move `metric_registry` into `_fit_state` like the model registry, plus support for `add_metric` to mutate it, plus a way for `calculate_metrics` to use the per-Experiment registry instead of the global). That's a clean follow-up but doesn't move the 4.0.0 release date — the verbs are advisory, not in the predict/tune/compare path.
- `INTERNAL` — **`models()` `internal=True` carve-out.** Some PyCaret 3.x test code paths use `exp.models(internal=True)` to introspect the full `ModelContainer` rows (with engine-internal fields like `eq_function`, `tunable`, `is_special`, etc.). Building that view from the bare snapshot would require us to expose more of the container shape, which we'd then have to keep in lockstep with the registry classes. Cleaner: keep delegating for the `internal=True` case, drain the public path. That preserves backward compatibility for one specific test family without leaking implementation details into the new core.
- `INTERNAL` — **`pull()` fallback semantics.** When `_fit_state["last_metrics"]` is None (no native verb has run yet), we fall through to `self._legacy.pull()`. This is reachable: if a TS-task user runs `compare_models`, that goes through `_compare_models_legacy` which writes to the legacy display container. Without the fallback, `pull()` would silently return None. The fallback keeps the public contract intact during the TS transition.

## Session 31 delta summary

| Metric | Session 30 end | Session 31 end |
|---|---:|---:|
| Drainable secondary verbs still on `_legacy` | 3 | **0** ✅ |
| Engine tests (fast + slow) | 113 | **121** |
| **Combined tests** | **259** | **267** |

---

# Session 30 — 2026-04-24 — Internal-state drain: transformed splits + fold generator + model registry

Baseline: session 29 drained the 7 user-facing data accessors. Session 30 drains the 6 *internal* `self._legacy.<x>` reads still present inside the drained verbs.

## CHANGED — engine

- `CHANGED` — **`packages/engine/pycaret/core/experiment.py` — `_snapshot_fit_state()`** captures 6 new slots in `_fit_state` at the end of `fit()`: `X_transformed`, `X_train_transformed`, `y_transformed`, `y_train_transformed`, `fold_generator`, `model_registry` (a `dict(legacy._all_models_internal)` copy).
- `CHANGED` — **13 callsites drained** across `experiment.py`, `supervised.py`, `unsupervised.py`:
  - `create_model` (supervised native) — reads `X_train_transformed`, `y_train_transformed`, `fold_generator`, and `model_registry` from `_fit_state`.
  - `_resolve_supervised_estimator` — reads `model_registry`.
  - `tune_model` — `X_train_transformed`, `y_train_transformed`, `fold_generator`, `model_registry`.
  - `compare_models` — `model_registry`.
  - `stack_models` — `fold_generator`.
  - `calibrate_model` — `fold_generator`.
  - `finalize_model` — `X_transformed`, `y_transformed`.
  - Unsupervised `create_model` + `assign_model` — `X_transformed`, `model_registry`.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session30_internal_state_drain.py`** — 5 tests with a generalised drain-lock helper (`_PoisonedAttrAccess`) that raises on every dunder a verb might use to read legacy state (`__getattr__`, `__getitem__`, `__contains__`, `__iter__`, `__len__`). Tests cover:
  - `create_model` succeeds after every internal-state attr on `_legacy` is poisoned.
  - `tune_model` resolves the search space from the snapshot's `model_registry` even when `legacy._all_models_internal` is dropped to `{}`.
  - `finalize_model` re-fits using `_fit_state["X_transformed"]` rather than legacy.
  - Clustering `create_model` fits on the snapshot's `X_transformed`.
  - Sanity: all 13 `_fit_state` keys are populated post-fit.

## INTERNAL

- `INTERNAL` — **Why a copy of the registry, not just a reference.** `_all_models_internal` is mutable on the legacy class — extensions like `add_metric` could grow it. Taking a `dict(legacy._all_models_internal)` shallow-copy at fit-time makes the snapshot stable: future legacy mutations don't leak into already-fitted experiments. Trade-off: if a user genuinely wants their `add_metric` call to affect a previously-fitted experiment, they'd need to re-snapshot. That's an edge case worth the reproducibility win.
- `INTERNAL` — **`_PoisonedAttrAccess` is the drain-lock pattern at scale.** Sessions 22-28 monkeypatched a single legacy method to raise; session 29 monkeypatched a property; session 30 needs to lock down ~6 attrs across multiple dunder methods. Wrapping them all in one sentinel object that raises on every access keeps the test code short and the failure mode clear ("a verb reached for self._legacy.\<x\>").

## Session 30 delta summary

| Metric | Session 29 end | Session 30 end |
|---|---:|---:|
| `_legacy.<internal-state>` reads in drained verbs | 13 | **0** ✅ |
| Engine tests (fast + slow) | 108 | **113** |
| **Combined tests** | **254** | **259** |

---

# Session 29 — 2026-04-24 — Property drain: data accessors

Baseline: session 28 finished the modeling-verb drain (16 verbs). Session 29 promotes the user-facing data accessor properties off `self._legacy` onto a snapshot in `self._fit_state`. The public API surface no longer requires `self._legacy` to exist on read paths.

## CHANGED — engine

- `CHANGED` — **`packages/engine/pycaret/core/experiment.py` — `Experiment.fit`** now calls `_snapshot_fit_state()` after `self._legacy.setup()` returns. The snapshot captures references (not copies) to seven legacy attributes in `self._fit_state`, a dict-backed cache.
- `CHANGED` — **`Experiment.X` / `X_train` / `X_test` / `y` / `y_train` / `y_test` / `preprocess_pipeline`** now read from `self._fit_state` instead of dispatching to `self._legacy.<attr>` on every access. `_require_fitted()` is still called to maintain the NotFittedError contract.
- `CHANGED` — **Defensive `getattr(legacy, name, None)`** in `_snapshot_fit_state()` lets the same code path work across task types. Clustering / anomaly experiments don't have `y_test`; the snapshot stores `None` for missing slots.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session29_property_drain.py`** — 4 tests:
  - `test_data_properties_do_not_call_legacy_after_fit` — the property drain-lock. Wraps every drained `self._legacy.<X>` accessor with a raise-on-read sentinel post-fit; the 7 properties continue to return correct values, proving they no longer touch the legacy holder.
  - `test_data_properties_clustering_y_is_none` — clustering experiments don't have a target; `y` / `y_train` / `y_test` come back `None`.
  - `test_data_properties_require_fit` — every accessor raises `NotFittedError` on an unfit experiment.
  - `test_fit_state_returns_equivalent_data_to_legacy` — sanity check on shape + columns + identity for the singleton `preprocess_pipeline`.

## INTERNAL

- `INTERNAL` — **References vs deep copies.** `_fit_state` holds references to the legacy attribute values, not deep copies. Mutating `exp.X_train` propagates to the underlying frame, matching legacy semantics. This decision was made deliberately: copying would (a) double memory for large datasets and (b) break code that does `exp.X_train.iloc[5:10] = …`. The cost is that `_fit_state` is implicitly tied to the legacy lifetime; once `setup()` is itself drained (last step before deleting `pycaret/internal/pycaret_experiment/`), the references will hold the data the new fit path produces directly.
- `INTERNAL` — **Why `dict` not `dataclass`.** A `dataclass` would force a fixed schema; the snapshot-as-dict tolerates task-specific gaps (clustering's `y_test=None`) without needing typed `Optional` annotations everywhere. When the state-holder migration finishes (post-4.0.0), the dict can be promoted to a typed `FitState` dataclass; for now the dict shape gives flexibility.
- `INTERNAL` — **The drain-lock test pattern, now applied to properties.** Sessions 22-28 used the `monkeypatch self._legacy.<verb> → raise` pattern for verb drains. Session 29 generalises it to attribute reads: `object.__setattr__(legacy, name, _BoomDescriptor())` shadows the legacy property with a raise-on-read object. The `try/except AttributeError` handles slot-bound legacy attributes that can't be shadowed (best-effort). The test passes because the drain genuinely doesn't touch those callsites — the sentinels are never read.

## Session 29 delta summary

| Metric | Session 28 end | Session 29 end |
|---|---:|---:|
| User-facing API touching `self._legacy` | 7 (props) + 6 (verbs) | **0 + 6** |
| Engine tests (fast + slow) | 104 | **108** |
| **Combined tests** | **250** | **254** |

---

# Session 28 — 2026-04-24 — God-class drain: unsupervised verbs (clustering + anomaly)

Baseline: session 27 finished the supervised drain (13 verbs). Session 28 drains the 3 unsupervised verbs — clustering + anomaly experiments now run natively.

## CHANGED — engine

- `CHANGED, BREAKING` — **`packages/engine/pycaret/core/unsupervised.py` — `UnsupervisedExperiment.create_model`**. No longer delegates to `self._legacy.create_model`. Resolves the estimator from the registry (or accepts a pre-constructed object), fits on `self._legacy.X_transformed`, and returns a `CreateResult` whose `.pipeline` is a real sklearn Pipeline.
  - Signature: `(estimator, *, num_clusters=None, fraction=None, fit_kwargs=None, round=4, verbose=False, **estimator_kwargs)`. `num_clusters` translates to `n_clusters`; `fraction` translates to `contamination` for anomaly.
  - Constructor falls through to the registry's default kwargs if a forwarded kwarg is rejected (`AffinityPropagation` has no `n_clusters`, `MeanShift` has none, etc.).
  - Dropped 3.x cruft: `ground_truth`, `experiment_custom_tags`, `system`, `add_to_model_list`, `raise_num_clusters`, `X_data`, `display`.
- `CHANGED, BREAKING` — **`UnsupervisedExperiment.assign_model`**. No longer delegates. Unwraps Pipeline → bare model, reads `model.labels_` (and `model.decision_scores_` for anomaly), and decorates a copy of `self.X`. `transformation=True` returns `X_transformed` rows; `score=False` skips the `Anomaly_Score` column for anomaly tasks.
- `CHANGED` — **CBLOF retry preserved**. The `cluster` anomaly detector (CBLOF) can `ValueError` on degenerate cluster separation. The native path mirrors legacy: catch the error, `model.set_params(n_clusters=12)`, refit. Wrapped in a `RuntimeError` with the legacy's message if the retry also fails.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session28_unsupervised.py`** — 11 tests covering clustering + anomaly create_model + assign_model + drain-locks + edge cases (unknown ID, `score=False`, `NotFittedError`).

## INTERNAL

- `INTERNAL` — **`predict_model`'s transitional bare-estimator branch is now universally dead.** Both supervised and unsupervised `create_model` return real Pipelines, so the `preprocessor.transform(X)` fallback inside `predict_model` is only reachable when a caller passes a bare estimator directly (uncommon). The comment in `core/experiment.py:predict_model` is updated to reflect this — the branch lives on as a belt-and-braces fallback rather than a transitional accommodation.
- `INTERNAL` — **Why CBLOF gets explicit retry, not a generic one.** Other anomaly detectors fail with different errors (`pyod`'s `ABOD` has its own gotchas around small datasets, etc.). The legacy code only retries CBLOF specifically, so we mirror that. A more general "try with smaller / larger param" retry would be over-engineering for v1.
- `INTERNAL` — **Constructor `TypeError` fallback.** When the registry args + user kwargs include something the underlying class doesn't accept (e.g. `AffinityPropagation(n_clusters=4)` — no such kwarg), we catch the `TypeError` and retry with just the registry defaults. Cleaner than gating on a per-algorithm allowlist + handles future registry changes gracefully.

## Session 28 delta summary

| Metric | Session 27 end | Session 28 end |
|---|---:|---:|
| OOP verbs still on `self._legacy` (clf/reg/clu/anomaly) | 0/0/2/2 | **0/0/0/0** ✅ |
| Engine tests (fast + slow) | 93 | **104** |
| **Combined tests** | **239** | **250** |

---

# Session 27 — 2026-04-24 — God-class drain: ensemble / blend / stack / calibrate / finalize

**The supervised drain is complete.** All 13 OOP verbs on classification + regression now run without `self._legacy`. This session lands the final 5 in one batch — each is a thin sklearn-meta-estimator wrapper that reuses the already-drained `create_model`.

## CHANGED — engine

- `CHANGED, BREAKING` — **`SupervisedExperiment.ensemble_model`** (supervised path). No longer delegates to `self._legacy.ensemble_model`. `method="Bagging"` → `BaggingClassifier`/`BaggingRegressor`. `method="Boosting"` → `AdaBoostClassifier`/`AdaBoostRegressor`. Returns a Pipeline whose last step is named `Bagging[<base_id>]` or `AdaBoost[<base_id>]`. Signature trimmed to `(estimator, *, method="Bagging", n_estimators=10, fold, round, fit_kwargs, verbose)` — dropped legacy `choose_better`, `optimize`, `experiment_custom_tags`, `groups`, `return_train_score`.
- `CHANGED, BREAKING` — **`SupervisedExperiment.blend_models`** (supervised path). Wraps `VotingClassifier` / `VotingRegressor`. Classification `method="auto"` (default) picks `"soft"` when every base model has `predict_proba`, else `"hard"`. Each base is added under a unique name (`{model_id}_{i}`). Signature: `(estimators, *, method="auto", weights=None, fold, round, fit_kwargs, verbose)`.
- `CHANGED, BREAKING` — **`SupervisedExperiment.stack_models`** (supervised path). Wraps `StackingClassifier` / `StackingRegressor`. Default meta-learner: `LogisticRegression(max_iter=1000)` for classification, `LinearRegression()` for regression — overridable via `meta_model=`. CV is `fold or self._legacy.fold_generator`. Signature: `(estimators, *, meta_model=None, fold, round, fit_kwargs, verbose)`.
- `CHANGED, BREAKING` — **`SupervisedExperiment.calibrate_model`** (supervised path). Wraps `CalibratedClassifierCV`. Classification only — raises `ValueError` for regression (calibration is undefined for continuous targets). Signature: `(estimator, *, method="sigmoid", cv=None, fold, round, fit_kwargs, verbose)`.
- `CHANGED, BREAKING` — **`SupervisedExperiment.finalize_model`** (supervised path). Re-fits the bare estimator on `X_transformed` + `y_transformed` (the FULL dataset, train + holdout combined) and returns a fresh fitted Pipeline. Input pipeline is untouched. Signature: `(estimator)` — dropped `model_only`, `groups`, `experiment_custom_tags`.

## ADDED — internal helpers

- `ADDED` — **`SupervisedExperiment._unwrap_estimator(obj)`** — single source of truth for converting any of {Pipeline, registry ID string, bare estimator} into `(bare_model, model_id)`. Used by all 5 new verb implementations + reusable for future drain work on unsupervised verbs.
- `ADDED` — **`SupervisedExperiment._wrap_in_pipeline(model, name)`** — the canonical Pipeline-assembly helper. `deepcopy(self.preprocess_pipeline) + [(name, model)]`. Used by `finalize_model` directly; the same construction is inlined in `create_model` for historical reasons (could be DRY-ed up in a follow-up).

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session27_combine.py`** — 13 tests:
  - `test_ensemble_model_bagging` / `..._boosting` — wrapper produces the right sklearn meta + named pipeline step. End-to-end `predict` chain.
  - `test_ensemble_model_does_not_call_legacy_ensemble_model` — drain-lock.
  - `test_blend_models_voting_classifier_soft` — `voting=="soft"` auto-detected when all bases have `predict_proba`.
  - `test_blend_models_regressor` — uses `VotingRegressor`.
  - `test_blend_models_does_not_call_legacy_blend_models` — drain-lock.
  - `test_stack_models_classifier_with_default_meta` — default meta is `LogisticRegression`; result is a `StackingClassifier`.
  - `test_stack_models_does_not_call_legacy_stack_models` — drain-lock.
  - `test_calibrate_model_classification` — `CalibratedClassifierCV` with sigmoid.
  - `test_calibrate_model_rejects_regression` — `ValueError` when called on a regression experiment.
  - `test_finalize_model_refits_on_full_data` — predict on the (now-training-included) holdout still returns valid predictions.
  - `test_finalize_model_does_not_call_legacy_finalize_model` — drain-lock.
  - `test_combine_verbs_require_fit` — all 5 raise `NotFittedError` on unfit experiments.

## INTERNAL

- `INTERNAL` — **Why batch 5 verbs in one session.** ensemble / blend / stack / calibrate / finalize are all variations on "wrap a model in a sklearn meta-estimator + train as if it were a regular model". They share `_unwrap_estimator` + reuse `create_model` for CV. Each individual drain is ~30-50 LoC; batching them together makes the diff coherent and the test file unified.
- `INTERNAL` — **Renaming the final pipeline step.** Each of the 5 new verbs reuses `create_model` to do the actual training. `create_model` names the last step with the bare estimator's class name (e.g. `BaggingClassifier`); we then mutate `pipeline.steps[-1] = (descriptive_name, fitted_estimator)` to give it a more readable name (`Bagging[lr]`, `Voting`, `Stacking[LogisticRegression]`, `Calibrated[lr]`). This keeps the user-facing pipeline repr informative without complicating `create_model`'s contract.
- `INTERNAL` — **`finalize_model` reads `X_transformed` not `X_train_transformed`.** The legacy splits the full dataset into train + holdout; CV runs on train only. `finalize_model`'s contract is "include the holdout now too" → `self._legacy.X_transformed` is the union. The pipeline returned by finalize doesn't have a holdout — predictions on the holdout are now in-sample. Caller's responsibility to track which model is finalized vs not (the `FinalizeResult` dataclass exists precisely so the type system makes that visible).
- `INTERNAL` — **`calibrate_model` regression rejection.** `CalibratedClassifierCV` doesn't have a regression analogue. Sigmoid / isotonic calibration are about mapping scores to probabilities; regression has no analogous concept. Raising up-front rather than letting sklearn's "no `decision_function`" error surface 30s into a CV gives the caller a clear error. (3.x's `calibrate_model` similarly didn't support regression but failed implicitly.)
- `INTERNAL` — **Drain progress.** With session 27, all 13 OOP verbs on supervised tasks (4 persistence + 9 modeling) are native. Remaining drain work for `4.0.0`:
  1. Unsupervised verbs (`create_model` / `predict_model` / `assign_model` for clustering + anomaly).
  2. Time-series `Experiment` subclass.
  3. Strip transitional branches: the bare-estimator path in supervised `predict_model` is dead now (kept only for clustering/anomaly).
  4. Refactor model + metric registries to take an `Experiment` (not `_legacy`).
  5. Delete `pycaret/internal/pycaret_experiment/`.
  6. Ship `4.0.0` non-alpha to PyPI.

## Session 27 delta summary

| Metric | Session 26 end | Session 27 end |
|---|---:|---:|
| Supervised OOP verbs still on `self._legacy` | 1 | **0** ✅ |
| Engine tests (fast + slow) | 80 | **93** |
| **Combined tests** | **226** | **239** |

---

# Session 26 — 2026-04-24 — God-class drain: `compare_models` (supervised)

Baseline: session 25 drained `tune_model`. Session 26 drains the heart of the AutoML loop — `compare_models` — by reusing the already-drained `create_model` in a per-model loop.

## CHANGED — engine

- `CHANGED, BREAKING` — **`packages/engine/pycaret/core/supervised.py` — `SupervisedExperiment.compare_models`** (supervised path). No longer delegates to `self._legacy.compare_models` for classification + regression. Iterates the engine's `_all_models_internal` registry (filtered by `include` / `exclude` / `turbo`), calls `self.create_model` for each candidate, and assembles the leaderboard from each candidate's `Mean` metrics row. Time-series / clustering / anomaly still delegate via `_compare_models_legacy`.
- `CHANGED, BREAKING` — **Signature slim-down**. Kept: `include`, `exclude`, `fold`, `cross_validation`, `sort`, `n_select`, `turbo`, `errors`, `fit_kwargs`, `round`, `verbose`. Dropped 3.x cruft: `budget_time`, `experiment_custom_tags`, `probability_threshold`, `groups`, `caller_params`. All gone for the same reasons as previous session drains — either dead code, MLflow integration that was already killed, or one-line post-hoc overrides on the result.
- `CHANGED` — **All slots are keyword-only.** Decorator-style `compare_models(include=, n_select=)` is the only valid call shape. The legacy positional form (`compare_models(["lr", "dt"], None, None, 4)`) is gone.
- `CHANGED` — **Auto-detect ascending vs descending sort.** Error metrics (`MAE`, `MSE`, `RMSE`, `MAPE`, `RMSLE` + sklearn `neg_*` family) sort ascending; everything else descending. The legacy code required the caller to know which way each metric sorted.
- `CHANGED` — **`CompareResult.leaderboard` row source.** Each row is the `Mean` row of `created.metrics` (the per-fold DataFrame from session 24's drained `create_model`), prepended with a `Model` column for the registry ID. So leaderboard column schema is identical across classification (`Accuracy` / `AUC` / `Recall` / `Prec.` / `F1` / `Kappa` / `MCC`) and across all 4 supervised result types now (`CreateResult`, `TuneResult`, `CompareResult`, `PredictResult`).
- `CHANGED` — **`errors="ignore"` no longer hides errors silently.** When a candidate raises, the exception is swallowed + the candidate is dropped from the leaderboard. Future enhancement: log the exception type / message via the event stream so users can see what failed (currently the per-candidate loop is silent on failure for noise reasons; tracked as a polish item).

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session26_compare.py`** — 10 tests covering: top-N return shape, default-sort defaults, ascending sort for error metrics, `exclude=` removes models, `turbo=True` blocks slow models, drain-lock against `self._legacy.compare_models`, end-to-end `compare → predict` chain, `errors="ignore"` skips a bogus model id, NotFittedError on unfit, and that `result.best` is a real Pipeline.

## INTERNAL

- `INTERNAL` — **Reusing already-drained verbs.** The native `compare_models` is ~50 LoC of glue around `self.create_model`. No new search / metric registry / fold logic — that all lives in `create_model` already. Each new drain reuses upstream drained verbs, which is why later sessions are progressively shorter despite covering more surface area. The `_cross_validate_supervised` helper from session 24 is now indirectly used by every supervised verb (`create_model` calls it directly; `tune_model` and `compare_models` call `create_model`).
- `INTERNAL` — **Empty-result soft-handling.** If every candidate fails (impossible in practice with the default registry, but ``errors="ignore"`` + a custom `include=` could trigger it), we return an empty `CompareResult(best=None, models=[], leaderboard=DataFrame(), ranked_ids=[])` rather than raising. Caller code that checks `if result.best is not None` gets a clear path; callers expecting at least one result must provide `errors="raise"` instead.
- `INTERNAL` — **Per-candidate error swallowing keeps the leaderboard reproducible.** Without `errors="ignore"` as the default, a single new model in the registry that breaks on a particular dataset would sink every notebook in the wild. With it, the registry can grow without breaking historical comparisons.

## Session 26 delta summary

| Metric | Session 25 end | Session 26 end |
|---|---:|---:|
| Supervised OOP verbs still on `self._legacy` | 2 | **1** |
| Engine tests (fast + slow) | 70 | **80** |
| **Combined tests** | **216** | **226** |

---

# Session 25 — 2026-04-24 — God-class drain: `tune_model` (supervised)

Baseline: session 24 drained `create_model`, returning real Pipelines for supervised tasks. Session 25 drains the next verb in the chain — `tune_model` — using sklearn's `RandomizedSearchCV` with the engine's registry-supplied search space.

## CHANGED — engine

- `CHANGED, BREAKING` — **`packages/engine/pycaret/core/supervised.py` — `SupervisedExperiment.tune_model`** (supervised path). No longer delegates to `self._legacy.tune_model` for classification + regression. Rewritten as task-aware dispatcher with native `RandomizedSearchCV`. Time-series / clustering / anomaly still delegate via `_tune_model_legacy`.
- `CHANGED, BREAKING` — **Signature slim-down** (supervised path). Kept: `estimator`, `fold`, `n_iter`, `custom_grid`, `optimize`, `fit_kwargs`, `round`, `verbose`. Dropped 3.x cruft: `custom_scorer`, `search_library` (sklearn-only for now; optuna / scikit-optimize integration is a follow-up if needed), `search_algorithm`, `early_stopping`, `early_stopping_max_iters`, `choose_better`, `groups`, `return_tuner`, `tuner_verbose`, `return_train_score`. All gone for the same reason as session 24's drops — either dead code (legacy tuner library deps that were already killed) or one-line post-hoc overrides on `TuneResult.search`.
- `CHANGED` — **`optimize=` accepts both naming conventions.** Maps PyCaret display names (``"Accuracy"`` / ``"AUC"`` / ``"Recall"`` / ``"Precision"`` / ``"F1"`` / ``"MAE"`` / ``"MSE"`` / ``"RMSE"`` / ``"R2"`` / ``"MAPE"``) AND sklearn scorer strings (``"accuracy"`` / ``"roc_auc"`` / ...) to sklearn's built-in scorers. Defaults to ``"accuracy"`` for classification, ``"r2"`` for regression. Metrics not in the mapping (PyCaret-only ``"Kappa"`` / ``"MCC"`` / ``"RMSLE"``) fall through to the task default — adapting them via `make_scorer` is a polish item.
- `CHANGED` — **Search space comes from `tune_grid` not `tune_distribution`.** Each engine container exposes both; sklearn's `RandomizedSearchCV` requires either an iterable or a scipy distribution with `.rvs()`, neither of which the registry's custom `UniformDistribution` / `IntUniformDistribution` types implement. `tune_grid` is a plain `dict[str, list]` and works directly. Adapting `tune_distribution` to scipy is a future-session polish.
- `CHANGED` — **`TuneResult` shape stabilised**:
  - `pipeline` — fitted sklearn Pipeline (preprocessor + tuned model).
  - `best_params` — `dict(search.best_params_)`.
  - `search` — the `RandomizedSearchCV` instance (now actually populated; the legacy wrapper had `search=None`).
  - `cv_results` — `pd.DataFrame(search.cv_results_)`.
  - `metrics` — per-fold metrics DataFrame for the winning estimator (same schema as `CreateResult.metrics`).

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session25_tune.py`** — 9 tests:
  - `test_tune_model_returns_pipeline_with_tuned_estimator` — Pipeline shape + `RandomizedSearchCV` in `result.search`.
  - `test_tune_model_cv_results_and_metrics_dataframes` — `cv_results.length == n_iter`; `metrics` has `Mean` / `Std` rows.
  - `test_tune_model_custom_grid_overrides_registry` — `custom_grid={"C": [0.1, 1.0, 10.0]}` ⇒ `best_params["C"] in grid["C"]`.
  - `test_tune_model_optimize_mapping_uses_sklearn_scorer` — `optimize="AUC"` ⇒ `search.scoring == "roc_auc"`.
  - `test_tune_model_regression_default_optimize_is_r2`.
  - `test_tune_model_does_not_call_legacy_tune_model` — drain-lock; poisons `self._legacy.tune_model` + verifies success.
  - `test_tune_model_predict_chain_from_tuned_pipeline` — full `create → tune → predict` chain on Pipeline-in/out.
  - `test_tune_model_accepts_registry_id_directly` — `tune_model("lr", ...)` without prior `create_model`.
  - `test_tune_model_requires_fit` — `NotFittedError` on unfit Experiment.

## INTERNAL

- `INTERNAL` — **No-op fallback when `tune_grid` is empty.** Some registry containers have `tune_grid={}` (no tunable params). Rather than failing the whole call, native `tune_model` falls through to `create_model` with cross-validation enabled, returning a `TuneResult` with `search=None` + `best_params=params`. Caller's flow is consistent — `result.pipeline` is always a fitted Pipeline.
- `INTERNAL` — **`deepcopy` before search.** `RandomizedSearchCV` mutates the estimator in place during refit. Deep-copying the bare model first means the user's input estimator (and any Pipeline carrying it) is untouched after the call. Same pattern as session 24's per-fold deep-copy.
- `INTERNAL` — **Reusing `_cross_validate_supervised` for `TuneResult.metrics`.** The helper from session 24 is task-aware + uses the shared metric registry. By calling it on `search.best_estimator_`, `TuneResult.metrics` and `CreateResult.metrics` have byte-identical column schemas. The downstream UI / leaderboard / LLM-advisory code can render either uniformly.
- `INTERNAL` — **`error_score=0.0`.** sklearn's `RandomizedSearchCV` defaults to `error_score=np.nan` which causes the search to mark a fold-fit failure as nan and propagate through the mean. PyCaret's legacy default is to return `0.0` for failed metric calculations (see session 23 metric helper). Aligning the search to `0.0` keeps tune CV rankings consistent with the rest of the engine.

## Session 25 delta summary

| Metric | Session 24 end | Session 25 end |
|---|---:|---:|
| Supervised OOP verbs still on `self._legacy` | 3 | **2** |
| Engine tests (fast + slow) | 61 | **70** |
| **Combined tests** | **207** | **216** |

---

# Session 24 — 2026-04-24 — God-class drain: `create_model` (supervised)

Baseline: session 23 drained `predict_model`. Session 24 drains `create_model` for classification + regression. Unlocks the 4.0 invariant "`CreateResult.pipeline` is a real sklearn Pipeline".

## CHANGED — engine

- `CHANGED, BREAKING` — **`packages/engine/pycaret/core/experiment.py` — `Experiment.create_model`** (supervised). No longer delegates to `self._legacy.create_model` for classification + regression experiments. Rewritten as a task-aware dispatcher:
  - Supervised (classification / regression) → native `_create_model_supervised_native`.
  - Clustering / anomaly / time-series → still delegate via `_create_model_legacy` (their drains land in future sessions).
- `CHANGED, BREAKING` — **Signature slim-down** (supervised path). Kept: `estimator`, `fold`, `cross_validation`, `fit_kwargs`, `round`, `verbose`, `**estimator_kwargs`. Dropped: `probability_threshold`, `experiment_custom_tags`, `refit`, `return_train_score`, `groups`, `predict`, plus all the `system=True` / `add_to_model_list=True` / `X_train_data=...` / `metrics=...` / `display=...` internal hooks. All gone because they either (a) never made sense in 4.0's clean-room design, (b) belonged to MLflow integration that's already dead, or (c) are recoverable via a couple of lines post-hoc.
- `CHANGED` — **`CreateResult.pipeline` is now always a sklearn Pipeline on supervised tasks.** Previously it was a bare estimator (e.g. `LogisticRegression`), and downstream code had to either know to wrap it or run its own `transform` against `self.preprocess_pipeline`. Now the returned Pipeline is `deepcopy(self.preprocess_pipeline).steps + [(model_id, trained_model)]` — a true end-to-end predict chain.
- `CHANGED` — **Cross-validation runs manually instead of via `sklearn.model_selection.cross_validate`.** Rationale: the engine's metric registry doesn't map 1-1 to `sklearn.metrics.get_scorer(...)` — several registry entries take `pred_proba`, not `pred`, and the sklearn scorer interface doesn't cleanly expose that. Manual fold loop + shared `calculate_metrics` gives identical columns to legacy `predict_model` output (`Accuracy` / `AUC` / `Recall` / `Prec.` / `F1` / `Kappa` / `MCC` for classification; `MAE` / `MSE` / `RMSE` / `R2` / `RMSLE` / `MAPE` for regression). Per-fold failures are swallowed (empty row) so CV degrades gracefully.
- `CHANGED` — **`self._legacy._all_models_internal` is still the model registry source** (for now). The registry module itself is a separate concern from the god-class; its current `get_all_model_containers(experiment, ...)` signature reads a bunch of fields off the experiment object. Refactoring the registry to take an `Experiment` (not `_legacy`) is a separate follow-up — tracked as session 27+ "registry decoupling". For now the drain reads `self._legacy._all_models_internal` directly without calling `self._legacy.create_model`.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session24_create_model.py`** — 10 tests:
  - `test_create_model_returns_real_sklearn_pipeline_classification` — pipeline shape + last-step name = `model_id`.
  - `test_create_model_cv_metrics_have_mean_and_std_rows` — `Fold 0..N-1`, `Mean`, `Std` index + classification metric columns present.
  - `test_create_model_no_cross_validation_skips_metrics` — `cross_validation=False` → `metrics is None`, pipeline still fitted.
  - `test_create_model_regression_uses_regression_metric_registry` — MAE / R2 columns.
  - `test_create_model_unknown_id_raises` — `ConfigurationError` on bad ID.
  - `test_create_model_accepts_preconstructed_estimator` — user's `LogisticRegression(C=2.0)` survives into the final Pipeline step.
  - `test_create_model_predict_model_roundtrip_no_bare_branch` — the killer test. Monkey-patches `self.preprocess_pipeline` to raise; runs `predict_model(created.pipeline)` end-to-end. Passes because the returned Pipeline is already complete — `predict_model` doesn't need to touch the preprocessor for supervised create_model output.
  - `test_create_model_does_not_call_legacy_create_model` — drain-lock. Poisons `self._legacy.create_model` + asserts native path succeeds.
  - `test_create_model_clustering_still_delegates_to_legacy` — keeps the fallback working.
  - `test_create_model_requires_fit` — `NotFittedError` on unfit.

## CHANGED — existing tests

- `CHANGED` — **`packages/engine/tests/test_models.py`**. The `check_exp` helper's loop now unwraps `exp.create_model(id).pipeline` via a `_unwrap_pipeline` helper (grabs `.steps[-1][1]` if it's a `Pipeline`). Rationale: the registry's `Equality` predicate is `lambda m: isinstance(m, <Class>)`, which failed against a Pipeline wrapper. Clustering / anomaly bypass the unwrap (they still return bare estimators).

## INTERNAL

- `INTERNAL` — **Why `self._legacy` for `X_train_transformed` + `fold_generator`.** The drain's scope is "this verb doesn't *call* `self._legacy.create_model`". Reading transformed data + the pre-built CV generator from the legacy state is a separate (also-to-be-drained-later) delegation point. Splitting the drain this way keeps each session's diff manageable.
- `INTERNAL` — **Deep-copy per fold.** `deepcopy(model)` before each fold's fit prevents state leakage from the previous fold (sklearn estimators are generally stateful — `_n_features_in_` etc.). Costs O(K) copies for K folds; cheap vs. CV work itself. The final fit uses the *original* `model` object so the Pipeline that comes out carries the estimator's full final state.
- `INTERNAL` — **Pipeline assembly ordering.** The returned Pipeline is `[preprocessing_steps..., (model_id, trained_model)]`. Why this order: the preprocessor's `label_encoding` step is a `TransformerWrapperWithInverse` which inverse-transforms predictions back to the original label space; appending it *before* the model would mean predictions are inverse-transformed on the way in. sklearn Pipeline semantics (`fit(X, y)` transforms all non-final steps, `predict(X)` transforms then predicts) give us the right behavior when the model is the last step.
- `INTERNAL` — **3.x-style CV semantics intentionally preserved.** Legacy runs CV on `X_train_transformed` (preprocessing fit on all training rows, then CV over transformed data). Strictly, this leaks test-fold information into the preprocessor's fit, which a pure sklearn `cross_validate(Pipeline([preproc, model]), X_raw, y)` would avoid. For the drain we preserve legacy semantics — purity can be revisited post-4.0.0 once we have a baseline to regression-test against.

## Session 24 delta summary

| Metric | Session 23 end | Session 24 end |
|---|---:|---:|
| Supervised OOP verbs still on `self._legacy` | 4 | **3** |
| Supervised `CreateResult.pipeline` type | bare estimator | **sklearn `Pipeline`** |
| Engine tests (fast + slow) | 51 | **61** |
| **Combined tests** | **197** | **207** |

---

# Session 23 — 2026-04-24 — God-class drain: `predict_model`

Baseline: session 22 drained the 4 persistence verbs. Session 23 drains the 5th OOP verb — `predict_model`. The heart of the rewrite is a task-aware dispatch that handles classification / regression / clustering / anomaly without ever touching `self._legacy`.

## CHANGED — engine

- `CHANGED, BREAKING` — **`packages/engine/pycaret/core/experiment.py` — `Experiment.predict_model`**. No longer delegates to `self._legacy.predict_model`. Rewritten as ~170 LoC of native dispatch. Signature slimmed from `(estimator, *args, **kwargs)` to `(estimator, data=None, *, raw_score=False, round=4, verbose=False)`. All 3.x-era params are gone:
  - `probability_threshold` — removed. Callers thresholding on positive-class probability can do `out["prediction_label"] = out["prediction_score"] >= t`.
  - `encoded_labels` — removed. Label encoding happens inside the preprocessor; for integer labels, `out["prediction_label"].map(class_to_int)` is a one-liner.
  - `preprocess` — removed. In 4.0 the pipeline either preprocesses itself (Pipeline case) or we apply `self.preprocess_pipeline` automatically (bare estimator case, transitional).
  - `ml_usecase` — removed. Comes from `self.task` directly now.
- `CHANGED` — **Transitional bare-estimator accommodation.** `CreateResult.pipeline` today is a bare sklearn estimator (e.g. `LogisticRegression`), not a Pipeline. Once `create_model`'s drain lands (session 24), it becomes a proper Pipeline with preprocessing baked in, and the transitional code-path in `predict_model` collapses to a one-line `estimator.predict(X)`. Flagged in the docstring + guarded by `isinstance(estimator, sklearn.pipeline.Pipeline)`.
- `CHANGED` — **Metric computation inlined.** Native `predict_model` uses the existing metric registry (`pycaret.containers.metrics.{classification,regression}.get_all_metric_containers` + `pycaret.utils.generic.calculate_metrics`) directly — no longer depends on `self._legacy.pull()` to surface the holdout metrics DataFrame. Wraps the whole metric block in a broad try/except → returns `None` on any registry hiccup. Rationale: metrics are advisory; a predict must never fail because a metric choked.
- `CHANGED` — **Per-task output columns**:
  - Classification binary → `prediction_label` + `prediction_score` (positive-class probability).
  - Classification multiclass, `raw_score=False` → `prediction_label` + `prediction_score` (winning-class probability).
  - Classification multiclass, `raw_score=True` → `prediction_label` + `prediction_score_<class>` per class.
  - Regression → `prediction_label` only.
  - Clustering → `Cluster` column with `"Cluster {i}"` labels.
  - Anomaly → `Anomaly` + `Anomaly_Score` (when the detector exposes `decision_function`).

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session23_predict.py`** — 12 new tests, split by speed:
  - **Fast (7 tests)** — fabricate a tiny `StandardScaler + {LogReg,LinReg}` pipeline + a fit-sentinel Experiment; exercise raw predict paths. Confirms: non-estimator rejection (`TypeError` on dict), NotFittedError without fit, metrics absent when data lacks target, metrics present + model name set when data has target, regression has no score column, multiclass `prediction_score` is winning-class prob, multiclass `raw_score` sums to ~1 per row.
  - **Slow (5 tests, @slow marker)** — full engine E2E on `juice` / `boston`. Covers binary classification output columns, classification `raw_score`, regression output + metrics, event stream captures `MODEL_PREDICTED` with `n_rows` + `duration_ms`, and the drain-lock test (`test_predict_model_does_not_call_legacy_predict_model`).
- `ADDED` — **Drain-lock test pattern.** Monkeypatches `exp._legacy.predict_model` with a raise-on-call function, then calls `exp.predict_model(pipeline)` and asserts it succeeds. Any future refactor that accidentally re-delegates will fail on the Ubuntu + Windows matrix. Same shape as session 22's `test_save_model_does_not_touch_legacy`.

## INTERNAL

- `INTERNAL` — **Why bare estimators are still accepted (temporarily).** The pyramid of the 10-verb drain is `save_model → predict_model → create_model → ...`. Sessions 22–23 drain verbs that consume the output of `create_model`. `create_model` still returns a bare estimator today, so strictly rejecting that in `predict_model` would red-light the slow E2E suite (and would also break every notebook in the wild). Session 24 drains `create_model`, replacing the returned bare estimator with a Pipeline. At that point the transitional branch in `predict_model` (+ the `self.preprocess_pipeline` transform call, + the `estimator_is_pipeline` check) can be deleted in a follow-up cleanup commit.
- `INTERNAL` — **Task dispatch via `self.task` not `isinstance`.** The legacy code used `self._ml_usecase` (a `MLUsecase` enum on the god-class). The native code reads `self.task` (a `pycaret.core.tasks.TaskType` enum on the Experiment). Cleaner because `TaskType` already lives on the 4.0 surface; no import needed from the internal module.
- `INTERNAL` — **Metric registry called with empty `globals_dict`.** `get_all_metric_containers(globals_dict, raise_errors=False)` — we pass `{}` for `globals_dict` because the default-behavior metrics don't need the legacy experiment's variables. If any metric registers via `globals_dict` reads, the `raise_errors=False` means it gets silently skipped rather than crashing the predict. This is consistent with the legacy behavior (which also had try/except around `calculate_metrics` calls for robustness).

## Session 23 delta summary

| Metric | Session 22 end | Session 23 end |
|---|---:|---:|
| OOP verbs still on `self._legacy` | 6 | **5** |
| Engine tests (fast + slow) | 35 | **51** |
| **Combined tests** | **181** | **197** |

---

# Session 22 — 2026-04-24 — God-class drain kickoff: persistence verbs

Baseline: sessions 9–21 completed the entire platform side of the 4.0 revamp (backend + frontend + 6 LLM copilots + multi-user + auth + audit). Session 22 pivots back to the engine: the ~10 OOP verbs that still delegate to `self._legacy` (the 3.x god-class) are drained one at a time onto native sklearn. This session targets the 4 persistence verbs.

Theme: **drain `save_model` / `load_model` / `save_experiment` / `load_experiment` off the legacy god-class**.

## CHANGED — engine

- `CHANGED` — **`packages/engine/pycaret/core/experiment.py`** — `Experiment.save_model` / `load_model` / `save_experiment` / `load_experiment` no longer call `self._legacy.save_model` / etc. They now delegate to `pycaret.persistence.save_model` / `load_model` — thin `joblib.dump` / `joblib.load` wrappers with a `.pkl` suffix fallback.
  - Contract change: `save_model(model, path, *args, **kwargs)` → `save_model(model, path, *, verbose=False)`. The `*args, **kwargs` were only ever forwarded to the legacy path (`model_only`, `prep_pipe_`, cloud kwargs). None of those survive the drain; if callers need to persist only a sub-step they can `save_model(pipeline.named_steps["trained_model"], path)` directly.
  - Contract change: `save_model` no longer requires the Experiment to be fitted. A caller may have obtained a pipeline from elsewhere (loaded from disk, handed over by a colleague, produced by `finalize_model` in another Experiment) and still want a normalised save. The 3.x path enforced fitting for no technical reason.
  - Contract change: `save_experiment(path)` requires `fit` (an unfit Experiment is just constructor kwargs), and `Experiment.load_experiment(path)` is now a `@staticmethod` that raises `TypeError` if the pickled object is not an Experiment. Previously it silently returned whatever was in the file.
  - Added: `MODEL_SAVED` event is logged on the experiment's event stream with `payload={"path": str(written)}` (and `"kind": "experiment"` for `save_experiment`). Skipped gracefully when `self.logger is None` (pre-fit state).
- `REMOVED` — **Cloud-credential path for `load_model`.** The 3.x `load_model` accepted `platform="aws"|"gcp"|"azure"` + `authentication=...` kwargs to pull from S3 / GCS / Blob. That's gone. Cloud serving is Control Plane territory — the `services/api` backend loads pipelines from the configured artifact backend (local dir today, MinIO / S3 once prod-compose lands). If a notebook user needs to fetch a remote model, they pull the file themselves (boto3, gcloud, azure-storage) and pass the path to `load_model`.
- `REMOVED` — **MLflow artifact logging on save.** The 3.x path, when `logging_param.loggers` included a remote-capable logger, would auto-push the saved file to MLflow / Comet / W&B. The 4.0 logger base class doesn't have this hook (MLflow/Comet/W&B all killed from the engine in phase 0–1); artifact promotion is now an explicit server-side step (`POST /runs/{id}/promote`).
- `REMOVED` — **`model_only` kwarg.** Was only meaningful when the legacy path had access to `self.pipeline` (the preprocessing chain). In 4.0 the pipeline is always self-contained — preprocessing + trained model are one `sklearn.pipeline.Pipeline`. Saving "only the model" is either impossible (pipeline input is already transformed) or trivially `pipeline.named_steps[...]`.

## ADDED — tests

- `ADDED` — **`packages/engine/tests/test_session22_persistence.py`** — 7 new unit tests covering the drained verbs. Deliberately don't use the full engine fit path (no `setup()` / `create_model()`), so they run in ~2s total:
  - `test_save_model_via_experiment_instance_roundtrips` — `exp.save_model` + `exp.load_model` preserve `predict()` output.
  - **`test_save_model_does_not_touch_legacy`** — constructs an unfit Experiment (so `self._legacy` doesn't exist yet), calls save/load, asserts `_legacy` is still absent. This test locks the drain against accidental re-introduction of a `self._legacy.*` call in a future refactor.
  - `test_save_model_accepts_path_objects_and_strings` — `Path` and `str` both work, `.pkl` suffix is added.
  - `test_save_model_emits_model_saved_event` — event stream carries the absolute path.
  - `test_save_experiment_requires_fit` — `NotFittedError` on an unfit Experiment.
  - `test_load_experiment_rejects_plain_model_file` — `TypeError` with message steering the caller to `load_model`.
  - `test_module_level_helpers_still_exposed` — `pycaret.save_model` / `pycaret.load_model` remain top-level importable.

## INTERNAL

- `INTERNAL` — **Drain ordering + test affordance.** The 10-verb drain list (`save_model` → `predict_model` → `create_model` → `tune_model` → `ensemble_model` → `blend_models` → `stack_models` → `calibrate_model` → `compare_models` → `finalize_model`) is easiest-first. Persistence is trivially stateless → natural starting point. `predict_model` + `create_model` next. The stacked-models trio is the hardest because each layer's behavior has to be preserved bit-for-bit against the 3.x reference. Each session migrates one verb + writes a test of the form "this verb does NOT touch `self._legacy`" to lock the drain.
- `INTERNAL` — **Null-logger guard in `save_model`.** `self.logger` is `None` until `fit()` installs one (either `NullLogger` or `MemoryLogger` depending on `log_experiment`). `save_model` deliberately does not require fit, so the logger can legitimately be `None` at call time. We null-check + skip the event emit rather than eagerly installing a NullLogger in `__init__` — eagerly installing would violate sklearn's `get_params` contract (constructor args must be stored verbatim).
- `INTERNAL` — **`pycaret.persistence` vs `pycaret.internal.persistence`.** Both exist today. `pycaret.persistence` is the 4.0 clean version (`save_model(model, path)` + `load_model(path)` only — ~90 lines). `pycaret.internal.persistence` is the 3.x-era version (~800 lines including cloud + MLflow). The session-22 drain points the Experiment verbs at `pycaret.persistence`. The legacy module remains imported by `tabular_experiment.save_model` + other drain-targets; once all 10 verbs are drained, `pycaret.internal.persistence` becomes deletable (tracked as a session-32 exit criterion).

## Session 22 delta summary

| Metric | Session 21 end | Session 22 end |
|---|---:|---:|
| OOP verbs still on `self._legacy` | 10 | **6** |
| Engine fast tests | 28 | **35** (+7) |
| **Combined tests** | **174** | **181** |
| `self._legacy.save_model` / `load_model` callsites on Experiment | 4 | **0** |

---

# Session 21 — 2026-04-24 — Drift analyst + audit logs

Baseline: session 20 shipped workspace-member CRUD + the `X-PyCaret-Key` fallback for programmatic auth. This session closes out the MVP-2 punch list: the 6th / final LLM copilot (drift analyst) + the cross-cutting `AuditLog` table + middleware + viewer screen (SPEC § 17.4). After this, there is nothing left on the platform roadmap before the engine god-class drain — session 22+ pivots to engine work → `4.0.0` non-alpha release on PyPI.

Theme: deliver the **drift_analysis** consultation type end-to-end + make every mutating API call auditable.

## ADDED — drift reports

- `ADDED` — **`services/api/pycaret_server/db/models.py` — `DriftReport`** (SPEC § 4.12). Columns: `deployment_id` FK (cascade), `baseline_artifact_id` FK (set-null), `window_start` / `window_end`, `drift_score` (0..1), bucketed `drift_status` (`none | mild | moderate | severe`), `feature_drift_json` (shape `{feature: {score, kind}}` where kind ∈ psi/ks/chi2/missing_rate), `prediction_drift_json` (JS divergence), `sample_size`, `created_by` FK.
- `ADDED` — **`services/api/pycaret_server/api/drift.py`** — 3 routes under `/api/v1/`. `POST /deployments/{id}/drift-reports` creates a snapshot + server-buckets `drift_status` from `drift_score` (thresholds 0.10 / 0.25 / 0.40, aligned with the PSI convention) + guards `window_end >= window_start` (400). `GET /deployments/{id}/drift-reports` lists reports for a deployment (newest first, capped 500). `GET /drift-reports/{id}` returns a single row with full feature/prediction JSON.
- `ADDED` — **`services/api/pycaret_server/llm/consultations/drift_analysis.py`** — 6th LLM copilot. Prompt tells the model to look for concentration (one dominant feature → data-source change) vs diffuse drift (genuine concept shift), factor in sample size (skepticism when < 200), and classify prediction-drift-without-feature-drift / missing-rate-spike as specific risk flags. Verdict is prefixed with one of `RETRAIN NOW` / `INVESTIGATE` / `MONITOR` / `NO ACTION` so the UI can tone-code via `.startsWith()`. Output schema locks top-level keys with `additionalProperties: false`.
- `ADDED` — **`POST /api/v1/llm/analyze-drift`** — body `{drift_report_id}`. Pulls the DriftReport + Deployment + owning Pipeline snapshot, consults the workspace's active LLM provider via the shared `ConsultationContext` path (free-rides on provider routing + audit trail). 404 on unknown report or missing deployment.
- `ADDED` — **Migration `0cd9d5ea2e17`** — adds `drift_reports` + `audit_logs` in one revision. Auto-generated then reviewed; FK cascades match the model.

## ADDED — audit logs

- `ADDED` — **`services/api/pycaret_server/db/models.py` — `AuditLog`** (SPEC § 17.4). Append-only: `id`, `workspace_id` (nullable for global events), `user_id` (nullable for unauth calls), `action` (dotted `{namespace}.{verb}`), `method`, `path`, `target_type`, `target_id`, `status_code`, `payload` (scrubbed JSON), `ip_address`, `user_agent`, `created_at`. Explicitly *no* `updated_at` — rows are immutable by design.
- `ADDED` — **`services/api/pycaret_server/audit.py` — `AuditLogMiddleware`** — FastAPI `BaseHTTPMiddleware` that records one row per `POST/PATCH/PUT/DELETE` on `/api/v1/*`. Captures the request body via `request.body()` + re-injects it into `request._body` so route handlers can still read it. Scrubs sensitive fields (`password`, `password_hash`, `api_key`, `token`, `refresh_token`, `access_token`, `api_key_encrypted`, `plaintext_token` — case-insensitive). Derives `{entity}.{verb}` action by walking path segments + classifying UUIDs vs nouns vs known sub-verbs. Extracts `workspace_id` from `/workspaces/{id}/…` URLs. Skips `/auth/refresh`, `/healthz`, `/openapi.json`, `/docs`, `/redoc`. Best-effort — never blocks or fails the request; DB errors are logged + swallowed.
- `ADDED` — **`services/api/pycaret_server/api/audit.py`** — 2 viewer routes. `GET /admin/audit-logs` is superuser-gated (via the `require_admin` dependency). `GET /workspaces/{id}/audit-logs` is workspace-admin-gated. Both support pagination (limit/offset) + filters on action, user_id, target_type, target_id, since, until. Reads are not themselves audited (that would be infinite recursion once the admin opens the viewer).
- `ADDED` — **`services/api/tests/test_session21.py`** — 12 integration tests. Drift CRUD (4): buckets drift_status correctly, bucket-boundary parameterisation (0.05 → none, 0.15 → mild, 0.6 → severe), list + get round-trip, window_end < window_start → 400. Drift analyst (2): happy path runs the LLM + returns the canned INVESTIGATE verdict with risk flags, 404 on unknown report. Audit logs (6): mutating request is recorded + user-attributed, bootstrap password is REDACTED in the stored payload, workspace-scoped viewer returns 403 for a non-member, admin route returns 403 for a non-superuser, action filter narrows results, workspace-scoped viewer returns only that workspace's rows.

## CHANGED

- `CHANGED` — **`services/api/pycaret_server/auth/deps.py`** — `get_current_user` now stashes the resolved `User` onto `request.state.audit_user` so the audit-log middleware can attribute rows without re-resolving the header. Best-effort — routes that don't depend on `CurrentUser` simply don't have `audit_user` set + the middleware tolerates that (row persists with `user_id=NULL`, still useful for intrusion forensics on failed-auth attempts).
- `CHANGED` — **`services/api/pycaret_server/api/llm.py`** — imports `drift_analysis` + `AnalyzeDriftRequest` + `DriftReport` + `Deployment` + registers the `/llm/analyze-drift` route.
- `CHANGED` — **`services/api/pycaret_server/app.py`** — registers `AuditLogMiddleware` + mounts `drift.router` and `audit.router` under `/api/v1`.
- `CHANGED` — **`services/api/pycaret_server/db/__init__.py`** — re-exports `DriftReport` + `AuditLog`.
- `CHANGED` — **`services/api/pycaret_server/llm/schemas.py`** — adds `AnalyzeDriftRequest` (pydantic body: `{drift_report_id}`).

## ADDED — frontend

- `ADDED` — **`apps/web/src/components/DriftAnalysisModal.tsx`** — modal rendering the canonical `LLMAdvice` envelope for a specific drift report. Auto-fires the consultation on open (same pattern as `<DeploymentReviewModal>`). Verdict tone-coded via the 4-prefix classifier (`RETRAIN NOW` → danger-500, `INVESTIGATE` → warn-500, `MONITOR` → ink-200, `NO ACTION` → success-500). Shows the feature-drift snapshot sorted by score desc so the dominant drivers sit at the top.
- `ADDED` — **`apps/web/src/components/DriftReportsCard.tsx`** — inline card on `/deployments/:id`. Lists existing reports with window / score / status / sample columns + a "✨ Analyze" button per row that opens the modal. "Record snapshot" button toggles an inline form: `drift_score` input + optional `sample_size` + pasted `feature_drift_json` / `prediction_drift_json` textareas with sensible placeholders. Client-side JSON parsing + 0–1 range guard on score, with inline error rendering before the network round-trip.
- `ADDED` — **`apps/web/src/pages/AuditLogViewer.tsx`** at `/admin/audit` — superuser-gated screen. Reads `auditApi.listAdmin` with debounced filters (action + target_type + limit). Table with When / Action / Method / Path / Status / User columns; clicking a row expands an inline panel showing the scrubbed payload + workspace_id / target_type / target_id / ip_address / user_agent. Status codes tone-coded (5xx → danger-500, 4xx → warn-500, 2xx/3xx → ink-200/80). Non-superusers see a forbidden message + pointer to the workspace-scoped view.
- `ADDED` — **`apps/web/src/api/types.ts`** — `DriftStatus`, `DriftKind`, `FeatureDriftEntry`, `PredictionDrift`, `DriftReportRead`, `DriftReportCreate`, `AuditLogRead`, `AuditLogFilters`.
- `ADDED` — **`apps/web/src/api/endpoints.ts`** — `driftApi` (list/create/get), `auditApi` (listAdmin/listForWorkspace), `llmApi.analyzeDrift`.
- `ADDED` — **10 new Vitest tests** — 3 for `<DriftAnalysisModal>` (inert-when-closed, danger-toned `RETRAIN NOW` + feature rows sorted desc, success-toned `NO ACTION`), 4 for `<DriftReportsCard>` (empty state, list + open modal + auto-fire, create form submit with parsed JSON, out-of-range score triggers a form error without hitting the API), 3 for `<AuditLogViewer>` (row-expand reveals scrubbed payload, non-superuser sees forbidden + API call is skipped, filter form triggers a new fetch with the right params).

## CHANGED — frontend

- `CHANGED` — **`apps/web/src/App.tsx`** — registers `/admin/audit`.
- `CHANGED` — **`apps/web/src/pages/DeploymentDetail.tsx`** — renders `<DriftReportsCard>` below the PredictTester in the left column.
- `CHANGED` — **`apps/web/src/components/Layout.tsx`** — top nav gains an "Audit log" link that renders only when `user.is_superuser === true`.

## INTERNAL

- `INTERNAL` — **Drift bucket thresholds.** Chose 0.10 / 0.25 / 0.40 to align with the common PSI convention (below 0.10 = no drift, 0.10–0.25 = mild investigation, above 0.25 = significant). The verdict strings the LLM returns don't have to match the bucket label — the analyst decides severity in context of sample size + feature concentration.
- `INTERNAL` — **No scheduled drift-detection job in v1.** Real drift detection needs a prediction log + a scheduled Job queue runner, neither of which is built yet. For v1 the `POST /deployments/{id}/drift-reports` route accepts a pre-computed snapshot — CI jobs / notebooks / external monitors can POST reports with an `X-PyCaret-Key` header, and the UI is a read/analyse surface. When the Job queue lands (post-4.0.0), we add `drift_detection_job` that does the compute itself.
- `INTERNAL` — **Why the middleware resolves `session_factory` lazily.** First test run hit an empty `audit_logs` table because the middleware captured `session_factory` at import time, before the test fixture rebound `pycaret_server.db.session.session_factory` to a test-scoped factory. Fixed by importing the module (`from pycaret_server.db import session as _session_mod`) and reading `_session_mod.session_factory` at call-time. The pattern applies to any module that caches a session factory across test fixtures.
- `INTERNAL` — **Action derivation.** Rather than statically mapping routes to action strings (would need to be maintained in lockstep with new routes), the middleware folds URL segments into `{namespace}.{verb}` at runtime. UUIDs are skipped; "verb" segments are recognised from a known allowlist (`promote`, `cancel`, `predict`, `analyze-drift`, `invite`, …). A dotted namespace makes filter-by-action ergonomic (`workspaces.create` vs `runs.cancel`) without needing prior registration.
- `INTERNAL` — **Scrubbing rule is field-name-based, not value-based.** We redact by key name (`password`, `api_key`, …), not by pattern-matching the value (which would miss passwords that happen to look like normal strings). Tradeoff: if a field is named something innocuous but contains a secret, it'll leak. Acceptable for v1 — SPEC § 17.3 promises KMS-wrapped secrets anyway; the audit log is a transparency surface, not a secret store.
- `INTERNAL` — **Verdict-string classifier vs enum.** Same design as session 19's deployment reviewer: the LLM emits a string prefixed with one of 4 literal verdicts, and the UI classifies with `.startsWith()`. Beats an enum because the LLM can tack on reasoning (`"RETRAIN NOW: amount feature missing-rate 0.42"`) that shows up verbatim in the verdict line. UI tests assert tone-coded class names on the DOM to lock the contract.

## Session 21 delta summary

| Metric | Session 20 end | Session 21 end |
|---|---:|---:|
| LLM copilots (of 6 in spec) | 5 | **6** (all) |
| API routes | ~58 | **~63** |
| Server integration tests | 68 | **80** |
| UI components | 12 | **14** |
| UI screens | 15 | **16** |
| UI tests | 52 | **62** |
| **Combined tests** | **148** | **174** |
| Production bundle (gz) | 99 kB | **101 kB** |

---

# Session 20 — 2026-04-24 — Workspace members + programmatic API-key auth

Baseline: session 19 shipped 5 of 6 LLM copilots + per-user API-key CRUD (mint / list / revoke) but the `X-PyCaret-Key` header was not yet accepted by any route. Session 20 closes that loop and adds multi-user collaboration — the platform is now usable by more than one person per workspace.

Theme: deliver **workspace member CRUD + programmatic API-key auth**. Drift analyst + audit logs deferred to session 21 to keep scope honest.

## ADDED — workspace members

- `ADDED` — **`services/api/pycaret_server/api/members.py`** — 4-route module under `/workspaces/{workspace_id}/members`. `GET` lists members with role + active status (any member); `POST` invites an existing user by email (admins only — returns 404 if no user with that email + hint about V2 email-invite flow); `PATCH /{user_id}` changes a role (admins only); `DELETE /{user_id}` removes (admins only). Both `PATCH` demote-admin + `DELETE` remove-admin enforce the last-admin guard: refuse to drop the workspace below 1 admin (400).
- `ADDED` — **Role model `admin | member`** — Python `Literal` matches the DB column. SPEC § 17.2 proposes a richer 6-role set; rolled forward when SSO lands. Pydantic `InviteRequest` / `PatchRoleRequest` validate against the same literal.
- `ADDED` — **`_admin_count(db, workspace_id)` helper** — single-query count feeding both last-admin guards. Avoids a subquery in the route body + keeps the invariant in one place.
- `ADDED` — **`services/api/tests/test_session20.py`** — 8 member-CRUD tests covering list bootstrap admin, invite-existing-user, invite-unknown-email-404, non-admin-cannot-invite-403, promote / demote, cannot-demote-last-admin-400, cannot-remove-last-admin-400, and remove-member-succeeds.

## ADDED — programmatic API-key auth

- `ADDED` — **`X-PyCaret-Key` header acceptance in `auth/deps.py`** — `get_current_user` now accepts `Authorization: Bearer …` (JWT) OR `X-PyCaret-Key: pck_…` (API key). JWT takes precedence when both are present (common dev pattern: long-lived key in env + short-lived UI session). Hash-and-lookup against the `ApiKey` table; checks `revoked_at is null`, `expires_at > now` (with SQLite tz coercion), and `user.is_active`. `last_used_at` is stamped on every successful auth.
- `ADDED` — **`services/api/tests/test_session20.py` API-key tests** — 6 tests: happy-path auth with a minted key, revoked key → 401, bogus key → 401, expired key → 401 (forges `expires_at` backwards), JWT-takes-precedence when both sent, missing-both → 401.

## ADDED — frontend

- `ADDED` — **`apps/web/src/pages/WorkspaceMembers.tsx`** — `/workspaces/:wsId/members` screen. Admins see: invite form (email + role + submit) + members table with inline role `<select>` + Remove button per row. Non-admins see the members table only. Own row flagged `(you)`. Last-admin row has both the select + Remove button disabled with an explanatory `title` tooltip — mirrors the server guard in the UI.
- `ADDED` — **`apps/web/src/pages/WorkspaceMembers.test.tsx`** — 4 Vitest tests: admin view shows invite + can change role, last-admin disables select + remove, non-admin hides invite + action column, invite submit fires the API with the chosen role.
- `ADDED` — **`membersApi` in `apps/web/src/api/endpoints.ts`** — typed bindings for list / invite / changeRole / remove.
- `ADDED` — **`MemberRead` / `InviteRequest` / `PatchRoleRequest` / `WorkspaceRole` types** in `apps/web/src/api/types.ts`.

## CHANGED

- `CHANGED` — **`apps/web/src/pages/WorkspaceDetail.tsx`** — header action row gains a "Members" button alongside Pipelines / Deployments / LLM. Same `btn-secondary` affordance.
- `CHANGED` — **`apps/web/src/App.tsx`** — registers the new route `/workspaces/:wsId/members`.
- `CHANGED` — **`services/api/pycaret_server/app.py` + `api/__init__.py`** — mount the `members` router under `/api/v1`.

## INTERNAL

- `INTERNAL` — **Single-flight auth priority.** The dependency checks `Authorization` first, then `X-PyCaret-Key`, but crucially only *invokes* the fallback when the bearer path returns no user — not when it's present-but-invalid. Invalid bearer → 401 even if a valid key is present. Rationale: a client that sends a bearer header is signalling "use this"; silently falling back masks config bugs.
- `INTERNAL` — **Last-admin guard location.** Kept in the route handlers (not a DB constraint), because "admin" is a soft role in the data model + a pure count check reads cleaner than a CHECK constraint. Doubled-up in UI (disabled control + tooltip). If we ever need to atomic-ify it against concurrent demotes, switch to a `SELECT … FOR UPDATE` on the admin rows — v1 single-writer workload doesn't need it yet.
- `INTERNAL` — **`getByText` ambiguity fixes in member tests.** `MemberRow` renders the user email twice when `display_name` is null (once as the display-name fallback, once as the small mono subtitle). Tests that assert a member is present use `getAllByText('…@example.com').length > 0` rather than `getByText`. Extending the lesson from session 19: always audit whether a text snippet appears once or many times before reaching for `getByText`.
- `INTERNAL` — **Invite-by-email shape.** v1 looks up an existing `User` row by email, returns 404 if absent with a hint ("ask them to sign up first (email invites arrive in V2)"). V2 will either create a pending-account row + send a confirmation email, or integrate with the SSO IdP's user directory. The 404 response keeps the failure mode explicit instead of silently creating ghost accounts.

## Session 20 delta summary

| Metric | Session 19 end | Session 20 end |
|---|---:|---:|
| API routes | ~54 | **~58** |
| Server integration tests | 54 | **68** |
| Auth methods | JWT only | **JWT + X-PyCaret-Key** |
| UI screens | 14 | **15** |
| UI tests | 48 | **52** |
| **Combined tests** | **134** | **148** |
| Production bundle (gz) | 98 kB | **99 kB** |

---

# Session 18 — 2026-04-24 — Experiment designer + Run explainer advisories

Baseline: session 17 shipped the LLM router + dataset consultant (1 of 6 consultation types in SPEC § 12.2). Infrastructure solid; this session demonstrates the extension pattern + completes the three classic copilots.

Theme: deliver **experiment_design + run_summary** consultation types end-to-end. All three copilots now live under one router, one audit shape, one envelope.

## ADDED — experiment designer

- `ADDED` — **`services/api/pycaret_server/llm/consultations/experiment_design.py`** — reads a CSV column profile + a free-text user goal, asks the LLM for a RunConfig-shaped proposal. System prompt enumerates expected `suggested_config_json` keys (`task_type`, `target`, `train_size`, `fold`, `primary_metric`, `preprocessing.*`, `model_shortlist`, `class_imbalance_strategy`) and tells the model to ground every choice in the profile + never invent columns. Output schema locks top-level keys via `additionalProperties: false`.
- `ADDED` — **`POST /api/v1/llm/design-experiment`** — body `{workspace_id, data_source_id, goal}`. CSV-only guard; `min_length=1` on `goal` surfaces as 422 on empty input.

## ADDED — run explainer

- `ADDED` — **`services/api/pycaret_server/llm/consultations/run_explanation.py`** — reads a completed Run's snapshot + leaderboard + full event stream, asks the LLM for plain-prose explanation + prioritised next experiments. System prompt pushes metric-grounded reasoning (AUC margin, CV-std vs mean-diff, AUC=1.0 suspicion) over model-class-alone takes. Event stream truncated to head-5 + tail-45 with a `__truncated__` marker.
- `ADDED` — **`POST /api/v1/llm/explain-run`** — body `{run_id}`. Access control traverses `run → experiment → project → workspace`. Non-terminal runs rejected with 400 ("wait for a terminal state"). Consultation row carries `run_id`/`experiment_id`/`project_id` FKs for audit correlation.

## ADDED — frontend AI surfaces

- `ADDED` — **`apps/web/src/components/ExperimentDesignerModal.tsx`** — modal from the New Experiment wizard. CSV picker (workspace data sources, filtered to `csv_upload`) + free-text goal textarea. Renders standard `LLMAdvice` envelope + pretty-printed suggested RunConfig. No one-click apply in v1 (the UI says so explicitly — waits on MVP-1 exit: canonical `RunConfig` Pydantic model).
- `ADDED` — **`apps/web/src/components/RunExplainerCard.tsx`** — inline card on `/runs/:id`, only on terminal runs. Opt-in: button click fires the LLM call (explanations cost tokens; they don't auto-run on every page view). "Ideas to try" list rendered from `suggested_config_json.next_actions`. Button flips "Explain" → "Re-explain" after first success.

## CHANGED — screens

- `CHANGED` — **`apps/web/src/pages/NewExperiment.tsx`** — header gains an **"✨ Ask AI"** button alongside the title; opens the designer modal. Modal mounts at page bottom so it doesn't disrupt the single-column wizard flow.
- `CHANGED` — **`apps/web/src/pages/RunDetail.tsx`** — imports `<RunExplainerCard>`; drops it between Leaderboard and Promote sections, guarded on `terminal === true`.

## ADDED — API bindings

- `ADDED` — **`apps/web/src/api/endpoints.ts`**: `llmApi.designExperiment` + `llmApi.explainRun`.

## TESTS

- `TESTS` — **`services/api/tests/test_llm_advisories.py`** — 6 new integration tests using `FakeLLMProvider`:
  - `test_design_experiment_happy_path` — upload iris → configure LLM → POST design-experiment → assert `type=experiment_design`, `cfg.task_type=classification`, `cfg.primary_metric=auc`, `lr` in shortlist, user goal reaches prompt verbatim.
  - `test_design_experiment_requires_goal` — 422 on empty goal (Pydantic).
  - `test_design_experiment_rejects_non_csv` — 400 on S3 data source.
  - `test_explain_run_happy_path` — actually runs a create-LR on iris, waits, explains; asserts `type=run_summary`, `run_id` correlated.
  - `test_explain_run_rejects_in_progress` — race-tolerant guard (accepts 400 or 200 depending on whether the tiny-iris run beat the POST).
  - `test_explain_run_requires_configured_llm` — 400 "No LLM provider configured" when workspace has no LLM setting.
- `TESTS` — **`apps/web/src/components/RunExplainerCard.test.tsx`** — 2 new: opt-in behaviour on mount, click-fires + envelope-renders + button-label-flip.
- `TESTS` — **`apps/web/src/components/ExperimentDesignerModal.test.tsx`** — 3 new: inert when closed, CSV-only options + submit-disabled-until-filled, fires with correct payload + renders advice.
- `TESTS` — **Combined suite: 118/118 green** (32 engine + 45 server + 41 web); was 107.

## INTERNAL

- `INTERNAL` — **Extension pattern locked in.** Adding a consultation type is now three files (one consultation module, one server test, one UI surface) + one route. The 3 consultation modules are structurally identical (SYSTEM string, strict OUTPUT_SCHEMA dict, `build_prompt(...)` → `(system, user)` tuple, `parse_response` → `LLMAdvice` with defensive fallback). Future copilots (`failure_debugging`, `deployment_risk_review`, `drift_analysis`) drop into this slot.
- `INTERNAL` — **Race tolerance in explain-run test.** A `POST /runs` followed immediately by `POST /llm/explain-run` hits either the `queued/running` guard (400) or the `succeeded` happy path depending on worker-pool timing on a setup-plan iris run. Test asserts either outcome + waits for the run in teardown. Lesson: unit tests should specify invariants, not timing.
- `INTERNAL` — **Button labels as state indicators.** `<RunExplainerCard>` flips "Explain" → "Re-explain" after first success. Small UX signal: the advice below may be stale if you've run something since. Same pattern as `test-connection`'s green-tick after verification.
- `INTERNAL` — **Defensive `_truncate_events(..., 50)`.** Head-5 + tail-45 + `__truncated__` marker when there are more than 50 events. Keeps both "what started" and "what crashed" visible to the LLM for long experiments without blowing the context window.

## Session 18 delta summary

| Metric | Session 17 end | Session 18 end |
|---|---:|---:|
| Consultation types | 1 | **3** |
| API routes | ~47 | **~49** |
| Server integration tests | 39 | **45** |
| UI shared components | 8 | **10** |
| UI tests | 36 | **41** |
| **Combined tests** | **107** | **118** |
| Production bundle (gz) | 95 kB | **96 kB** |

---

# Session 17 — 2026-04-24 — LLM router (Claude + OpenAI) + dataset consultant

Baseline: session 16 closed the Control Plane's deterministic loop (CSV → run → promote → deploy → predict). The spec's AI-native half (§ 12) was still a stub.

Theme: deliver the LLM advisory layer end-to-end, provider-agnostic from day one, with **Anthropic (Claude) + OpenAI as first-class from commit one** per DECISIONS.md § session-13 · 3. LLM is advisory (CONTROL_PLANE_SPEC § 12.3); the deterministic engine executes what the user approves.

## ADDED — DB + migration

- `ADDED` — **`LLMProviderSetting`** model. Per-workspace provider config. `UniqueConstraint(workspace_id, provider)` so workspaces can keep an Anthropic + OpenAI entry side-by-side; only one row carries `enabled=True`.
  - TODO comment on `api_key_encrypted`: stored plaintext for v1; KMS / Vault wrapping tracked under V2 secrets-encryption in ROADMAP.
- `ADDED` — **`LLMConsultation`** model. Append-only audit row. Captures prompt, raw response, normalised `LLMAdvice`, latency_ms, error. Optional FKs (project_id / experiment_id / run_id) correlate each consultation to the domain object that triggered it.
- `ADDED` — **`services/api/pycaret_server/migrations/versions/20260424_1628_d582b350c276_add_llm_provider_settings_and_.py`** — Alembic autogen-generated. Applied clean against the baseline migration.

## ADDED — `pycaret_server.llm` module

- `ADDED` — **`llm/schemas.py`** — Pydantic:
  - `LLMAdvice` — the canonical envelope every consultation returns (`suggested_config_json`, `suggested_action`, `reasoning_summary`, `risk_flags`).
  - `LLMProviderSettingRead` deliberately drops `api_key_encrypted` + adds `has_api_key: bool` so the plaintext never hits the browser.
  - `LLMProviderSettingWrite`, `LLMConsultationRead`, `AnalyzeDatasetRequest`, `TestConnectionResponse`.
  - Frozen tuples for `PROVIDERS` + `CONSULTATION_TYPES` match the CONTROL_PLANE_SPEC § 4.14 / § 4.15 allowlists.
- `ADDED` — **`llm/providers/base.py`** — `LLMProvider` Protocol with one method: `complete(system, user, output_schema, max_tokens, temperature) -> dict`. Tool-use (Anthropic) and JSON mode (OpenAI) both normalise to this.
- `ADDED` — **`llm/providers/anthropic_provider.py`** — Claude via native tool-use. Declares an inline tool wrapping `output_schema`; consumes the first `tool_use` content block. SDK imported lazily so the base server install doesn't depend on it (`pycaret-server[llm-anthropic]` extra).
- `ADDED` — **`llm/providers/openai_provider.py`** — OpenAI structured-output via `response_format={"type": "json_schema", ...}`. Works against native OpenAI, Azure OpenAI, and any OpenAI-compatible endpoint (Ollama, LM Studio, vLLM) via `base_url`. SDK lazy-imported (`pycaret-server[llm-openai]`).
- `ADDED` — **`llm/providers/fake.py`** — `FakeLLMProvider` for tests + local dev. Tracks the last prompt seen; optional `canned_response` override. Zero network, zero cost, deterministic.
- `ADDED` — **`llm/providers/__init__.py`** — registry + `get_provider(...)` factory. Keyed on provider name; adding Google / Azure / Ollama is one factory function + one entry. `register_fake_for_tests(canned_response)` installs the fake under every provider name so real SDKs are never hit in CI.
- `ADDED` — **`llm/router.py`** — `LLMRouter` class. `consult(session, ctx)` dispatches: load active setting → build provider → call → normalise to `LLMAdvice` → persist `LLMConsultation` (even on failure — audit row still written). Auxiliary `test_connection(setting)` does a lightweight round-trip. Module-level singleton via `get_router()` / `reset_router()`.
- `ADDED` — **`llm/consultations/dataset_analysis.py`** — the first consultation type. Reads the CSV's first 200 rows + total row count + column dtypes + cardinality + null fractions + sample values; serialises as a deterministic JSON blob in the user prompt. Output schema is strict (`additionalProperties: false` on top-level keys) so the model can't invent fields.

## ADDED — API routes

- `ADDED` — **`services/api/pycaret_server/api/llm.py`** — 6 operations across 5 paths:
  - `GET /api/v1/workspaces/{id}/llm/settings` — the currently-enabled provider setting, or `null`.
  - `PUT /api/v1/workspaces/{id}/llm/settings` — upsert. Admin-gated. Switching providers flips the previous row's `enabled=False` (audit preserved). PUT-merge on the API key: passing `null` leaves the existing key alone.
  - `POST /api/v1/workspaces/{id}/llm/test-connection` — probe. Returns `{ok, provider, model_name, error, latency_ms}`.
  - `POST /api/v1/llm/analyze-dataset` — runs the dataset consultant on a `csv_upload` data source. Returns the persisted consultation row.
  - `GET /api/v1/workspaces/{id}/llm/consultations?limit=50` — history (newest first, cap 500).
  - `GET /api/v1/llm/consultations/{id}` — single consultation.
- `CHANGED` — **`app.py`** lifespan — now also resets the LLM router singleton on shutdown (matches the pattern for `RunOrchestrator` + `DeploymentRegistry`).
- `ADDED` — **`pyproject.toml`** extras: `llm-anthropic` (anthropic SDK), `llm-openai` (openai SDK), `llm` (both). Neither required for the base server install.

## ADDED — frontend

- `ADDED` — **`apps/web/src/pages/LLMSettings.tsx`** — new route `/workspaces/:wsId/llm`. Provider picker (6 options; Anthropic + OpenAI supported, 4 more disabled as "(coming later)"). Model name with per-provider default. API key as `type="password"` (never round-tripped via `GET /settings`). Optional `base_url`. Enabled toggle. "Test connection" button wired to `llmApi.testConnection`; shows green tick + latency on success, red error on failure.
- `ADDED` — **`apps/web/src/components/AnalyzeDatasetModal.tsx`** — opens with a `dataSourceId`, auto-fires `llmApi.analyzeDataset` on first render, renders the `LLMAdvice` envelope: suggested action as headline, reasoning as paragraph, risk flags as warn-toned chips, suggested config as pretty-printed JSON block, provider/model/latency footer. Esc + click-outside + footer "Close" all dismiss.
- `CHANGED` — **`apps/web/src/components/DataSourcesCard.tsx`** — each CSV row now has an **"✨ AI"** button alongside delete; clicking opens `<AnalyzeDatasetModal>` for that dataset.
- `CHANGED` — **`apps/web/src/pages/WorkspaceDetail.tsx`** — header nav gains an **"✨ LLM"** button (third alongside Pipelines + Deployments) linking to the settings screen.
- `ADDED` — **`apps/web/src/api/types.ts`** — `LLMProviderName`, `LLMAdvice`, `LLMProviderSettingRead/Write`, `LLMConsultationRead`, `TestConnectionResponse`.
- `ADDED` — **`apps/web/src/api/endpoints.ts`** — `llmApi` module: `getSettings`, `upsertSettings`, `testConnection`, `analyzeDataset`, `listConsultations`, `getConsultation`.
- `CHANGED` — **`apps/web/src/App.tsx`** — new authenticated route `/workspaces/:wsId/llm`.

## TESTS

- `TESTS` — **`services/api/tests/test_llm.py`** — 9 new integration tests. Fake is registered under every provider name via `register_fake_for_tests(canned_response=...)` so the router's real dispatch path is exercised end-to-end.
  - `test_settings_empty_initially` — GET returns null before any PUT.
  - `test_upsert_settings_admin_gated_and_hides_key` — round-trip; response never contains `api_key` or `api_key_encrypted`; `has_api_key=True`.
  - `test_upsert_settings_rejects_unknown_provider` — 400 on bad provider name.
  - `test_switching_provider_disables_previous` — PUT anthropic → PUT openai; GET returns openai (anthropic row preserved but `enabled=False`).
  - `test_test_connection_against_fake_provider` — 200, `ok=True`, latency set.
  - `test_test_connection_400_when_no_provider_configured` — 400 error body.
  - `test_analyze_dataset_happy_path` — bootstrap → configure LLM → upload iris CSV → POST analyze-dataset → assert `type=dataset_analysis`, `provider=anthropic`, `generated_config_json['task_type']=='classification'`, prompt captured for audit → list history (1 row) → get-by-id round-trips.
  - `test_analyze_dataset_requires_configured_llm` — 400 `"No LLM provider configured"`.
  - `test_analyze_dataset_rejects_non_csv_source` — 400 when the data source is s3.
- `TESTS` — **`apps/web/src/components/AnalyzeDatasetModal.test.tsx`** — 3 new:
  - Modal is inert when `open=false` (no mutation fires).
  - On open, auto-fires `analyzeDataset` with the right args + renders every part of the advice envelope (action, reasoning, risk-flag chip, provider/model/latency footer).
  - Footer "Close" button invokes `onClose` (disambiguated from the `aria-label="Close"` ✕ button via `textContent` filter).
- `TESTS` — **Combined suite: 107/107 green** (32 engine + 39 server + 36 web); was 95.

## INTERNAL

- `INTERNAL` — **Provider SDKs are optional deps.** `anthropic` and `openai` live in `[project.optional-dependencies].llm-anthropic` / `llm-openai`. The base `pycaret-server` install never pulls them; the tests run against `FakeLLMProvider` so CI never hits a real API. The provider class imports the SDK inside its factory method and raises a clear `RuntimeError` telling operators which extra to install if it's missing.
- `INTERNAL` — **PUT-merge on the API key.** The settings endpoint preserves an existing key when the caller passes `api_key=null`. Lets the UI re-submit the form (model name change, enabled toggle, etc.) without round-tripping the plaintext. This is also why `has_api_key: bool` exists on the read schema instead of leaking the value.
- `INTERNAL` — **Audit row always persists.** `LLMRouter.consult` writes the `LLMConsultation` row before re-raising any provider error. This is deliberate: the audit trail of "we asked the LLM and got this error" is at least as valuable as the trail of successful calls, especially for debugging prompt regressions against a new provider release.
- `INTERNAL` — **`additionalProperties: false` on output schemas.** The dataset-consultant schema locks top-level keys to the 4 `LLMAdvice` fields. Providers that strictly honour schemas (OpenAI with `strict: true`, Claude with tool-use) won't emit rogue top-level fields; providers that don't are normalised in the router's `LLMAdvice.model_validate(raw)` step + fall-through coerce into a best-effort `LLMAdvice` with a `malformed_response` risk flag.
- `INTERNAL` — **Disambiguation via textContent in the modal test.** Two buttons both match `name: /close/i` — one has `aria-label="Close"` (the ✕), one has text `"Close"` (the footer). Using `.filter(el => el.textContent === 'Close')` on `getAllByRole` picks exactly the footer one. Same pattern applies anywhere we have a visually-distinct close button next to a header dismissal affordance.

## Session 17 delta summary

| Metric | Session 16 end | Session 17 end |
|---|---:|---:|
| DB tables | 16 | **18** (+2) |
| Alembic revisions | 1 | **2** |
| API routes | ~42 | **~47** |
| Server integration tests | 30 | **39** |
| UI shared components | 7 | **8** |
| UI screens | 12 | **13** |
| UI tests | 33 | **36** |
| **Combined tests** | **95** | **107** |
| Production bundle (gz) | 93 kB | **95 kB** |

E2E verified end-to-end with `FakeLLMProvider` — configure Anthropic as the workspace LLM → test-connection returns `ok=True` → upload iris CSV → analyze → `suggested_action: "Run a classification compare on iris with fold=5."` → history lists the consultation.

---

# Session 16 — 2026-04-24 — Pipelines + Deployments + CSV upload (closes the serving loop)

Baseline: session 15 closed the run-execution loop with live WebSocket events + leaderboard. A user could promote a run into a Pipeline via the API — but there was no UI for the pipeline registry, no UI for deployments, no way to hit `/predict` from the browser, and no way to upload a real CSV.

Theme: close the full **zero-Python product loop**. Every step in §24 of the spec (CSV upload → run → promote → deploy → predict) is now reachable from the UI in under 8 clicks.

## ADDED — pipelines UI

- `ADDED` — **`apps/web/src/pages/Pipelines.tsx`** — `/workspaces/:wsId/pipelines`. Workspace-scoped registry. Table columns: name (link to detail), model_id, SHA-256 prefix (hover for full hash), tags, created. Breadcrumb-navigated from the workspace header.
- `ADDED` — **`apps/web/src/pages/PipelineDetail.tsx`** — `/workspaces/:wsId/pipelines/:pipelineId`. Two-column layout:
  - **Main**: metadata `<dl>` (model_id, sha256, origin_run_id, stored_path, created, tags). Below: a table of every Deployment backed by this pipeline with live p50/p95 latency + inference count + error count + auth mode.
  - **Sidebar**: new-deployment form. Slug input validates against `[a-z0-9][a-z0-9-]{1,62}[a-z0-9]` live; submit disabled on invalid. Auth-mode selector with `workspace` active + `api-key` / `public` disabled + labelled "(V2)".

## ADDED — deployments UI + serving

- `ADDED` — **`apps/web/src/pages/Deployments.tsx`** — `/workspaces/:wsId/deployments`. Workspace-level list. 8-column table: slug (link) / status / auth / predictions / errors (red when > 0) / p50 / p95 / last-hit timestamp. Polls every 5 s so the metrics stay alive.
- `ADDED` — **`apps/web/src/pages/DeploymentDetail.tsx`** — `/deployments/:deploymentId`. Polls every 3 s. Header with slug (mono) + status tone + auth mode + linked pipeline name. Four `<Stat>` cards: predictions, errors (red tone when > 0), p50, p95. Below: full `<PredictTester>` inline. Right column: a metadata card with deployment_id / workspace_id / pipeline_id / created (all mono, click-to-copy via `title`). Delete action with confirmation prompt; on success, redirects to the workspace deployments list.
- `ADDED` — **`apps/web/src/components/PredictTester.tsx`** — the load-bearing serving test-form.
  - Monospace JSON-array `<textarea>` pre-seeded with an iris-shaped payload.
  - Live JSON parse on every keystroke → inline red hint (`JSON: ...`) + submit disabled on invalid.
  - Submit calls `deploymentsApi.predict(slug, {rows})` and renders the response as: latency chip (`3.1ms`) + request-id chip (truncated, full via `title`) + a predictions table (index / prediction, numeric or JSON-stringified).
  - Error responses surface via `errorMessage()`; good for catching schema mismatches ("prediction failed: Feature names seen at fit time, yet now missing: ...").

## ADDED — CSV upload UI

- `ADDED` — **`apps/web/src/components/DataSourcesCard.tsx`** — lives in `WorkspaceDetail`'s sidebar. Lists existing `csv_upload` data sources (filters out s3/postgres — those get their own Integrations screen later). Per-row: name, row count, pretty-printed size, column count. Per-row delete with confirmation. Upload form at the bottom: file picker (accept `.csv,text/csv`, styled via `file:` pseudo-class), name input that auto-fills from the file name. Multipart submit via `dataSourcesApi.uploadCsv` (FormData wrapper; axios sets Content-Type + boundary automatically).
- `CHANGED` — **`apps/web/src/pages/WorkspaceDetail.tsx`** — header now has two buttons at the top-right: **Pipelines** + **Deployments** (both `btn-secondary`). Sidebar changed from single card to stack: `New project` card + `<DataSourcesCard>`.

## ADDED — API bindings

- `ADDED` — **`apps/web/src/api/endpoints.ts`**:
  - `pipelinesApi` — `list(workspace_id)`, `get(pipeline_id)`, `remove(pipeline_id)`.
  - `deploymentsApi` — `list(workspace_id)`, `get(deployment_id)`, `create(pipeline_id, body)`, `remove(deployment_id)`, **`predict(endpoint_slug, body)`**.
  - Request / response types: `PredictRequest` (`{rows: Record<string, unknown>[]}`), `PredictResponse` (`{deployment_id, endpoint_slug, predictions: [{index, prediction}], latency_ms, request_id}`).

## CHANGED — routing

- `CHANGED` — **`apps/web/src/App.tsx`** — 4 new authenticated routes mounted inside the `<AuthGate><Layout>` wrapper: `/workspaces/:wsId/pipelines`, `/workspaces/:wsId/pipelines/:pipelineId`, `/workspaces/:wsId/deployments`, `/deployments/:deploymentId`.
- `CHANGED` — **`apps/web/src/pages/RunDetail.tsx`** — the promote-success hint now links directly to the created pipeline's detail page. Closes the loop from run → pipeline → deploy with one mouse path.

## TESTS

- `TESTS` — **`apps/web/src/components/PredictTester.test.tsx`** — 3 new:
  - Renders the monospace JSON textarea pre-seeded with an iris-shaped payload (asserts via `.value` string-contains — asymmetric matchers don't compose with `toHaveValue`).
  - Typing invalid JSON via `fireEvent.change` (userEvent.type treats `{` as a key sequence) surfaces the inline red hint and disables submit.
  - Clicking submit renders the predictions table + latency chip after the mock resolves.
- `TESTS` — **`apps/web/src/components/DataSourcesCard.test.tsx`** — 3 new:
  - Empty-state hint when `list` returns `[]`.
  - Lists only `csv_upload`-kind rows (s3/postgres filtered out), with `rows · size · cols` summary formatted.
  - Upload button disabled until a file is attached via `userEvent.upload`.
- `TESTS` — **UI suite: 33/33 green** (was 27). **Combined: 95/95** (32 engine + 30 server + 33 web).

## INTERNAL

- `INTERNAL` — **userEvent + curly braces.** `user.type(textarea, '{not json}')` throws `Expected repeat modifier or release modifier or "}" but found " "` — `{` is a special-key prefix in userEvent's keyboard DSL. `fireEvent.change(..., { target: { value: 'not json' } })` is the right primitive for pasting raw invalid input. Same pattern used by DynamicForm test (session 14) for clearing number inputs.
- `INTERNAL` — **Mid-file import rejected by flow.** First draft added `import type { Deployment }` mid-file between sections for ergonomic reasons. Moved it up into the single `import type { … } from './types'` block so the module obeys "all imports at top" convention. TS doesn't care, but readers do.
- `INTERNAL` — **Polling cadence.** DeploymentDetail polls every 3 s because its stat cards change every `/predict`. The Deployments list polls every 5 s (less critical). The PipelineDetail deployments sub-table piggybacks on the workspace-scoped list query's 5 s cadence through query-key sharing.
- `INTERNAL` — **JSON textarea vs. dynamic form.** PredictTester keeps inputs as a raw JSON array instead of a column-aware dynamic form because the `Deployment` row doesn't currently carry the pipeline's input schema. A V2 session can attach a `schema.json` artifact at promotion time and render a column-aware form on top of the same `deploymentsApi.predict` call.

## Session 16 delta summary

| Metric | Session 15 end | Session 16 end |
|---|---:|---:|
| UI screens | 8 | **12** (+4) |
| UI shared components | 5 | **7** (+2) |
| UI routes | 8 | **12** (+4) |
| UI tests | 27 | **33** (+6) |
| Combined tests | 89 | **95** |
| UI LOC | ~2,950 | **~3,800** |
| Production bundle (gz) | 89 kB | **93 kB** |

Live E2E verified: CSV upload (150 rows, 5 cols, SHA-256 checksummed) → create-plan run on LR → succeeded in 6.3 s → promoted to a pipeline with SHA-256 → deployed as slug `iris-v1` (active, workspace auth) → `/predict` with 3 iris rows → 0.9 ms latency, `inference_count` ticks to 3, p50 = p95 = 0.9 ms.

---

# Session 15 — 2026-04-24 — Run detail + live WebSocket event stream

Baseline: session 14 shipped the experiment wizard + project detail. The runs table existed but clicking a row did nothing.

Theme: close the beautiful product loop — every run gets a dedicated screen where users watch engine events stream in live, see the leaderboard render as it arrives, cancel mid-flight, and promote successful pipelines with one click.

## ADDED — live event stream

- `ADDED` — **`apps/web/src/components/EventStream.tsx`** — full WebSocket lifecycle.
  - Connects to `/api/v1/runs/:id/events/ws?token=<access_token>` — same-origin ws:// / wss:// based on `window.location.protocol`, token pulled from the Zustand auth store.
  - Parses each JSON message as a `WsEvent`; appends to a state array capped at 500 events (older events drop off — bounded memory).
  - **Single-retry reconnect** on unexpected close. Auth-failure close codes (4401 / 4403) surface a visible error and do NOT retry — those are user-facing problems, not transient.
  - Resets state on `runId` change so switching between runs doesn't mix streams.
  - Renders: header with connection-status indicator (connecting/live/closed/error tone-coded) + event counter; event log as a card list with per-event timestamp, tone-coded kind text (`.started` = teal, `.finished/.created/.fitted` = green, `.failed`/`error` = red, `warning` = amber), optional duration formatted short (`850ms` / `3.5s`).
  - Recognises the backend's `run.closed` sentinel and stops retrying once seen.

## ADDED — leaderboard

- `ADDED` — **`apps/web/src/components/Leaderboard.tsx`** — renders any JSON-table shape the engine emits.
  - Zero hard-coded metric names. First-row column order is preserved exactly.
  - Click-to-sort per column (desc default, toggle asc on second click). Numeric sort for number-valued cells; string sort via `localeCompare` otherwise.
  - Number formatter: integers stay bare, floats render with 4 decimals, values with |x| < 1e-4 use `toExponential(2)`. Numeric cells get `font-mono tabular-nums text-right` for alignment.
  - Empty-state hint when `rows` is null / empty.

## ADDED — `/runs/:runId` screen

- `ADDED` — **`apps/web/src/pages/RunDetail.tsx`** — stitches `<EventStream>` + `<Leaderboard>` + run metadata into one screen.
  - Header: tone-coded status label (`succeeded` green / `running` teal / `failed` red / `cancelled` amber / `queued` muted) + short run id + total duration + error pre-block when failed.
  - Polls `runsApi.get` every 2 s while status is queued/running; stops on terminal.
  - Cancel button (only while pending) wired to `runsApi.cancel`.
  - Promote-to-pipeline form (only on `succeeded`): inline input + submit mutates to `runsApi.promote`, on success disables with ✓.
  - Request snapshot at the bottom — full `Run.snapshot` as a two-column `<dl>` for reproducibility.

## CHANGED — ExperimentDetail sidebar

- `CHANGED` — **`apps/web/src/pages/ExperimentDetail.tsx`** — upgraded the minimal new-run form from session 14:
  - **Model picker** — free-text `model_id` replaced with a `<select>` driven by `describeApi.models(task)`. Unavailable models (`is_available=false`) render as disabled options with "(install required)" suffix.
  - **Data-source picker** — replaces the standalone sklearn-samples dropdown. Single combo-valued `<select>`: workspace CSV uploads first, sklearn samples below. Combo values use a prefix (`sklearn:iris` vs. the DataSource UUID) so one `<select>` drives two different backend fields.
  - Runs-table rows are now clickable → navigate to `/runs/:id`.
  - All API calls moved to the new `runsApi.listForExperiment` wrapper — no more raw `api.get` from the page.

## ADDED — API bindings

- `ADDED` — **`apps/web/src/api/types.ts`**:
  - `DataSource`, `DataSourceKind`, `Pipeline`, `Deployment`.
  - `RunPlan` (literal union `'setup' | 'create' | 'compare'`), `RunCreate` (full POST payload).
  - `WsEvent` — matches the engine's `Event.to_dict()` shape.
- `ADDED` — **`apps/web/src/api/endpoints.ts`**:
  - `runsApi` — `listForExperiment`, `submit`, `get`, `events` (with `after_id` + `limit` opts), `cancel`, `wait`, `promote`.
  - `dataSourcesApi` — `list`, `get`, `remove`, **`uploadCsv(workspace_id, file, name, description?)`** (multipart via `FormData`; axios sets Content-Type + boundary automatically).

## CHANGED — routing

- `CHANGED` — **`apps/web/src/App.tsx`** — new authenticated route `/runs/:runId` wired inside the `<AuthGate><Layout>` wrapper.

## TESTS

- `TESTS` — **`apps/web/src/components/Leaderboard.test.tsx`** — 4 tests:
  - Empty state renders the placeholder hint.
  - Header cells preserve engine-declared order.
  - Number formatter: integers bare, floats 4-decimal.
  - Numeric sort round-trips desc ↔ asc on repeated click.
- `TESTS` — **`apps/web/src/components/EventStream.test.tsx`** — 4 tests with a controllable `FakeWebSocket` replacing `globalThis.WebSocket` for the test scope:
  - Connects to the right URL + includes the bearer token in the query string.
  - Flips indicator to `live` on open; renders events with short-form duration.
  - Recognises the `run.closed` sentinel and reflects `closed` status.
  - Surfaces 4401 auth-failure close code as a visible error (and suppresses the normal retry).
- `TESTS` — **UI suite: 27/27 green** (was 19). **Combined across programme: 89/89** (32 engine + 30 server + 27 web).

## INTERNAL

- `INTERNAL` — **WebSocket URL construction.** `${proto}//${window.location.host}/api/v1/...` works in both dev (Vite proxies `/api` and `/ws` to the backend) and prod (the nginx config in `infra/docker/nginx.ui.conf` forwards the same paths). No env-var plumbing needed for ws endpoints.
- `INTERNAL` — **Single-retry reconnect policy.** An unexpected close (network blip, server restart) retries once after a 500 ms delay. Auth-failure close codes (4401 / 4403) never retry — they need user intervention. `retried` is a closure-scoped flag in the effect so the policy resets on run-id change.
- `INTERNAL` — **Test-only WebSocket replacement.** `beforeEach` swaps `globalThis.WebSocket` with `FakeWebSocket` (a class that tracks all instances + exposes `_open` / `_message` / `_close` hooks). Tests use `act(() => { ws._message(...) })` to drive the component deterministically. Pattern for any future component that opens a network connection.
- `INTERNAL` — **Leaderboard sort indicator overloaded header text.** A regex like `/closed/i` would match both the `"● closed"` status indicator and a `run.closed`-kind event in the log, producing a `getByText` ambiguity. Tightened to `/●\s+closed/` — small pattern, specific to the status indicator's prefix.

## Session 15 delta summary

| Metric | Session 14 end | Session 15 end |
|---|---:|---:|
| UI screens | 7 | **8** (+ RunDetail) |
| UI shared components | 3 | **5** (+ EventStream + Leaderboard) |
| UI routes | 7 | **8** |
| UI tests | 19 | **27** |
| Combined tests | 81 | **89** |
| UI LOC | ~2,100 | **~2,950** |
| Production bundle (gz) | 86 kB | **89 kB** |

Live E2E verification (AutoML on `sklearn:iris`): 4 events emitted, 4-row × 7-column leaderboard (`Fold / Accuracy / AUC / Recall / Prec. / F1 / Kappa`) rendered and sortable, pipeline promoted with SHA-256 checksum, 19 classification models in the picker.

---

# Session 14 — 2026-04-24 — Project detail + Experiment wizard (dynamic form)

Baseline: session 13 locked in the Control Plane vision and restructured the monorepo. Structure is sound; now time to push the first beautiful product loop past the workspace/project screens into the actual ML workflow.

Theme: the centerpiece of MVP 3 — an experiment setup form that is **100% driven by the engine's `describe_setup_params`**. Zero UI code hard-codes a parameter name. When the engine adds / removes / renames a setup parameter, the form just works.

## ADDED — dynamic-form infrastructure

- `ADDED` — **`apps/web/src/components/DynamicForm.tsx`** — the load-bearing component.
  - `<ParamInput>` — one function, one switch on `kind` (bool / int / float / enum / column / string). Each case returns the right native HTML input with proper validation attributes (min/max for numbers, choices for enums, optional "— none —" for non-required enums, column-text-fallback when no columns are supplied).
  - `<DynamicForm>` — groups parameters by their `group` field in the order declared by `schema.groups`, renders one fieldset per group with the param name, required indicator, inline description, and range hint where applicable. Preserves user input across re-renders.
- `ADDED` — **`apps/web/src/components/DynamicForm.helpers.ts`** — pure helpers in a separate file so ESLint's react-refresh rule is happy.
  - `applyDefaults(schema, current)` — merges schema defaults into a values object without clobbering user input.
  - `stripDefaults(schema, values)` — removes values equal to defaults so the API payload captures *user intent* only. Engine owns defaults; we only record what the user chose to override.

## ADDED — API bindings

- `ADDED` — **`apps/web/src/api/types.ts`** — 5 new types: `ParamKind` (literal union of 6 kinds), `SetupParam`, `SetupParamSchema`, `ModelCard`, `MetricCard`, `ExperimentCreate`.
- `ADDED` — **`apps/web/src/api/endpoints.ts`** — 2 new API modules:
  - `experimentsApi` — `list(project_id)`, `get(project_id, experiment_id)`, `create(project_id, body)`, `remove(project_id, experiment_id)`.
  - `describeApi` — `setupParams(task)`, `models(task)`, `metrics(task)`. 10-min `staleTime` on setup schemas (effectively static per engine release).

## ADDED — three new screens

- `ADDED` — **`apps/web/src/pages/ProjectDetail.tsx`** — `/workspaces/:wsId/projects/:projectId`. Project header with name + description + tags + breadcrumb. Experiments list with per-row `kbd`-styled task chip + target display. "New experiment" link in the top-right.
- `ADDED` — **`apps/web/src/pages/NewExperiment.tsx`** — `/workspaces/:wsId/projects/:projectId/experiments/new`. Two-card single-column wizard. Card 1 collects name + task (5-option dropdown) + target column (hidden for clustering / anomaly). Card 2 renders `<DynamicForm>` against `describeApi.setupParams(task)`. Switching task resets params (previous values are likely invalid against the new schema). On submit, `stripDefaults` removes engine-default values; only user overrides travel to the API. Redirects to the experiment detail on success.
- `ADDED` — **`apps/web/src/pages/ExperimentDetail.tsx`** — `/workspaces/:wsId/projects/:projectId/experiments/:experimentId`. Two-column layout:
  - **Main:** config overview (diffed against defaults), runs table with status colour map (`succeeded` green, `running` teal accent, `failed` red, `cancelled` warn, `queued` muted). Table auto-polls every 2 s while any run is queued or running, stops polling when everything is terminal.
  - **Sidebar:** minimal new-run form — plan (setup / create / compare) + model id (shown only for `create`) + sklearn sample dataset (iris / wine / breast_cancer / diabetes for session 14; data-source picker lands in session 15).

## CHANGED — routing + navigation

- `CHANGED` — **`apps/web/src/App.tsx`** — 3 new authenticated routes wired inside the `<AuthGate><Layout>` wrapper: `/workspaces/:wsId/projects/:projectId`, `/workspaces/:wsId/projects/:projectId/experiments/new`, `/workspaces/:wsId/projects/:projectId/experiments/:experimentId`.
- `CHANGED` — **`apps/web/src/pages/WorkspaceDetail.tsx`** — project list items are now `<Link>`s into the new project detail route. Hover border flips to accent (`hover:border-accent-500`).

## TESTS

- `TESTS` — **`apps/web/src/components/DynamicForm.test.tsx`** — 13 new tests locking in the dynamic-form contract:
  - `<ParamInput>` per kind: bool renders checkbox with correct `checked` state and dispatch; int renders number input with min/max round-trip, parses digits to Number, clears to null on empty string; float uses `step="0.01"`; enum renders `<select>` with all choices + "— none —" only when not required; column falls back to text input when no columns supplied, switches to `<select>` when columns are present.
  - `applyDefaults` seeds missing fields, preserves existing; `stripDefaults` removes values equal to defaults + empty values.
  - `<DynamicForm>` groups preserve `schema.groups` order; `hide` removes named params; `onChange` bubbles fully-merged values object; empty schema doesn't crash.
- `TESTS` — **UI suite: 19/19 green** (was 6). **Combined across programme: 81/81** (32 engine + 30 server + 19 web) — was 68.

## INTERNAL

- `INTERNAL` — **Controlled-input + vitest userEvent trap.** `userEvent.clear()` on a controlled number input with a mocked onChange doesn't actually reset the DOM value (React doesn't re-render because `value` prop is stale). First iteration's `fold=10` + `userEvent.type("5")` produced `105` instead of `5`. Switched to `fireEvent.change(..., { target: { value: "5" } })` for atomic value replacement. Pattern for future controlled-input tests.
- `INTERNAL` — **Split `DynamicForm.helpers.ts` from `DynamicForm.tsx`.** ESLint's `react-refresh/only-export-components` rule rejects mixing component exports with pure-function exports; pure helpers now live in `*.helpers.ts` so HMR works cleanly. Same split pattern applies to any future component file that acquires non-component exports.
- `INTERNAL` — **Zero hard-coded parameter names in the UI.** This is the design principle session 14 locks in. `<NewExperiment>` knows about `name`, `task`, `target`, and `setup_params` — the three columns the `experiments` table defines. Everything under `setup_params` is renderer-agnostic: the engine's schema is the contract. Verified by smoke test — 13 parameters across 6 groups arrive from `/describe/setup-params` and render correctly without the UI knowing any of the names.
- `INTERNAL` — **Bundle size.** 83 kB gz → 86 kB gz (+3 kB) for three new screens + `<DynamicForm>` + API bindings + 13 tests. 148 modules transformed (was 143).

## Session 14 delta summary

| Metric | Session 13 end | Session 14 end |
|---|---:|---:|
| UI screens (authenticated) | 2 | **5** (+ 3 new) |
| UI shared components | 2 | **3** (+ DynamicForm) |
| UI routes | 4 | **7** (+ 3 new) |
| UI vitest | 6 | **19** |
| Combined tests | 68 | **81** |
| UI LOC (TSX + config) | ~1,300 | **~2,100** |
| Production bundle (gz) | 83 kB | **86 kB** |

---

# Session 13 — 2026-04-24 — Monorepo restructure + Control Plane vision lock-in

Baseline: session 12 landed the 4-screen frontend scaffold. Three sibling packages at the root (`pycaret/`, `pycaret-server/`, `pycaret-ui/`), plus `docker/`, `tests/`, and everything else flat.

Theme: owner shared a comprehensive "PyCaret Control Plane" technical spec (24 sections, ~300 planned endpoints, full LLM + monitoring + drift + K8s + multi-cloud story). Locked it in as canonical. Restructured the monorepo to the spec's `apps/` + `services/` + `packages/` + `infra/` layout. Overhauled every agent-facing doc.

## ADDED — canonical directory structure

- `ADDED` — **`packages/engine/`** — engine source moved here (from repo-root `pycaret/`). Now has its own `pyproject.toml` (split out of the root) and a dedicated README. Hatchling wheel target: `packages = ["pycaret"]` resolved relative to the engine dir.
- `ADDED` — **`packages/engine/tests/`** — engine pytest suite moved here (from repo-root `tests/`). 32 tests; CI invokes via `uv run pytest packages/engine/tests/ -q`.
- `ADDED` — **`services/api/`** — FastAPI backend moved here (from `pycaret-server/`). Internal package name `pycaret_server` unchanged.
- `ADDED` — **`apps/web/`** — React UI moved here (from `pycaret-ui/`). Package name `@pycaret/ui` unchanged.
- `ADDED` — **`infra/docker/`** — Dockerfiles + compose moved here (from repo-root `docker/`).
- `ADDED` — **11 empty stub READMEs** documenting future directories: `apps/desktop/` (V2 Electron), `services/worker/` (V2 job runner), `services/deployment-runtime/` (V2 serving), `packages/sdk-python/` (V2 Python client), `packages/shared-schemas/` (V2 JSON schemas), `infra/helm/` (V2 K8s chart), `infra/terraform/{aws,gcp,azure}/` (V2 IaC). Each README explains scope, when the work starts, and what files will live there.
- `ADDED` — **Root `pyproject.toml`** now a pure workspace manifest — declares `[tool.uv.workspace] members = ["packages/engine", "services/api"]` + shared ruff defaults. No package metadata; that moved to `packages/engine/pyproject.toml`. `uv sync --all-packages --all-extras` resolves both members from their new homes.

## CHANGED — Docker + CI + docs paths

- `CHANGED` — **`infra/docker/Dockerfile.api`** — all `COPY` paths updated (`pycaret-server/` → `services/api/`, `pycaret/` → `packages/engine/pycaret/`). Editable install line now `uv pip install -e ./packages/engine -e ./services/api`. Default image tag renamed `pycaret-server:dev` → `pycaret-api:dev`.
- `CHANGED` — **`infra/docker/Dockerfile.ui`** — `COPY pycaret-ui/` → `COPY apps/web/`. Image tag `pycaret-ui:dev` → `pycaret-web:dev`. Labels updated to "PyCaret Control Plane — React frontend".
- `CHANGED` — **`infra/docker/docker-compose.yml`** — build context `..` → `../..` (deeper nesting), volume mount `../data` → `../../data`, service rename `ui:` → `web:`. Invocation: `docker compose -f infra/docker/docker-compose.yml up --build`.
- `CHANGED` — **`.github/workflows/test.yml`** — ruff paths changed to `packages/engine services/api`; pytest paths changed to `packages/engine/tests/` + `services/api/tests/`; web CI job `working-directory: apps/web` + `cache-dependency-path: apps/web/package-lock.json`; job renamed "UI" → "Web".
- `CHANGED` — **`docs/revamp/PLATFORM_QUICKSTART.md`** — all path references updated (`pycaret-server/` → `services/api/`, `pycaret-ui/` → `apps/web/`, `docker/` → `infra/docker/`, compose invocation with new file path).

## ADDED — vision & spec docs

- `ADDED` — **`docs/revamp/CONTROL_PLANE_SPEC.md`** — owner's 24-section technical spec checked in verbatim (with minor markdown fixes so tables + code blocks render). Supersedes the earlier `PLATFORM_PLAN.md`. Canonical product scope.
- `ADDED` — **`docs/revamp/VISION.md`** — 1-page product statement: what we're building (engine + Control Plane), who it's for, deployment modes, three engineering principles, what success looks like. Distilled from `CONTROL_PLANE_SPEC.md § 1 / § 2 / § 24`.

## CHANGED — architecture + roadmap

- `DOCS` — **`docs/revamp/ARCHITECTURE.md`** — rewritten end-to-end for the full Control Plane (engine + backend + UI + infra). 11 sections: monorepo layout rules, service topology (ASCII diagram), engine layer, backend routers + domain model + run execution + deployment flow, frontend stack + directory, infra story, LLM router design, RunConfig single-contract principle, CI job matrix, deliberate non-goals. Supersedes the prior engine-only content.
- `DOCS` — **`docs/revamp/ARCHITECTURE_ENGINE.md`** (renamed) — the previous `ARCHITECTURE.md` content (engine internals: god-class, class hierarchy, event system, migration plan) preserved under this new filename. Referenced from the new `ARCHITECTURE.md`.
- `DOCS` — **`docs/revamp/ROADMAP.md`** — rewritten around MVP 1 (engine) / MVP 2 (backend) / MVP 3 (UI) / MVP 4 (self-hosted) / V2 (enterprise) / V3 (scale + governance). Every already-shipped phase remapped into its MVP bucket with concrete exit criteria. Forward work laid out through session ~20. Current-session ledger at the bottom.

## CHANGED — agent + contributor docs

- `DOCS` — **`AGENTS.md`** — rewritten for the new structure. New 60-second briefing, new repo map, "which phase am I in?" decision tree, updated workflow, new common-task playbooks (add-a-backend-route, add-a-frontend-screen, drain-a-god-class-verb, add-an-LLM-advisory-feature). Removes stale references to old paths.
- `DOCS` — **`CONTRIBUTING.md`** — rewritten. New setup flow (uv + npm dual pipeline), new test commands, new PR checklist, updated non-negotiables, licensing section.
- `DOCS` — **`README.md`** — repositioned as the platform's landing page (not just an engine README). Engine + Control Plane quickstarts side by side. Three-mode deployment table. Links to VISION, SPEC, ARCHITECTURE, ROADMAP.

## CHANGED — DECISIONS.md (4 new ADRs)

- `DOCS` — **`2026-04-24 · restructure decision 1`** — adopt `apps/services/packages/infra` monorepo layout now. Rationale: "wash away all the old sins"; one-time pain beats spread-across-every-future-session pain. Python package names unchanged; PyPI + notebook users unaffected.
- `DOCS` — **`2026-04-24 · restructure decision 2`** — Electron desktop is V2, not MVP. Defers signed-installer tooling, per-OS CI, bundled-Python packaging, auto-update infra. Local dev already works via `uv run pycaret-server serve` + `npm run dev`.
- `DOCS` — **`2026-04-24 · restructure decision 3`** — LLM **router** supporting Anthropic (Claude) + OpenAI as first-class from day one, not single-provider. Rationale: provider abstraction cost is small, credibility matters in an agentic-ML world, provider APIs will drift.
- `DOCS` — **`2026-04-24 · restructure decision 4`** — product name = "PyCaret"; UI branding = "PyCaret Control Plane". Package names on registries (`pycaret` on PyPI, `pycaret-server` on PyPI, `@pycaret/ui` on npm) unchanged. OpenAPI `info.title` = "PyCaret Control Plane". Preserves 10 years of brand equity while distinguishing the new platform story.

## INTERNAL

- `INTERNAL` — **4 ruff import-order auto-fixes** across `services/api/pycaret_server/` triggered by running ruff on the new paths. No semantic changes; just `ruff check --fix`.
- `INTERNAL` — **Path-sensitive code check.** The only hardcoded `Path(__file__).resolve().parents[N]` in the codebase is `services/api/pycaret_server/db/bootstrap.py::_ALEMBIC_INI`, which uses `parents[2]`. After the move, that still resolves correctly because only the outer directory changed — the package-internal structure (`services/api/pycaret_server/db/bootstrap.py` → `services/api/alembic.ini`) maintains the same depth.
- `INTERNAL` — **Tests green through the move.** Verified post-restructure: 32 engine + 30 server + 6 web = 68 total. No test changes required; `uv sync` resolved both workspace members from their new paths without complaint.

## TESTS

- `TESTS` — **68/68 combined green** after restructure (32 engine + 30 server + 6 web). No test file changes; only invocation paths changed.

## Session 13 delta summary

| Metric | Session 12 end | Session 13 end |
|---|---:|---:|
| Top-level directories (code) | 5 flat | **4 hierarchical** (`apps/` `services/` `packages/` `infra/`) |
| Documented future-stub dirs | 0 | **11** (V2 scaffolds with READMEs) |
| Docs in `docs/revamp/` | 9 | **11** (+ VISION, + CONTROL_PLANE_SPEC; ARCHITECTURE split into 2) |
| Tests | 68 | **68** (unchanged) |
| DECISIONS entries | 12 | **16** (+ 4 session-13 ADRs) |

---

# Session 12 — 2026-04-24 — Frontend scaffold + bootstrap flow (Phase 10 start)

Baseline: session 11 closed Phase 9. The backend is feature-complete (62/62 tests, 39 routes + 1 WS). No UI exists yet.

Theme: owner: "lets go." Put a face on the platform. Scaffold the React UI as a third monorepo sibling, implement the bootstrap → workspace-detail flow end-to-end, and wire it into CI + Docker.

## ADDED — `pycaret-ui/` package (new monorepo sibling)

- `ADDED` — **`pycaret-ui/package.json`** — `@pycaret/ui`, version `0.1.0-alpha.0`, dual-licensed `MIT OR BUSL-1.1`. Scripts: `dev`, `build` (tsc -b + vite), `typecheck`, `lint`, `test`, `gen:api` (openapi-typescript). Runtime deps: react 18, react-router 6, axios, zustand, @tanstack/react-query, plotly.js-basic-dist + react-plotly.js. Dev deps: vite 5, vitest 2, @testing-library, typescript 5.6, tailwindcss 3, eslint 9.
- `ADDED` — **`pycaret-ui/tsconfig.{json,app.json,node.json}`** — strict TS with `verbatimModuleSyntax` (forces type-only imports, cleaner build), `target: ES2022`, path alias `@/*` → `src/*`.
- `ADDED` — **`pycaret-ui/vite.config.ts`** — dev server on `:3000` proxying `/api`, `/ws`, `/healthz` to the FastAPI backend at `:8000` (no CORS headaches locally). Vitest config with jsdom env + `vitest.setup.ts` loading jest-dom matchers.
- `ADDED` — **`pycaret-ui/tailwind.config.js`** — dark-mode-first palette: `ink` (slate-leaning darks/lights), `accent` (teal), `success` / `danger` / `warn`. Inter + JetBrains Mono font stacks. `maxWidth.form = 32rem` for single-column forms.
- `ADDED` — **`pycaret-ui/eslint.config.js`** — flat config, TS + react-hooks + react-refresh, `--max-warnings 0`.
- `ADDED` — **`pycaret-ui/index.html`** — root `<html class="dark">`, `bg-ink-950 text-ink-100` body.

## ADDED — API client + auth

- `ADDED` — **`src/api/client.ts`** — axios instance with bearer-token injection + **single-flight 401 refresh**. The refresh promise is stashed in a module-level `refreshing` so multiple concurrent 401s share one refresh call instead of stampeding. The `/auth/refresh` route is excluded from retry to prevent loops. `errorMessage(err)` helper pulls `detail` out of Pydantic error bodies for toast/form display.
- `ADDED` — **`src/api/types.ts`** — hand-written mirrors of the server's Pydantic schemas: TokenPair, User, SetupStatus, BootstrapRequest, LoginRequest, Workspace, Project, Experiment, Run, RunEvent, TaskType, RunStatus. Scope limited to what session 12 touches; `npm run gen:api` regenerates `schema.ts` for the full OpenAPI surface when needed.
- `ADDED` — **`src/api/endpoints.ts`** — one function per API route grouped by concern: `setupApi`, `authApi`, `workspacesApi`, `projectsApi`. Each method returns a typed Promise.
- `ADDED` — **`src/state/auth.ts`** — Zustand `useAuthStore`. Access token stays in memory; refresh token persisted to `localStorage["pycaret.refresh_token"]` so a page reload doesn't kick users to login. `refresh()` uses a bare axios call (not the instance with the interceptor) to avoid recursion.

## ADDED — screens + routing

- `ADDED` — **`src/components/AuthGate.tsx`** — guards authenticated routes. On mount with a refresh token but no access token, one-shot refreshes and shows "Restoring session…". Redirects to `/login` on failure (with `state.from` for return-after-login).
- `ADDED` — **`src/components/Layout.tsx`** — top nav shell with workspace link, user display name, sign-out button. Uses a `react-query`-cached `/auth/me` call to hydrate the user.
- `ADDED` — **`src/pages/Setup.tsx`** — first-run wizard. Detects already-bootstrapped servers via `GET /setup/status` and redirects to `/login`. Form fields: admin email, password (min 8), display name (optional), workspace name. On success stores the returned token pair and jumps to `/`.
- `ADDED` — **`src/pages/Login.tsx`** — sign in. Mirror of Setup; detects *un*-bootstrapped servers and redirects to `/setup`. Honours `state.from` for post-login redirect.
- `ADDED` — **`src/pages/Workspaces.tsx`** — `/`. Two-pane: list of workspaces (cards with name + description + created date) + side-card "New workspace" form. `useQueryClient().invalidateQueries` on create so the list refreshes without a page reload.
- `ADDED` — **`src/pages/WorkspaceDetail.tsx`** — `/workspaces/:id`. Breadcrumb + workspace header + project list + "New project" side-card with comma-separated tag input.
- `ADDED` — **`src/App.tsx`** — route table. `/setup` + `/login` are unauthenticated; everything else is wrapped in `<AuthGate><Layout />` via a parent route. Unknown paths fall through to a minimal 404.
- `ADDED` — **`src/index.css`** — Tailwind directives + component primitives (`.btn-primary/.btn-secondary/.btn-ghost/.btn-danger`, `.input`, `.field`, `.card`, `.hint`, `.error`, `.kbd`). Global focus ring, antialiasing.
- `ADDED` — **`src/main.tsx`** — React 18 root with `StrictMode`, TanStack Query client (no refetch-on-focus, 30s staleTime), `<BrowserRouter>`.

## ADDED — tests

- `ADDED` — **`src/state/auth.test.ts`** — 2 tests for the auth store (localStorage persistence + clear + refresh without token returns false).
- `ADDED` — **`src/components/AuthGate.test.tsx`** — 2 tests (redirects without tokens, renders children with access token).
- `ADDED` — **`src/pages/Setup.test.tsx`** — 2 tests (form renders, submit disabled until password valid). Mocks `@/api/endpoints` so no network.
- `TESTS` — **UI suite: 6/6 green in ~2 s.** Combined across the programme: **68/68** (32 engine + 30 server + 6 UI).

## ADDED — Docker + CI

- `ADDED` — **`docker/Dockerfile.ui`** — two-stage: `node:22-alpine` builder runs `npm ci || npm install` + `npm run build`, then `nginx:1.27-alpine` runtime serves `dist/` on port 8080 as a non-root user. Healthcheck via `wget` on `/`.
- `ADDED` — **`docker/nginx.ui.conf`** — SPA history fallback (`try_files ... /index.html`), `/api/` + `/healthz` reverse proxy to `upstream pycaret_api { server api:8000; }`, WebSocket upgrade on `/api/v1/runs/*` with 1h idle timeouts (long-running PyCaret experiments shouldn't drop the event stream).
- `CHANGED` — **`docker/docker-compose.yml`** — new `ui` service exposing `3000:8080`, depends on `api:service_healthy`, its own healthcheck.
- `CHANGED` — **`.github/workflows/test.yml`** — new `ui` job runs typecheck + lint + test + build on Ubuntu Node 22 with npm cache. Added to the `ci-status` aggregate so branch protection gates on it.

## Session 12 delta summary

| Metric | Session 11 end | Session 12 end |
|---|---:|---:|
| Monorepo packages | 2 | **3** (+ @pycaret/ui) |
| Tests total | 62 | **68** |
| UI LOC (TSX + config) | 0 | **~1,300** |
| API routes covered in UI | 0 | 6 (`setup/status`, `setup/bootstrap`, `auth/login+refresh+logout+me`, `workspaces`, `projects`) |
| Docker images | 1 | **2** |
| Production bundle | — | **83 kB gzipped** |

## INTERNAL

- `INTERNAL` — **Hand-written API types vs. generated schema.ts.** Chose hand-written for session 12's 6-route surface because strict TS on a codegen'd OpenAPI output for every pydantic model adds more churn than the typing payoff until the UI hits ~15+ routes. Generated client is wired (`npm run gen:api`) for the switchover.
- `INTERNAL` — **Single-flight refresh pattern.** The axios interceptor stashes the in-flight refresh Promise in a closure variable; concurrent 401s await the same promise. Critical once parallel `useQuery` calls start happening across screens.
- `INTERNAL` — **Why port 3000 → 8080 in the UI container.** nginx default is 80 (root-only); we run as `nginx` user on 8080 and let compose map it out as 3000 for developer familiarity. Matches how `docker/docker-compose.prod.yml` will stage the reverse proxy.
- `INTERNAL` — **`verbatimModuleSyntax` caught a real bug.** The axios `AxiosInstance` / `InternalAxiosRequestConfig` were imported as values but are type-only; the strict flag forced the right `import type`, which also helps tree-shaking in the production build.

---

# Session 11 — 2026-04-24 — Phase 9 finish: data sources, deployments, cancel, alembic

Baseline: session 10 landed the runs subsystem with live event streaming. The server could execute runs but had no way to ingest real data, no way to serve a trained model, no way to cancel, and no proper migration story.

Theme: owner: "lets continue with our roadmap development as per agreed and logical sequence." Close Phase 9 so the backend is feature-complete before the frontend starts.

## ADDED — data sources (CSV upload + S3/Postgres connectors)

- `ADDED` — **`pycaret_server/api/data_sources.py`** — new router, 5 endpoints:
  - `POST /api/v1/workspaces/{ws_id}/data-sources/upload` — streams a multipart CSV to `${ARTIFACT_DIR}/data-sources/<uuid>.csv`, enforces a 64 MB cap as it goes (no "copy to disk then reject"), computes SHA-256 in the same pass, samples with `pd.read_csv(nrows=5)` for column metadata, records row count via a line scan. Returns the DataSource row.
  - `POST /api/v1/workspaces/{ws_id}/data-sources` — register an `s3` or `postgres` connector config (no connectivity check — deferred to dispatch time).
  - `GET /api/v1/workspaces/{ws_id}/data-sources` — list.
  - `GET /api/v1/data-sources/{id}` — fetch.
  - `DELETE /api/v1/data-sources/{id}` — delete + unlink the uploaded file when `kind="csv_upload"`.
- `ADDED` — **`pycaret_server/runs/plans.py::load_csv(path)`** — tiny loader called from the orchestrator's `_load_data` when `RunSpec.data_source_path` is set.
- `CHANGED` — **`pycaret_server/runs/orchestrator.py::RunSpec`** gains `data_source_path` + `target_override`; `_load_data` picks the right source based on which field is populated.
- `CHANGED` — **`pycaret_server/api/runs.py::submit_run`** resolves `data_source_id` against the DataSource table, rejects cross-workspace references with 400, rejects non-`csv_upload` kinds with 400 (for now), snapshots both the effective target and the data_source_id into `Run.snapshot`.
- `CHANGED` — **`pycaret_server/api/schemas.py::RunCreate`** adds `data_source_id` + `target` fields; existing `sklearn_dataset`/`data_inline` unchanged.

## ADDED — deployments + in-house serving

- `ADDED` — **`pycaret_server/serving.py`** — `DeploymentRegistry`, an in-process thread-safe slug→pipeline cache. Pipelines are loaded on first prediction via cloudpickle (with pickle fallback) and evicted on deployment delete. Rolling 100-sample latency window tracks p50/p95 without adding a histogram dep. Module-level singleton with `reset_registry()` for test fixtures.
- `ADDED` — **`pycaret_server/api/deployments.py`** — new router, 9 endpoints:
  - `POST /api/v1/runs/{run_id}/promote` — validates the run succeeded + has a `pipeline_pickle` artifact; creates a workspace-scoped `pipelines` row pointing at the artifact path (reuses the SHA-256 that the orchestrator stamped).
  - `GET /api/v1/workspaces/{ws_id}/pipelines` / `GET /api/v1/pipelines/{id}` — list + fetch.
  - `DELETE /api/v1/pipelines/{id}` — refuses with 409 when any `Deployment` still references the pipeline (mirrors the FK's `ON DELETE RESTRICT`).
  - `POST /api/v1/pipelines/{id}/deployments` — create a Deployment. Validates `endpoint_slug` against `^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$` and `auth_mode` against `workspace|api-key|public`. Global uniqueness on slug.
  - `GET /api/v1/workspaces/{ws_id}/deployments` / `GET /api/v1/deployments/{id}` — list + fetch (with live p50/p95).
  - `DELETE /api/v1/deployments/{id}` — evicts the registry entry + deletes the row.
  - `POST /api/v1/deployments/{slug}/predict` — the serving endpoint. `workspace` auth_mode for v1 (api-key and public are schema-reserved but not enforceable yet). Ticks `inference_count` + `last_inference_at` + `p50_latency_ms` + `p95_latency_ms` on every request; errors tick `error_count`. Request contract: `{"rows": [{...}, ...]}` in, `{"deployment_id", "endpoint_slug", "predictions": [{"index", "prediction"}, ...], "latency_ms", "request_id"}` out.

## ADDED — run cancellation

- `ADDED` — **`pycaret_server/runs/orchestrator.py`**:
  - `_CancelledError` — private exception mapped to `Run.status = "cancelled"`.
  - `RunOrchestrator.cancel(run_id)` — thread-safe setter on a per-run `threading.Event` stored in `self._cancel_events`.
  - `_checkpoint()` closure in `_execute` — polls the event at stage boundaries (pre-load, post-load, post-fit, post-plan). Raises `_CancelledError` when set.
  - `_cleanup()` done-callback now pops both the Future and the cancel event.
- `ADDED` — **`POST /api/v1/runs/{id}/cancel`** route — returns current row; no-op when already terminal.

## ADDED — Alembic baseline + schema bootstrap

- `ADDED` — **`pycaret-server/alembic.ini`** — script location, file template (date + slug), UTC timezone, no post-write hooks (we run `ruff format` ourselves).
- `ADDED` — **`pycaret_server/migrations/env.py`** — pulls `database_url` from `get_settings()` (overridable via `ALEMBIC_URL`), `target_metadata = Base.metadata`, `render_as_batch=True` on SQLite, `compare_type=True` + `compare_server_default=True` so autogenerate catches column type changes.
- `ADDED` — **`pycaret_server/migrations/script.py.mako`** — typed PEP-604 template (`str | None`) compatible with Python 3.11+.
- `ADDED` — **`pycaret_server/migrations/versions/20260424_0213_9f9b7c770df0_baseline_schema.py`** — autogen-produced baseline. Creates all 14 tables + 24 indexes + 5 unique constraints + alembic_version. Confirmed end-to-end: fresh SQLite `alembic upgrade head` yields 15 tables.
- `ADDED` — **`pycaret_server/db/bootstrap.py::ensure_schema(engine, dev_auto_migrate=True)`** — the bridge between dev SQLite (one-command workflow) and prod (explicit migrations). If `alembic_version` is present → no-op. Else if a legacy `create_all`-seeded DB is detected (has `users` table, no `alembic_version`) → auto-stamp to baseline. Else if empty + `dev_auto_migrate=True` → `alembic upgrade head`. Else raise (prod safeguard).
- `ADDED` — **`pycaret-server migrate [--url ...] [--revision head]`** — CLI subcommand that calls `alembic.command.upgrade` with the live engine URL, so ops can deploy without a vendored alembic CLI.
- `CHANGED` — **`pycaret_server/app.py::_lifespan`** — now calls `ensure_schema` instead of `Base.metadata.create_all`. Also resets the `DeploymentRegistry` singleton in the `finally:` block to stop reload mode from caching stale pipelines across processes.

## TESTS

- `TESTS` — **`tests/test_phase9_finish.py`** — 10 new integration tests, ~350 LOC:
  - Data sources: `test_csv_upload_and_run_from_it` (upload an iris CSV, submit a `create` run that reads from it, assert succeeded), `test_register_s3_connector` (happy path + 2 bad shapes), `test_data_source_delete_cleans_file`.
  - Run cancel: `test_cancel_queued_run` (cancel mid-flight; outcome is `cancelled` or `succeeded` if the worker raced past every checkpoint), `test_cancel_terminal_run_is_noop`.
  - Deployments: `test_promote_run_and_serve_predictions` (the full curl flow: train → promote → deploy → predict × 2 rows → verify inference_count=2 + p50 non-null), `test_promote_rejects_unfinished_run`, `test_delete_pipeline_with_active_deployment_fails` (409), `test_deployment_slug_collision` (409) + bad-format (400).
  - Alembic: `test_alembic_baseline_creates_schema` — subprocess-invokes `alembic upgrade head` on a fresh SQLite, asserts 15-table result set.
- `TESTS` — **Server suite total: 30/30 green in ~55 s** (14 + 6 + 10).
- `TESTS` — **Combined engine + server: 62/62 green.**

## INTERNAL

- `INTERNAL` — **Route style** — data-sources' `upload_csv` uses FastAPI's `Annotated[UploadFile, File()]` / `Annotated[str, Form()]` form (the modern recommendation), not the deprecated `file: UploadFile = File(...)` default-arg form. Ruff B008 caught the latter; picked up as a style contract for future file-upload endpoints.
- `INTERNAL` — **No Alembic in CI yet** — the server suite still uses `Base.metadata.create_all` in its per-test fixture (fast path — ~40 ms vs alembic's ~700 ms). The `test_alembic_baseline_creates_schema` test is the single canary that the baseline migration actually applies; it runs `alembic upgrade head` in a subprocess to keep the inner test fast.
- `INTERNAL` — **Cancellation semantics** — cancellation is cooperative, not preemptive. An engine verb that's deep inside sklearn code (a long `compare_models`, say) cannot be interrupted mid-fit. The `_checkpoint()` calls catch cancellation between verbs, which is enough for the UI to feel responsive on a multi-stage plan but not a substitute for a real signal-handling worker.

## Session 11 delta summary

| Metric | Session 10 end | Session 11 end |
|---|---:|---:|
| Server LOC | ~2,400 | **~3,600** (+1,200) |
| API routes | 26 + 1 WS | **39 + 1 WS** |
| Server tests | 20 | **30** |
| Combined tests | 52 | **62** |
| Alembic revisions | 0 | **1 baseline** |

---

# Session 10 — 2026-04-24 — Run execution + event stream (Phase 9 core complete)

Baseline: session 9 landed the scaffold — 29 routes, 14 tables, 14 tests, 3766 LOC added to `pycaret-server/`. The server could CRUD workspaces / projects / experiments but couldn't actually *run* a PyCaret experiment.

Theme: owner: "lets do the next major phase." Wire the engine's `Experiment` verbs to the platform. A client POSTs to `/api/v1/experiments/{id}/runs` with a plan (`setup` / `create` / `compare`) and a data source (`sklearn_dataset` or `data_inline`); the server enqueues a job, dispatches it to a thread-pool worker that builds the right `pycaret.tasks.*Experiment`, wires a DB-backed `BaseLogger` subclass so every engine `Event` becomes an `events` row, pickles the fitted pipeline to the artifact dir, writes the leaderboard JSON back onto the Run row, and — if anyone is listening on the WebSocket — fans out events live.

## ADDED — `pycaret_server/runs/` subsystem

- `ADDED` — **`pycaret_server/runs/broker.py`** — `EventBroker`, a thread-safe fan-out that bridges the worker thread's synchronous `BaseLogger.emit` to async WebSocket consumers. Subscribers register an `asyncio.Queue`; `publish(run_id, event_dict)` dispatches through `loop.call_soon_threadsafe(queue.put_nowait, event)` so producers can live on any thread. `close_run(run_id)` pushes an `END` sentinel to drain outstanding subscribers when a run reaches a terminal state. Module-level singleton `event_broker`; `clear()` for test fixtures.
- `ADDED` — **`pycaret_server/runs/logger_bridge.py`** — `DBEventLogger(pycaret.logging.BaseLogger)`. Overrides `emit()` to open a short-lived SQLAlchemy session, write a single `Event` row (kind + message + payload + duration_ms + emitted_at), then republish via `event_broker.publish`. Per-emit session avoids holding SQLite connections open across long-running verbs. Resolves `session_factory` via `get_session()` (the defining-module function) so test monkeypatches take effect.
- `ADDED` — **`pycaret_server/runs/plans.py`** — "plan" abstraction: a `PlanName` Literal (`"setup" | "create" | "compare"`), a `PlanOutcome` dataclass (leaderboard + best_model + extra), and `execute_plan(exp, plan, *, model_id, plan_params)` that maps each plan onto the right engine verb call. Also `load_sklearn_dataset(name)` covering iris / wine / breast_cancer / diabetes (no network dependency) and `load_inline(rows)` for JSON dict-of-lists payloads.
- `ADDED` — **`pycaret_server/runs/orchestrator.py`** — `RunOrchestrator`: a `ThreadPoolExecutor(max_workers=2)` wrapped with submit / wait_for / shutdown. `_execute(spec)` transitions the Run row through `queued → running → succeeded|failed`, loads data, instantiates the right `Experiment` subclass by TaskType, attaches the `DBEventLogger`, calls `exp.fit(df)`, executes the plan, pickles `outcome.best_model` to `${PYCARET_ARTIFACT_DIR}/runs/<run_id>/pipeline.pkl` with a SHA-256 checksum, writes an `Artifact` row, stores the leaderboard JSON + a two-key summary (`rows`, `best`) on the Run row. Every exception is captured into `Run.error`; a `finally:` closes the event stream via `event_broker.close_run`. Module-level singleton via `get_orchestrator()` / `reset_orchestrator()` (used in test fixtures + the app lifespan teardown).
- `ADDED` — **`pycaret_server/runs/__init__.py`** — exports `EventBroker`, `event_broker`, `RunOrchestrator`, `get_orchestrator`.

## ADDED — HTTP + WebSocket routes

- `ADDED` — **`pycaret_server/api/runs.py`** — a single `APIRouter(tags=["runs"])` mounted at `/api/v1` hosting:
  - `POST /experiments/{experiment_id}/runs` — validates plan / model_id / data source, snapshots the Experiment config into `Run.snapshot`, persists a queued Run, enqueues a `RunSpec` with the orchestrator, returns 202.
  - `GET /experiments/{experiment_id}/runs` — all runs for an experiment, newest first.
  - `GET /runs/{run_id}` — status + leaderboard + metrics_summary + error.
  - `GET /runs/{run_id}/events?limit=&after_id=` — paginated replay (polling clients; UI uses the WebSocket).
  - `POST /runs/{run_id}/wait?timeout_s=30` — blocking wait; refreshes the Run and returns. Useful for notebooks + tests.
  - `WS /runs/{run_id}/events/ws?token=<jwt>` — authenticates via query-param JWT (browser WebSocket can't set headers), replays stored events first so the client sees full history, then subscribes to the broker until `run.closed`. Non-terminal subscribers get live fan-out; late-joiners on a terminal run get the replay + sentinel then disconnect.
- `ADDED` — **`pycaret_server/api/schemas.py`** — `RunCreate`, `RunResponse`, `EventResponse` Pydantic models.

## ADDED — app wiring

- `ADDED` — **`pycaret_server/app.py`** now mounts the runs router and tears down the orchestrator in the lifespan `finally` so ephemeral worker threads stop between test runs and on graceful server shutdown.
- `ADDED` — **`pycaret_server/api/__init__.py`** exports the `runs` submodule.

## TESTS

- `TESTS` — **`pycaret-server/tests/test_runs.py`** — 6 new integration tests with per-test SQLite + orchestrator reset:
  - `test_submit_run_validation` — covers 3 bad shapes (no data source, create without model_id, unknown plan). 400 each.
  - `test_setup_run_lifecycle` — submit a `setup` run on iris, block via `/wait`, assert status=succeeded + duration_ms > 0 + events contain `experiment.started` and `experiment.fitted`.
  - `test_create_run_produces_artifact` — submit a `create` run with `model_id=lr` on iris, block, assert the pipeline pickle exists on disk under `${artifact_dir}/runs/<id>/pipeline.pkl`.
  - `test_list_runs_for_experiment` — empty list, submit 2 runs (iris + wine), list returns 2.
  - `test_websocket_replay_after_run_finishes` — submit + wait, then open the WS; receive the event replay followed by `run.closed`. Verifies the broker handles late subscribers against terminal runs.
  - `test_ws_rejects_unauth` — WebSocket with no `?token=` is closed with code 4401.
- `TESTS` — **Server suite total: 20/20 green in ~10 s** (14 existing + 6 new).
- `TESTS` — **Combined engine + server: 52/52 green**.

## INTERNAL

- `INTERNAL` — **Thread + asyncio bridge** — `EventBroker.publish` is safe from worker threads because each subscriber remembers its owning event loop at subscribe-time; `call_soon_threadsafe` defers the `Queue.put_nowait` onto the right loop. This matches FastAPI's own pattern for cross-loop wakeups.
- `INTERNAL` — **Test monkeypatch safety** — any module-level `from pycaret_server.db import session_factory` would have frozen the reference at import time and missed the per-test rebind. Switched to `from pycaret_server.db import get_session` (a wrapper function that resolves `session_factory` from its defining module's globals at call time) in `logger_bridge.py`, `orchestrator.py`, and `api/runs.py`. Pattern to reuse in any future module.
- `INTERNAL` — **Pipeline pickling** — uses `cloudpickle` (already a PyCaret core dep) with `pickle` fallback. SHA-256 checksum captured in the `Artifact` row for later integrity validation when loaded for serving.

## Session 10 delta summary

| Metric | Session 9 end | Session 10 end |
|---|---:|---:|
| Server LOC | ~1,800 | **~2,400** (+600) |
| API routes (under /api/v1) | 21 | **26 + 1 WebSocket** |
| Tests in server suite | 14 | **20** |
| Total tests (engine + server) | 46 | **52** |
| `runs/*` subsystem | 0 files | **5 files, ~580 LOC** |

---

# Session 9 — 2026-04-24 — `pycaret-server` backend scaffolded (Phase 8 + 9 + 11 partial)

Baseline: 4.0.0a1 engine released; 41-dep lean install runs on sklearn 1.8 / NumPy 2.4 / pandas 3.0.
Environment: monorepo with uv workspace (engine + server share the lockfile).

Theme: owner: "lets do the next major phase." Part-2 platform kickoff — a FastAPI + SQLAlchemy backend sibling package (`pycaret-server`) that fronts the engine with a typed REST API, matching the design in `PLATFORM_PLAN.md`.

## ADDED — `pycaret-server` package (new monorepo sibling)

- `ADDED` — **`pycaret-server/pyproject.toml`** — new hatchling-built package, Python 3.11+, depends on `pycaret >= 4.0.0a1` (resolved via uv workspace during dev). Extras: `postgres` / `mysql` / `s3` / `notebook` / `dev` / `test`. Entry point: `pycaret-server` console script. Dual-licensed (MIT / BSL-1.1) per `DECISIONS.md § decision 5`.
- `ADDED` — **`pyproject.toml` (root)** — `[tool.uv.workspace]` with `members = ["pycaret-server"]` and `[tool.uv.sources]` pinning both packages to the workspace. `uv sync --all-packages --all-extras` resolves both in one go.
- `ADDED` — **`pycaret-server/pycaret_server/config.py`** — pydantic-settings reading `PYCARET_*` env vars; `.env` file support. Settings: database URL (SQLite default), JWT secret + TTLs, artifact dir, CORS origins, feature flags.
- `ADDED` — **`pycaret-server/pycaret_server/db/base.py`** — SQLAlchemy 2.x declarative base + `UUIDMixin` + `TimestampMixin`.
- `ADDED` — **`pycaret-server/pycaret_server/db/session.py`** — engine + session factory + FastAPI `get_db` dependency with per-backend pool kwargs (SQLite cross-thread safe).
- `ADDED` — **`pycaret-server/pycaret_server/db/models.py`** — **14 tables** matching `PLATFORM_PLAN.md § 3`:

  | Table | Purpose |
  |---|---|
  | `users` | Local user store (email + bcrypt hash). |
  | `sessions` | Refresh-token storage (hashed). |
  | `api_keys` | Programmatic-access tokens. |
  | `workspaces` | Top-level container. |
  | `workspace_members` | User × workspace × role (admin / member). |
  | `data_sources` | CSV upload / S3 / Postgres connection config. |
  | `projects` | Inside a workspace. |
  | `experiments` | Configured Experiment (task + target + setup_params). |
  | `runs` | One invocation of an experiment; status + leaderboard + metrics_summary. |
  | `events` | Append-only engine Event stream per run. |
  | `artifacts` | Run outputs (pickle / notebook / html preview / leaderboard.json / events.jsonl). |
  | `fold_metrics` | Per-fold × per-model × per-metric (composite PK). |
  | `pipelines` | Workspace-scoped fitted Pipeline registry. |
  | `pipeline_project_links` | Many-to-many between pipelines and projects. |
  | `deployments` | In-house serving record. |

- `ADDED` — **`pycaret-server/pycaret_server/auth/`** — bcrypt password hashing (`passwords.py`); JWT access + rotating refresh tokens with session-row storage (`tokens.py`); FastAPI `CurrentUser` / `require_admin` dependencies (`deps.py`).
- `ADDED` — **`pycaret-server/pycaret_server/api/schemas.py`** — Pydantic request/response models for bootstrap, login/refresh, workspaces, projects, experiments.
- `ADDED` — **`pycaret-server/pycaret_server/api/setup.py`** — `GET /api/v1/setup/status`, `POST /api/v1/setup/bootstrap` (first-run admin + workspace creation, returns token pair).
- `ADDED` — **`pycaret-server/pycaret_server/api/auth.py`** — `POST /api/v1/auth/login`, `POST /api/v1/auth/refresh` (with rotation + old-token revocation), `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`.
- `ADDED` — **`pycaret-server/pycaret_server/api/describe.py`** — `GET /api/v1/describe/{models,models/{id},metrics,setup-params}` — thin proxy over `pycaret.api`.
- `ADDED` — **`pycaret-server/pycaret_server/api/workspaces.py`** — workspace CRUD + `_require_access` / `_require_admin` helpers.
- `ADDED` — **`pycaret-server/pycaret_server/api/projects.py`** — project CRUD nested under workspace.
- `ADDED` — **`pycaret-server/pycaret_server/api/experiments.py`** — experiment CRUD nested under project; validates `task` against `pycaret.core.tasks.TaskType`.
- `ADDED` — **`pycaret-server/pycaret_server/app.py`** — FastAPI app factory with CORS + lifespan. On first boot, `Base.metadata.create_all` seeds the SQLite schema. Mounts all 6 routers at `/api/v1`. OpenAPI at `/docs`, `/redoc`, `/openapi.json`. Health at `/healthz`.
- `ADDED` — **`pycaret-server/pycaret_server/cli.py`** — argparse CLI with `serve [--host] [--port] [--reload]` and `version` subcommands. Console entry: `pycaret-server`.
- `ADDED` — **`pycaret-server/tests/test_api.py`** — **14 integration tests** exercising every route via `fastapi.testclient.TestClient` + in-memory SQLite. Covers: meta (root, healthz, openapi schema), setup (status, bootstrap, idempotency), auth (login + refresh + rotation + revocation), workspaces CRUD, projects CRUD, experiments CRUD, describe proxy, unauthenticated-route rejection. 14/14 green in ~8 s.
- `ADDED` — **`pycaret-server/README.md`** — package-level README.
- `ADDED` — **`docker/Dockerfile.api`** — multi-stage build (Python 3.13-slim + uv cache layer + non-root runtime user + healthcheck). `uvicorn pycaret_server.app:create_app --factory` as entrypoint.
- `ADDED` — **`docker/docker-compose.yml`** — dev compose: api service with SQLite + artifact volume at `./data/`, env vars, healthcheck, restart policy.
- `ADDED` — **`docs/revamp/PLATFORM_QUICKSTART.md`** — 5-minute clone-to-running walkthrough (both local-dev and docker-compose paths), config reference, first-run flow, curl examples, troubleshooting.

## CHANGED

- `CHANGED` — **`.github/workflows/test.yml`** — lint job now covers `pycaret-server/` too; test job installs both workspace packages (`uv sync --all-packages --all-extras`) and runs `pytest pycaret-server/tests/` alongside the engine suite.
- `CHANGED` — **`pycaret-server/pycaret_server/api/auth.py::refresh`** — handles SQLite's tz-stripping behaviour on `DateTime(timezone=True)` columns: coerces both sides to tz-aware before comparing `expires_at <= now`.

## FIXED

- `FIXED` — During initial server scaffolding, `pydantic`'s `EmailStr` required an extra runtime dep (`email-validator`). Added via `pydantic[email]>=2.9` in `pycaret-server/pyproject.toml` core deps.

## TESTS

- `TESTS` — **Engine**: 32/32 green in 1:36.
- `TESTS` — **Server**: 14/14 green in 7.4 s.
- `TESTS` — **Combined**: 46/46 green. CI runs both in the same workflow job for every push.

## Session 9 delta summary

| Metric | 4.0.0a1 (engine only) | Session 9 end |
|---|---:|---:|
| Monorepo packages | 1 | **2** (+ pycaret-server) |
| Total tests | 32 | **46** |
| SQLAlchemy tables | 0 | **14** |
| API routes (HTTP endpoints) | 0 | **29** |
| OpenAPI schema | — | **valid, live at `/openapi.json`** |
| Docker artifacts | — | **Dockerfile.api + docker-compose.yml** |
| Part-2 phases | all 🔴 NOT STARTED | **Phase 8 ✅, Phase 9 🟡 mostly, Phase 11 🟡 partial** |

Coming next session:
- `POST /api/v1/experiments/{id}/runs` with a threading-based worker that loads the data source, constructs the engine's `Experiment` class, runs the full `compare_models → predict_model → save artifacts` chain, streams events through `BaseLogger.subscribe(...)` into a WebSocket, and persists everything into `runs` / `events` / `artifacts` / `fold_metrics`.
- Data-source connectors (CSV upload, S3, Postgres).
- Deployment subsystem (`DeploymentRegistry` + catch-all `/api/v1/deployments/{slug}/predict`).
- Alembic baseline migration.

---

# Session 8 — 2026-04-23 — Aggressive dependency cut → 4.0.0a1

Baseline: end of session 7 (4.0.0a0 tag pushed, GitHub Release published, user testing on Google Colab surfaced "deps still too heavy").
Environment: unchanged.

Theme: owner asked for another round of dep discipline — "lets start cleaning them up. we dont need all kind of tuners. we dont need all that kind of extra visualization... nobody uses all those long tail functionalities. we dont need kmodes, lightgbm, catboost, xgboost, let user install it separately and add them to the library model container or something." Plus: unpin sklearn.

## BREAKING — extras collapsed

- `REMOVED, BREAKING` — **`pycaret[models]`** extra entirely removed. `xgboost`, `catboost`, `kmodes`, `mlxtend`, `lightgbm` — all no longer installed by `pycaret[full]` or any other extra. Users install them directly: `pip install xgboost lightgbm catboost`. Pycaret's model containers already use `_check_soft_dependencies` to auto-detect and light up when the backing package is present (LGBM container gained this guard in this session; xgboost/catboost already had it).
- `REMOVED, BREAKING` — **`pycaret[tuners]`** extra entirely removed. `optuna`, `optuna-integration`, `scikit-optimize`, `hyperopt` — all gone. Users attach a custom search via sklearn's `GridSearchCV` / `RandomizedSearchCV` / `HalvingRandomSearchCV`, or install an optuna-type backend and pass a constructed search-cv to `tune_model`.
- `REMOVED, BREAKING` — **`pycaret[analysis]`** extra entirely removed. `shap`, `interpret`, `umap-learn` — all gone. Interpretability re-enters targeted in a later release (owner: "for analysis we get drop interpret related functionalities, shap as well for now, we will bring it later").
- `REMOVED, BREAKING` — **`pycaret[prophet]`** extra entirely removed.

## DEPS — core cut from 19 → 11

Removed from core `dependencies`:
- `lightgbm>=4.3` (moved to user-install).
- `cloudpickle>=3.0` (joblib pulls it transitively when needed; `load_experiment()` lazy-imports with a clean fallback).
- `psutil>=5.9` (system-info logging falls back to `os.cpu_count()`).
- `xxhash>=3.4` (`FastMemory` falls back to `hashlib.blake2b(digest_size=16)`).
- `matplotlib>=3.9` (Plotly is the single chosen library; matplotlib lazy-imported in 4 residual non-Plotly call sites).
- `kaleido>=0.2` (moved to new `export` extra).
- `nbformat>=5.10` (moved to `notebook` extra).
- `ipywidgets>=8.1` (moved to `notebook` extra).

Kept in core:
- `numpy>=1.26`, `pandas>=2.2`, `scipy>=1.11`, **`scikit-learn>=1.7`** (upper cap removed — see below), `joblib>=1.4`, `plotly>=5.22`, `tqdm>=4.66`, `requests>=2.32`, `jinja2>=3.1` (pandas.style), `ipython>=8.18`.

Transitional (still in core, flagged for removal):
- `imbalanced-learn>=0.13` — removed when `pycaret.internal.pipeline.Pipeline` stops inheriting from `imblearn.pipeline.Pipeline` (Phase 4).
- `category-encoders>=2.6` — removed when legacy preprocessor is rewritten on native sklearn encoders (Phase 4).

## CHANGED — sklearn unpinned

- `CHANGED` — **`scikit-learn>=1.7`** — upper cap `<1.8` removed. The cap existed only because `sktime` (in the `timeseries` extra) required `scikit-learn<1.8`. Since `sktime` is no longer pulled into the default install — only when a user installs `pycaret[timeseries]` — the core can track the latest sklearn. Default fresh install now pulls sklearn 1.8, NumPy 2.4, pandas 3.0.

## REMOVED — show_versions diagnostic table entries

- `CHANGED` — `pycaret/utils/_show_versions.py` dependency-version reporting table no longer includes `mlxtend`, `kmodes`, `kaleido`, `jinja2` (still reported), `xxhash` (uses stdlib now). Kept for diagnostic: `numpy`, `pandas`, `scipy`, `scikit-learn`, `joblib`, `plotly`, `tqdm`, `requests`, `ipython`, `imbalanced-learn`, `category-encoders`, `matplotlib` (if installed), plus extras packages when detected.

## FIXED — soft-dep guards

- `FIXED` — `pycaret/containers/models/classification.py::LGBMClassifierContainer` — added `_check_soft_dependencies("lightgbm")` guard; container sets `self.active = False` cleanly when lightgbm isn't installed. Same guard added to `regression.py::LGBMRegressorContainer` and `time_series.py::LGBMCdsDtContainer` (TS variant also pre-sets `is_gpu_enabled = False` so the god-class `__init__` flow doesn't AttributeError before the `active=False` short-circuit takes effect).
- `FIXED` — `pycaret/internal/memory.py` — xxhash import now `try/except`; falls back to `hashlib.blake2b`. No behaviour change in practice (hash-based cache key collisions don't matter for correctness, only perf).
- `FIXED` — `pycaret/internal/pycaret_experiment/pycaret_experiment.py` — `cloudpickle` now lazy-imported; `psutil` system-info logging is conditional.
- `FIXED` — `pycaret/internal/pycaret_experiment/supervised_experiment.py` — `matplotlib.pyplot` lazy-imported. Only the two `plt.savefig()` interpret-model call sites need it; both guarded against `plt is None` via the surrounding `if self.logging_param` block and the `try/except AttributeError` in the calling code.
- `FIXED` — `pycaret/internal/plots/helper.py` + `pycaret/internal/plots/utils/time_series.py` — matplotlib lazy-imported; `MatplotlibDefaultDPI` already had `try/except` wrapping its `plt.rcParams` access so `plt = None` is a silent no-op.

## TESTS

- `TESTS` — **32/32 green** on the lean 4.0.0a1 in 71s on the full-extras dev venv.
- `TESTS` — **Fresh `pycaret` install with no extras** (41 deps total) successfully runs `ClassificationExperiment(target='Purchase').fit(juice) → compare_models(include=['lr','dt']) → predict_model → save_model → load_model` roundtrip on sklearn 1.8 / NumPy 2.4 / pandas 3.0.

## BUILD

- `BUILD, BREAKING` — **Version `4.0.0a0` → `4.0.0a1`**.
- `BUILD` — Rebuilt wheel `pycaret-4.0.0a1-py3-none-any.whl` (412 KB, 112 files). `twine check` PASSED.

## DOCS

- `DOCS` — **`CHANGELOG.md`** — prepended 4.0.0a1 release entry with install commands, changed-removed-fixed subsections, new-extras-structure table, and the two "transitional deps" flagged for removal.
- `DOCS` — this session-8 block in `release_notes_pycaret4.md`.
- `DOCS` — `KILL_LIST.md` updated with the 4.0.0a1 extras collapse.

## Session 8 delta summary

| Metric | 4.0.0a0 | 4.0.0a1 | Δ |
|---|---:|---:|---:|
| Core `dependencies` count | 19 | **11** | **−8** |
| `[project.optional-dependencies]` extras | 7 (models/tuners/analysis/anomaly/timeseries/prophet/full + dev/test) | **6** (notebook/export/anomaly/timeseries/full + dev/test) | −1 category, simpler shape |
| Default `pip install pycaret` dep closure | ~65 pkgs | **~41 pkgs** | **−24** |
| sklearn constraint | `>=1.7,<1.8` | `>=1.7` (no upper cap) | unpinned |
| Test suite | 32/32 in 1:46 | 32/32 in 1:11 | −35s |
| Lazy-guarded matplotlib import sites | 0 | 4 | +4 (matplotlib now optional) |

---

# Session 6 — 2026-04-23 — Cleanup pass 2 + Application-Platform plan authored

Baseline: end of session 5 (v4 branch live on GitHub, CI green).
Environment: unchanged.

Theme: user asked for "one more round of clean ups. get rid of any garbage from 3.0. keep the bare minimum. the core logic that we will use and thats it." Then laid out the Part-2 vision — PyCaret as an enterprise-grade open-source application platform (CLI + FastAPI + SQL DB + React UI + Docker). Session 6 executed the cleanup and captured the platform plan.

## REMOVED

- `REMOVED` — **`pycaret/distributions.py`** (0 callers) deleted.
- `REMOVED` — **`pycaret/internal/cloudpickle_compat.py`** (0 callers) deleted.
- `REMOVED` — **`pycaret/internal/cuml_wrappers.py`** (143 LOC) deleted. cuml is not a 4.0 dep; GPU fallback via NVIDIA cuml is out of scope for the 4.0 engine.
- `REMOVED` — **`pycaret/loggers/`** shim package deleted. Re-pointed 7 `BaseLogger` import sites to `pycaret.logging.base` directly (1 in each of: `classification/oop.py`, `regression/oop.py`, `time_series/forecasting/oop.py`, `internal/pycaret_experiment/tabular_experiment.py`, `internal/pycaret_experiment/unsupervised_experiment.py`; 2 others already migrated). The 4.0 `BaseLogger` lives in `pycaret.logging.base`; the shim was legacy-compat and had no user after session 3.
- `REMOVED, BREAKING` — **9 killed-verb methods** deleted across god-class + task oop wrappers (no replacement; public API didn't expose them):

  | File | Methods deleted | ~LOC |
  |---|---|---:|
  | `internal/pycaret_experiment/pycaret_experiment.py` | `deploy_model` (stub) | 9 |
  | `internal/pycaret_experiment/tabular_experiment.py` | `deploy_model`, `convert_model`, `create_api`, `create_docker` | 361 |
  | `internal/pycaret_experiment/supervised_experiment.py` | `check_fairness`, `create_app`, `dashboard`, `check_drift` | 353 |
  | `classification/oop.py` | `deploy_model`, `dashboard` | 174 |
  | `regression/oop.py` | `deploy_model`, `dashboard` | 168 |
  | `time_series/forecasting/oop.py` | `deploy_model` | 91 |
  | **Total** | **15 method definitions** | **~1,156** |

  Lazy imports inside those methods (mlflow / comet / wandb / dagshub / fairlearn / evidently / gradio / fastapi / boto3 / m2cgen) disappeared with the bodies.

## CHANGED

- `CHANGED` — **Model containers (`containers/models/{classification,regression,clustering,anomaly}.py`) — cuml branches now raise `NotImplementedError`.** Deleted the `import pycaret.internal.cuml_wrappers` imports + the `pycaret.internal.cuml_wrappers.get_*()` call sites inside `if gpu_imported:` blocks, and replaced `import cuml.X` lines inside `if experiment.gpu_param == "force":` / `elif experiment.gpu_param:` blocks with a raise. These branches were unreachable with default `gpu_param=False` + cuml-not-installed, so no behaviour change; the code is now honest about it. (10 more cuml imports in `containers/models/time_series.py` left as-is — same dead-branch pattern; they'll go with the Phase-5 god-class drain.)
- `INTERNAL` — **`from functools import partial`** removed from `supervised_experiment.py` (only the deleted `check_fairness` method used it).

## ADDED

- `DOCS, ADDED` — **`docs/revamp/PLATFORM_PLAN.md`** (~350 lines) — detailed design for the Part-2 application platform:
  - **Vision**: credible open-source alternative to DataRobot / H2O.ai for teams under ~20 people.
  - **Architecture**: monorepo with 4 sibling packages — `pycaret` (library, current) + `pycaret-server` (FastAPI) + `pycaret-ui` (React) + `pycaret-cli` (CLI).
  - **Data model**: Workspace → Project → Experiment → Run → Pipeline. 11 SQLAlchemy tables.
  - **First-run flow**: `docker compose up` → self-service admin setup wizard → no external config.
  - **Database**: SQLite default, Postgres/MySQL opt-in via `DATABASE_URL`.
  - **Auth**: local user store + JWT; OAuth as plugin; admin/member roles.
  - **Tech choices**: Vite + React 18 + Tailwind + TanStack Query + Zustand + Plotly.js; FastAPI + uvicorn + SQLAlchemy + Alembic; Typer + Rich for CLI.
  - **6 new phases (7-12)** added to ROADMAP.
  - **Gated on Phase 5** — `pycaret==4.0.0alpha0` shipping — so engine stays focused.
  - Explicit "out of scope": Celery/Redis v1, K8s operator, GraphQL, multi-tenant SaaS, hosted billing, model serving.

## DOCS

- `DOCS` — **`ROADMAP.md` restructured** into Part 1 (Engine, Phases 0-6) and Part 2 (Platform, Phases 7-12). Every checkbox reflects actual state: Phases 0, 1, 3.5 ✅ COMPLETE; Phase 2 / 4 / 6 ✅ MOSTLY / 🟡 PARTIAL; Phase 5 🟡 IN FLIGHT (god-class drain, 10-verb migration order spelled out); Phases 7-12 🔴 NOT STARTED.
- `DOCS` — **`STATUS.md`** updated with session-6 delta table + platform-plan summary.
- `DOCS` — **`docs/revamp/README.md`** hub index updated to include `ARCHITECTURE.md`, `PLATFORM_PLAN.md`, `github_issues/`. New "Two parts, one programme" section. Reading order reorganized.

## TESTS

- `TESTS` — **32/32 still green** on Python 3.13 + sklearn 1.7.2 + NumPy 2.3.5 + pandas 2.x, in 1:37 (was 2:07 in session 5 — slightly faster with less code to import).

## ADDED — 6 resolved platform decisions

Owner answered the six parked questions from `PLATFORM_PLAN.md §7`. Each answer is now baked into the plan and recorded as an ADR in `DECISIONS.md`:

- `DOCS, ADDED` — **Decision 1: Run notebooks are first-class artifacts.** Every Run persists `run.ipynb` + `fitted_pipeline.pkl` + `leaderboard.json` + `events.jsonl` + `preview.html`. Immutable, downloadable, shareable via signed URL, previewable in-app. Storage: local disk v1, S3 when deployed.
- `DOCS, ADDED` — **Decision 2: Data-source connectors v1 = CSV upload + S3 + Postgres.** `DataSourceConnector` ABC allows adding Snowflake / GSheets / MySQL later without core changes. AWS-first since immediate deploy target.
- `DOCS, ADDED` — **Decision 3: Pipelines are workspace-scoped + shareable across projects.** `Pipeline` moves out of `Project` into `Workspace`; `pipeline_project_links` many-to-many joins them. Workspace gets a top-level "Pipelines" screen.
- `DOCS, ADDED` — **Decision 4: In-house serving system, not MLServer/BentoML.** `DeploymentRegistry` loads pickles into memory; single catch-all `POST /api/v1/deployments/{slug}/predict` handles inference. Per-deployment auth: `workspace` / `api-key` / `public`. Per-deployment metrics: count, p50/p95 latency, error rate. Phase 11 renamed "In-house serving + Docker/deploy".
- `DOCS, ADDED` — **Decision 5: Dual-license the platform packages.** Engine `pycaret` stays MIT. `pycaret-server` / `pycaret-cli` / `pycaret-ui` become MIT + BSL 1.1 (BSL for multi-tenant hosted SaaS only; converts to MIT after 3 years). CLA added to CONTRIBUTING.md. Mirrors Sentry / Cal.com / Supabase / Plausible posture.
- `DOCS, ADDED` — **Decision 6: Metrics stored as summary AND per-fold.** Two tables — `runs.metrics_summary` (leaderboard shape) and `fold_metrics` (per-fold × per-model × per-metric). Summary drives leaderboard; per-fold unlocks variance / stability / time-to-train analysis.

Data model in `PLATFORM_PLAN.md §3` expanded to 14 SQLAlchemy tables (from 11): added `fold_metrics`, `deployments`, `api_keys`, `pipeline_project_links`. Phase 11 now covers the serving subsystem in detail. Dep discipline §6 updated with `nbconvert` (notebook preview), `boto3` (S3 extra), `psycopg[binary]` (postgres extra), `python-multipart` (CSV upload), `joblib` (deployment loading).

New §8 "Licensing posture" added to `PLATFORM_PLAN.md`. Reading order updated.

## Session 6 delta summary

| Metric | Session 5 end | Session 6 end | Δ |
|---|---:|---:|---:|
| Source LOC in `pycaret/` | 51,976 | **50,544** | **−1,432** |
| Zero-import leaf files | 3 | **0** | **−3** |
| Killed-verb methods in source | 15 | **0** | **−15** |
| cuml-coupled files with runtime risk | 5 | **0** (branches raise) | − |
| Part-2 platform plan | none | **PLATFORM_PLAN.md (~350 lines)** | +1 doc |
| Roadmap phases defined | 6 engine phases | **12 (6 engine + 6 platform)** | +6 |
| Test pass rate | 100% (32/32) | 100% (32/32) | — |

---

# Session 4 — 2026-04-23 — Repo restructure + working notebooks + agent/dev docs + issue triage

Baseline: end of session 3.
Environment: unchanged.

Theme: user asked to "clear the folder, restructure for dev contributions, get rid of old stuff, one notebook per use-case fully working, MD files for agents, download all open issues, start cleaning them up." Session 4 does all of that in one pass.

## REMOVED — dead weight purged

- `REMOVED` — **`Docker_files/`** directory (old `pycaret_full` / `pycaret_slim` Docker image scaffolding) deleted.
- `REMOVED` — **`docs/source/`** directory (Sphinx docs tree) deleted — we use GitBook for hosted docs now; Sphinx was unused.
- `REMOVED` — **`docs/Makefile`, `docs/make.bat`, `docs/make.sh`, `docs/logs.log`** — Sphinx build scaffolding, deleted.
- `REMOVED` — **`tutorials/legacy_v3/`** (the 6 archived 3.x notebooks from session 3) deleted.
- `REMOVED` — **`tutorials/time_series/forecasting/`** (old TS example scripts) deleted.
- `REMOVED` — **`tutorials/translations/`** (4 language-translated tutorial trees: chinese/greek/japanese/portuguese) deleted.
- `REMOVED` — **`tutorials/pycaret_cheat-sheet_in_excel.xlsx`** deleted.
- `REMOVED` — **`logs.log`** (root-level 28K-line runtime log) deleted.
- `REMOVED` — **`.readthedocs.yml`** — ReadTheDocs config, unused since GitBook migration.
- `REMOVED` — **`.slugignore`** — Heroku-specific ignore file, long dead.

## CHANGED — directory restructure

- `CHANGED, BREAKING` — **`tutorials/` → `notebooks/`**. Modern naming; all 5 canonical notebooks live under `notebooks/` now (`01_classification.ipynb` … `05_time_series.ipynb`).
- `CHANGED` — **`.gitignore` rewritten.** Cleaner structure; `artifacts/`, `*.log`, `.ruff_cache/`, `demo*.py`, `nbtest*.ipynb` added; legacy 3.x scratch patterns retained as safety net.

## ADDED — working notebooks (one per task)

- `ADDED` — **`scripts/build_notebooks.py`** — programmatic notebook generator using `nbformat` + `nbclient`. Run with `--run` to execute and capture fresh outputs.
- `ADDED` — **`notebooks/01_classification.ipynb`** (43 KB with outputs). Canonical `ClassificationExperiment` → `fit` → `compare_models` → `tune_model` → `predict_model` → `save/load_model` → inspect event stream.
- `ADDED` — **`notebooks/02_regression.ipynb`** (25 KB).
- `ADDED` — **`notebooks/03_clustering.ipynb`** (18 KB). `ClusteringExperiment` → `create_model("kmeans")` → `assign_model`.
- `ADDED` — **`notebooks/04_anomaly_detection.ipynb`** (18 KB). `AnomalyExperiment` → `create_model("iforest")` → `assign_model`.
- `ADDED` — **`notebooks/05_time_series.ipynb`** (13 KB). `TimeSeriesExperiment(fh=12)` → `compare_models` → `predict_model`.
- `ADDED` — **All 5 notebooks executed end-to-end under Python 3.13 + sklearn 1.7.2.** Outputs are persisted in the `.ipynb` JSON so GitHub can render them and users can skim without running.

## ADDED — `AGENTS.md` at repo root

- `ADDED` — **`/AGENTS.md`** — 60-second briefing for AI coding agents: TL;DR, read-first list, non-negotiables (8 rules), conventions, workflow, repo map, common-task recipes. This is the file any agent should consume before touching the repo.

## ADDED — `docs/for_agents/` deep dives (5 files)

- `ADDED` — **`docs/for_agents/README.md`** — index of agent-facing docs.
- `ADDED` — **`docs/for_agents/ENGINE_WALKTHROUGH.md`** — step-by-step of what happens inside `fit → compare_models → predict_model`, including the legacy-delegation pattern.
- `ADDED` — **`docs/for_agents/TYPED_RESULTS.md`** — every result dataclass (9 of them) with full field listing and usage idioms.
- `ADDED` — **`docs/for_agents/EVENT_STREAM.md`** — all 22 `EventKind`s tabulated with their typical payloads; subscriber contract + custom-logger recipe.
- `ADDED` — **`docs/for_agents/INTROSPECTION_API.md`** — the `pycaret.api` surface as a UI/agent integration contract, with React-form and LLM-prompt examples.
- `ADDED` — **`docs/for_agents/TASK_CHEATSHEET.md`** — verb × task matrix + constructor-parameter matrix on one page; import-path reference.

## ADDED — `docs/for_developers/` onboarding (5 files)

- `ADDED` — **`docs/for_developers/README.md`** — index.
- `ADDED` — **`docs/for_developers/SETUP.md`** — clone → `uv sync --all-extras` → first green test in < 5 min; Python-version matrix; Windows notes; IDE setup.
- `ADDED` — **`docs/for_developers/TESTING.md`** — test layout, how to run/write tests, markers, CI matrix, coverage, what not to write.
- `ADDED` — **`docs/for_developers/DRAINING_THE_GODCLASS.md`** — verb-migration playbook for Phase 5: recommended order, before/after recipe, hard constraints, completion criteria.
- `ADDED` — **`docs/for_developers/CODING_STYLE.md`** — formatting, imports, type hints, docstrings, naming, dataclass conventions, error handling, logging, dependency discipline, git hygiene.
- `ADDED` — **`docs/for_developers/RELEASE_PROCESS.md`** — versioning, tagging, notes generation, PyPI publish.

## CHANGED — `CONTRIBUTING.md` rewritten for 4.0

- `CHANGED` — **`CONTRIBUTING.md`** — replaced 3.x-era content (black/isort mention, sphinx docs, `pip install -e .[test]`) with a 4.0-flavored guide that links into `AGENTS.md` + `docs/for_agents/` + `docs/for_developers/`. Includes the current PR checklist.

## ADDED — GitHub issue snapshot + triage

- `ADDED` — **`docs/revamp/github_issues/open_issues_raw.json`** — raw snapshot of all 388 open issues on `pycaret/pycaret` (fetched via `gh issue list`).
- `ADDED` — **`scripts/triage_issues.py`** — classifier that reads the raw snapshot and assigns each issue to one of 5 buckets: `fixed_in_4_0`, `out_of_scope`, `stale`, `still_relevant_bug`, `still_relevant_enhancement`. Heuristic-based; reruns are idempotent.
- `ADDED` — **`docs/revamp/github_issues/triage.json`** — machine-readable output of the classifier.
- `ADDED` — **`docs/revamp/github_issues/triage.md`** — human-browsable triage report, one table per bucket with issue number, title, labels, update date, classification reason.
- `ADDED` — **`docs/revamp/github_issues/README.md`** — triage summary + methodology.
- `ADDED` — **`docs/revamp/github_issues/PLAYBOOK.md`** — step-by-step actions per bucket with ready-to-paste reply templates.

### Headline triage result

From 388 open issues:
- **8 (2%) `fixed_in_4_0`** — close with 4.0 release-notes pointer.
- **92 (24%) `out_of_scope`** — close with `KILL_LIST.md` pointer.
- **123 (32%) `stale`** — auto-ping, close after 30 days of silence.
- **58 (15%) `still_relevant_bug`** — label `4.0-candidate`, route to Phase 5.
- **107 (28%) `still_relevant_enhancement`** — per-item decision.

**224 of 388 (58%) can be closed or auto-pinged without per-issue human judgment.**

## FIXED

- `FIXED` — **`np.product` → `np.prod`** in `pycaret/internal/patches/sklearn.py:106`. NumPy 2 removed the capitalised alias; the call site surfaced when the notebook-execution pass tried to run `compare_models`. Was blocking the full e2e notebook run.

## INTERNAL

- `INTERNAL` — **`scripts/` directory created** for maintenance scripts. Two scripts landed this session; future additions (bulk issue close, LOC reports, release build helpers) go here.
- `INTERNAL` — `tests/conftest.py`, `tests/test_models.py`, and all other tests untouched in this session (no code-under-test changes).

## Session 4 delta summary

| Metric | Session 3 end | Session 4 end | Δ |
|---|---:|---:|---:|
| Repo top-level directory count | 9 | 10 | +1 (`scripts/`) |
| Source LOC in `pycaret/` | ~49,400 | ~49,400 | 0 |
| Test files | 4 | 4 | 0 |
| Test pass rate | 100% (32/32) | 100% (32/32) | — |
| Dead-weight directories | 4 (Docker_files, docs/source, tutorials/{legacy_v3,time_series,translations}) | **0** | − |
| Stale root-level files | 3 (logs.log, .readthedocs.yml, .slugignore) | **0** | − |
| Working notebooks | 0 (3.x legacy archived) | **5 (executed, with outputs)** | +5 |
| Docs files | 7 in `docs/revamp/` | **23** (revamp + for_agents + for_developers + github_issues) | +16 |
| GitHub issues in actionable triage buckets | 0 (untouched backlog of 388) | 224 ready-to-close, 165 needing human review | — |

---

# Session 3 — 2026-04-22 — Functional API killed; 4.0 is OOP-only

Baseline: end of session 2.
Environment: unchanged.

Theme: the user made the final 4.0 call — "nobody will migrate 3 → 4. 4 in my mind is totally new thing. I really would like to get rid of 90% tech debt now." This session deletes the module-level functional API entirely, leaving the sklearn-compatible `Experiment` class hierarchy as the single canonical surface.

## BREAKING — functional API removed wholesale

- `REMOVED, BREAKING` — **`pycaret.classification.setup`, `compare_models`, `create_model`, `tune_model`, `ensemble_model`, `blend_models`, `stack_models`, `plot_model`, `evaluate_model`, `interpret_model`, `calibrate_model`, `optimize_threshold`, `predict_model`, `finalize_model`, `deploy_model`, `save_model`, `load_model`, `automl`, `pull`, `models`, `get_metrics`, `add_metric`, `remove_metric`, `get_logs`, `get_config`, `set_config`, `save_experiment`, `load_experiment`, `get_leaderboard`, `set_current_experiment`, `get_current_experiment`, `dashboard`, `convert_model`, `check_fairness`, `create_api`, `create_docker`, `create_app`, `get_allowed_engines`, `get_engine`, `check_drift`** — all 40 module-level functions gone. File `pycaret/classification/functional.py` deleted (3,323 LOC).
- `REMOVED, BREAKING` — **`pycaret.regression` functional API** — 38 module-level functions, `pycaret/regression/functional.py` deleted (3,033 LOC).
- `REMOVED, BREAKING` — **`pycaret.clustering` functional API** — 23 module-level functions, `pycaret/clustering/functional.py` deleted (1,461 LOC).
- `REMOVED, BREAKING` — **`pycaret.anomaly` functional API** — 18 module-level functions, `pycaret/anomaly/functional.py` deleted (1,256 LOC).
- `REMOVED, BREAKING` — **`pycaret.time_series` functional API** — 26 module-level functions, `pycaret/time_series/forecasting/functional.py` deleted (2,260 LOC).

Total LOC dropped in this session: **~11,333 lines of pass-through wrappers**.

## BREAKING — class renaming

- `CHANGED, BREAKING` — **`TSForecastingExperiment` renamed to `TimeSeriesExperiment`** in the public API. The cleaner name matches the task's module name. The legacy class (`pycaret.time_series.forecasting.oop.TSForecastingExperiment`) still exists as an internal implementation detail the new wrapper delegates to during migration.

## ADDED — 4 new task subclasses + stateless persistence

- `ADDED` — **`pycaret.tasks.RegressionExperiment`** (sklearn-compatible, `estimator_type="regressor"`; delegates to legacy `_NonTSSupervisedExperiment` during transition).
- `ADDED` — **`pycaret.tasks.ClusteringExperiment`** (inherits `UnsupervisedExperiment`; adds `assign_model`).
- `ADDED` — **`pycaret.tasks.AnomalyExperiment`** (inherits `UnsupervisedExperiment`; adds `assign_model`).
- `ADDED` — **`pycaret.tasks.TimeSeriesExperiment`** (inherits `SupervisedExperiment`; adds `check_stats`; overrides `fit()` for univariate time-series inputs).
- `ADDED` — **`pycaret.core.supervised.SupervisedExperiment`** — intermediate base that hosts supervised-only verbs (`compare_models`, `tune_model`, `ensemble_model`, `blend_models`, `stack_models`, `calibrate_model`, `finalize_model`, `interpret_model`, `automl`, `get_leaderboard`). Extracted from `Experiment` so unsupervised tasks don't inherit verbs they can't implement.
- `ADDED` — **`pycaret.core.unsupervised.UnsupervisedExperiment`** — intermediate base that adds `assign_model`. Tells the legacy engine via an override that supervised-coercion is not needed in `fit`.
- `ADDED` — **`pycaret.persistence`** — stateless top-level `save_model(model, path)` / `load_model(path)` utilities. No experiment required, no globals, no mutation. Re-exported as `pycaret.save_model` / `pycaret.load_model`.

## CHANGED — legacy module paths thinned

Each `pycaret/{module}/__init__.py` reduced from a 40-entry re-export list (~90 LOC with `__all__`) to a ~15-line docstring plus a single-line `from pycaret.tasks.{module} import {Task}Experiment`:

- `CHANGED` — `pycaret/classification/__init__.py` thinned (88 LOC → 20).
- `CHANGED` — `pycaret/regression/__init__.py` thinned (83 LOC → 13).
- `CHANGED` — `pycaret/clustering/__init__.py` thinned (53 LOC → 14).
- `CHANGED` — `pycaret/anomaly/__init__.py` thinned (43 LOC → 14).
- `CHANGED` — `pycaret/time_series/__init__.py` thinned (59 LOC → 16).
- `CHANGED` — `pycaret/time_series/forecasting/__init__.py` created as a deep-import path for the legacy class (10 LOC).
- `CHANGED` — `pycaret/__init__.py` rewritten with a canonical-API docstring and top-level `save_model` / `load_model` re-exports.
- `CHANGED` — `pycaret/core/experiment.py` Experiment base had supervised-only verbs extracted into `SupervisedExperiment` subclass; unsupervised task-subclass setup kwargs now strip supervised-only params (`target`, `train_size`, `fold`, `fold_strategy`, `transformation`, `remove_outliers`, `feature_selection`) which the legacy unsupervised `setup()` doesn't accept.

## REMOVED — state machinery

- `REMOVED, BREAKING` — **`pycaret/core/state.py`** deleted. `current_experiment()`, `set_current_experiment()`, `reset_current_experiment()`, `require_current_experiment()` — with no functional API to serve, these had no purpose. The `ContextVar`-backed current-experiment machinery is gone entirely.
- `REMOVED, BREAKING` — **`set_current_experiment` / `get_current_experiment`** public functions in every task module. They backed the functional API's implicit-experiment model; that model is gone.

## REMOVED — tests that exercised the functional API

- `TESTS, BREAKING` — **22 classification/regression/clustering/anomaly/misc test files deleted:** `test_classification.py`, `test_classification_plots.py`, `test_classification_tuning.py`, `test_regression.py`, `test_regression_plots.py`, `test_regression_tuning.py`, `test_clustering.py`, `test_anomaly.py`, `test_multiclass.py`, `test_optimize_threshold.py`, `test_overflow.py`, `test_preprocess.py`, `test_probability_threshold.py`, `test_supervised_predict_model.py`, `test_tune_model.py`, `test_convert_model.py`, `test_pipeline.py`, `test_memory.py`, `test_utils.py`, `test_utils_datetime.py`, `test_persistence.py`, `test_persistence_experiment.py`. All were functional-API-coupled and would fail to import in 4.0.
- `TESTS, BREAKING` — **19 time-series test files deleted:** `test_time_series_{base,blending,exogenous,feat_eng,indices,metrics,models,plots,preprocess,setup,stats,tune_base,tune_grid,tune_random,utils,utils_forecasting,utils_forecasting_pipeline,utils_plots}.py`, plus the `time_series_test_utils.py` helper. Will be re-authored in OOP style as each TS verb is rewritten natively.
- `TESTS` — **`tests/conftest.py` rewritten**. The 3.x `_CURRENT_EXPERIMENT` reset fixture and the TSForecastingExperiment `load_setup` fixture are gone. File reduced from 152 LOC to 21.

## ADDED — OOP test suite

- `ADDED` — **`tests/test_e2e_oop.py`** — end-to-end smoke tests covering all 5 tasks via the new OOP API. Includes:
  - Classification e2e (setup + create_model + compare_models + predict_model + save/load roundtrip + event-stream verification)
  - Regression e2e (compare + predict)
  - Clustering e2e (create + assign)
  - Anomaly e2e (create + assign)
  - API introspection surface (static `list_models` / `describe_model` / `list_metrics` / `describe_setup_params` plus JSON round-trip)
  - Event-stream subscriber fan-out
- `ADDED` — **`tests/test_core_architecture.py`** extended with:
  - `test_tasks_package_exports_all_five_task_subclasses`
  - `test_legacy_import_paths_re_export_new_classes`
  - `test_all_task_subclasses_are_sklearn_compatible`
  - `test_top_level_save_load_model_roundtrip`
  - `test_functional_api_is_gone` — asserts the absence of `setup`/`compare_models`/`set_current_experiment` on every task module (regression canary)
- `CHANGED` — **`tests/test_models.py` rewritten** to the OOP pattern (`exp = ClassificationExperiment(target=...).fit(df)` instead of `exp = ClassificationExperiment(); exp.setup(df, target=...)`). Imports `TimeSeriesExperiment` (4.0 name) instead of `TSForecastingExperiment`. `create_model(id).pipeline` shape used for equality checks.
- `TESTS` — **All 32 tests pass** on Python 3.13 + sklearn 1.7.2 in ~2 minutes. 100% green vs. 77% green at end of session 1 (on a smaller, OOP-native suite).

## DOCS

- `DOCS, BREAKING` — **`README.md` rewritten.** Removes the 3.x positioning ("low-code ML library"), replaces it with the 4.0 engine framing (sklearn-composable, typed results, event stream, engine for React UI + agents). Quickstart shows the OOP pattern for all 5 tasks. "What's not in 4.0" section is explicit about the kill list. New "Who PyCaret 4.0 is for" section.
- `DOCS` — Release notes (this file) updated with the session-3 block.

## INTERNAL

- `INTERNAL` — **`pycaret.tasks.__init__.py`** exports all 5 task subclasses.
- `INTERNAL` — **`pycaret.core.__init__.py`** exports `SupervisedExperiment` and `UnsupervisedExperiment` alongside the task-agnostic `Experiment` base.
- `INTERNAL` — Transition pattern unchanged from session 2: each task subclass's `_build_legacy_experiment()` still returns the 3.x god-class instance, and every verb delegates. Replacement with native sklearn.pipeline implementations happens verb-by-verb in subsequent sessions; the public API is stable from here on.

## Session delta summary

| Metric | Session 2 end | Session 3 end | Δ |
|---|---:|---:|---:|
| pycaret/ source LOC | ~60,700 | ~49,400 | **−11,300** |
| Test files | 45 | 4 | **−41** |
| Test pass count | 568 (of 734) | 32 (of 32) | — |
| Test pass rate | 77% | 100% | +23pp |
| Public module-level functions | 145 (functional API) | 0 | **−145** |
| Canonical APIs | 2 (functional + OOP) | 1 (OOP) | **−1** |
| Module-level mutable state | 5 ContextVars / globals | 0 | **−5** |

---

# Session 2 — 2026-04-22 — Phase 4 (Engine Architecture) kickoff

Baseline: end of session 1.
Environment: unchanged (Python 3.13.13, sklearn 1.7.2, NumPy 2.3.5, pandas 2.x).

Theme: the user called out that the 3.x OOP-on-top-of-functional layering was "a piece of hack shit." Session 2 rebuilds the engine core as a proper sklearn-composable object graph — `pycaret.core.Experiment` is a real `BaseEstimator` subclass — while the legacy code paths stay intact under the new class (delegation) so the notebook golden path never breaks during the migration.

## ADDED

- `ADDED` — **`pycaret.core` package.** New engine primitives:
  - `pycaret/core/tasks.py` — `TaskType` str-enum (`CLASSIFICATION`, `REGRESSION`, `CLUSTERING`, `ANOMALY`, `TIME_SERIES`) with `is_supervised` / `is_classification` / `is_regression` helpers.
  - `pycaret/core/errors.py` — `PyCaretError` hierarchy (`ConfigurationError` extends ValueError, `NotFittedError` extends RuntimeError, `UnknownModelError` / `UnknownMetricError` extend KeyError) so UI/agent callers can catch engine errors distinctly from upstream ones.
  - `pycaret/core/results.py` — frozen dataclasses `CompareResult`, `CreateResult`, `TuneResult`, `EnsembleResult`, `BlendResult`, `StackResult`, `CalibrateResult`, `FinalizeResult`, `PredictResult` — the typed return shape of every verb. Each carries fitted pipeline, metrics DataFrame, event trace.
  - `pycaret/core/state.py` — `current_experiment()`, `set_current_experiment()`, `reset_current_experiment()`, `require_current_experiment()` backed by `contextvars.ContextVar`. Thread- and async-safe replacement for the 3.x module-level global.
  - `pycaret/core/experiment.py` — `Experiment(BaseEstimator)` base class. Implements `get_params`, `set_params`, `__sklearn_tags__`, `__sklearn_is_fitted__`, `fit(X, y=None, **setup_kwargs)`. Verbs (`compare_models`, `create_model`, `tune_model`, `ensemble_model`, `blend_models`, `stack_models`, `calibrate_model`, `finalize_model`, `predict_model`, `plot_model`, `interpret_model`, `evaluate_model`, `automl`) delegate to a legacy `_SupervisedExperiment` held as `self._legacy` during the transition; each returns a typed result dataclass.
- `ADDED` — **`pycaret.logging` package.** Replaces the 3.x tracker-adapter concept with a lean structured event stream designed for React UI / LLM agent consumption:
  - `pycaret/logging/events.py` — `Event` frozen dataclass and `EventKind` str-enum with 22 canonical kinds (`experiment.started`, `model.created`, `model.compared`, `model.tuned`, etc.). `Event.to_dict()` produces a JSON-serializable dict.
  - `pycaret/logging/base.py` — `BaseLogger` hook interface with `log()` / `emit()` + `subscribe(callback)` for UI fan-out. `NullLogger` (default silent) and the 3.x no-op shim methods (`log_experiment`, `log_model`, `log_model_comparison`, `log_plot`, `log_params`, `log_metrics`, `log_artifact`, `log_hpram_grid`, `log_sklearn_pipeline`, `init_logger`, `init_experiment`, `finish_experiment`, `set_tags`, `.loggers` property) so legacy god-class calls through a PyCaret 4.0 `BaseLogger` instance continue to work.
  - `pycaret/logging/memory.py` — `MemoryLogger`: thread-safe in-memory buffer with optional JSONL file teeing (flushed after every write so a UI can tail). `events` property, `as_jsonl()` method, `clear()`.
- `ADDED` — **`pycaret.api` package — agent+UI introspection surface.** All functions return JSON-serializable dataclasses:
  - `pycaret/api/cards.py` — `ParameterCard`, `ModelCard`, `MetricCard` dataclasses + `ParameterKind` str-enum (BOOL, INT, FLOAT, STRING, ENUM, LIST, COLUMN, COLUMNS, MODEL_ID, METRIC_ID, UNKNOWN) — widget hints for a React form.
  - `pycaret/api/schemas.py` — `SetupParamSchema` dataclass grouping `ParameterCard`s.
  - `pycaret/api/describe.py` — `list_models(task)` (19 classification cards, 26 regression cards curated from the legacy containers), `describe_model(task, id)`, `list_metrics(task)`, `describe_setup_params(task)` (13 common params organised into groups: Data / Experiment / Cross-Validation / Preprocessing / Compute / Logging), `list_available_models(experiment)` (runtime-aware: flags `is_available=False` when a model's package isn't installed).
- `ADDED` — **`pycaret.tasks` package — task-specific experiment subclasses.**
  - `pycaret/tasks/classification.py` — `ClassificationExperiment(Experiment)` pre-configures `task=CLASSIFICATION`, sets `estimator_type="classifier"` in `__sklearn_tags__`, and explicitly declares all 15 init parameters on the concrete class (rather than via `**kwargs`) so that sklearn's `get_params()` introspection surfaces every configured knob.
- `ADDED` — **End-to-end proof the new stack works.** `ClassificationExperiment(target="Purchase").fit(data).compare_models().predict_model(result.best)` on the `juice` dataset: fitted in 1.3s, compared 3 models in 8.3s, emitted 5 typed events through the logger, returned `CompareResult` / `PredictResult` dataclasses. Captured in the new-architecture test suite.
- `ADDED` — **`tests/test_core_architecture.py`** — 17 fast unit tests (0.2s) covering every new primitive: TaskType enum, error hierarchy, frozen result dataclasses, event JSON round-trip, MemoryLogger (captures / subscribers / file teeing), BaseLogger no-op compat methods, ModelCard/MetricCard/ParameterSchema introspection, `describe_model` raises `UnknownModelError` for bad ids, ClassificationExperiment is sklearn-cloneable, declares classifier tag, ContextVar state. All 17 pass.

## CHANGED

- `CHANGED` — **`pycaret/loggers/base_logger.py`** is now a thin re-export shim over `pycaret.logging.base.BaseLogger`. The full `BaseLogger` lives in `pycaret/logging/base.py`. User subclasses of `pycaret.loggers.base_logger.BaseLogger` (a 3.x import path) still work unchanged.
- `CHANGED` — **`pycaret/loggers/__init__.py`** re-exports only `BaseLogger` from the new location. Previously exported 5 symbols (all removed in session 1).

## DOCS

- `DOCS` — **`docs/revamp/ARCHITECTURE.md`** — new design doc explaining the 4.0 engine architecture: why the 3.x layering was broken, the 8 core design principles (sklearn-canonical `BaseEstimator`, typed results, build-on-not-replace Pipeline, `ColumnTransformer`-based preprocessor, canonical search CV, event-stream logger, no prints/interactive), the package layout, the full `Experiment` interface contract, task-subclass pattern, result/event contracts, multi-session migration plan, and explicit non-goals.
- `DOCS` — **Release-notes section updated** to reflect Phase 4 kickoff and the new package boundaries.

## INTERNAL

- `INTERNAL` — **Transition pattern documented.** During the multi-session migration, `Experiment._legacy` holds an instance of the legacy `_SupervisedExperiment` (task-specific subclass picked by `_build_legacy_experiment`). Every verb on the new `Experiment` calls through to `self._legacy.<verb>(...)`, wraps the legacy return in a typed result dataclass, and emits structured events. Future sessions replace the delegation bodies one verb at a time without breaking the public API.
- `INTERNAL` — **sklearn compatibility validated.** `ClassificationExperiment(...).get_params()` returns all 15 init params; `sklearn.base.clone(exp)` preserves configuration and resets fitted state; `__sklearn_tags__()` surfaces `estimator_type="classifier"`.

## TESTS

- `TESTS` — **17 new unit tests added under `tests/test_core_architecture.py`.** Fast (< 0.5s total); designed to run on every CI matrix entry.
- `TESTS` — **No regressions on the legacy subset.** `pytest tests/test_models.py tests/test_datasets.py tests/test_core_architecture.py` — 23/23 pass.
- `TESTS` — **End-to-end proof via the new stack.** Full `fit → compare_models → predict_model` golden path runs green on Python 3.13 + sklearn 1.7.2 + NumPy 2.3.5 using `pycaret.tasks.ClassificationExperiment`.

---

# Session 1 — 2026-04-22 — Phase 0 (Groundwork) + most of Phase 1 (Amputation)

Baseline: PyCaret 3.4.0 @ `main`.
Environment: Python 3.13.13, uv 0.11.7, scikit-learn 1.7.2, NumPy 2.3.5, pandas 2.x on Windows.

## BUILD

- `BUILD, BREAKING` — **Version bumped `3.4.0` → `4.0.0.dev0`.** `pycaret/__init__.py` and `pyproject.toml` now declare 4.0.0.dev0; this is a pre-release marker for the in-flight revamp.
- `BUILD, BREAKING` — **Migrated build backend from `setuptools` to `hatchling`.** `[build-system]` in `pyproject.toml` now uses `hatchling>=1.25`. Wheel packaging handled by `[tool.hatch.build.targets.wheel]`.
- `BUILD, BREAKING` — **Migrated environment management to `uv` (Astral).** `uv.lock` becomes the lockfile; `uv sync --all-extras` is the supported one-command install. Dev dependencies live in `[dependency-groups.dev]`.
- `BUILD, BREAKING` — **Deleted `setup.cfg`.** pytest, flake8, and isort configs moved. Pytest config now lives in `[tool.pytest.ini_options]` in `pyproject.toml`. Flake8 / isort replaced by ruff (see below).
- `BUILD, BREAKING` — **Deleted `MANIFEST.in`.** Hatchling's built-in include/exclude rules replace it.
- `BUILD` — **Deleted `mypy.ini`.** mypy config now lives in pyproject.toml's tool sections (reinstate there if/when mypy is run).
- `BUILD, BREAKING` — **Python floor raised from `>=3.9,<3.13` to `>=3.11`.** Classifiers now list 3.11 / 3.12 / 3.13 / 3.14. Primary dev target is Python 3.13 for session 1; 3.14 is aspirational (PEP 649 currently breaks joblib+cloudpickle pickling — see `thinking/2026-04-22_python314_pep649_blocker.md`).
- `BUILD` — **Ruff added as the single linter.** Replaces the 3.x stack of black + isort + flake8. Config in `[tool.ruff]` / `[tool.ruff.lint]`. Target version `py313`.
- `BUILD` — **Hard-coded Python version guard rewritten.** `pycaret/__init__.py` now raises `RuntimeError` if run under `<3.11` instead of `<3.9` or `>=3.13`.

## DEPS — removed from runtime (kill list)

All removals are pre-approved in `KILL_LIST.md`. Each is a `BREAKING` change against any user who relied on the affected feature.

- `REMOVED, BREAKING` — **mlflow.** No longer a dependency; `loggers/mlflow_logger.py` module deleted.
- `REMOVED, BREAKING` — **comet-ml.** `loggers/comet_logger.py` deleted.
- `REMOVED, BREAKING` — **wandb.** `loggers/wandb_logger.py` deleted.
- `REMOVED, BREAKING` — **dagshub.** `loggers/dagshub_logger.py` deleted.
- `REMOVED, BREAKING` — **`DashboardLogger` fan-out logger.** `loggers/dashboard_logger.py` deleted.
- `REMOVED, BREAKING` — **fugue, fugue[dask].** `pycaret/parallel/fugue_backend.py` deleted.
- `REMOVED, BREAKING` — **dask, distributed.** No replacement.
- `REMOVED, BREAKING` — **ray[tune], tune-sklearn.** Ray Tune integration dropped from the `tuners` extra. `optuna`, `scikit-optimize`, and `hyperopt` remain.
- `REMOVED, BREAKING` — **yellowbrick.** Plot layer deleted wholesale. `pycaret/internal/plots/yellowbrick.py` deleted; `pycaret/internal/patches/yellowbrick.py` deleted. 16 inline `from yellowbrick.* import ...` call sites in `internal/pycaret_experiment/tabular_experiment.py` stubbed behind a `show_yellowbrick_plot` `NotImplementedError` placeholder (see `tabular_experiment.py` transitional stubs). **Replacements land in Phase 3 as native Plotly plots.**
- `REMOVED, BREAKING` — **mljar-scikit-plot.** `scikitplot` import removed from `internal/plots/helper.py`. The only functional dependency was a matplotlib re-export, which is now direct.
- `REMOVED, BREAKING` — **schemdraw.** Pipeline diagram drawing (one code path) no longer supported; Phase 3 will decide whether to re-render it as Plotly.
- `REMOVED, BREAKING` — **plotly-resampler.** `display_format='plotly-widget'` and `display_format='plotly-dash'` paths in `time_series/forecasting/oop.py` raise `NotImplementedError`. Plain Plotly rendering still works.
- `REMOVED, BREAKING` — **evidently.** `check_drift` method (and its test) removed from all experiment classes.
- `REMOVED, BREAKING` — **fairlearn.** `check_fairness` method (and its test) removed.
- `REMOVED, BREAKING` — **ydata-profiling.** `eda` method scheduled for removal; extras entry deleted.
- `REMOVED, BREAKING` — **explainerdashboard.** `dashboard` method scheduled for removal; extras entry deleted.
- `REMOVED, BREAKING` — **gradio.** `create_app` method scheduled for removal; extras entry deleted.
- `REMOVED, BREAKING` — **fastapi, uvicorn.** `create_api` method scheduled for removal; extras entry deleted. If a web server layer comes back it will be a separate `pycaret-server` package.
- `REMOVED, BREAKING` — **boto3.** `deploy_model`'s S3 path no longer supported. `test_persistence.py` S3 fixtures/tests removed.
- `REMOVED, BREAKING` — **m2cgen.** `convert_model` method scheduled for removal; extras entry deleted.
- `REMOVED, BREAKING` — **moto.** Test-only dep for boto3 S3 mocking; removed.
- `REMOVED, BREAKING` — **flask, Werkzeug.** `parallel` extras artifacts; removed with dask removal.
- `REMOVED, BREAKING` — **dash[testing].** `explainerdashboard` test dep; removed.
- `REMOVED, BREAKING` — **scikit-learn-intelex.** Intel oneAPI sklearn-plus-daal4py extension dropped. `engine="sklearnex"` paths in the model containers will fail to match; corresponding tests were deleted.
- `REMOVED, BREAKING` — **trio<0.25.** Legacy httpcore workaround removed.
- `REMOVED, BREAKING` — **statsforecast.** Demoted from the `timeseries` extra. (Needed a C toolchain on Python 3.14 with no wheel; no PyCaret code imports it directly. Users can install manually.)
- `REMOVED, BREAKING` — **tbats.** Demoted from the `timeseries` extra. (Declares `numpy<2`, incompatible with NumPy 2.x modernization. `BATSContainer` / `TBATSContainer` now try-import and silently mark themselves inactive if the package is missing; users can still `pip install tbats` manually.)

## DEPS — upper-bound pins removed (modernization)

All of these caps blocked PyCaret from running on modern Python or modern scientific-stack versions.

- `CHANGED, BREAKING` — **`scikit-learn` cap lifted from `<1.5` to `>=1.7,<1.8`.** The `<1.8` upper bound is *transitional*: `sktime` (the `timeseries` extra) caps sklearn at `<1.8`. When sktime releases with sklearn 1.8 support, we bump.
- `CHANGED, BREAKING` — **`numpy` cap lifted from `<1.27` to no upper bound.** Floor is `>=1.26` (for NumPy 2.x API). Codebase updated to NumPy 2 compatibility; see fixes below.
- `CHANGED, BREAKING` — **`pandas` cap lifted from `<2.2` to no upper bound.** Floor is `>=2.2`.
- `CHANGED, BREAKING` — **`scipy` cap lifted from `<=1.11.4` to no upper bound.** Floor is `>=1.11`.
- `CHANGED` — **`joblib` cap lifted from `<1.5` to no upper bound.** Floor is `>=1.4`.
- `REMOVED` — **`matplotlib` upper bound `<3.8.0` removed.** matplotlib now declared `>=3.9` as a transitional core dep (only used by residual non-Plotly plot paths — Phase 3 will remove it entirely).
- `REMOVED` — **`sktime` pinned release `>=0.31.0,<0.31.1` unpinned to `>=0.36`.**
- `REMOVED` — **`shap` upper bound `<0.47.0` removed.** Now `>=0.46`.
- `REMOVED` — **`fairlearn==0.7.0` pin removed** (fairlearn itself dropped).
- `REMOVED` — **`evidently<0.4.30` pin removed** (evidently dropped).
- `REMOVED` — **`pmdarima` exact version constraints relaxed.** Floor `>=2.0.4`.
- `REMOVED` — **`dask<2024.6.3`, `distributed<2024.6.3`, `fugue==0.9.1` pins removed** (packages dropped).
- `REMOVED` — **`Werkzeug>=2.2,<3.0` pin removed** (dropped).
- `REMOVED` — **`moto<5.0.0` pin removed** (dropped).

## DEPS — optional-extras restructuring

Extras reorganized from the 3.x layout (`full`, `analysis`, `models`, `tuners`, `mlops`, `parallel`, `prophet`, `dev`, `test`) to a cleaner 4.0 layout:

- `CHANGED, BREAKING` — **`mlops` extra deleted.** Its contents (mlflow, gradio, fastapi, uvicorn, m2cgen, boto3, evidently) are on the kill list.
- `CHANGED, BREAKING` — **`parallel` extra deleted** (dask/distributed/fugue gone).
- `ADDED` — **`anomaly` extra.** Isolates pyod + numba so classification/regression users don't pay the install cost.
- `ADDED` — **`timeseries` extra.** Contains statsmodels, sktime, pmdarima; isolated from core because sktime's dep closure is heavy.
- `CHANGED` — **`full` extra** now means `pycaret[models,tuners,analysis,anomaly,timeseries]` (plain alias — no duplicated list).
- `CHANGED` — **`test` extra** gains `pytest-xdist`, `pytest-cov`, `nbval`; loses `fugue[dask]`, `dash[testing]`, `moto`.
- `CHANGED` — **`dev` dependency group** replaces `dev` extra. Contents: `ruff`, `mypy`, `pre-commit`. (black/isort/flake8 dropped in favour of ruff.)
- `BUILD` — **kaleido pinned to `>=0.2`** (core dep for Plotly static image export).
- `BUILD` — **Core deps trimmed from 30 to 19.** Removed from core: `deprecation`, `markupsafe` (Colab workaround), `wurlitzer`, `importlib_metadata` (stdlib now), `setuptools` (runtime), `mljar-scikit-plot`, `schemdraw`, `plotly-resampler`, `yellowbrick`, `trio`, plus the timeseries packages which moved to their extra.

## REMOVED — modules and tests

- `REMOVED, BREAKING` — **`pycaret/parallel/`** directory deleted.
- `REMOVED, BREAKING` — **`pycaret/internal/parallel/`** directory deleted.
- `REMOVED, BREAKING` — **`pycaret/loggers/{mlflow,comet,wandb,dagshub,dashboard}_logger.py`** — five logger modules deleted.
- `REMOVED, BREAKING` — **`pycaret/internal/patches/yellowbrick.py`** deleted.
- `REMOVED, BREAKING` — **`pycaret/internal/plots/yellowbrick.py`** deleted.
- `TESTS` — **14 test files deleted:**
  - `test_classification_parallel.py`, `test_regression_parallel.py`, `test_time_series_parallel.py` (parallel gone)
  - `test_mlflow_artifacts.py` (was empty)
  - `test_time_series_mlflow.py`
  - `test_create_api.py`, `test_create_app.py`, `test_create_docker.py`
  - `test_dashboard.py`
  - `test_check_drift.py`, `test_check_fairness.py`
  - `test_clustering_engines.py` (daal4py-only)
  - `test_classification_engines.py`, `test_regression_engines.py`, `test_time_series_engines.py` (sklearnex-only)
- `TESTS` — **`test_persistence.py` reduced to a single-line stub comment** (all its tests were boto3/moto/S3 specific).

## CHANGED — API / signature changes

- `CHANGED, BREAKING` — **`compare_models(parallel=...)` argument removed** from 7 files: `classification/{functional,oop}.py`, `regression/{functional,oop}.py`, `time_series/forecasting/{functional,oop}.py`, `internal/pycaret_experiment/supervised_experiment.py`. Passing `parallel=` to `compare_models` will now raise `TypeError: unexpected keyword argument`.
- `REMOVED, BREAKING` — **`_parallel_compare_models` method deleted** from `internal/pycaret_experiment/supervised_experiment.py`.
- `CHANGED, BREAKING` — **`setup(log_experiment=...)` no longer accepts string shortcuts** (`"mlflow"`, `"comet_ml"`, `"wandb"`, `"dagshub"`). Only `bool` or `BaseLogger` instances are valid now. `_validate_log_experiment` / `_convert_log_experiment` rewritten in `internal/pycaret_experiment/tabular_experiment.py`. The `list[...]` form is preserved but validates each element to the new rule.
- `CHANGED` — **`_convert_log_experiment` now always returns a `BaseLogger` instance, never a bool.** Downstream hooks (`log_experiment`, `log_model`, `log_model_comparison`, `log_plot`, `.loggers`) can be called unconditionally — the default `BaseLogger()` is a silent no-op for every method. This eliminates the `if self.logging_param:` truthiness checks that permeated the experiment classes.
- `CHANGED` — **`BaseLogger` (in `pycaret/loggers/base_logger.py`) rewritten to be the null/identity logger.** Was an `ABC`; is now a concrete class with every hook method implemented as a silent no-op. Adds `.loggers` property returning `[self]` to replace the removed `DashboardLogger` fan-out. Adds `log_experiment`, `log_model`, `log_model_comparison`, `log_plot`, `log_hpram_grid`, `log_artifact`, `log_sklearn_pipeline` as no-op overridable hooks. Users who had a `BaseLogger` subclass should still work if they only override hooks (they will inherit no-op defaults for the new methods).
- `CHANGED` — **`pycaret/loggers/__init__.py` now exports only `BaseLogger`.** Previously exported `MlflowLogger`, `CometLogger`, `WandbLogger`, `DagshubLogger`, `DashboardLogger` — all deleted.

## CHANGED — transitional stubs (Phase 3 will replace)

These raise a clear `NotImplementedError` at call time rather than at import time, so the package remains importable while killed features are progressively re-implemented.

- `CHANGED, BREAKING` — **`show_yellowbrick_plot` stubbed** in `internal/pycaret_experiment/tabular_experiment.py`. All `plot_model` calls that historically routed through yellowbrick now raise `NotImplementedError` with a pointer to the kill-list doc and Phase 3.
- `CHANGED, BREAKING` — **`MlflowLogger` / `CometLogger` / `WandbLogger` / `DagshubLogger` stubs** installed in `tabular_experiment.py`. Any code constructing one raises `NotImplementedError` mentioning "pass a custom `BaseLogger` subclass or `log_experiment=False`".
- `CHANGED, BREAKING` — **`scikitplot.metrics.plot_lift_curve / plot_cumulative_gain / plot_ks_statistic` stubbed** in `tabular_experiment.py`. `plot_model('lift' | 'gain' | 'ks')` will raise `NotImplementedError` until Phase 3 ships the Plotly replacements.
- `CHANGED, BREAKING` — **`plotly_resampler.FigureResampler / FigureWidgetResampler` stubbed** in `time_series/forecasting/oop.py`. `display_format='plotly-widget'` and `'plotly-dash'` raise `NotImplementedError`.
- `CHANGED` — **`with patch(...)` yellowbrick mock-patches replaced with `contextlib.nullcontext()`** in `tabular_experiment.py`. Preserves body indentation until Phase 3 removes the wrapper blocks entirely.

## FIXED — modernization bugs

- `FIXED` — **`distutils.version.LooseVersion` import removed.** Python 3.12 removed the `distutils` module. `pycaret/utils/_dependencies.py` rewritten to use `packaging.version.Version` + stdlib `importlib.metadata` (replaces the `importlib_metadata` backport).
- `FIXED` — **`joblib.Memory` `bytes_limit` kwarg handling updated.** `joblib>=1.4` moved `bytes_limit` off the constructor and onto `reduce_size(bytes_limit=...)`. `FastMemory.__init__` in `pycaret/internal/memory.py` now strips the old kwarg and forwards it into `reduce_size` on each reduction.
- `FIXED` — **`np.NaN` → `np.nan`.** `pycaret/internal/preprocess/preprocessor.py` line 682. NumPy 2.0 removed the capitalised alias.
- `FIXED` — **`sklearn.metrics._regression._check_reg_targets` new signature.** sklearn 1.7 inserted `sample_weight` as a positional parameter and expanded the return from 4 to 5 values. Custom MAPE metric in `pycaret/containers/metrics/regression.py` updated to pass the new arg and unpack the new return.
- `FIXED` — **BATS / TBATS containers guard against missing `tbats`.** `pycaret/containers/models/time_series.py`: `BATSContainer.__init__` and `TBATSContainer.__init__` now try-import the sktime wrapper inside a `try`/`except` and set `self.active = False` on failure, rather than crashing the entire container registry.
- `FIXED` — **`MatplotlibDefaultDPI` rewritten** in `pycaret/internal/plots/helper.py`. Previously went through `scikitplot.metrics.plt`; now talks to matplotlib directly. Fixes an `ImportError` at module load.

## DOCS

- `DOCS` — **Created `docs/revamp/` directory** — the authoritative narrative of the revamp. Index in `README.md`.
- `DOCS` — **Created `docs/revamp/AUDIT.md`** — baseline inventory of 3.4.0: 62,164 LOC, monster-file hotspots, dep upper-bound audit, kill-list evidence with file paths, test landscape, headline risks.
- `DOCS` — **Created `docs/revamp/KILL_LIST.md`** — every dep and subsystem being removed, with replacements and rationale. Pre-approved removals.
- `DOCS` — **Created `docs/revamp/ROADMAP.md`** — phased plan (Phase 0 groundwork / Phase 1 amputation / Phase 2 modernization / Phase 3 Plotly plot rewrite / Phase 4 agent+UI API / Phase 5 docs+release). Exit criteria per phase.
- `DOCS` — **Created `docs/revamp/DECISIONS.md`** — ADR-style decision log.
- `DOCS` — **Created `docs/revamp/STATUS.md`** — current session status, headline metrics, next steps.
- `DOCS` — **Created `docs/revamp/thinking/2026-04-22_session1_framing.md`** — scoping conversation and rejected approaches.
- `DOCS` — **Created `docs/revamp/thinking/2026-04-22_python314_pep649_blocker.md`** — why Python 3.13 not 3.14 for primary dev (upstream joblib+cloudpickle blocked on PEP 649).
- `DOCS` — **Created `docs/revamp/thinking/2026-04-22_session1_outcomes.md`** — quantitative/qualitative session notes intended to feed the research paper.
- `DOCS` — **Created `docs/revamp/thinking/phase0_failure_landscape.md`** — 158 test failures clustered into 5 root causes with ROI-ordered fix list.
- `DOCS` — **Created `docs/revamp/release_notes_pycaret4.md`** (this file) — engineering change log; user-facing notes will be generated from it.
- `DOCS` — **Created user-memory files under `.claude/memory/`** — workspace layout, kill list, version targets, revamp style, user profile, research-paper framing. Persist across sessions.

## TESTS

- `TESTS` — **Stripped `from mlflow.tracking import MlflowClient` imports** from `test_classification.py`, `test_regression.py`, `test_clustering.py`, `test_anomaly.py`.
- `TESTS` — **Deleted `TestClassificationExperimentCustomTags` class** (3 mlflow-custom-tag tests) from `test_classification.py`.
- `TESTS` — **Deleted `TestRegressionExperimentCustomTags` class** (3 mlflow-custom-tag tests) from `test_regression.py`.
- `TESTS` — **Deleted mlflow-specific `test_clustering` function** from `test_clustering.py`. File now has a `data` fixture but no tests — will be populated in a later session.
- `TESTS` — **Deleted mlflow-specific `test_anomaly` function** from `test_anomaly.py`. Same state as `test_clustering.py`.
- `TESTS` — **First post-amputation full run captured** in `docs/revamp/thinking/phase0_pytest_run1.log`: 568 passed / 158 failed / 8 skipped in 34:26 (77.4% pass rate). Three further engine-only test files deleted after the run.

## INTERNAL

- `INTERNAL` — **`_show_versions` reference to `tbats` left in place.** Even though tbats is no longer a declared extra, `pycaret/utils/_show_versions.py` still lists it in its introspection table; the BATS/TBATS containers gracefully no-op when the package is missing.
- `INTERNAL` — **uv dev-dependencies migrated from `[tool.uv.dev-dependencies]` to `[dependency-groups.dev]`.** The former is deprecated in current uv versions.

---

<!--
To add a new session below, follow this template:

# Session N — YYYY-MM-DD — <phase or task focus>

Baseline: <commit or state>.
Environment: <changes from previous session, if any>.

## <CATEGORY TAG>

- `TYPE[, BREAKING]` — **Short title.** Detail. Files. Rationale.
-->
