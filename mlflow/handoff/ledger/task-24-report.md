# Task 24 report: drift alerts and guarded scheduled retraining

**Status:** DONE_WITH_CONCERNS (the concerns are small; see the last section)
**Branch / worktree:** `feat/studio-v2-t24` in `.worktrees/sv2-t24` (base 79af5586)
**Commits:**
- `4f483a87` feat(api): drift threshold alerts and guarded scheduled retraining
- `10da5f5d` feat(web): drift thresholds, alert log and scheduled retraining panels

## What already existed, and what I reused

| Existing piece | How I used it |
|---|---|
| `drift_monitor.py` (`run_drift_check`: PSI for numeric features, Cramer's V for categorical ones, from `prediction_logs`) | Extended it. Each feature entry now also stores an uncapped `psi`: quantile PSI for numeric features, and a new category-frequency PSI for categorical ones. After a report is written, `evaluate_drift_report` checks it against the thresholds. I removed the old status-based `drift.alert` firing (it fired on "moderate"/"severe" mean score) because threshold alerts replace it. |
| `ScheduledJob` + `scheduler.py` + `api/schedules.py` (the `drift_monitor` kind already targets a deployment) | **Thresholds live on the existing `drift_monitor` schedule's `spec`** (`psi_threshold`, `feature_thresholds`), so there is no settings table. I added a `deployment_retrain` kind with its own handler, target validation and spec validation. "Run now" reuses `POST /schedules/{id}/run-now`. |
| `webhooks.fire_event_async` + `drift.alert` event type | Drift alerts fire `drift.alert` for real. I added a `retrain.decision` event type (API whitelist + the web Webhooks page list). |
| `AlertRule` / `MetricPoint` / `monitoring/delivery.py` | **Not extended, and this was a deliberate choice.** `AlertRule` defines metric-window rules: one metric, one threshold, one destination, and no record of when it fired. Per-feature PSI thresholds don't fit that shape, and nothing in the codebase stored fired alerts. So the thresholds went onto the schedule spec, and fired alerts got a new, small `drift_alerts` record table. |
| `prediction_logs` shared with external deployments (Task 43) | The drift paths use `db.get(Deployment)` without the internal-only filter, so external deployments (hidden `status="external"` rows) get thresholds, checks and alerts unchanged. Tested end to end with scoped-key ingestion. |
| Pipeline versioning (`family_id`/`version`) + rollback (repoints `Deployment.pipeline_id`) | Promotion follows the rule "Deployments are versioned; every row points at one Pipeline". It writes a **new** `Pipeline` row (next version in the family) plus a matching `RegisteredModelVersion` when the deployment is registry-backed, then repoints the deployment. The old artifact and row are never touched, so the Versions tab and rollback keep working. |
| `execute_pipeline_spec` dispatch path (`validate_model_selection`, `run_plan_from_selection`, `dispatch_run(pipeline_spec=...)`) | A retrain dispatches exactly the way "execute pipeline" does, tagged `triggered_by="retrain_schedule"`. |
| `reconcile_run_status` | Small hook: when a `retrain_schedule` run turns terminal, its pending decision settles straight away. The next schedule tick is the fallback. |

## Backend changes

- **Models + migration** (`e70c762be3f4`, chained off `3c8f1a9d27b4`; single head verified; upgrade and downgrade tested on a fresh SQLite database):
  - `drift_alerts`: `status` is open, acknowledged or resolved. Each row stores the breached features (feature, psi, threshold), `max_psi`, `occurrences`, first and last seen, ack and resolve stamps, and a per-channel `notifications` outcome.
  - `retrain_decisions`: `status` is pending, deciding, promoted, kept, failed or skipped. Each row stores the metric, direction, margin and margin type, the current and candidate values, the candidate trial, the previous and new pipeline, the pipeline spec and its version, the dataset and its version, the reason and `decided_at`.
- **Alert semantics:** a feature breaches when PSI > its threshold (default 0.2; per-feature overrides are allowed).
  - One alert stays open, or acknowledged, while the breach persists. Each later breaching check bumps `occurrences` and does **not** re-notify.
  - A clean report resolves the alert.
  - Reports POSTed externally (CI) are evaluated too. They are accepted as `psi`, or as `score` with `kind="psi"`.
- **`pycaret_server/notifications.py`** is the notification seam:
  - `notify_drift_alert(db, alert)` always fires the webhook. Email is attempted through a registered hook, and reports `not_configured` when none is registered.
  - `notify_retrain_decision(db, decision)` does the same for `retrain.decision`.
  - It never raises.
- **`pycaret_server/retraining.py`** holds the guarded retrain logic.
  - **`start_retrain`** runs on each schedule tick:
    1. Settles any pending decisions first.
    2. Logs `skipped` if a retrain is still in flight, or if the deployment is external.
    3. Resolves the recipe: the latest **live** version of the deployed pipeline's `PipelineSpec` family, or a configured `pipeline_spec_id`.
    4. Resolves the **latest `Dataset` version** of that recipe's data source.
    5. Dispatches the run and logs a `pending` decision.
  - **`finalize_retrain_decision`** claims `pending→deciding` with a conditional UPDATE, so the run hook and a tick can never both promote.
  - **Run failed or cancelled →** `failed`, with the run error.
  - **Winner selection:** the best succeeded candidate that has metrics and an artifact. Baselines are excluded with `getattr(trial, "is_baseline", False)`.
  - **Primary metric:** the configured one, otherwise the first of Accuracy/AUC/F1/R2/MAE/RMSE/MSE that the current model reports.
  - **Direction:** MAE, MSE, RMSE, RMSLE, MAPE and Log Loss are lower-is-better.
  - **Margin:** absolute (in metric units) or relative (a fraction of the current value). The candidate is promoted only if `improvement > 0 and improvement >= required`.
  - **Missing metrics → `kept`, with a reason.** This covers the metric missing on the current model, on every candidate, or the current model having no metrics at all.
  - **Current-model metrics** are resolved through the current Pipeline's trial, so after a rollback or a previous promotion the comparison is against what is actually served.
- **New routes:**
  - `api/drift_alerts.py`:
    - `GET` and `PUT /deployments/{id}/drift-settings` (PUT is admin-only)
    - `POST /deployments/{id}/drift-check` (admin)
    - `GET /deployments/{id}/drift-alerts`
    - `GET /workspaces/{ws}/drift-alerts` (`status`, `limit`, `offset`, `total`)
    - `POST /drift-alerts/{id}/acknowledge`
  - `api/retraining.py` (all return 404 for external deployments):
    - `GET` and `PUT /deployments/{id}/retrain-settings`; GET shows the resolved recipe and dataset, current metrics, the effective metric and its direction, and a list of problems.
    - `GET /deployments/{id}/retrain-decisions` (paginated)

## Web changes

- `components/monitoring/DriftAlertsPanel.tsx`
  - **Drift thresholds card** (Card + InfoTooltip): scheduled-checks Switch, frequency Select, global PSI threshold, per-feature overrides (datalist of known features, Trash2 to remove), "Check now", "Save thresholds".
  - **`DriftAlertList`**: status filter, server-side Pagination with `clampPage`, EmptyState, Acknowledge. Each row shows breached-feature chips, how many times the alert was seen, and the notification outcome.
- `components/monitoring/RetrainingPanel.tsx`
  - **Scheduled retraining card** shows:
    - the deployed model, and "Retrains with <spec vN> on dataset version N"
    - the current metrics, with any problems listed in an amber callout
  - **Retraining settings:** frequency, primary metric ("Automatic (X)" or one of the current model's metrics), required improvement, and Absolute/Relative margin. Relative margins are entered as a percentage and stored as a fraction.
  - **"Run now"** asks for confirmation in a Dialog and calls `schedulesApi.runNow`.
  - **Decision log:** status pill, `metric current -> candidate (model)`, direction and margin, "vN replaced by vM", a "View run" link and the reason. Paginated, with an EmptyState, and it polls while a decision is pending.
- **DeploymentDetail:** the Drift tab now shows the alerts panel above the existing reports card, and there is a new **Retraining** tab.
- **DriftDashboard:** shows the workspace-wide alert list (including external deployments, labelled by name).
- **MonitorTab** (external deployments): each registered deployment has a "Drift alerts" button that opens the same panel in a Dialog.
- `endpoints.ts`/`types.ts`: `driftAlertsApi`, `retrainApi`, the new types, and the `deployment_retrain` ScheduleKind. Schedules.tsx gets a target label for it.
- Style: lucide icons only, `dark:` variants throughout, grids collapse to one column below `sm`, English copy, errors shown through `errorMessage()`.

## Tests (focused, one command at a time)

| Command | Result |
|---|---|
| `uv run --package pycaret-server pytest services/api/tests/test_drift_alerts_retraining.py -q` | **9 passed** |
| `... pytest services/api/tests/test_external_deployments.py -q` | 20 passed |
| `... pytest services/api/tests/test_session33_phase9_schedules.py -q` | 2 passed |
| `... pytest services/api/tests/test_session21.py -q -k drift` | 6 passed |
| `... pytest services/api/tests/test_session24.py -q -k "schedule or webhook"` | 5 passed |
| `alembic heads` / upgrade head / downgrade -1 on fresh SQLite | single head `e70c762be3f4`; both tables created and dropped |
| `ruff check` + `ruff format --check` on all touched Python files | clean (only the 4 new files were formatted) |
| `npm run typecheck` | clean |
| `eslint` on changed web files | clean |
| `vitest run src/components/monitoring --testTimeout=30000` | **13 passed** |
| `vitest run src/pages/tabs.test.tsx` (updated for the Retraining tab) | 3 passed |
| `vitest run DeployExportPanel.test.tsx pagination.test.tsx pageHeaders.test.tsx` | 21 passed |

The scheduler tests call `run_drift_monitor(job_id)` and `run_deployment_retrain(job_id)` directly, with no sleeps. Retrain runs are stubbed at `dispatch_run` and settled through the real `reconcile_run_status`, so no model is trained.

Retrain scenarios covered:
- promote with a new pipeline version, leaving the old artifact intact
- the next tick comparing against the promoted model and keeping it
- a lower-is-better metric with a relative margin
- an absent metric
- a skip while a retrain is in flight
- a failed run
- a dispatch error surfacing on the schedule
- a baseline trial never being chosen

The web tests ran against a temporary junction to `studio-v2/apps/web/node_modules` (identical package.json and lockfile). I removed the junction afterwards.

## Notification seam (for wiring Task 25 at merge)

`pycaret_server/notifications.py`:

- `register_email_notifier(fn)` installs the email hook, with this contract:
  - `fn(db: Session, kind: str, payload: dict) -> str`
  - `kind` is `"drift_alert"` or `"retrain_decision"`.
  - `payload` is the same JSON dict that goes to webhooks: workspace and deployment ids, alert or decision id, breached features or metric values, and the reason.
  - Return a short status such as `"sent"` or `"skipped"`. Exceptions are caught and recorded as `"failed: ..."`.
- **Fallback:** if nothing is registered, the seam looks for a callable `notify(db, kind, payload)` in `pycaret_server.email` or `pycaret_server.emails`.
- **Wiring Task 25:** either call `register_email_notifier(...)` at app startup, or export `notify` from the email module.
- The result is stored on `DriftAlert.notifications["email"]`, and the UI shows it as "Email sent" or "Email not configured".

## Release-notes text (for `docs/revamp/release_notes_pycaret4.md`, Studio v2 session)

- **ADDED** Per-deployment drift thresholds: PSI per feature (default 0.2, per-feature overrides) are checked on the deployment's `drift_monitor` schedule. A breach opens one `DriftAlert` per incident: later breaching checks update it, a clean check resolves it, and users can acknowledge it. Alerts fire the `drift.alert` webhook, and email once a mail module registers with `pycaret_server.notifications`. This works for external deployments too. New routes: `/deployments/{id}/drift-settings`, `/deployments/{id}/drift-check`, `/deployments/{id}/drift-alerts`, `/workspaces/{ws}/drift-alerts`, `/drift-alerts/{id}/acknowledge`.
- **ADDED** Guarded scheduled retraining (`deployment_retrain` schedule kind). It re-runs the deployed model's Pipeline Studio recipe (latest live version) on the latest dataset version, and promotes the best non-baseline candidate only if it beats the current model on the primary metric by the configured absolute or relative margin. Lower-is-better metrics are handled. Promotion writes a new Pipeline (and registry) version and repoints the deployment, so the previous version stays available for rollback. Every outcome (promoted / kept / failed / skipped) is stored in `retrain_decisions`, announced via the `retrain.decision` webhook, and shown in the deployment's Retraining tab. New routes: `/deployments/{id}/retrain-settings`, `/deployments/{id}/retrain-decisions`.
- **CHANGED** Computed drift reports now carry an uncapped `psi` for every feature (categorical features included). The automatic `drift.alert` webhook now fires on threshold breaches instead of on a "moderate"/"severe" mean drift score.
- **ADDED** Web: drift thresholds and alert log on the deployment Drift tab, a new Retraining tab (schedule + decision log), workspace drift alerts on the drift dashboard, and a "Drift alerts" panel for external deployments.
- **INTERNAL** Migration `e70c762be3f4` adds the `drift_alerts` and `retrain_decisions` tables.
- **TESTS** `services/api/tests/test_drift_alerts_retraining.py`; web `components/monitoring/*.test.tsx`.

## Decisions and concerns

1. **Alert model:** thresholds sit on the existing `drift_monitor` schedule spec, and fired alerts go in a new `drift_alerts` table. `AlertRule` was not extended because it has no fired-alert history and its single-metric shape doesn't fit per-feature PSI.
2. **Webhook trigger changed:** `drift.alert` used to fire on a "moderate"/"severe" mean score. It now fires on a threshold breach, once per incident. Existing subscribers will see different timing.
3. **What the comparison actually compares:** the current model's metrics are its training-time CV metrics. The candidate's are CV metrics on the newer dataset. That is the only comparison available with no holdout, and it is documented in the InfoTooltip copy.
4. **Retrain prerequisites:** retraining needs a Pipeline Studio recipe linked to the deployed pipeline, or a configured `pipeline_spec_id`, plus a dataset. Classic-experiment deployments show this in "problems", Run now is disabled, and a tick logs a `failed` decision. `pipeline_spec_id` can only be set through the API; the UI keeps the resolved recipe.
5. **Data sources:** dispatch only supports `csv_upload` data sources, which is an existing `dispatch_run` limitation. Other kinds produce a logged `failed` decision.
6. **Crash during the decision step:** if the process dies between claiming `deciding` and settling, that row stays `deciding`. It does not block later ticks: only `pending` counts as in flight.
7. **Pending decisions are not cleaned up:** a retrain run that never reaches a terminal status keeps its decision `pending`, and later ticks log "skipped: still running". There is no timeout.
8. **Line endings:** my Python patch scripts wrote CRLF into some files in the working copy. Git normalised them to LF on commit, and the committed diff is clean.

## Fix round 1

**Commit:** `408e48d8` fix(drift,retrain): trustworthy drift signal and safer retrain decisions. It sits on top of `10da5f5d`.

### Important items 1–8

1. **Binary and low-cardinality numeric features.** If the reference values of a numeric feature have at most `PSI_BINS` (10) distinct levels, the check now scores it with category-frequency PSI. Before, the deduplicated quantile edges collapsed such a feature into one bucket. Test: a 0/1 flag moving from 10% to 90% ones gives PSI > 1 and opens an alert.
2. **Minimum samples and hysteresis.**
   - **Minimum samples:** a feature needs `min_samples` values on each side before it is scored (default 200, a setting on the schedule spec). Below that it is reported as `{"kind": "insufficient_data", "psi": null, "n_reference", "n_current"}` and never scored. `drift_score` averages only the scored features.
   - **Hysteresis:** an alert opens when PSI goes above the threshold. A check counts as clean only when every scored feature is below `resolve_ratio x threshold` (default 0.8). The alert resolves after `resolve_after` consecutive clean checks (default 2). Both are settings, and the streak is stored in the new `drift_alerts.clean_streak` column.
   - **Tests:**
     - Same-distribution Gaussian traffic at exactly 200 values per side, over 6 checks, gives at most one alert and one notification, and never flaps.
     - Deterministic band test: 0.30 opens. 0.18 sits in the band, so the alert stays open. Then 0.10, then 0.25 (the same incident, so the streak resets and nobody is re-notified). Then two clean checks resolve it. Exactly one webhook fires.
     - Features below the minimum are not scored.
3. **Pinned reference window.**
   - The new `deployments.live_since` column (added to my migration `e70c762be3f4`) records when the served model went live. It is set on both deployment-create routes, on rollback, and on a retrain promotion. When it is NULL, `created_at` is used. For external deployments only an explicit `live_since` bounds the logs, because they may backfill older timestamps.
   - The reference is the first `reference_rows` logs after `live_since` (a setting, default 200). While fewer than 2× that exist, it is the older half, so it only grows until it is full. The current window is the latest 200 logs after the reference.
   - With 50–99 logs, the reference falls back to the training data of the run behind the model: CSV data source, sklearn dataset or inline rows, target column dropped, at most 5000 rows. With neither, there is no report.
   - **Tests:**
     - Sustained drift stays open over 3 more checks of purely drifted traffic (the sliding window used to self-resolve).
     - Moving `live_since` restarts the reference.
     - The training-sample fallback opens an alert with `n_reference` equal to the training rows.
4. **Reports with no PSI.** A report with no scored feature (chi2-only, `insufficient_data`, or an older format) is a no-op: the open alert, its `clean_streak` and its `occurrences` are untouched. Tested.
5. **Metric direction comes from the engine.**
   - `higher_is_better(metric, task)` reads `greater_is_better` from `pycaret.api.catalogue.metric_cards(task)`. The task comes from the experiment of the run behind the deployment.
   - `KNOWN_LOWER_IS_BETTER` can only make a metric lower-is-better. It covers MAE/MSE/RMSE/RMSLE/MAPE, SMAPE, MASE, RMSSE, MedAE, Log Loss, Davies-Bouldin and TT. It is needed for task extras that aren't installed (time series without sktime) and for the engine's Davies-Bouldin container, which wrongly claims `greater_is_better=True`.
   - `PUT /retrain-settings` returns 422 for a `primary_metric` the deployed model does not report. If the model reports no metrics, the engine catalogue for its task is used as the allowed list instead.
   - **Tests:**
     - Direction unit test: R2, MAE, Accuracy and Silhouette come from the engine; MedAE, SMAPE, MASE and Davies-Bouldin are lower-is-better.
     - A worse MedAE candidate is kept.
     - An unknown metric returns 422.
   - The existing "absent metric" decision test now makes the policy stale through `PATCH /schedules`, because the settings route rejects such a metric up front.
6. **Stale retrain runs.**
   - Each tick runs `expire_stale_decision`:
     - A `pending` decision older than `timeout_hours` (a setting, default 6 h) whose run never reached a terminal state is settled `failed`, with reason "Timed out: ... kept the current model."
     - A `deciding` decision not updated for 1 h (a crash mid-decision) is settled the same way.
   - Both settle through the same conditional claim, and the tick then dispatches a fresh retrain. Test: a 7 h old pending decision times out and a new retrain is dispatched; a stale `deciding` row also times out.
   - The run itself is not cancelled.
7. **`drift.alert` payload.** The payload is now a superset of the old one:
   - legacy keys: `workspace_id`, `deployment_id`, `drift_score`, `drift_status` and `report_id`, all from the report that triggered the alert;
   - new keys: `event: "opened"`, `alert_id`, `status`, `psi_threshold`, `max_psi` and `breached_features`.

   The timing change is tagged BREAKING in the release notes below. Tested.
8. **`clampPage` with server-side offsets.** `DriftAlertList` and `DecisionLog` now step back to the clamped page with a `useEffect` when the list shrinks below the current page. Vitest: acknowledging the only alert on page 2 refetches offset 0 and shows the 20 alerts on page 1, not an empty state.

### Item 9

Not changed, per the ruling.

### Minor items

**Done:**
- **M1:** read-only roles (`viewer`, `service_account`) get 403 on acknowledge.
- **M2:** `create_drift_report` logs failed evaluations.
- **M3:** a `pending` row with no `run_id` younger than 5 min counts as "being dispatched", not orphaned.
- **M4:** `previous_pipeline_id` is set inside `_promote`.
- **M5 (part):** promotion records lineage, and the registry's `current_version_id` moves only when this deployment was serving it.
- **M7:** margin `Field(description=...)`, the schedules docstring now explains the fraction, and relative margins above 1 are rejected with 400.
- **M8:** a second `drift_monitor` or `deployment_retrain` schedule for the same deployment is rejected with 409 (tested).
- **M10:** the InfoTooltip explains once-per-incident and resolve-after.

**Skipped:**
- **M5 (part):** `family_id` stays NULL when the previous pipeline had none, which matches rollback's same-name fallback.
- **M6:** a "missing in current window" breach.
- **M9:** admin-only button gating in the UI needs the role in the client, so it still relies on 403 plus `errorMessage()`.

### Web

- New settings fields: minimum values per feature, reference size, clean checks to resolve, and the retrain timeout (hours). A relative margin above 100% is rejected client-side.
- The status line shows the go-live time and how many features had too few values.
- Types updated: `DriftKind` now includes `insufficient_data`, and `FeatureDriftEntry` has `psi` and the `n_*` counts.

### Tests (focused, one at a time)

| Command | Result |
|---|---|
| `pytest services/api/tests/test_drift_alerts_retraining.py` | **22 passed** (9 updated, 13 new) |
| `pytest test_external_deployments.py` | 20 passed |
| `pytest test_session24.py -k "schedule or webhook"` | 5 passed |
| `pytest test_session33_phase9_schedules.py` | 2 passed |
| `pytest test_session21.py -k drift` | 6 passed |
| alembic upgrade/downgrade on fresh SQLite | `live_since` and `clean_streak` added, then removed |
| ruff check + format | clean |
| `npm run typecheck`; eslint on changed files | clean |
| `vitest run src/components/monitoring` | **14 passed** |

The heavy rollback test in `test_session24` was not run; it trains a model. The change on that path is a single `live_since` assignment.

### Release notes (replaces the earlier text)

- **BREAKING (webhook timing)** `drift.alert` now fires once per drift incident: when a feature's PSI first exceeds its threshold. It no longer fires on every check with a "moderate"/"severe" mean score, and is not repeated while the alert stays open. The payload is a superset of the previous one (`workspace_id`, `deployment_id`, `drift_score`, `drift_status`, `report_id`) plus `event`, `alert_id`, `status`, `psi_threshold`, `max_psi` and `breached_features`.
- **ADDED** Per-deployment drift thresholds and alerts.
  - PSI per feature, default 0.2, with per-feature overrides.
  - A pinned reference window: the first predictions after the served model went live, or its training data when there are too few.
  - A minimum number of values per feature (default 200).
  - Low-cardinality numerics are scored as categories.
  - One `DriftAlert` per incident, with hysteresis: it resolves after 2 consecutive checks below 0.8 × threshold.
  - Acknowledge.
  - Works for external deployments.
  - New routes: `/deployments/{id}/drift-settings`, `/deployments/{id}/drift-check`, `/deployments/{id}/drift-alerts`, `/workspaces/{ws}/drift-alerts` and `/drift-alerts/{id}/acknowledge`.
- **ADDED** Guarded scheduled retraining (`deployment_retrain` schedule kind).
  - It re-runs the deployed model's Pipeline Studio recipe (its latest live version) on the latest dataset version.
  - It promotes only when the candidate beats the current model on the primary metric by an absolute or relative margin. Metric direction comes from the engine's metric containers.
  - Promotion writes a new Pipeline (and registry) version and repoints the deployment.
  - A retrain that does not finish within `timeout_hours` (default 6) is logged as failed.
  - Every decision is stored in `retrain_decisions`, sent on the `retrain.decision` webhook, and shown in the deployment's Retraining tab.
  - New routes: `/deployments/{id}/retrain-settings` and `/deployments/{id}/retrain-decisions`.
- **CHANGED**
  - Computed drift reports carry an uncapped `psi`, `n_reference` and `n_current` per feature. Under-sampled features are reported as `insufficient_data`.
  - Deployments record `live_since`.
  - At most one `drift_monitor` and one `deployment_retrain` schedule per deployment (409 on a duplicate).
- **ADDED** Web:
  - The deployment Drift tab has thresholds and the alert log.
  - A new Retraining tab has the schedule and the decision log.
  - The drift dashboard lists workspace drift alerts.
  - External deployments have a "Drift alerts" panel.
- **INTERNAL** Migration `e70c762be3f4`: tables `drift_alerts` and `retrain_decisions`, and column `deployments.live_since`.
- **TESTS** `services/api/tests/test_drift_alerts_retraining.py`; web `components/monitoring/*.test.tsx`.

### Remaining concerns

1. **Small residual false-positive rate.** No-drift noise at the 200-sample minimum still exceeds 0.2 about 2% of the time per feature per check. Hysteresis prevents flapping and repeat notifications, but a stray alert can still open. Raising `min_samples` lowers the rate.
2. **The training-data fallback loads data synchronously.** It reads the training CSV inside the drift check, capped at 5000 sampled rows after loading. Large CSVs make that check slower.
3. **The engine's Davies-Bouldin container has the wrong direction** (`greater_is_better=True`). The server overrides it; the engine itself should be fixed separately.

## Fix round 2

This round is one commit, `e8bd4678` (`fix(drift): wide-model-safe defaults, configurable windows, no unscored reports`), on top of `408e48d8`. It has no schema change: `window_rows` is stored in the `drift_monitor` schedule spec JSON.

### New-1: false alerts on wide models

**Addressed.**

- **The window follows the config.** A new `window_rows` setting sets the current window. It is in `DriftConfig`, `drift_config`, the PUT model, the settings payload and the UI. The fixed 200-row `WINDOW_ROWS` limit is gone.
- **Validation.** A `min_samples` larger than `reference_rows` or `window_rows` is rejected with **422**. The check is `_check_window_sizes` in `validate_spec`, so it covers the drift-settings PUT, schedule create and schedule PATCH. The message names the field and why it fails: "a window of N one-row predictions holds at most N values per feature, so no feature would ever be scored". The web form rejects the same case on the client.
- **Defaults: I chose about 500 values per side, not a sample-size-aware threshold.**
  - `reference_rows`, `window_rows` and `min_samples` all default to 500.
  - With no drift, PSI ≈ (1/n₁ + 1/n₂)·χ²(k−1). At 500 per side a 10-bucket breach needs χ²₉ > 50, about 1e-7 per feature. A clean check (every feature below 0.16) fails about 1e-5 of the time. At 200 per side the per-feature breach rate is about 2.4%.
  - I picked this over a sample-size-aware threshold because the configured threshold keeps its plain meaning and nothing needs scipy. The cost is a longer warm-up: 1000 one-row logs after go-live. Batch traffic gets there sooner. The InfoTooltip now explains that lowering the minimum below about 500 brings back noise on wide models.
- **Categorical PSI was capped at 11 buckets.** Each categorical now gets the top 10 reference levels plus one "other" bucket. With one bucket per level, rare long-tail levels missing from one window inflated PSI at any sample size, through the 1e-6 floor. A level that becomes common still moves the "other" bucket. Low-cardinality numerics (10 levels or fewer) are unchanged.
- **Minor-1 (fallback guard).** The training-data fallback is loaded only when the current window already has `min_samples` values. `min_rows` is now derived from the config: `max(100, 2 × min_samples)`. The settings payload also returns `logs_since_live`.

### New-2: unscored checks saved as "no drift"

**Addressed by not persisting them.**

- When no feature reaches `min_samples`, `check_drift` stores no `DriftReport` and returns the reason. `run_drift_check` keeps its `DriftReport | None` signature.
- `POST /drift-check` returns `report: null` and a message such as "No feature has 500 values on both sides yet: N feature(s) below the minimum after M logged predictions ... Nothing was recorded."
- The scheduler records `last_status = "skipped"` with the reason in `last_error`. The drift card shows "recorded nothing (too few values)", and the Schedules page renders the status as a neutral pill.
- Partially scored reports still keep their under-sampled features as `insufficient_data` with `psi: null`, and `drift_score` averages only the scored features.
- Two downstream consumers could still read the 0 placeholder:
  - The LLM drift-analysis payload now drops the placeholder `score` from `insufficient_data` entries.
  - `DriftAnalysisModal` shows "not scored" instead of `0.000`.
- No new `DriftStatus` was needed, so the drift card and the Monitoring page are unaffected.
- `test_features_below_min_samples_are_not_scored` was rewritten. It now checks: no report stored, the message, the scheduled check marked `skipped`, no `DriftReport` rows, and `min_rows` = 1000 / `logs_since_live` = 120.

### Cheap Minors

| Item | Status | How |
|---|---|---|
| UI copy states the wrong minimum | Addressed | It now reads "Scoring starts after {min_rows} one-row predictions since this model went live (...); {logs_since_live} logged so far.", with `min_rows` taken from the config. |
| A timed-out retrain allows a concurrent second run (Minor-2) | Addressed | A timeout now calls `get_orchestrator().cancel(run_id)` (best-effort). Each tick then skips with "The timed-out retrain run X has not stopped yet ..." while that run is non-terminal. To avoid a deadlock on runs orphaned by a restart, the wait is limited to `2 × timeout_hours` after the decision was created. |
| The 422 for an unknown metric names the wrong source (Minor-3) | Addressed | When the model reports no metrics, the message says "the deployed model reports no metrics; the engine's {task} metrics are [...]". |
| Acknowledge 403 for read-only roles (Minor-4) | Tested | `viewer` and `service_account` get 403 on acknowledge and can still list alerts. A `member` can acknowledge. |
| 409 for a second `deployment_retrain` schedule (Minor-4) | Tested | |
| Migration `e70c762be3f4` was edited in place (Minor-5) | Open, noted | **Any dev database stamped at the earlier T24 head is missing `deployments.live_since` and `drift_alerts.clean_streak`. Reset or re-stamp the dev stack (downgrade to `3c8f1a9d27b4`, then upgrade) before using this head.** Acceptable while unmerged. There is no trivial cleaner option: splitting the columns into a new revision would break databases that already ran the edited version. This round adds no schema change. |
| `event: "opened"` key name (Minor-6) | Not changed | Cosmetic, and the payload already shipped as a superset. |

### Tests (focused, one command at a time)

| Command | Result |
|---|---|
| `pytest services/api/tests/test_drift_alerts_retraining.py` | **29 passed**: 28 in the full run, plus the 422-fallback test run separately with `-k unknown_metric` (2 passed) |
| `pytest test_external_deployments.py` | 20 passed |
| `pytest test_session24.py -k "schedule or webhook"` | 5 passed |
| `vitest run DriftAlertsPanel.test.tsx` | **9 passed** (2 new) |
| `vitest run DriftAnalysisModal.test.tsx` | 3 passed |
| `npm run typecheck`; eslint on the changed web files | clean |
| ruff check and format on the touched Python files | clean |

`test_drift_alerts_retraining.py` changed as follows:

**Removed:** `test_no_drift_noise_at_minimum_does_not_flap`, which was premised on the 200-sample default.

**New:**
- `test_wide_model_without_drift_raises_no_alert_at_defaults`: 24 unchanged features, of which 12 are Gaussian, 8 are uniform and 4 are Zipf categoricals with 30 levels. Seed 2024, 4 checks at 500/500. It asserts every PSI is below 0.16, with no alert and no webhook.
- `test_null_false_breach_rate_is_low_at_default_sample_size`: a seeded simulation of 25 checks of 20 features. It asserts 0 breaching checks at 500 per side, and at least 3 at 200 per side, which shows the test can tell the two apart.
- `test_partially_scored_report_keeps_under_sampled_features_unscored`
- `test_windows_follow_the_settings_and_min_samples_must_fit`: `n_current` follows `window_rows`; 422 on PUT and PATCH.
- `test_training_reference_is_not_loaded_when_the_current_side_is_too_small`
- `test_read_only_roles_cannot_acknowledge_but_members_can`
- `test_second_deployment_retrain_schedule_is_rejected`
- `test_unknown_metric_message_names_the_engine_catalogue_fallback`

**Rewritten:**
- `test_features_below_min_samples_are_not_scored`
- `test_stale_retrain_times_out_and_unblocks_the_schedule`. It now covers: the cancel is requested, the next ticks skip while the run is queued, a retrain is dispatched once the run is cancelled, a stale `deciding` row, and the orphan escape after 2 × timeout.

`test_external_deployments.py::test_drift_check_runs_on_external_logs` now sets `min_samples=50`. It posts 120 records, which is below the new default, and it had only passed before because unscored reports were persisted.

The `apps/web` worktree had no `node_modules`. I linked `studio-v2`'s (identical `package.json` and lockfile) through a temporary junction for vitest and typecheck, then removed the junction. The target is untouched.

### Release notes delta (replaces the matching lines in the earlier text)

- **ADDED** A minimum number of values per feature (default 500) and configurable reference and current windows (`reference_rows`, `window_rows`, both default 500). `min_samples` may not exceed either window (422).
- **CHANGED** A drift check that scores no feature is no longer stored; the scheduled job records `skipped` with the reason. Categorical PSI uses the 10 most frequent reference levels plus an "other" bucket.
- **CHANGED** A retrain that times out is asked to cancel. No new retrain starts while its run is still active, for up to 2 × `timeout_hours`.

### Open items and concerns

1. **Warm-up is longer.** One-row traffic now needs 1000 logs after go-live before anything is scored (it was 400 in practice). This is the deliberate trade-off for a trustworthy signal, and the UI states it.
2. **Lowering the minimum is still allowed.** A user can set `min_samples` and the windows back to 200, which brings back about a 50% breach rate on 30 features. The InfoTooltip warns about this, but there is no hard floor.
3. **Cancel is cooperative.** It only reaches workers in this process (`RunOrchestrator.cancel`). In redis or worker mode the run keeps going until it ends on its own, and the 2 × timeout limit then applies.
4. **The training CSV load is still synchronous** when the fallback does apply (batch traffic only).
5. **Migration reset note:** see Minor-5 above.

## Fix round 3

This round is one commit, `c01aacf8` (`fix(drift): pool rare categorical levels and smooth PSI instead of flooring`), on top of `e8bd4678`. It has no schema change and no web change.

### R2-1: flat high-cardinality categoricals false-alert

**Addressed as ruled.**

- **Rare levels are pooled.** In `_psi_categorical`, a level gets its own bucket only when it holds at least `MIN_LEVEL_SHARE = 0.05` of the reference, and at most `PSI_BINS` (10) levels qualify. Every other level, including levels new in the current window, shares one "other" bucket.
- **Smoothing replaces the floor.** Bucket shares use additive smoothing of `LEVEL_SMOOTHING = 0.5` per bucket on both sides, instead of the 1e-6 floor. The function returns 0 when there are fewer than 2 buckets, for example a column whose levels are all rare.
- **Scope.** The same function serves low-cardinality numerics (10 distinct values or fewer). Numeric quantile PSI (`_psi`) is unchanged: at 500 per side its buckets are never empty, and re-review 2 verified it.

Seeded simulation with the real function at 500 per side (200 trials per row). I ran this as a scratch script, not a test.

| Distribution | Median PSI | P(PSI > 0.2) |
|---|---|---|
| Flat 2 / 5 / 11 / 20 / 50 levels | 0.002 / 0.013 / 0.041 / 0.049 / 0.0 | 0 |
| Flat 100 / 1000 / 10 000 levels | 0.0 | 0 |
| Zipf 30 / 100 / 1000 levels, no drift | 0.016 / 0.012 / 0.007 | 0 |

Real shifts, 30 trials each:

| Shift | Median PSI | Breach rate |
|---|---|---|
| Zipf 30, mix reversed | 1.84 | 100% |
| Zipf 30, top level swapped with the 4th | 0.53 | 100% |
| Zipf 100, top level swapped with the 4th | 0.28 | 83% |
| Binary 10% → 90% | 3.43 | 100% |
| Binary 1% ones, no drift | 0.002 | 0 |

**Known limitation, now stated in the module docstring:** a shift among rare levels (each under 5% of the reference) is not detected. Only changes in how much of the traffic the common levels carry are. With a flat 1000-level column, a swap that moves only rare levels is invisible. That is the price of not alerting on noise.

### Minors

| Item | Status | How |
|---|---|---|
| Docstring overclaims | Addressed | The module docstring now describes the 5% / pooling / smoothing rule. It explains why per-level and top-k buckets fail on flat columns, and states the limitation above. I also fixed a long line in the docstring. |
| Cancel-wait `skipped` rows pile up | Addressed | If the newest decision is already the same "has not stopped yet" skip, the tick returns that row instead of adding another. A different later decision restarts the log normally. |
| Queued-run cancel is a no-op | Left as a noted concern, per ruling | |
| No hard floor on `min_samples` | Left as a noted concern, per ruling | |

### Tests

| Command | Result |
|---|---|
| `pytest services/api/tests/test_drift_alerts_retraining.py` | **31 passed** (2 new, 1 extended) |
| ruff check and format on the touched files | clean |

**New:**
- `test_flat_high_cardinality_categoricals_stay_quiet_but_a_real_shift_alerts`, at the defaults with seed 31.
  - The model has `zip` (100 flat levels), `sku` (1000 flat levels) and `channel` (Zipf over 30 levels).
  - Over 4 no-drift checks, every PSI stays below 0.16 and there is no alert.
  - A window with the reversed channel mix then opens one alert, breached on `channel` only, with one webhook.
- `test_categorical_psi_pools_rare_levels_and_keeps_two_level_behaviour`, which asserts:
  - A two-level 10% → 90% flip gives PSI > 1, and an identical mix gives about 0.
  - A common level falling from 40% to 10% among 1000 rare levels breaches.
  - A flat 1000-level column with no drift gives exactly 0.

**Extended:** `test_stale_retrain_times_out_and_unblocks_the_schedule` now runs two more waiting ticks and asserts exactly one "has not stopped yet" decision.

**Unchanged and passing:**
- `test_binary_feature_shift_alerts`
- the 2-level `color` checks in `test_scheduled_check_opens_alert_once_and_notifies`
- the wide-model and null-rate tests

I did not re-run `test_external_deployments.py` or the web tests. This round touches neither the numeric drift path those tests use nor any web code.

### Open items and concerns
1. **Rare-level shifts are not detected** (see the limitation above). Columns where every level is under 5% are effectively monitored only for the share of traffic their common levels carry, and a flat ID-like column has no common levels.
2. **Still noted from re-review 2:** cancel cannot stop a run that is still queued, there is no hard floor on `min_samples`, the warm-up is longer, and the migration edited in place needs a dev database reset.
