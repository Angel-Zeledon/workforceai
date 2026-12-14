# Task 24 re-review 1: drift alerts and scheduled retraining (fix round `408e48d8`)

This is a scoped re-review of the fix round only.
- **Read:** `review-10da5f5d..408e48d8.diff`, in a single pass over all 16 files.
- **Code outside the diff:** I checked it only for the named risks listed under "Checks I ran".
- **Paths:** line numbers refer to the `sv2-t24` worktree at `408e48d8`, under `services/api/pycaret_server/` unless a path says otherwise.

## Spec Compliance
- ✅ **Spec compliant.** The brief's scope is unchanged: per-deployment PSI thresholds, alert records, webhook plus email seam, and guarded scheduled retraining with a visible decision log. The fix round only hardens behaviour.
- ⚠️ **Cannot verify from the diff:**
  - The 375px and dark-mode rendering of the new settings inputs. I read the code only: the inputs use `grid sm:grid-cols-3` and the existing `INPUT` and `LABEL` tokens.
  - `Trial.is_baseline` is still pending on Task 20, unchanged from review 1.

## Verdicts on review-1 findings

### Important

| # | Finding | Verdict | Evidence |
|---|---|---|---|
| 1 | Binary and low-cardinality numerics read PSI 0 | **Addressed** | `drift_monitor.py:225`: `_psi_categorical` is used when the reference has at most `PSI_BINS` levels. The test `test_binary_feature_shift_alerts` checks a 10%→90% flag gives PSI > 1 and an alert. |
| 2 | Small samples cause false alerts and flapping | **Partially addressed.** Flapping is fixed; the false-positive rate is not, and the advertised remedy does not work. | Hysteresis is correct: `drift_monitor.py:378-390` keeps a clean streak, resets it inside the band, and resolves after `resolve_after` checks, as tested in `test_hysteresis_keeps_alert_open_inside_the_band`. The min-samples gate is at `:204-212`. See **New-1** for the remaining defect. |
| 3 | The sliding reference self-resolves sustained drift | **Addressed** | The reference is pinned to the first `reference_rows` logs after `live_since` (`drift_monitor.py:151-181`). `live_since` is set on both create routes (`api/deployments.py:416, 489`), on rollback (`:614`) and on promotion (`retraining.py:654`). I checked: those are the only two places that write `Deployment.pipeline_id`, so no repoint path is missed. `test_sustained_drift_keeps_alert_open_with_pinned_reference` and `test_reference_restarts_when_a_new_model_goes_live` both pass. |
| 4 | A report without PSI resolves an alert | **Addressed** | `drift_monitor.py:365-366`: `if not evaluated: return current`. Tested by `test_report_without_psi_values_is_a_no_op`, which checks that the streak and occurrences are untouched. |
| 5 | Hard-coded metric direction | **Addressed** | `retraining.py:109-140`: `higher_is_better(metric, task)` reads `metric_cards(task)`, and `KNOWN_LOWER_IS_BETTER` (`:56`) can only force lower-is-better. I checked that `MetricCard.id` is the container's `display_name` (`catalogue.py:450-463`), so names match what the leaderboard reports. PUT returns 422 for an unknown metric (`api/retraining.py:200`). Covered by the direction unit test, the worse-MedAE-is-kept test and the 422 test. |
| 6 | A stuck pending decision blocks retraining forever | **Addressed** | `expire_stale_decision` (`retraining.py:413-450`) times out `pending` after `timeout_hours` and `deciding` after 1 h. The tick now loads both statuses (`:304-312`). The race with a live `_decide` is closed: `updated_at` has a Python `onupdate` (`db/base.py:42-46`), which Core `update()` applies, so the claim bumps it. Tested, including a check that a fresh dispatch follows. The run itself is not cancelled; see Minor-2. |
| 7 | The `drift.alert` webhook breaks subscribers | **Addressed** | I compared against the legacy body at base `79af5586`: `{workspace_id, deployment_id, drift_score, drift_status, report_id}`. The new payload (`notifications.py:82-101`) is a strict superset. The new `event: "opened"` key sits under the envelope's `data` (`webhooks.py:106-113`), so it does not collide with the envelope's own `event`. The release notes re-tag the change as BREAKING (webhook timing). Tested. |
| 8 | `clampPage` with server-side offsets | **Addressed** | `DriftAlertsPanel.tsx` (`DriftAlertList`) and `RetrainingPanel.tsx` (`DecisionLog`) each add a `useEffect` that calls `setPage(clamped)` once data has loaded. `clampPage` is 0-based (`ui/paginate.ts:9-12`), so an empty list goes to page 0. Vitest acknowledges on the last page and checks that offset 0 is refetched. |
| 9 | Module and migration-head collision with Task 25 | **Deferred by controller ruling.** I did not judge it. | It is still a merge-time item: the add/add conflict on `notifications.py` and the two heads off `3c8f1a9d27b4`. |

### Minor

| # | Verdict | Evidence |
|---|---|---|
| M1 acknowledge open to every role | Addressed (untested) | `api/drift_alerts.py:350-352`. `_require_access` returns `None` for superusers (`workspaces.py:110`), which is handled correctly. No test covers a viewer or service account. |
| M2 swallowed evaluation error | Addressed | `api/drift.py:167` now logs with `exception`. |
| M3 dispatch-window race | Addressed | `retraining.py:467-470` adds a 5-minute `DISPATCH_GRACE`. |
| M4 stale `previous_pipeline_id` | Addressed | `retraining.py:619` |
| M5 `_promote` differs from the promote path | Mostly addressed | Lineage is recorded (`:660`, and `record_lineage` commits itself). The registry pointer moves only when this deployment was serving the current version (`:627, 645`). Leaving `family_id` NULL is an accepted skip. |
| M6 features missing from one window | Skipped (acceptable) | Now stated in the module docstring. |
| M7 relative-margin unit | Addressed | `Field(description=...)`, the docstring, and a 400 for relative margins above 1 (`api/schedules.py:223-228`). Tested. |
| M8 more than one schedule per deployment | Addressed | `api/schedules.py:299-312` returns 409. A test covers `drift_monitor`; `deployment_retrain` is not tested. |
| M9 admin-only buttons shown to everyone | Skipped (acceptable) | Non-admins still get a 403 surfaced through `errorMessage()`. |
| M10 no escalation while an alert is open | Addressed | The InfoTooltip copy now explains it. |

### Parked items
- **Davies-Bouldin direction in the engine: parking is acceptable.**
  - The server forces it to lower-is-better, and a unit test covers that (`test_metric_direction_comes_from_the_engine_with_fallback`).
  - The engine container is outside this task's scope. The controller should log a follow-up, because the engine's own clustering sort uses the same wrong flag.
- **Synchronous CSV read for the training fallback: parking is acceptable as Minor.**
  - It only runs while a deployment has 50–99 logs since it went live.
  - Under the defaults it is usually wasted work; see Minor-1 for a cheap guard.

## Checks I ran
- **Legacy `drift.alert` payload:** `git show 79af5586:…/drift_monitor.py`. The new payload is a superset of it.
- **Webhook envelope:** `webhooks.py:102-113`. The payload is nested under `data`.
- **External deployment marker:** `status == "external"` is used consistently (`external_deployments.py:221`, plus five other routes). That matches `drift_monitor.py:151`.
- **Writers of `Deployment.pipeline_id` and `Deployment(` constructors:** only rollback and `_promote` repoint a deployment. External create leaves `live_since` NULL on purpose.
- **`TimestampMixin.updated_at`:** it has a Python-side `onupdate`, so the stale-`deciding` timer is reset by the claim.
- **Migration `e70c762be3f4`:**
  - `add_column("deployments", "live_since", nullable=True)` with no backfill. The code treats NULL as `created_at`, and as unbounded for external deployments, which is correct.
  - `clean_streak` has `server_default="0"`.
  - The downgrade drops the column after the tables.
  - The chain is unchanged (it still revises `3c8f1a9d27b4`).
- **Consumers of `drift_score` and `drift_status`:** `DriftReportsCard.tsx`, `pages/Monitoring.tsx`, `DriftAnalysisModal.tsx` and `api/llm.py`. This check supports New-2.
- **Simulation of the null-drift false-positive rate.** I ran the real `pycaret_server.drift_monitor._psi` on 30 i.i.d. Gaussian features, 200 values per side, over 300 trials:

  | Measure | Result |
  |---|---|
  | Per-feature PSI > 0.2 | 2.4% |
  | P(any feature breaches) | **50%** |
  | P(every feature < 0.8 × 0.2, a clean check) | **6.7%** |

## New issues introduced or exposed by the fix

### Important (must fix)

**New-1. With no drift at all, a wide model opens a false alert within about two checks, and the alert practically never resolves. The documented remedy, raising `min_samples`, silently turns drift checking off.**
- **Where:**
  - `drift_monitor.py:62`, where `WINDOW_ROWS = 200` is fixed;
  - `drift_monitor.py:178` and `:190`, where the current window is limited to `WINDOW_ROWS` logs;
  - `drift_monitor.py:204`, the `min_samples` gate;
  - `api/drift_alerts.py:68-72`, where `min_samples` accepts any value of 1 or more.
- **What's wrong:**
  - **The window caps the sample size.** The current window never holds more than 200 logs. With single-row traffic (the common online case) `n_current` is at most 200. Any `min_samples` above 200 therefore marks every feature `insufficient_data` forever, with no error.
  - **So the remedy is false.** The report's mitigation ("Raising `min_samples` lowers the rate") cannot work, and a user who tries it loses drift monitoring without noticing.
  - **The defaults are noisy.** At the default 200 per side, the simulation above shows a 30-feature model with no drift breaches on half of all checks. Only 6.7% of checks are clean. Two consecutive clean checks happen about 0.4% of the time. The result is a permanently open false alert. There is no notification storm any more, but the alert carries no signal.
  - **The tests miss it.** The no-flap test (`test_no_drift_noise_at_minimum_does_not_flap`) uses only 2 features, so it cannot catch this.
- **Fix:**
  - **Size the window from the config.** For example, take the current window as `max(WINDOW_ROWS, cfg.reference_rows)`, or add a `window_rows` setting.
  - **Validate the settings.** Reject a config where `min_samples > reference_rows` (and greater than the window) with a 400, in both `validate_spec` and the PUT model.
  - **Make the default trustworthy for wide models.** Either option works:
    - Raise the defaults to about 500 for the reference, the window and `min_samples`. Under no drift, PSI is roughly (1/n₁ + 1/n₂)·χ²₉, which puts per-feature false positives near zero at 500 per side.
    - Make the threshold sample-size aware: breach only when PSI is above the threshold and above a null quantile for the given n.
  - **Test it.** Add a test with at least 20 no-drift features at the defaults, asserting no alert or one that resolves.

**New-2. Reports where no feature was scored are stored as `drift_score = 0.0`, `drift_status = "none"`, which claims "no drift" for something that was never measured.**
- **Where:** `drift_monitor.py:242` (`… if scores else 0.0`); the report is then persisted with `bucket_status(0.0)`, which is `"none"`.
- **When it happens:** under the defaults with single-row traffic, every check between 100 and 399 logs since go-live produces such a report. So does every check in the 50–99 training-fallback window, because `n_current` is under 100, which is below 200. The tests confirm this: `test_features_below_min_samples_are_not_scored` gets a persisted report back.
- **Why it matters:**
  - These rows feed `DriftReportsCard`, the Monitoring page and the LLM drift analysis (`api/llm.py`). Each would show or reason over a "none" status that was never computed.
  - That goes against the global "no fabricated numbers" constraint.
  - Before this round, those checks either produced no report (under 100 logs) or a real score.
- **Fix:**
  - When `scores` is empty, do not persist the report. Return `None`, and have `check_drift_now` say "N features have fewer than `min_samples` values".
  - Alternatively, persist it with a distinct status. That needs a `DriftStatus` and UI change, so not persisting is cheaper.
  - Keep the settings "insufficient" hint by computing it from the counts rather than from the latest report.
  - Update `test_features_below_min_samples_are_not_scored` to match.

### Minor
1. **The advertised minimum does not match the real one, and the training fallback is effectively unreachable.**
   - `api/drift_alerts.py:170` still advertises `min_rows = 100`, and the UI says "Needs at least 100 logged predictions". Under the defaults, scoring actually needs 400 single-row logs.
   - The training-data fallback (`drift_monitor.py:183-191`) runs at 50–99 logs. There the current side cannot reach `min_samples=200` for single-row traffic, yet `_training_reference` still loads the whole CSV on every check (`:292`).
   - **Fix:** skip the fallback load when the current window's value count is below `min_samples`, and derive `min_rows` from the config.
2. **A timed-out retrain run is not cancelled** (`retraining.py:413-450`). If training regularly takes longer than `timeout_hours`, every tick starts another concurrent run. Cancel the run through the orchestrator when it times out, or at least skip dispatch while the timed-out run is still active.
3. **The 422 message for an unknown `primary_metric` can be wrong** (`api/retraining.py:200-204`). It says "the deployed model reports [...]" even when the list came from the engine catalogue fallback.
4. **Some new paths are untested:** read-only roles getting 403 on acknowledge (M1), and the 409 for a duplicate `deployment_retrain` schedule (M8).
5. **Migration `e70c762be3f4` was edited in place.** That is fine while the branch is unmerged, but a dev database already stamped at `e70c762be3f4` (from the earlier T24 head) will be missing `deployments.live_since` and `drift_alerts.clean_streak`. Every Deployment query would then fail. Reset or re-stamp the dev stack before using this head.
6. **The payload key `event: "opened"` inside `data` reads ambiguously** next to the envelope's `event: "drift.alert"`. Consider `alert_event`. This is cosmetic, and the change is already shipped as a superset.

## Assessment
**Task quality:** Needs fixes

**Reasoning:** Seven of the eight Important items are fixed solidly, and the parks are acceptable. However, the drift signal is still untrustworthy for realistic feature counts: about 50% of checks breach and almost none resolve, and the only tuning knob silently disables checking because the window is fixed at 200. The fix also introduced persisted "none / 0.0" drift reports for checks where nothing was measured.

**Verdict: Changes requested.** Must-fix:
1. **New-1:** make the current window follow the config (or a `window_rows` setting); validate `min_samples` against the reference size and window; make the defaults trustworthy for wide models, either with about 500 samples or a sample-size-aware threshold; add a test with at least 20 no-drift features.
2. **New-2:** do not persist (or distinctly mark) drift reports in which no feature was scored; update `test_features_below_min_samples_are_not_scored`.
