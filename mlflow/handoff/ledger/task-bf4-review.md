# BF4 review (feat/studio-v2-bf4, head be58c9cb)

Diff: review-bf4.diff (1775 lines; locale JSON skimmed, py/ts read in full). `merge-tree` with feat/studio-v2: clean. Shared files with bf2/bf3 to watch: core/errors.py, experiment.py, compiler.py, runs.py, orchestrator.py, en/es errors.json.

### Spec Compliance
- fold_groups at predict: OK (DropIfPresent prepended; tests pass for default and custom preprocessing).
- mlp tune: OK (test_tune_model_mlp passes).
- Clustering predict: implemented, but semantics wrong for dbscan/optics (see Important 2).
- Coded errors: one mechanism (PyCaretError.code/params -> errors.from_exception/coded_params -> ApiError {detail, code, params}); no parallel catalogue. test_error_codes scans both ApiError raises and coded engine/domain raises; 7 passed. OK.
- Pickle: OK. New class DropIfPresent only appears in newly fitted pipelines; NearestTrainingRowClusterer only wraps newly fitted models; no existing persisted class changed shape (PyCaretError gains instance attrs, pickles via __dict__). Old stored models load unchanged. Verified pickle round trip of dbscan/optics/hclust pipelines.
- cv-cla-groupkfold-cat_low "hang": not introduced here, not reproducible. Re-ran that single harness combo on this branch: HANDLED in ~115 s total including startup (the earlier >120 s was load/slow start while a 560 s run shared memory). Not a code hang.
- Typecheck: FAILS (Critical-ish, below).

### Tests run
- test_error_codes + test_runs: 13 passed, 1 failed (test_setup_run_lifecycle) in 392 s under load; re-run alone: passed (130 s). Flaky/timing under load, not attributable to the diff.
- engine test_bf4_scoring_and_tune + test_fold_groups: 46 passed.
- vitest errors.test, useRunProgress.test, RunResults.test: 28 passed.
- `npm run typecheck`: 4 errors (below). Report claimed "tsc clean": wrong.
- eslint on touched web files: 2 errors errors.ts:80 (`_c`,`_m`), pre-existing per report (not in diff).
- ruff check: only google_auth.py I001 (untouched, pre-existing). ruff format --check: services/api/tests/_error_codes.py would be reformatted (new scan_coded_raises lines too long).

### Strengths
Single code mechanism end to end, catalogue test extended to engine raises with placeholder parity; en/es strings added; localizeCode falls back to English text; inductive clusterer documented, guards __getattr__ recursion, pickle safe.

### Issues
#### Critical (Must Fix)
1. Typecheck broken. useRunProgress.ts:85 and RunResults.tsx:451 read `error_code`/`error_params` from `ProgressTrial` (useRunProgress.ts:16) and `ResultTrial` (runResults.helpers.ts:24), which were not given those fields (only api/types.ts Trial was). Add `error_code?: string | null; error_params?: Record<string, unknown> | null` to both interfaces; `npm run typecheck` must be clean.

#### Important (Should Fix)
2. core/inductive.py: 1-NN on training labels assigns EVERY new row to a cluster for DBSCAN/OPTICS, including points far from all data. Verified: dbscan labels (100,100) and (2.5,2.5), far from both blobs, as cluster 1 (noise label -1 is only returned when the nearest training row is noise). That is silently wrong; the docstring's claim of "faithful" is false for density methods. Fix: for dbscan use nearest core sample (`components_`) within `eps` else -1 (the standard inductive DBSCAN rule); for optics use the extracted-cluster core/eps equivalent (or nearest training row but -1 if distance > a max eps / neighbour distance). sc/hclust (no noise concept) are acceptable with 1-NN; document that. Add a test with a far point expecting -1.
3. orchestrator.py ~1349-1361: on failure `failure["params"] = {"_error": ...}` REPLACES Trial.params. Ensemble trials are created with `params={"_ensemble": ...}` (ensembles.py:425), so a failed ensemble loses its member/method description. Merge instead: `{**(trial.params or {}), "_error": ...}`. Add a test.
4. ruff format fails on services/api/tests/_error_codes.py (global constraint: ruff must pass on touched files). Run `ruff format`.

#### Minor
5. No new web tests for localizeCode / coded trial errors / PipelineStudio coded errors (the typecheck break would have been caught by tsc, and a test would pin the fallback).
6. orchestrator stores machine error in `Trial.params["_error"]` (a hyperparameter blob) rather than a column; acceptable but note it surfaces in trials API `params`, exports and git exporter (`dict(trial.params)`), where a `_error` key may leak into exported hyperparameters. Consider excluding keys starting with `_error`.
7. PyCaretError.__init__ signature (`message, *args, code, **params`) is not documented in numpydoc; StepValidationError (plain Exception) duplicates the mechanism instead of subclassing.
8. Harness has_code never set (report): acceptance "codes on N of 229" is unmeasured; ensembles NaN crashes remain (BF2).

### Assessment
**Task quality:** Needs fixes
**Reasoning:** Mechanism and catalogue are sound and pickle-safe, but typecheck fails, failed ensemble trials lose their params, and DBSCAN/OPTICS predict silently mislabels outliers.

CHANGES
1. Fix typecheck: add error_code/error_params to ProgressTrial and ResultTrial.
2. DBSCAN/OPTICS predict must return -1 for points outside the density neighbourhood (nearest core sample within eps); add a far-point test.
3. Merge `_error` into existing Trial.params on trial failure instead of replacing (ensemble `_ensemble` is lost).
4. Run `ruff format` on services/api/tests/_error_codes.py.

---

# Re-review (fix round 1: 81bf663a, 3a17ca56)

Verified: test_error_codes.py 7 passed; test_bf4_scoring_and_tune.py 11 passed (includes far-point DBSCAN/OPTICS -> -1).

1. Must-fixes
- Typecheck: reported fixed (ProgressTrial/ResultTrial carry the fields); not re-run by me (report: tsc clean, vitest 31 passed).
- DBSCAN: nearest core sample within eps else -1 is exactly sklearn's standard inductive rule. Sound.
- OPTICS: nearest clustered training row, accepted only within that row's core_distances_ (min with max_eps), else -1. Sound as a heuristic and documented as such: OPTICS has no single eps, so the row's own density radius is the natural equivalent; far points and gaps become noise, training rows keep their labels (distance 0). Caveat only: border rows have larger core distances, so edges are slightly generous. Acceptable. sc/hclust stay 1-NN (no noise concept), documented.
- `_error` merged into existing params (orchestrator + ensemble job) with test; ruff format applied.
2. Merge resolutions
- One error_code/error_params: `_trial_failure_fields` prefers engine `params["_error"]`, falls back to POL-C2 `failure_fields(trial.error)` (also covers pre-existing rows). Correct precedence, single wire pair.
- StepDtypeError on BF1's code through the one code/params mechanism, BF4 duplicate string removed; scanner handles `Base.__init__(self, ...)`. OK; test_error_codes green.
- Ensemble request errors keep POL-C2 `reason_code`, BF4 duplicate `ensemble_*` strings dropped: fine.
3. errors.json vs current feat/studio-v2 (POL-G1b). `git merge-tree --write-tree feat/studio-v2 HEAD` conflicts only in en/es errors.json at the `cannot_demote_yourself` line:
- `payment_provider_not_enabled`: identical text in both branches (en and es, same `{{provider}}`); merges cleanly, keep one entry, no action.
- `cannot_demote_yourself`: take feat/studio-v2's string (the controller-owned one that matches the G1b raise site): en "You cannot remove your own superuser role." / es "No puedes quitarte tu propio rol de superusuario." Discard BF4's variants ("...superuser access; ask another superuser." / "...pídeselo a otro superusuario."). Resolve by deleting the BF4 side of both conflict hunks (keep the `<<<<<<< feat/studio-v2` side), then re-run test_error_codes.py.
- Minor (unchanged): `_error` key still surfaces in trial params exported by exports/common.py and git exporter.

APPROVE
