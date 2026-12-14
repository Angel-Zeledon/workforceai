# Task 24 re-review 3: drift alerts and scheduled retraining (fix round `c01aacf8`)

This is a scoped re-review of fix round 3 only.
- **Read:** `review-e8bd4678..c01aacf8.diff`, all 3 files in full.
- **Paths:** line numbers refer to the `sv2-t24` worktree at `c01aacf8`, under `services/api/pycaret_server/` unless a path says otherwise.

## Spec Compliance
- ✅ **Spec compliant.** The brief's scope is unchanged. This round only changes categorical PSI bucketing and deduplicates the wait message in the retrain log.
- ⚠️ **Cannot verify from the diff:** nothing new. There is no web change this round.

## Verdict on the re-review 2 must-fix

**R2-1, flat high-cardinality categoricals false-alert: Addressed, as the controller ruled.**
- **What changed:** `drift_monitor.py` `_psi_categorical`.
  - A level gets its own bucket only when it holds at least `MIN_LEVEL_SHARE` (0.05) of the reference, and at most `PSI_BINS` (10) levels can qualify. Everything else is pooled into "other".
  - The 1e-6 floor is replaced by +0.5 smoothing per bucket, on both sides.
  - With fewer than 2 buckets the function returns 0.
- **Check I ran:** the real function at commit `c01aacf8`, 500 values per side. No-drift rows use 200 trials each; shift rows use 50 trials each.

  | Case | Median PSI | P(PSI > 0.2) | P(PSI ≥ 0.16) |
  |---|---|---|---|
  | Flat, 100 / 1 000 / 10 000 levels, no drift | 0.0 / 0.0 / 0.0 | 0 | 0 |
  | Zipf, 30 / 100 / 1 000 levels, no drift | 0.018 / 0.011 / 0.007 | 0 | 0 |
  | Zipf 30, mix reversed | 1.83 | 100% | n/a |
  | Zipf 30, top level swapped with the 4th | 0.51 | 100% | n/a |
  | 5 levels, all traffic moves to a level never seen in the reference | 12.1 | (single case) | n/a |

  - Re-review 2 measured 7.5% (100 levels) and 96.5% (1000 levels) breach rates with no drift. Both are now **0**.
  - Real shifts in skewed columns are still detected.
  - The implementer's own table matches mine.
- **Tests:**
  - `test_flat_high_cardinality_categoricals_stay_quiet_but_a_real_shift_alerts` runs zip (100 levels), sku (1000 levels) and a Zipf channel through the full API at the defaults. It asserts 4 quiet checks, then one alert on `channel` only, with one webhook.
  - `test_categorical_psi_pools_rare_levels_and_keeps_two_level_behaviour` covers the function directly.

## Low-cardinality numeric path through `_psi_categorical`

Numeric features with 10 or fewer distinct reference values go through this function (`drift_monitor.py`, `len(set(b)) <= PSI_BINS`). Check I ran, with the real function:

| Case | Result |
|---|---|
| Flat 10-level numeric code, no drift | median PSI 0.033, 0 breaches |
| One code moves from 10% to 25% | median 0.201, 52% breach |
| Binary with 1% ones, no drift | 0.001 |
| Binary, ones move 1% → 10% | median 0.201, 50% breach |
| Binary, ones move 1% → 30% | 1.07, 100% breach |
| Binary, 10% → 90% flip (existing test) | > 1 |

- **Binary is unaffected.** A rare level (for example 1% ones) is pooled into "other", but with two levels that is still one bucket per level, so the PSI is unchanged.
- **Smoothing is negligible here.** +0.5 against 500 values does not move these results.
- **Moderate shifts sit near the threshold.** That reflects PSI's magnitude, not this change; per-level bucketing gives the same values.
- **Existing tests:** `test_binary_feature_shift_alerts` and the two-level `color` features keep their behaviour.

## Minors from re-review 2

| # | Verdict | Evidence |
|---|---|---|
| 1. Docstring overclaims | Addressed (one remaining overstatement, see N3-2) | The module docstring now explains pooling and smoothing, and states the rare-level limitation. |
| 2. Queued-run cancel is a no-op | Left open by ruling | n/a |
| 3. "Has not stopped yet" decisions pile up | Addressed | `retraining.py:321-336`: if the newest decision has the identical skip reason, the tick returns that row instead of adding another. The reason includes the run id, so a different run starts a fresh entry. Skipping `_settle` also avoids firing a second `retrain.decision` webhook. The extended test asserts exactly 1 wait row after 3 ticks. |
| 4. No floor on `min_samples` | Left open by ruling | n/a |

## Is the accepted limitation documented honestly?

**Mostly yes.**
- **Module docstring (`drift_monitor.py`, around lines 30–37):** "Pooled, such a column is one bucket and stays quiet; the price is that a shift *among* rare levels (each under 5%) is not detected, only a change in how much of the traffic the common levels carry." That is accurate.
- **Report:** says plainly that "a flat ID-like column has no common levels".
- **What the wording undersells:** the limitation also covers a *collapse*. Check I ran:
  - A flat 1000-level column whose traffic moves entirely onto one level gives PSI **0.0**.
  - A flat 100-level column where one level goes from 1% to 30% gives median PSI **0.0** and no breach.

  A reader of the docstring can infer this, but it is not spelled out. Two places mislead (N3-1, N3-2).

## Regression checks
- **Other callers of `_psi_categorical`:** only `drift_monitor.py`, plus the tests. Numeric quantile `_psi` is unchanged, so `test_external_deployments` (numeric features) and the wide-model and null-rate tests are not affected.
- **Inputs the new code can see:**
  - An empty `current` or `base_n == 0` returns 0, which matches the old behaviour.
  - A single bucket on both sides returns 0.
  - A level not seen in the reference lands in "other", whose smoothed reference share is about 0.001. That still produces a large PSI when the new level dominates (12.1 above). One stray new value adds only about 0.002, down from about 0.015 under the floor, so stray values no longer cause spurious breaches.
- **Retrain dedupe:**
  - When the wait is already logged, `start_retrain` returns the existing `skipped` row. A manual "run now" during the wait therefore gets that same accurate row back.
  - The "still running" and timeout paths are untouched.
- **Tests:** I ran no pytest. The implementer reports 31 passed. The simulations above, which used the real function, gave me no reason to doubt that.

## New issues

### Critical / Important
None.

### Minor
- **N3-1. The release-notes text in the report is stale (action for the controller at merge).**
  - The round-2 delta still says: "Categorical PSI uses the 10 most frequent reference levels plus an 'other' bucket."
  - Round 3 added no replacement, so the release notes would describe a rule that no longer exists and would omit the limitation.
  - Suggested replacement: "**CHANGED** Categorical (and low-cardinality numeric) PSI gives a bucket only to levels with at least 5% of the reference (at most 10), pools all other levels into one 'other' bucket and uses +0.5 smoothing. A shift among rare levels, including a flat high-cardinality column collapsing onto one value, is not detected."
- **N3-2. The function docstring overstates what pooling still catches.** It says "a level that becomes or stops being common still moves its own bucket or 'other'". That is only true when the column has at least one common level. When every reference level is under 5%, there is one bucket and nothing moves. Add "(when the column has at least one level above 5%)".
- **N3-3. Columns that can't be monitored still show PSI 0.000.** Because every level is pooled, PSI is 0 by construction for a flat high-cardinality column. It still counts as evaluated, as clean for the resolve streak, and as `0.000` in the settings feature list, which reads as "stable".
  - Consider marking such entries, for example `"pooled": true` or `psi: null` with `kind: "chi2"`, so the UI can say "not monitored by PSI".
  - This is optional, because the controller has accepted the limitation.

## Assessment
**Task quality:** Approved

**Reasoning:**
- R2-1 is fixed. With the real function, flat 100-, 1000- and 10 000-level columns go from 7.5–99% no-drift breach rates to 0.
- Real skewed shifts, unseen levels, and the binary and low-cardinality numeric paths are still detected.
- No regressions were found.
- The accepted rare-level limitation is stated honestly in the module docstring and in the report. Only two clarifications remain, both Minor (N3-1 and N3-2).

**Verdict: Approved.** Must-fix: none. Controller action at merge: use the corrected release-notes line from N3-1, not the stale round-2 delta.
