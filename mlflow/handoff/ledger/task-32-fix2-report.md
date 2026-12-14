# Task 32 fix round 2 report

Branch `feat/studio-v2-t32` (worktree `.worktrees/sv2-t32`), on top of FIX_BASE 2644a049.

## Commits
- `3ac185a3` fix(deep): sklearn mixin first so the MLPs report their estimator type
- `2df36081` test(deep): estimator type, roc_auc scorer and keras best-weights restore

## What was fixed
- **Must-fix 1.** `ClassifierMixin` / `RegressorMixin` now come first on all four estimators: `TorchMLPClassifier`, `TorchMLPRegressor`, `KerasMLPClassifier` and `KerasMLPRegressor`. A comment at the class declarations explains why.
  - I checked the MRO for all four. Each one is `<cls> -> <Mixin> -> _Base*MLP -> FrameworkStateMixin -> BaseEstimator -> ...`, so `FrameworkStateMixin` still comes before `BaseEstimator`.
- **Must-fix 2.** New tests that need neither torch nor keras installed:
  - `test_estimator_type_is_reported_to_sklearn[4 estimators]` asserts `is_classifier` / `is_regressor`, including the negated check and the `Pipeline` wrapper.
  - `test_roc_auc_scorer_accepts_a_fitted_classifier[2 classifiers]` uses a stub for the fitted net (`net_`) with a real `predict_proba`, so the estimator's own `predict_proba` runs. It asserts that `get_scorer("roc_auc")` scores it 1.0.
- **Minor 5 (optional).**
  - `test_keras_fit_restores_the_recorded_best_weights` needs no framework. It checks that `_fit_wrapper` calls `set_weights` with the callback's `best_weights` and then clears them.
  - `test_real_keras_fit_ends_on_the_best_epoch` is opt-in, gated by `PYCARET_RUN_DEEP_TESTS=1`. It asserts three things:
    - the `EarlyStopping` instance is attached to the trained model, so SciKeras did not copy it;
    - our restore ran;
    - the final weights equal the last `set_weights` call.

## Verification
- `uv run pytest packages/engine/tests/test_deep_estimators.py -q -p no:cacheprovider` gave **74 passed, 8 skipped**. The skips are the opt-in real-framework tests.
- I put `TorchMLPClassifier` back in the old base-first order as a sanity check. Its estimator-type test and its roc_auc test both fail, so the new tests catch the regression.
- `ruff check` and `ruff format --check` are clean on the three changed files.

## Concerns
- The opt-in real Keras test was **not run**: this venv has no deep-learning frameworks, and the machine is low on memory. Its assertion that `callback.model is reg.net_.model_` depends on SciKeras not cloning callbacks, and that is still unverified with the real libraries.
