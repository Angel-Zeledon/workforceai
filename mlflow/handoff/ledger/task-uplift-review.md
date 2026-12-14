# Security review: uplift (feat/studio-v2-uplift)

Scope: services/api/pycaret_server/api/uplift.py, uplift/engine.py, config.py, UpliftPanel.tsx. Static read only, no tests run.

## Authz (OK)
- GET uses `_run_access(..., "viewer")`, POST uses `"editor"` (uplift.py:130, :441), via `require_run_role` on the run's project. Test asserts viewer POST = 403 (test_uplift.py:191).
- Data load goes through `load_run_frame`, which pins the read to the run's own workspace (plots.py:188-200). No cross-workspace dataset read.
- Targeting rows return up to 200 rows of the run's own dataset (6 columns) to an editor of that project; same exposure level as other run data views. The GET (viewer) returns only column names, 2 sample values per candidate column (`values`, uplift.py:106,113) and classes. That is a small sample-value disclosure to viewers, consistent with other viewer-level report endpoints. Acceptable.

## Resource bounds
- Rows capped at 50k, features 100, balance check capped 20k, one-hot max 20 categories: good.
- Rate limit 10 / 600 s per user, applied before the access check (uplift.py:434): a viewer or a user with no access can burn their own quota only; fine.
- No wall-clock timeout and no global concurrency cap. Worst case per request: balance AUC (3 HGB fits) + 3 folds x 2 models (t-learner) on 50k x 100 features, or random_forest 100 trees x 6 fits with min_samples_leaf=30 on 50k rows. Roughly tens of seconds to a few minutes of CPU, in a sync handler (threadpool). 10 requests per user per 10 min, many users in parallel, can saturate the API workers (the same process serves everything). `n_jobs=1` and HGB is multithreaded by OpenMP by default (it will take all cores per fit). This is a DoS-by-tenant risk, not a data risk. See SHOULD.
- `load_run_frame` loads the whole frame before the 50k cap; same as sibling endpoints, not new.

## CSV export injection (FIX)
- UpliftPanel.tsx:22-29: `esc` only quotes and doubles quotes. Cell values come from the user's dataset (`r.values[c]`, strings up to 40 chars from `_json_value`, uplift.py:215). A categorical value like `=HYPERLINK(...)` or `@SUM(...)` is exported as a live formula when opened in Excel/Sheets. The repo already has the convention (FORMULA_PREFIXES in pred_schedules/output.py:24, run_downloads.py:64). Datasets may be uploaded by another member, so this is a real cross-user vector.

## Leakage of other users' rows
- None found: single run frame, same workspace, role-gated. Nothing stored, no migration.

## MUST
1. apps/web/src/components/uplift/UpliftPanel.tsx:22-29: neutralize string cells that start with `= + - @ \t \r` (prefix with `'`) in `csv()` for the dataset-derived columns (not the numeric `row`/`uplift` fields, or only when the value is a string), and add a test.

## SHOULD (non-blocking)
- api/uplift.py:441: add a per-process/global concurrency semaphore (or 429 when another uplift is running for the same user) and set `OMP_NUM_THREADS`/threadpool limit around the fit; consider a row cap lower than 50k for random_forest.

VERDICT: FIX
