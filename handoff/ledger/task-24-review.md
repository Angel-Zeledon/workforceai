# Task 24 review: drift threshold alerts and guarded scheduled retraining

Reviewed `review-79af5586..10da5f5d.diff` in two passes: the API commit `4f483a87` first, then the web commit `10da5f5d`. All references below are to files in the `sv2-t24` worktree.

## Spec Compliance
- ✅ **Spec compliant.**
  - Per-deployment PSI thresholds default to 0.2, with per-feature overrides. They are stored on the existing `drift_monitor` schedule spec and checked by the existing scheduler.
  - A breach creates a `DriftAlert` record and fires the existing `drift.alert` webhook. Email goes through a notification seam (Task 25).
  - A `deployment_retrain` schedule re-runs the latest live `PipelineSpec` version on the latest `Dataset` version. It promotes only when the candidate beats the current model by the margin.
  - Every outcome (pending / promoted / kept / failed / skipped) is stored in `retrain_decisions`, sent on the `retrain.decision` webhook, and shown in the UI. Tests are present.
- ⚠️ **Cannot verify from the diff:**
  - The baseline exclusion relies on `getattr(t, "is_baseline", False)`. `Trial.is_baseline` does not exist on this base: I grepped `db/models.py` and found no column. The test monkeypatches the attribute. Re-verify once Task 20 merges.
  - The email channel is not wired, because Task 25 is still in progress.
  - I did not view the 375px layout or dark mode in a browser. I only read the code: grids collapse below `sm`, rows use `flex-wrap`, and `dark:` variants are present.

## Strengths
- **Alert lifecycle.** The open/update/resolve flow is simple and readable. `occurrences` counting avoids alert storms while a breach persists. A clean report followed by a new breach correctly opens a new incident and notifies again.
- **No double promotion.** `finalize_retrain_decision` claims a decision with a conditional `UPDATE … WHERE status='pending'`. That makes the run-completion hook and a schedule tick mutually exclusive. `_decide` re-reads the current model's metrics through the current Pipeline at decision time. So even two overlapping retrains cannot promote a model that is worse than whatever is being served by then.
- **Promotion follows repo rules.** Promotion matches the existing promote path (`api/runs.py:868-950`):
  - it writes a new `Pipeline` version in the same family;
  - it writes a `RegisteredModelVersion` with the same version number (lock-step);
  - it repoints `Deployment.pipeline_id`, the same mechanism rollback uses (`api/deployments.py:610`).

  The old artifact and the old row are untouched, which satisfies "artifacts immutable" and "every Deployment row points at one Pipeline row".
- **Decision handling.**
  - Missing metrics, failed or cancelled runs, external deployments and dispatch errors all become logged decisions with a readable `reason`.
  - Margin semantics are consistent between API and UI. Absolute is in metric units. Relative is stored as a fraction of `|current|` and entered in the UI as a percentage, with `raw / 100` on save and `* 100` on display.
- **Auth.**
  - Every new route resolves the workspace from the deployment or alert before calling `_require_access` or `_require_admin`.
  - Writes (PUT settings, drift-check) are admin-only.
  - Retrain routes return 404 for external deployments.
  - Drift routes deliberately support external deployments, and this is tested end to end.
- **Migration.** It is additive, chains off `3c8f1a9d27b4`, has a unique id, and its downgrade drops both tables. The indexes match the model's `index=True` columns.
- **Web.** It consistently uses `errorMessage()`, `EmptyState`, `InfoTooltip`, pills, lucide icons and `dark:` variants. `frequencyOptions` keeps custom intervals and crons so a save never silently changes them. The decision log polls while a decision is pending.
- **Check I ran:** `uv run --package pycaret-server pytest services/api/tests/test_drift_alerts_retraining.py -q` → **9 passed**. The 24 warnings are all the existing JWT `InsecureKeyLengthWarning` from the test key; none come from this task.

## Issues

### Critical (Must Fix)
None.

### Important (Should Fix)

**1. Binary and low-cardinality numeric features always get PSI 0, so a large shift never alerts.**
- **Where:** `services/api/pycaret_server/drift_monitor.py:304-326` (`_psi`), now used for alerting at `drift_monitor.py` around line 109 (`psi = score` in the numeric branch).
- **What's wrong:** Quantile edges are deduplicated. For a 0/1 feature the edges become `[0, 1]`, which is a single bucket, so every value lands in it.
- **Check I ran:** a 10%→90% shift in a 0/1 feature gives `_psi = 0.0`, while `_psi_categorical` gives 3.52. A 3-level integer feature does register (9.73), so the failure is specific to the single-bucket case.
- **Why it matters:** Flags, one-hot encodings and booleans sent as ints are common model inputs. A severe shift in them is silently missed.
- **Fix:** In the numeric branch, use `_psi_categorical` when `len(set(values)) <= bins`, or whenever the deduplicated edges produce fewer than 3 buckets. Add a test with a 0/1 feature.

**2. Small samples produce false alerts, and alerts then flap open and closed, re-notifying each time.**
- **Where:** `drift_monitor.py`, `run_drift_check` (minimum 100 logs, split 50/50) and `evaluate_drift_report` (any one feature breaching opens an alert; one clean report resolves it).
- **Check I ran:** rate at which no-drift Gaussian data scores PSI > 0.2 on a single feature, over 500 seeds:

  | Values per side | False-positive rate |
  |---|---|
  | 50 | 85% |
  | 100 | 41% |
  | 200 | 2.2% |

- **Why it matters:** At low traffic, almost every check breaches on some feature. The next clean check resolves the alert, and the one after reopens it with a fresh webhook and email. The once-per-incident guarantee then gives no protection against alert storms.
- **Fix:**
  - Skip a feature (no PSI, no breach) unless each side has at least about 200 values. Expose that minimum in `min_rows`.
  - Add hysteresis: resolve only after 2 consecutive clean reports (keep a `clean_streak` counter on the alert), or add a re-notify cooldown per deployment.

**3. The reference window slides, so a sustained drift resolves its own alert.**
- **Where:** `drift_monitor.py:72-95`. The baseline is the older half of the latest 400 logs, not the training distribution or a pinned post-deploy window.
- **What's wrong:** Once a shift fills both halves, PSI falls back under the threshold. `evaluate_drift_report` then marks the alert `resolved` while the model is still serving drifted data.
- **Why it matters:** The algorithm predates this task, but the new resolve-on-clean semantics make it load-bearing.
- **Fix:** Pin the reference to the earliest `BASELINE_ROWS` logs since the deployment's current pipeline was set (order ascending from that timestamp), and compare it against the latest `WINDOW_ROWS`. Alternatively, persist a training-data profile on promotion. At minimum, do not auto-resolve on a sliding comparison: require an explicit acknowledge or resolve.

**4. A report with no PSI values resolves an open alert.**
- **Where:** `drift_monitor.py`, `evaluate_drift_report`. The `if not breached:` branch resolves whenever no feature breached, including when no feature had a readable PSI at all.
- **What's wrong:** A CI or notebook report POSTed to `/drift-reports` that carries only Cramér's-V `score`, or `kind != "psi"`, closes an alert that the scheduled check opened. Older-format reports do the same.
- **Fix:** Count the evaluable features. If none were evaluated, return the current alert unchanged without resolving it. Add a test.

**5. Metric direction is hard-coded and incomplete, so a worse model can be promoted.**
- **Where:** `services/api/pycaret_server/retraining.py:53` (`LOWER_IS_BETTER`).
- **What's wrong:** The set misses lower-is-better metrics that the engine reports: `SMAPE`, `MASE` (the engine's default time-series sort metric, `packages/engine/pycaret/api/catalogue.py:183`), `RMSSE`, `MedAE`, and clustering `Davies-Bouldin`. If a user selects one of these as the primary metric, a worse candidate counts as an improvement and is auto-promoted.
- **Fix:**
  - Derive the direction from the engine's metric containers. `catalogue.py:465` already exposes `greater_is_better`. Keep the hard-coded set only as a fallback, extended with the metrics above.
  - On PUT, reject a `primary_metric` the current model does not report. This also catches typos that would otherwise log "kept" forever.
  - Add a test for a lower-is-better metric outside the current set.

**6. A stuck pending decision blocks retraining forever (report concern 7). A timeout is needed now.**
- **Where:** `retraining.py`, `start_retrain` and `finalize_retrain_decision`.
- **What's wrong:**
  - Runs are in-process. I grepped for a stale-run reaper or job-lease recovery (`lease`, `heartbeat`, `requeue`, `stale`, `recover`) and found none.
  - A single server restart during a retrain leaves the run `running` and its decision `pending`. Every later tick logs "skipped: still running" indefinitely, and the feature silently stops working.
  - A crash between claiming `deciding` and settling leaves the row `deciding` forever, and the UI keeps polling every 5 s because it treats `deciding` as in-flight.
- **Fix:**
  - In `start_retrain`, settle as `failed` ("timed out after Nh") any `pending` decision whose run is still non-terminal and older than `max(24h, 2 × interval)`. Optionally cancel the run.
  - Settle `deciding` rows older than about 1 h as `failed`.
  - Add a test.

**7. The `drift.alert` webhook change breaks existing subscribers (report concern 1).**
- **Where:** `drift_monitor.py` (the old firing block is removed) and `notifications.py:78-89`.
- **What's wrong:** Both the trigger and the payload changed:
  - *Trigger:* it used to fire on every moderate or severe check; now it fires once per threshold incident.
  - *Payload:* the old `drift_score` and `drift_status` keys are gone, and the new body has `alert_id`, `status`, `psi_threshold`, `max_psi` and `breached_features`.

  A subscriber that reads `drift_score` or `drift_status` breaks. The release-notes text tags this as CHANGED, not BREAKING.
- **Recommendation:** Keep the event name `drift.alert`, because the brief says to use the existing webhooks and the new trigger is the better one. Then:
  - make the payload a superset: add `drift_score` and `drift_status` from the triggering report, plus `"event": "opened"`;
  - re-tag the release-notes line as **BREAKING (webhook timing)**.

  If keeping compatibility matters more, the alternative is a new event `drift.threshold_breached` with the legacy `drift.alert` behaviour kept for one release, marked deprecated. The superset approach is the cheaper of the two.

**8. Server-side pagination ignores `clampPage`.**
- **Where:**
  - `apps/web/src/components/monitoring/DriftAlertsPanel.tsx`: `DriftAlertList`, which computes `const page = clampPage(pageRaw, total)` while `offset` uses `pageRaw`.
  - The same pattern in `RetrainingPanel.tsx` `DecisionLog`.
- **What's wrong:** In every other use of `clampPage` in the codebase, the clamped page drives a client-side slice. Here the query keeps the stale offset. With the "Open" filter on, acknowledging the last alert on the last page refetches an empty page. The panel then shows "No alerts with this status" and hides `Pagination`, so the user is stuck.
- **Fix:** When the data is loaded and `clampPage(pageRaw, total) !== pageRaw`, call `setPage(clamped)` (a `useEffect` or inline in render). Alternatively, derive the offset from the clamped page. Add a vitest for acknowledge-on-last-page.

**9. Merging with Task 25 will conflict: both tasks add `notifications.py`, and the migration chain would end up with two heads.**
- **Where:** `services/api/pycaret_server/notifications.py` and the migration `e70c762be3f4`.
- **What I checked:** the `sv2-t25` worktree.
- **What's wrong:**
  - Task 25 adds its own `pycaret_server/notifications.py`, which defines `notify_drift_alert(db, deployment_id, drift_score, drift_status)`. Its signature does not match this task's `notify_drift_alert(db, alert)`. Git will report an add/add conflict.
  - Task 25 also re-hooks the moderate/severe block in `run_drift_check` that this task deleted.
  - Task 25 provides neither `pycaret_server.email.notify` nor `pycaret_server.emails.notify`, so this task's auto-discovery fallback (`notifications.py:41-53`) never finds it. The report's wiring instructions do not match Task 25.
  - Task 25's migration `a4e7c2b9d150` also revises `3c8f1a9d27b4`, so the merged tree will have two migration heads.
- **Fix:**
  - Rename this module to `pycaret_server/alert_notifications.py`, or agree on one module.
  - Drop the import-scan fallback and keep only explicit `register_email_notifier`.
  - At merge, register an adapter that maps `("drift_alert", payload)` onto Task 25's per-user mailer, and remove Task 25's moderate/severe hook.
  - Re-chain one of the two migrations, or add a merge revision.

### Minor (Nice to Have)
1. **Acknowledge is open to every role.** `api/drift_alerts.py` `acknowledge_alert` uses `_require_access`, so `viewer` and `service_account` can acknowledge, which is a state change. Require a non-viewer role, or admin to match the PUT routes. The existing rollback route has the same looseness.
2. **A failed evaluation is swallowed without a log.** `api/drift.py:149-156` (`create_drift_report`) does `except Exception: db.rollback()` with no logging. Add `_log.exception(...)`, as `run_drift_check` does.
3. **Dispatch-window race.** `retraining.py` `start_retrain` commits the `pending` decision with `run_id=None` before dispatch. A concurrent tick, such as run-now during a scheduled tick, finalizes that row as failed with "The retrain run no longer exists." It then dispatches a second run. Promotion stays safe (see Strengths), but the log is wrong and the compute is wasted. Only treat a `run_id IS NULL` pending row as orphaned when it is older than a few minutes. Alternatively, guard with a per-deployment lock or a unique partial index on `status='pending'`.
4. **`previous_pipeline_id` can be stale.** It is captured at tick time (`start_retrain._new`). If the deployment is rolled back or promoted during training, the log shows the wrong "replaced" version. Set it inside `_promote` from `prev`.
5. **`_promote` differs from `api/runs.py` promote in three ways.**
   - It skips `record_lineage`.
   - It writes `family_id=None` when `prev.family_id` is unset, where the existing code generates one.
   - It always moves `RegisteredModel.current_version_id`. If this deployment was not the one serving the registry's current version (a canary or second region), it takes over the `/inference/{ws}/{model}` alias route (`api/deployments.py:816-826`). Only move `current_version_id` when the deployment's previous version was the current one.
6. **Features missing from one window are dropped silently.** `run_drift_check` intersects feature names, so a feature that disappears from live traffic produces no signal. Consider a "missing in current window" breach entry.
7. **The relative-margin unit is not documented on the API.** `RetrainSettingsUpdate.margin` and the `schedules.py` docstring don't say that `relative` is a fraction (0.05 = 5%). An API client sending `5` will never promote. Add a `Field(description=...)`, and consider rejecting relative margins above 1.
8. **Thresholds come from the newest schedule only.** When several `drift_monitor` schedules target one deployment (possible through `POST /schedules`), only the newest one's thresholds apply, but all of them run. Consider rejecting a second `drift_monitor` schedule per deployment.
9. **Admin-only buttons are shown to everyone.** Save thresholds, Check now and Save schedule are visible to non-admins and only fail with a 403 after a click. Disable them, with a tooltip, for non-admin roles.
10. **No escalation while an alert is open.** New features that breach during an open incident update the row but don't notify. That is acceptable for once-per-incident, but worth stating in the InfoTooltip, or re-notify when the breached-feature set grows.

## Assessment
**Task quality:** Needs fixes (Changes requested)

**Reasoning:** The architecture is sound: alerts reuse the existing schedules, promotion is versioned and claim-guarded, and the decision log is thorough. However, the drift signal can't be trusted yet: binary features read PSI 0, small samples give false positives, and the sliding baseline self-resolves real drift. Retraining can also promote the wrong way for unlisted lower-is-better metrics and can stall permanently. The webhook change needs a compatibility decision, and the Task 25 module collision has to be resolved before merge.
