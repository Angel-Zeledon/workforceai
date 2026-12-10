# Hotfix: "Length mismatch" fails every trial of a run with certain Pipeline Studio steps

Date: 2026-11-22. Branch `feat/studio-v2-hotfix` (worktree `.worktrees/sv2-hotfix`), commit **ee50b6c0**.
Not pushed, not merged, not deployed.

## Evidence (prod, read-only)

- The 4 job ids from the worker logs are `trial` jobs of **one run, `0ed82a5e-9954-4868-95d1-c1b5e9a7126a`**
  (models mlp, rbfsvm, rf, dummy). All 4 trials have `status=failed`, error
  `ValueError: Length mismatch: Expected axis has 1 elements, new values have 0 elements`.
  The `jobs` rows themselves say `succeeded`: the handler records the failure on the trial.
- Payload: classification, target `party_winner`, `setup_params={}`, data source
  `us_presidential_election_results` = the bundled sample `/app/datasets/us_presidential_election_results.csv`
  (sha256 is the same as `datasets/us_presidential_election_results.csv` in the repo, so no customer data was involved).
  Schema: `cycle` int, `state` object, `dem_poll_avg` float, `dem_poll_avg_margin` float,
  `incumbent_party` object, `incumbent_running` int, `party_winner` object.
- `pipeline_spec_steps`: `date_extraction` (columns `[]`), `drop_columns [dem_poll_avg_margin]`,
  `one_hot_encoding [incumbent_party]`, **`frequency_encoding [state]`**.
- Every other trial in the last 7 days had no pipeline steps, and all of them succeeded (runs 6b71446c, 879da6c9 and the 11-15 runs).
  The only run with Studio steps is the one that failed, and every one of its algorithms failed, because the error happens in `setup`.

## Root cause

`compile_pipeline_spec` wraps each step in a `ColumnTransformer` and calls `pipeline.set_output(transform="pandas")`.
sklearn names a transformer's pandas output by calling `get_feature_names_out()` **with no arguments**.
Seven custom step transformers implemented it as `list(input_features) if input_features is not None else []`,
so with no arguments they returned `[]`, and pandas raised while renaming the 1 (or N) output columns to 0 names.
The faulty one in this prod run was `frequency_encoding`. Reproduced locally by fitting the exact spec on the bundled CSV:
steps 1 to 3 fit fine and step 4 (`frequency_encoding`) raises the prod error.

Affected step types (each one fails whenever it is enabled, on any dataset, any task that compiles Studio steps, and with any algorithm):
`frequency_encoding`, `target_encoding`, `binary_encoding`, `change_dtype`, `winsorization`,
`outlier_treatment`, `log_transform`. `rename_columns` had already been patched for the same issue with its own one-off fix.
Steps backed by sklearn's own transformers, the datetime and correlation steps, and the text steps were not affected.
Runs with no Studio steps were not affected.

## Fix

The new `pycaret.steps.base.InputNamesMixin` records `feature_names_in_` and `n_features_in_` in `fit`, and
`_input_names()` answers `get_feature_names_out` from them. The seven transformers use it, and `rename_columns`
now uses it too in place of its one-off fix. The fix touches only engine step classes. It needs no migration, adds no
dependencies, and changes no API or schema.

## Tests

- New file `packages/engine/tests/test_steps_feature_names_contract.py` holds one parametrised contract test that
  covers **every registered step**, fitted through `compile_pipeline_spec` (with pandas output) on 1 column and on
  2 columns. Each case checks that the output is a DataFrame with unique columns, that pass-through columns are kept,
  that the fitted step names its output when called with no arguments, and that `transform` works on new rows.
  Before the fix: 14 failed (the 7 steps above × 2 widths). After the fix: 55 passed, 1 skipped
  (`sentence_embeddings`, because the `text` extra is not installed).
- New file `services/api/tests/test_trial_pipeline_spec_steps.py` replays the exact prod trial payload, plus a second
  spec that uses the other repaired steps, through `_fit_experiment_from_payload` and then `create_model("dummy")`.
  Without the fix it fails with the exact prod error. With the fix: 2 passed.
- The existing engine step suites all pass: encoding, structural_imputation, outliers, scaling, datetime, registry,
  dimensionality, describe_steps, time_series, text, pipeline_compiler and custom_preprocessing_hook.
- ruff check and format are clean on the changed files.

## Safe as a prod hotfix?

Yes. Every file it touches is byte-identical between prod `2ac601ea` and this branch's base, and the commit applies
cleanly to `2ac601ea` (checked with `git merge-tree`). The local sklearn and pandas versions (1.7.2 / 2.3.3) match
the prod worker. No migration is needed. Saved models are not affected: no fitted pipeline can contain these steps,
because they never fitted. Deploying it only needs the api and worker images rebuilt and restarted.
The failed run (0ed82a5e) has to be launched again by the user, because failed trials are not retried.

## Follow-up (not in this hotfix)

`target_encoding` still cannot run in a supervised experiment. `_native_setup_supervised` calls
`custom_preprocessing.fit(X_train)` without `y` (`packages/engine/pycaret/core/experiment.py` ~L615), and the
target is label-encoded only after that point, so the step raises `target_encoding requires y at fit time`. Fixing it
means moving the label-encoding before the custom-preprocessing fit and passing the encoded `y`. That change belongs
in its own engine PR. No prod run has used `target_encoding` so far.
