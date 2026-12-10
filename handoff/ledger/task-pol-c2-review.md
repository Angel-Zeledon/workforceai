# POL-C2 review (feat/studio-v2-polc2)

### Spec Compliance
- Compliant for C2-1..C2-13. C2-4 is met client-side from the existing `params._ensemble` record (ensembleTrialName, stored name as fallback), an acceptable reading of "store kind/n/method".
- Verified: n_estimators clamped on both ends in the web and enforced server-side (422 `n_estimators_out_of_range`, in errors.json en/es); blend method/reason mapped by id/code; eventLog.msg.<kind> with raw text under "Technical details"; Cancel + confirm + progressbar aria-label in TrainingOverlay; chart ticks via useModelNames; setup.<param>.description via generator + localizer; visible train blocker with aria-describedby; event log cap notice, text filter, aria-live moved to a status node; formatDate/hour12 forced removed.
- No duplication of ERRS: `runs/failure_codes.py` describes stored run/trial failures (`failure_*`, `runs:failure.*`), separate from `ApiError`/`errors:codes.*`. Ensemble 422s reuse ApiError with one literal code (`ensemble_request_invalid`), with `reason_code` in params. Consistent with the errors catalogue test (test_error_codes passes).

### Checks run
- pytest test_failure_codes, test_runs, test_ensembles_api, test_ensembles_validation, test_error_codes: 54 passed. ruff check clean.
- vitest (FailureNote, TrainingOverlay, ensembleText, runs.i18n): combined run had 4 TrainingOverlay failures (findByRole timeouts, machine under load); TrainingOverlay alone: 11/11 pass. Treated as load flake.
- typecheck clean. lint: only pre-existing errors in untouched files (api/errors.ts:80, AlgorithmTuning.tsx:27).
- Merge: clean against feat/studio-v2 and feat/studio-v2-polc1. CONFLICTS with feat/studio-v2-bf4 in 8 files: api/types.ts, useRunProgress.ts, en+es errors.json, RunResults.tsx, api/ensembles.py, api/runs.py, runs/ensembles.py. Whichever merges second must resolve (bf4 also codes ensemble/run errors; reconcile ensemble 422 codes and Run error fields there).

### Strengths
Server-side coding keeps old rows covered (no migration); graceful fallback to server English for unknown codes; good unit coverage (ensembleText, FailureNote, eventMessage via drawer tests, clamp, cap).

### Issues
#### Critical / Important
None.
#### Minor (nice-to-have)
- RunDetail.tsx RunLogPanel (~line 357) still prints the raw `r.error`; use FailureNote with error_code (outside C2 ownership list, so follow-up).
- failure_codes heuristics are broad (e.g. "keyerror", "no rows", "cancelled" anywhere in text); falls back safely but may mislabel. Raw text stays under details, so low risk.
- EventLogDrawer filter useMemo has an eslint-disable exhaustive-deps; cap test renders 1000 rows (~17s).
- Controller: resolve bf4 conflicts at merge.

APPROVE
