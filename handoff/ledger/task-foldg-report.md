# Task FOLDG report: group-aware cross-validation (fold_groups)

**Status:** DONE_WITH_CONCERNS (see Concerns)
**Branch / worktree:** `feat/studio-v2-foldg` in `.worktrees/sv2-foldg`, base `79d112cd`
**Migration:** none (settings live in JSON columns).

## Commits

| SHA | Summary |
|---|---|
| `53c10899` | feat(engine): group-aware CV with fold_groups and group fold strategies |
| `96c1a6e1` | feat(api): validate and pass group-aware CV settings to the engine |
| `620412a0` | feat(web): cross-validation card with group column in Studio and classic form (+ release note) |

## Engine (`packages/engine/pycaret/`)

- **New `core/group_cv.py`.** `GROUP_FOLD_STRATEGIES`, and `GroupBoundSplitter`, which wraps a splitter and carries the group labels as a Series keyed by row index. `split(X, y, groups=None)` looks the labels up by `X.index`, falling back to position for arrays of the same length. So sklearn callers that never pass `groups` still get group-aware folds: `GridSearchCV`, `RandomizedSearchCV`, optuna's `cross_validate`, `StackingClassifier`/`Regressor`, `CalibratedClassifierCV` and our `_cross_validate_supervised`. Because the lookup is by index, the splitter also works on inner fold subsets and on train plus holdout at `finalize_model`.
- **`Experiment(fold_groups=...)`.** Also on `ClassificationExperiment` and `RegressionExperiment`, and listed in `get_config`. It takes a column name or array-like labels aligned with the data passed to `fit`.
  - A column name: the column is dropped from `X`, so it never becomes a feature or reaches `custom_preprocessing`.
  - The train/test split becomes `GroupShuffleSplit`. `train_size` is then the share of groups, and the holdout is not stratified (documented in the class docstring).
  - The label encoder is fitted on all of `y`, so a class that lands only in the holdout still encodes.
  - `_fit_state` gains `fold_groups` (labels for train plus holdout) and `fold_groups_column`.
- **New `fold_strategy` values.**
  - `groupkfold` builds `GroupKFold`.
  - `stratifiedgroupkfold` (classification only) builds `StratifiedGroupKFold` with shuffling, seeded with `session_id`.
  - Both are built in `_build_supervised_fold_generator` and bound to the groups.
- **Validation (`ConfigurationError`).** Setup raises for:
  - a group strategy without groups;
  - groups with a non-group strategy;
  - `stratifiedgroupkfold` on regression;
  - a missing column, or the target used as the group column;
  - array labels whose length doesn't match the data;
  - missing labels;
  - fewer than 2 groups;
  - fewer training groups than folds;
  - a group split that leaves a single class in training.
- **`_resolve_cv(fold, groups=None)`.**
  - `fold=<int>` builds the group splitter with that fold count.
  - A splitter passed as `fold` is bound to the experiment's groups.
  - A per-call `groups=` (a column name, either the `fold_groups` column or a feature column, or one label per training row) replaces the setup groups. It needs a group strategy or a group splitter, otherwise it raises.
- **Per-call `groups=` on every CV verb.** I could not find PyCaret 3 code in the repo; the legacy directory was deleted. I used the PyCaret 3 public name `groups`. The verbs: `create_model`, `compare_models`, `tune_model`, `ensemble_model`, `blend_models`, `stack_models` (inner and outer CV), `calibrate_model`. `compare_models` now resolves the splitter once, so a bad `fold`/`groups` value fails the call instead of being swallowed per model by `errors="ignore"`.
- **Time series.** `fit` rejects group strategies before sktime is imported. TS `create_model`, `tune_model` and `compare_models` reject `groups=`. `TimeSeriesExperiment` has no `fold_groups` parameter.
- **`describe_setup_params`.** Adds `stratifiedgroupkfold` for classification and a `fold_groups` COLUMN card for classification and regression. It already listed `groupkfold`, which setup used to ignore silently.

## API (`services/api/pycaret_server/`)

- **New `api/cv_settings.py`.**
  - `check_group_settings` applies only the group-related rules, so classic `setup_params` that never mention groups behave as before. It checks:
    - time series and unsupervised tasks are refused;
    - group strategy and groups are paired;
    - `fold_groups` is a string;
    - the column is not the target;
    - the column exists in the dataset, when the columns are known;
    - no enabled step uses the column.
  - `validate_validation_block` checks the shape of `model_selection.validation`: known keys, `fold` from 2 to 20, and the strategies allowed per task.
  - `validation_setup_params` maps the block to setup params.
- **`model_selection.py`.** It validates the `validation` block, and `run_plan_from_selection` keeps it out of plan params.
- **`pipeline_specs.py`.**
  - Create, update and `create_spec_family` check the target, the steps and the dataset schema columns.
  - Execute checks against the real frame's columns. The frame is loaded only when a group column is set.
  - Execute merges `validation_setup_params` into `setup_overrides`, so the settings reach the run snapshot and every trial job.
- **`experiments.py`.** Classic `setup_params` get the group checks at create.
- **`runs/orchestrator.py`.** `_build_experiment` removes the `fold_groups` column from `_pipeline_spec_columns`. This matches what the engine feeds the steps, and a step that references the column fails schema simulation.
- **`runs/ensembles.py`.** A run with plan-param `groups` is no longer refused for blend and stack; `ensemble_cv_kwargs` forwards `groups`. Setup-level `fold_groups` need nothing here, because the ensemble's experiment is rebuilt from the snapshot's setup params.

## Web (`apps/web/src/`)

- **New `ValidationSettings.tsx` and helpers.** A "Cross-validation" card in the Studio Algorithms step, for classification and regression only (hidden for time series):
  - three controls: CV folds (2 to 20), Fold strategy (a select with the per-task strategies) and Group column (None plus candidate columns);
  - each control has a "?" tooltip that says what it does, its range and its effect;
  - picking a group column switches to the group strategy (Stratified becomes Stratified group), and clearing it switches back;
  - a mismatch shows an alert and disables Train;
  - settings the user never touches are not stored, so existing specs stay unchanged.
- **Candidate group columns.** The profile columns minus the target and minus columns that an enabled step uses (`groupColumnCandidates`, wired in `PipelineStudio.tsx`).
- **Classic `ExperimentConfigForm`.** A "Group column" field with a "?" tooltip: a select over the data source's columns, or a text box when the columns are unknown. It applies the same strategy auto-switch and adds the label for `stratifiedgroupkfold`.
- **i18n.** New `validation.*` keys, plus `configForm.cv.groupColumn*`, in both `en` and `es`. UI copy is in English, with Spanish translations alongside.
- **`IntBox`** is now exported from `ForecastSettings.tsx` and reused.

## Tests

- **Engine, `packages/engine/tests/test_fold_groups.py` (37 tests).**
  - Red first: the first run failed on the `fold_groups` kwarg.
  - Green: 37 passed.
  - Coverage:
    - the group column is not a feature;
    - the train/test split shares no group between train and holdout (column and array-like labels);
    - no group appears in more than one validation fold, and no validation group is trained on within its fold;
    - the `fold=<int>` override stays group-aware;
    - `stratifiedgroupkfold` is built with its seed;
    - predict works on new data that still has the group column;
    - every invalid configuration raises a clear error;
    - every verb is checked with a recording `GroupKFold` that asserts it received groups and that no fold leaked: compare, create, tune, ensemble, blend, stack (inner CV group-bound), calibrate;
    - a default-CV stack is group-bound and finalizes;
    - the per-call `groups=` paths (column name, array, wrong length, non-group strategy, explicit splitter);
    - an experiment without groups is unchanged;
    - time series rejects groups;
    - the `describe_setup_params` cards.
- **Engine regression.** `test_fold_int_override.py` plus `test_session27_combine.py`: 35 passed.
- **API, new `services/api/tests/test_fold_groups_api.py`.**
  - Shape rules (13 parametrized cases), good blocks, and the target, step and dataset rules.
  - Setup-params mapping and plan-params exclusion, and `_build_experiment` with the group column.
  - Endpoint tests: the target as group column is refused, a step on the group column is refused, a TS spec is refused, and execute is refused when the column is missing from the data.
  - Execute end to end with inline data: the snapshot and every trial job carry `fold_groups`, and the run succeeds.
  - Classic experiment create: 3 refusal cases and 1 success.
  - Together with the updated `test_ensembles_validation.py`: 46 passed.
  - These tests were written after the API code, so I never saw them fail. The engine side was strictly test-first.
- **API regression.** `test_pipeline_specs_models.py` plus `test_pipeline_specs_api.py`: 53 passed.
- **Web, new `AlgorithmsStep.validation.test.tsx`.** It covers:
  - the fields and their tooltips;
  - the tooltip text;
  - the per-task strategies;
  - the auto-switch and that Train saves the block;
  - Train blocked by a mismatch;
  - untouched settings are not stored;
  - the card is hidden for TS;
  - the helper rules.

  Results:
  - With `AlgorithmsStep.forecast.test.tsx`: 18 passed (10 new).
  - `experiments.i18n.test.tsx` and `studio.a11y.test.tsx`, which render `ExperimentConfigForm`: 16 passed.
  - `npm run typecheck` is clean.
  - `npm run lint` found one unused variable in the new helper. I fixed it and re-linted the touched files clean; I did not rerun the full lint.
  - `npm install` had modified `package-lock.json`; I reverted it.
- **Ruff** check and format pass on every touched Python file.

## Concerns

1. **A custom splitter object as `fold_strategy` is still ignored by supervised setup.** Setup only reads string strategies, as before this task. With `fold_groups` it is refused (it is not a group strategy). Passing the splitter as `fold=` works and gets the groups bound.
2. **The holdout is not stratified when groups are set** (`GroupShuffleSplit`), and `train_size` counts groups. This is documented in the docstring and in the tooltip.
3. **`calibrate_model(cv=<int>)` changed.** It now goes through `_resolve_cv`, so it uses the seeded, shuffled, group-aware splitter instead of sklearn's unshuffled one. `cv="prefit"`-style strings still pass through. This is noted in the release note.
4. **Plan-param `groups` (per-call) is forwarded to ensembles.** Trial dispatch passing `groups` into `create_model` was not exercised end to end. Setup-level `fold_groups` is the supported Studio path.
5. **Not tested here:**
   - Per-call `groups` on a stack, followed by `finalize_model`. Labels for training rows only can't cover holdout rows, so this raises a clear `ConfigurationError`. Setup-level groups cover all rows.
   - The time-series verb-level `groups=` rejection, which needs sktime.
6. **Release note.** One `ADDED`/`CHANGED` entry was appended under Session 2026-11-11 → Added. Nothing existing was edited.
