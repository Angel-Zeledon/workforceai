# Task 24 re-review 2: drift alerts and scheduled retraining (fix round `e8bd4678`)

This is a scoped re-review of fix round 2 only.
- **Read:** `review-408e48d8..e8bd4678.diff`, in a single pass over all 13 files.
- **Code outside the diff:** I checked it only for the named risks listed under "Checks I ran".
- **Paths:** line numbers refer to the `sv2-t24` worktree at `e8bd4678`, under `services/api/pycaret_server/` unless a path says otherwise.

## Spec Compliance
- ✅ **Spec compliant.** The brief's scope is unchanged. This round tunes how the drift signal is computed and when retrains run.
- ⚠️ **Cannot verify from the diff:** I did not view the new fourth settings input in a browser at 375px or in dark mode. The code uses `grid sm:grid-cols-2 lg:grid-cols-4` and the existing tokens.

## Verdicts on the re-review 1 must-fixes

| # | Finding | Verdict | Evidence |
|---|---|---|---|
| New-1 | False alerts on wide models | **Partially addressed.** Numeric features, low-cardinality features and long-tail (Zipf) categoricals are fixed. Flat high-cardinality categoricals still false-alert; see **R2-1**. | See the four points below the table. |
| New-2 | Unscored checks stored as "no drift" | **Addressed** | See the points below the table. |

**New-1 evidence:**
- **The window follows the config.** The current window is limited by `cfg.window_rows` (`drift_monitor.py:231`, and in the fallback branch). The settings payload returns `window_rows`. The test `test_windows_follow_the_settings_and_min_samples_must_fit` asserts `n_current == 80` with `window_rows=80`.
- **Validation covers every write path.**
  - The check `min_samples ≤ reference_rows` and `≤ window_rows` is `_check_window_sizes` (`api/schedules.py:238`), called from `validate_spec` (`:206`). That covers the drift-settings PUT, schedule create and schedule PATCH.
  - I checked that PATCH replaces the whole spec and validates it (`api/schedules.py:381-383`), so a partial spec can't slip past. Missing keys fall back to their defaults. This is tested on PUT and PATCH.
  - The web form makes the same check before calling the API (vitest).
- **Defaults are 500 / 500 / 500** (`drift_monitor.py:74`).
  - I re-ran my 30-feature Gaussian null simulation from re-review 1. The math is right: PSI ≈ 0.004·χ²₉, so a breach needs χ²₉ > 50.
  - The new wide-model test (24 features) and the seeded comparison of 500 against 200 values per side both show the difference.
- **Remaining gap:** categorical features, where the top-10 + "other" bucketing still leaves one case open. See R2-1.

**New-2 evidence:**
- **Nothing is stored when nothing was scored.** `drift_monitor.py:299-311` returns `DriftCheckResult(None, reason)`, and no `DriftReport` row is written.
- **The reason reaches users.**
  - `POST /drift-check` returns it as `message`.
  - The scheduler sets `last_status = "skipped"` and puts the reason in `last_error` (`scheduler.py:154`).
  - I checked the consumers: the Drift panel shows "recorded nothing (too few values)", and only `error` gets the red box. `Schedules.tsx:116-121` falls back to a neutral pill for statuses it doesn't know.
- **Partial reports keep their gaps visible.** Under-sampled features in a partially scored report are excluded from `drift_score`; this is tested.
- **No consumer reads the 0 placeholder any more.**
  - The LLM payload drops `score` from `insufficient_data` entries (`api/llm.py:612-620`).
  - `DriftAnalysisModal` shows "not scored".
  - `DriftReportsCard` and `Monitoring.tsx` now only see reports with a real `drift_score`.
- **Test:** `test_features_below_min_samples_are_not_scored` asserts that no `DriftReport` rows exist, the message, the `skipped` status, `min_rows=1000` and `logs_since_live=120`.

## Verdicts on the re-review 1 Minors

| # | Verdict | Evidence |
|---|---|---|
| 1. Misleading minimum; fallback loads CSV for nothing | Addressed | `min_rows = max(100, 2·min_samples)` (`drift_monitor.py:159`). I checked this is the correct one-row threshold given the validation: total ≥ 2·min_samples means both the reference and the window reach min_samples. The UI shows `logs_since_live`. The training data is loaded only when the current side already has `min_samples` values (`:248`). Tested with `_training_reference` monkeypatched. |
| 2. Timed-out run not cancelled | Addressed | `_request_cancel` (`retraining.py:460-471`) is best-effort through `RunOrchestrator.cancel`. `timed_out_run_still_active` (`:474`) blocks new dispatch until the run is terminal, for at most 2 × `timeout_hours` from when the decision was created. The tick order is in-flight check, then stopping check, then dispatch (`:321`). Tested: cancel requested, skip while queued, dispatch after the run is cancelled, and the orphan escape at 13 h with a 6 h timeout. |
| 3. 422 names the wrong source | Addressed | `api/retraining.py:198-210`; tested. |
| 4. Untested M1 and M8 paths | Addressed | `test_read_only_roles_cannot_acknowledge_but_members_can` (viewer and service_account get 403, member gets 200) and `test_second_deployment_retrain_schedule_is_rejected`. |
| 5. Migration edited in place | Accepted by controller | No schema change this round: `window_rows` lives in the spec JSON. |
| 6. `event` key name | Not changed (acceptable) | Cosmetic. |

## Regression checks requested by the controller
- **`test_external_deployments.py` `min_samples=50`: legitimate, not masking a bug.**
  - At base `79af5586` the test only asserts that a report is produced from 120 external records. Its purpose is to check that external logs reach the drift path.
  - Under round-1 code with a 200 minimum, that "report" was entirely `insufficient_data`. It passed only because unscored reports were stored, which is the New-2 bug.
  - With `min_samples=50` it now asserts a genuinely scored report, so the test is stronger than before.
- **Effect of categorical bucketing on existing tests and consumers.**
  - **Tests:** the `color` feature in `_log_predictions` has 2 levels, and low-cardinality numerics have 10 levels or fewer. Both keep every level, so their PSI is unchanged.
  - **Other callers:** I grepped for `_psi_categorical` and `run_drift_check`. The only other callers are tests and `scheduler.py:363` (`drift_check` job map, which is signature-compatible). `test_session24` only does schedule CRUD and never computes drift.
  - **Cramér's V:** the `score` is unchanged, so `drift_score` and `drift_status` for categorical features don't move.
  - **The PSI itself does change.** It is the alerting input, and that leads to R2-1.
- **Retrain cancel + 2 × timeout.**
  - **Cancel reach:** `RunOrchestrator.cancel` (`runs/orchestrator.py:235-247`) only reaches a run that has a live cancel event. A still-queued run gets no event, so cancel does nothing. That matches the existing `POST /runs/{id}/cancel`. The 2 × timeout limit keeps the schedule from deadlocking.
  - **Concurrent retrains:** these remain possible only in worker or redis mode, after 2 × timeout. The report documents this, and it is acceptable.
  - **Which decisions block:** only `failed` decisions with a `run_id` whose run is not terminal. In practice that is only the timeout path.

## Checks I ran
- **PATCH spec semantics:** `api/schedules.py:376-383` replaces and validates the whole spec.
- **`validate_spec` with an empty spec:** it returns early (`:185`), so a spec-less `drift_monitor` (`test_session24`) uses the defaults, which are valid.
- **`last_status` consumers:** `ScheduleOut.last_status` is a plain `str`. `Schedules.tsx` falls back to a neutral pill, and `DriftAlertsPanel` shows the error box only on `error`.
- **`RunOrchestrator.cancel` semantics:** checked against `api/runs.py:151-166`.
- **Null-PSI simulation for flat categoricals.** I ran the real `pycaret_server.drift_monitor._psi_categorical` at the defaults (500 per side, 200 trials each):

  | Levels (all equally likely) | Median PSI | P(PSI > 0.2) | P(PSI ≥ 0.16) |
  |---|---|---|---|
  | 11 / 20 / 50 | 0.04 / 0.05 / 0.07 | 0 | 0 |
  | **100** | 0.087 | **7.5%** | **11%** |
  | **1 000** | 0.353 | **96.5%** | **99.5%** |
  | **10 000** | 0.321 | **99%** | **100%** |

  For comparison:
  - Zipf with 100 or 1000 levels: about 0–1.5% breach.
  - Every level unique, as with a pure ID column: about 0.15, just below 0.16.

## New issues

### Important (must fix)

**R2-1. A flat categorical with hundreds or thousands of levels still raises a false alert on almost every check with no drift. Once open, the alert never resolves.**
- **Where:** `drift_monitor.py:577-600` (`_psi_categorical`); the bucket choice is at `:588` (`keep = top PSI_BINS levels`).
- **Why it happens:**
  - The 10 "top" levels are chosen from the reference sample itself. With about 1000 near-equally-likely levels, those are the levels that happened to appear about 3 times out of 500. They are noise winners: in the current window they average about 0.5 occurrences and are often absent.
  - Each absent level then hits the 1e-6 floor and contributes about 0.006·ln(6000) ≈ 0.05.
  - The result is a median PSI of 0.35 with no drift at all.
  - The "clean" condition (every feature below 0.16) is almost never met, so the alert never resolves.
- **Why it matters:** zip codes, SKUs, cities, store IDs and agent IDs are realistic model inputs that clients send in prediction requests. A single such column makes the deployment's drift alert permanently open, which is exactly the "alert carries no signal" failure that New-1 was meant to remove.
- **What the new test misses:** `test_wide_model_without_drift_raises_no_alert_at_defaults` uses Zipf categoricals with 30 levels, where the top 10 are stable, so it cannot catch this.
- **Fix:**
  - Give a level its own bucket only when its reference count is well above sampling noise. A share of about 5% or more, or a count of at least about 25 at n = 500, keeps rank-1 Zipf levels and drops the noise-selected ones. Pool everything else into "other".
  - Alternatively, replace the 1e-6 floor with additive smoothing (for example +0.5 per bucket).
  - **Check I ran on the obvious variant:** a minimum count of 10 fixes 1000 levels (0%) but still leaves 100 levels at 3.5%. Use a threshold of about 5% share, or test the chosen threshold.
  - Add a test of flat 100-level and 1000-level categoricals at the defaults, asserting no alert. Keep a positive test that a real shift in a Zipf categorical still alerts.

### Minor
1. **The module docstring overclaims.** `drift_monitor.py` says that capping categorical PSI "keeps long-tail categoricals on the same footing". That is true for long-tail (Zipf) distributions but not for flat high-cardinality ones. Reword it once R2-1 is fixed.
2. **Cancel is a no-op for a queued run.** A timed-out retrain run that is still queued (with no worker yet) does not stop. It will train once a worker frees up, after the schedule has already moved on, so it wastes compute. Consider marking queued runs `cancelled` directly in the database. This is the same limitation as the existing `POST /runs/{id}/cancel`, so it is not blocking.
3. **Skipped decisions pile up.** Each tick during the "has not stopped yet" wait writes a `skipped` decision. With frequent schedules and a 6–12 h wait, that can be dozens of rows. This matches the existing "still running" behaviour and is only log noise.
4. **No hard floor on `min_samples`.** Users can set it back to 200, which reintroduces wide-model noise. The InfoTooltip warns about this. Consider an inline warning below 500. Optional.

## Assessment
**Task quality:** Needs fixes

**Reasoning:**
- **Fixed:**
  - New-2 is fully fixed, with every consumer checked.
  - The window and validation work for New-1 is correct on every write path.
  - All Minors are closed, and the external-deployment test change is legitimate.
  - Retrain cancellation and the 2 × timeout limit are sound.
- **Still open:** the new top-10 categorical bucketing selects noise levels for flat high-cardinality features. One zip-code-like column therefore still produces a permanent false drift alert at the defaults: 96.5% of no-drift checks breach with 1000 levels, measured with the real function.

**Verdict: Changes requested.** Must-fix:
1. **R2-1:** in `_psi_categorical`, give a level its own bucket only when its reference share or count is well above sampling noise (about 5%, or about 25 at n = 500), or replace the 1e-6 floor with additive smoothing. Add tests: flat 100-level and 1000-level categoricals at the defaults raise no alert, and a real Zipf shift still alerts.
