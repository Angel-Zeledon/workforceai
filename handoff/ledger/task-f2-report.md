# Task F2 report: `fold=<int>` on every CV-running verb

**Status:** DONE_WITH_CONCERNS (concerns are scope notes, not failures; see below)
**Branch / worktree:** `feat/studio-v2-f2` in `.worktrees/sv2-f2`, base `5ca28928`

## Commits

| SHA | Summary |
|---|---|
| `1847e3fe` | fix(engine): resolve fold=<int> into the experiment's splitter on every verb |

## Root cause

The ticket assumed some verbs already turned an int `fold` into a splitter. None did. The code had no shared helper. Every verb did `cv = fold if fold is not None else self._fit_state["fold_generator"]`.

| Verb | What `fold=3` did before |
|---|---|
| `create_model` (supervised) | `AttributeError: 'int' object has no attribute 'split'` in `_cross_validate_supervised` (it only caught `TypeError`) |
| `compare_models`, `ensemble_model`, `blend_models`, `stack_models`, `calibrate_model` | the same crash, because each one calls `create_model(fold=fold)` |
| `tune_model` (supervised) | the search ran (sklearn accepts an int `cv`, unshuffled), but the per-fold metrics step raised inside a `try` and `metrics` came back `None` without an error |
| TS `create_model` / `tune_model` | `AttributeError: 'int' object has no attribute 'fh'` |

## Fix (`packages/engine/pycaret/core/experiment.py`)

- **`_build_supervised_fold_generator(n_splits)`:** shuffled `StratifiedKFold` for classification and `KFold` for regression, both seeded with `session_id`. Native setup now builds its splitter here too, so a per-call override differs from the setup splitter only in its fold count.
- **`_resolve_cv(fold)`** handles four cases:
  - `None` returns the setup splitter.
  - An object with `.split` is used unchanged.
  - An int of 2 or more builds a splitter: the supervised helper above, or `_build_ts_fold_generator` for time series, using the stored `y_train`, `fh` and `fold_strategy`.
  - A bool, an int below 2, or any other type raises `ConfigurationError`.
- **Call sites switched to `_resolve_cv`:**
  - `create_model` (supervised)
  - `tune_model`, `stack_models` (the inner `StackingClassifier`/`StackingRegressor` `cv`) and `calibrate_model` in `core/supervised.py`
  - TS `create_model` and `tune_model` in `tasks/time_series.py`

## Tests

**New file:** `packages/engine/tests/test_fold_int_override.py` (22 tests). It covers:
- the resolver for classification, regression, `None`, a splitter, and invalid values;
- `create_model` for classification and regression;
- `compare_models`;
- `tune_model`, `ensemble_model`, `blend_models` and `stack_models` for classification and regression;
- `calibrate_model`;
- the TS resolver and TS `create_model`.

**Red before the fix:**
- 20 failed, all crashing with `AttributeError: 'int' object has no attribute 'split'` or because `_resolve_cv` did not exist yet.
- The 2 TS tests could not run, because sktime is not in the dev env. I then ran them with `uv run --with "sktime>=0.36"` against the original `time_series.py`, and `test_ts_create_model_fold_int` failed with `AttributeError: 'int' object has no attribute 'fh'`.

**Green after the fix:**
- `test_fold_int_override.py`: 20 passed, 2 skipped in the dev env (the TS fixture uses `importorskip("sktime")`). With the sktime overlay, the 2 TS tests pass.
- `test_session27_combine.py`: 13 passed.
- `test_session24_create_model.py`: 9 passed. `test_session25_tune.py`: 10 passed. (These ran together, so it is not certain which count belongs to which file.)

Ruff check and format pass on all changed files.

## Concerns

1. **Groups are not respected, because they do not exist yet.** Native supervised setup has no `fold_groups` parameter and ignores `fold_strategy`: it always builds a shuffled `StratifiedKFold` or `KFold`. The int override reproduces exactly that, so it is consistent with setup. Real `fold_strategy` and groups support is a separate gap.
2. **TS with a custom splitter.** If `fold_strategy` was a custom splitter object, an int override falls back to the expanding window, because a custom splitter carries its own fold count.
3. **Behaviour change for `tune_model` and `stack_models`.** With `fold=<int>`, sklearn used to apply its own unshuffled splitter. It now uses the seeded, shuffled splitter that setup uses, so scores for that call can differ from before.
4. **TS tests are skipped without sktime.** The dev install does not include sktime, so in the dev env these tests skip rather than run. The existing TS session tests have the same limitation.
5. **Release notes.** One `FIXED` line was appended under "Session 2026-11-11 — Studio v2" → Fixed.
