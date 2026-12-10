### Spec Compliance
- ✅ Spec compliant (engine search_algorithm + fixed_params + grid cap, per-model `tuning` validated with 422, tune after create in the worker, manual params fixed / catalogue space searched, UI row, tests at engine/API/web).
- ⚠️ Cannot verify from diff: "baseline trial is never tuned". `Trial.is_baseline` does not exist on this branch (baseline task lands separately). Both guards (`getattr(t, "is_baseline", False)` in dispatch.py:321, `payload.get("is_baseline")` in orchestrator.py:940) are inert today; the payload never carries `is_baseline`. No test covers it.
- ⚠️ Web typecheck/lint/engine/API pass claims taken from report; not re-run. Reviewed the diff only (one pass, 1390 lines); spot-checked distributions.py, dispatch.py, supervised.py tail.

### Strengths
- Validation is thorough and consistent: bool/float/out-of-range n_iter (1..200) and folds (2..10), unknown keys, unknown method, non-dict, non-clf/reg task, no search space left after manual params, grid > 500 -> 422 with a clear "use random search or fix more parameters" message. Grid size is computed from the same catalogue tune_grid minus fixed params in both API and engine, so the two caps agree. Engine raises ValueError too (defence in depth).
- Scipy sampling is right: `uniform(lower, upper-lower)` (loc/scale, so upper inclusive-ish), `randint(lower, upper+1)` (upper inclusive, matching IntUniformDistribution docs), `loguniform` only when lower > 0, `_LogUniformInt` has the rvs(size, random_state) interface sklearn needs, bad ranges fall back to the discrete grid. This also fixes the old `get_base()` bug (uniform(lower, upper) as loc/scale).
- `model_tuning` is stripped from `trial_plan_params`; `tuning`/`fixed_params` ride only on that model's own job; `fixed_params` comes from manual params only (auto-mode params ignored). Compare-only keys still do not leak (e2e test asserts it). `best_params` converted to plain Python so it is JSON-safe.
- Reuses `_best_params`/`_cv_history` keys so the Trial detail panel works with no migration. e2e test genuinely proves tune ran (criterion absent from best_params, manual value kept on the trial).

### Issues
#### Critical (Must Fix)
None.

#### Important (Should Fix)
1. AlgorithmTuning.tsx:234 + AlgorithmsStep.helpers.ts:337 (`selectionFromEntries`), AlgorithmCard.tsx:107. When tuning is disabled after the user already chose Random/Grid (e.g. they then set every searchable param manually, or the task is unsupported), the UI shows "None" and the disabled reason, but `entry.tuning` is still present and `selectionFromEntries` still sends it. Train then fails with a 422 the user cannot explain from a row that displays "None". Fix: in AlgorithmCard, when `tuningReason !== null` and `entry.tuning` is set, drop it (effect calling onChange without tuning), or make `selectionFromEntries` take the same disabled computation; add a test (set all "Search space" params manual after choosing Random -> payload has no tuning).

#### Minor (Nice to Have)
2. orchestrator.py:940 / dispatch.py:321 - baseline guard is dead code today (see compliance note). Fix: gate on the trial row in the worker (`getattr(trial, "is_baseline", False)`), not on a payload key that is never written, and add a test once the column lands (or a test now using a stub trial attribute).
3. supervised.py (no-search-space fall-through, ~lines 610-628) + orchestrator.py:1203. If the registry lookup yields no space, `tune_model` silently does a plain CV fit and returns `search=None` with `best_params = all params`; the worker still records `_tuning` as if a search ran. API validation makes this unlikely but the catalogue and the session `model_registry` can differ. Fix: worker checks `tune_result.search is None` and records `{"skipped": "no search space"}` or fails the trial.
4. supervised.py `_random_search_space` `except Exception: continue` swallows range errors silently (e.g. loguniform with lower==upper) and degrades to grid points without a log event. Fix: log a warning event naming the param. Also IntUniform log uses rint of a continuous sample, so endpoints get half probability (cosmetic).
5. test_task17_tune_search.py:885 - the sampling test only asserts `hasattr(rvs)`. Nothing verifies bounds. Fix: draw ~200 samples with a seeded RNG from a UniformDistribution, IntUniformDistribution (assert both inclusive endpoints reachable and dtype int), and log variants, and assert range/type.
6. AlgorithmCard.tsx:97-103 - `enabled: open` fires one catalogue request per card on mount (cards default open) even in Automatic mode; a saved selection of N algorithms issues N parallel requests (deduped per id, staleTime Infinity, so no repeat storms, and closed cards do not fetch). Acceptable, but consider staggering/prefetch via one list call. Also on query error `tuningDisabledReason` returns null so tuning stays enabled and the server 422s. Fix: treat `card.error` as a disabled reason ("Could not load search space").
7. AlgorithmsStep.test.tsx:393 - removed `expect(modelMock).not.toHaveBeenCalled()` with no replacement. Add tests: closed card makes no request; "Every searchable parameter is set manually" copy; exactly one request per open card.
8. Duplicated limit: 500 appears in model_selection.py MAX_GRID_COMBINATIONS, supervised.py default `max_grid_size=500`, and the tooltip copy (AlgorithmTuning.tsx:259); likewise 10/5 defaults in three places. Fix: have the worker pass `max_grid_size=MAX_GRID_COMBINATIONS` and expose limits via the describe API, or add a comment tying them.
9. Grid search silently ignores params that only exist in tune_distribution (API only rejects when no discrete grid exists at all). Surface in the tooltip or the run params.
10. Random search with a purely discrete space and n_iter > grid size emits a sklearn UserWarning in the worker; clamp n_iter to the space size when all values are lists.

### Assessment
**Spec compliance:** ✅
**Task quality:** Changes requested
**Reasoning:** Backend validation, dispatch isolation and sampling are correct and well tested; the one real defect is the UI sending hidden `tuning` while the row displays "None" (finding 1), plus weak sampling/baseline/request-count test coverage.
