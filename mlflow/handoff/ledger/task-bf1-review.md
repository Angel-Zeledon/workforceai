# BF1 review - dtype gate (branch feat/studio-v2-bf1, 3 commits, merge-tree clean vs feat/studio-v2)

## What was done (no implementer report; reconstructed from the diff)
- Engine: new `steps/dtypes.py` (single kind vocabulary: numeric/categorical/datetime/text/boolean/empty; object columns resolved by sampling; `accepted_kinds` / `step_accepts`). `TransformStep.accepted_dtypes_for` (looser than `applicable_dtypes`: numeric steps take booleans, encoders take numeric/text/bool; imputation mean/median numeric only) exposed on the card as `accepted_dtypes`.
- Compiler: every compiled pipeline now starts with `BoolToInt`, wraps each step's columns in `KindFilter` (an incompatible column is skipped instead of crashing), and ends with `AutoFeaturePrep` (ordinal-encodes categoricals with -1 for unseen/missing, expands date strings to year/month/day/dow(/hour), casts bools, drops all-null / constant / free-text columns, records `notes_` and logs). `simulate_schema` raises a new `StepDtypeError` for a step on an incompatible kind.
- API: `StepDtypeError` becomes a coded 422 `step_step_id_cannot_run_on_column` (params step_id, step_type, column, dtype, accepted) on create, update and execute (execute judges the real frame, sampled); `/validate` errors now carry `code`+`params`; dataset profile kinds for object columns use the engine rule (datetime/text/boolean).
- Web: shared `stepCompatibility.ts` (mirrors engine), step catalog hides steps no dataset column can feed, column picker warning and "select all matching" use accepted kinds, localized validation text, en/es strings.
- Tests: engine `test_steps_autoprep.py`; API `test_pipeline_specs_step_dtypes.py`; web `stepCompatibility.test.ts`.

## Spec compliance
- Engine auto-handles string/date/text/bool/all-null: done (verified by tests + replays).
- Coded 422s: done, code scans statically (placeholders match raise-site params, checked by hand since the suite stops at a pre-existing failure, below).
- "Prevented in the UI": PARTIAL. Catalog hides unusable steps and the picker flags mismatches, but incompatible columns stay selectable (checkbox enabled, warning triangle only; StepConfigPanel.tsx ~L120-160). The user only learns on save via 422. `compatibleColumns` / `incompatibleSelection` in stepCompatibility.ts are exported but unused (dead code), which is the mechanism that was meant to do this. No StepConfigPanel test covers it.
- Bugbash "89 false blocks" direction: addressed via the looser accepted set (bonus).

## Checks run
- Engine: test_steps_autoprep, time_series, feature_names_contract, structural_imputation, registry, describe_steps, scaling, encoding, text: 99 passed, 2 skipped. One new-test ConvergenceWarning (`test_no_steps_still_gives_a_numeric_frame`, LogisticRegression max_iter) - noise, Minor.
- API: test_pipeline_specs_step_dtypes + test_pipeline_specs_api: all pass. test_error_codes: 3 fail ONLY on `payment_provider_not_enabled` (billing.py, not in this diff, missing from base catalogue; pre-existing on feat/studio-v2). New code verified manually: present in CODES, en+es placeholders subset of params.
- Web: `npm run typecheck` clean; vitest stepCompatibility + StepCatalogPanel + StepConfigPanel 25 passed; eslint on touched files: only 2 errors at api/errors.ts:80 (`_c`,`_m`), outside the diff (pre-existing).
- Replays (bugbash fixtures): rc04 (tfidf on numeric) OK; rc58 (winsorization on bool) OK; rc10 (impute mean on cat) OK; rc03 (raw cat, lr) no longer crashes at trial, now fails at `predict:nan` = root cause 2 (NaN at predict, separate item, not BF1). rc24 (date_extraction on cat, time series) CRASH "No module named 'sktime'" = environment (sktime absent), not verifiable here.

## Strengths
Single shared kind rule across engine, compiler, profile and API; KindFilter is picklable/stateless; auto-prep decisions are logged and recorded; 422 is coded and localized in en+es; validate returns codes; dataset-schema path and real-frame path both covered; clean merge.

## Issues
### Important
1. UI does not prevent picking an incompatible column (see above). Disable the checkbox (with tooltip) for columns `isKindCompatible` rejects, drop already-selected incompatible names via `incompatibleSelection` when params change (e.g. imputation strategy), and add a StepConfigPanel test.
### Minor
2. Dead exports `compatibleColumns` / `incompatibleSelection` (resolved by fix 1).
3. Silent dropping of text/constant/all-null columns is only logged server-side; `notes_` is not surfaced to the run result/UI. Acceptable now, worth a follow-up.
4. ConvergenceWarning in the new engine test: set `max_iter` or filter.
5. `_step_error` uses deprecated `HTTP_422_UNPROCESSABLE_ENTITY` (matches existing code; warning only).

## Release-notes text (for docs/revamp/release_notes_pycaret4.md, controller to add)
**Pipeline Studio: dtype-aware steps (BF1).** Steps are now checked against column kinds (numeric, categorical, date, text, boolean, empty). The step catalog hides steps no column can feed, the column picker flags incompatible columns, and saving or running a spec with a step on a column it cannot process returns a coded 422 naming the step and column. The engine no longer crashes on raw string, date, text, boolean or all-null columns: booleans become integers, categoricals are ordinal-encoded, date strings are expanded to year/month/day/day-of-week, and all-null, constant or free-text columns are dropped, with each decision logged. The validator accepts what the engine can really run (for example numeric steps on boolean columns).

## Verdict: CHANGES
Must-fix:
1. Make the column picker actually prevent incompatible selections (disable checkbox for incompatible columns, prune incompatible selections when params change) using the shared helpers, plus a StepConfigPanel test.

---

# Re-review (fix round, commit ab35197d)

Diff basis: merge-base b523ffe3 (current feat/studio-v2 tip) .. HEAD; 24 files, only BF1 content (no stray studio-v2 changes).

1. Must-fix satisfied: YES.
   - Wizard columns slide disables incompatible columns via `withDtypeBlocks` (reason `dtype`, en + es string `wizard.columns.blocked.dtype`, rendered by `blockReason` and exposed as the description); "all <kind>" skips blocked ones.
   - `pruneIncompatible` runs in the params `onChange` (StepWizard.tsx), using `incompatibleSelection`; `fitParamsToKinds` avoids a false block for imputation on categoricals. `compatibleColumns`/`incompatibleSelection` are now used.
   - No duplicated logic: `stepBlockFor` (transform side) and `withDtypeBlocks` (column side) both go through `acceptedKinds` / `acceptedKindsAnyParams`. Minor: `isStepOffered` in stepCompatibility.ts is now unused outside its own test (dead export; the catalog panel it served is gone). Not blocking.
2. Merge resolution correct: PipelineStudio.tsx differs from feat/studio-v2 by only the import and `validationErrorText` line (StepWizard layout intact); compiler.py and pipeline_specs.py diffs are exactly the BF1 changes (no conflict residue, StepCatalogPanel/StepConfigPanel gone, no dangling references: typecheck clean).
3. Booleans through numeric steps: OK. I compiled specs with a real bool column, a nullable `boolean` column and an object True/False/None column through standard_scaler, imputation mean and median, and winsorization: all fit_transform without error (bool is cast by `BoolToInt` first; the object-with-None column also works because sklearn coerces it). Accepted rule is safe for the engine. Unrelated residue: a column of nullable-boolean/object bools is not NaN-imputed unless the user adds a step (existing root cause 2/3).
4. Vitest (single worker, one at a time) on the BF1 branch: `PipelineStudioList.test.tsx` 13/13 pass; `PipelineStudio.linkedDataset.test.tsx` 1/1 pass. No failures, so no baseline run on feat/studio-v2 was needed (nothing to classify as pre-existing vs regression). Also: typecheck clean; StepWizard.test, stepWizard.helpers.test, stepCompatibility.test pass (3 files).
   Note: both worktrees share one node_modules, so stack traces show studio-v2 paths; sources run are the branch's.

Not re-run this round (unchanged since round 1): engine, API and error-code suites (round-1 results stand; the `payment_provider_not_enabled` test_error_codes failure was pre-existing).

## Verdict: APPROVE
