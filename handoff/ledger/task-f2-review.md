# Task F2 review: `fold=<int>` on engine verbs

Range 5ca28928..1847e3fe. `test_fold_int_override.py` run: 20 passed, 2 skipped (TS, no sktime).

## Spec Compliance

1. **Splitter parity: OK.** Setup now calls `_build_supervised_fold_generator(self.fold)` (experiment.py ~L757), the same function the resolver uses (L1309). The old setup code was `StratifiedKFold`/`KFold(n_splits, shuffle=True, random_state=seed)` with `seed = session_id or 0`. The helper has the identical class choice, shuffle and seed (`self.task == CLASSIFICATION` equals the old `is_clf`). So setup output is unchanged and an override differs only in `n_splits`. For time series, setup calls `_build_ts_fold_generator(fold=self.fold, fold_strategy=self.fold_strategy)` (L1097) and the resolver calls the same builder with the stored `y_train`/`fh`. A custom splitter object used as `fold_strategy` falls back to "expanding" on an int override. That is documented and reasonable.
2. **Shuffle concern: correct and reproducible.** Before, a raw int went to sklearn `cv=int`, which gave unshuffled `StratifiedKFold` for classifiers and unshuffled `KFold` for regressors. Matching setup's seeded, shuffled splitter is the right call. Otherwise one experiment would use two CV schemes depending on whether `fold` was passed. The seed is `session_id`, so repeated runs are deterministic. The score change for `tune_model` and `stack_models` with an int is real, but it makes the scores comparable to `create_model`/`compare_models`.
3. **Edge cases: OK.**
   - `fold=None` returns the identical setup object.
   - Anything with `.split` passes through unchanged.
   - 0, 1, negatives and bool raise `ConfigurationError`; strings and floats hit the same error path.
   - Groups: there is no `fold_groups` in the engine (grep finds none), so nothing regresses. The new code does not pass `groups`, and the old code never did either.
   - `calibrate_model` previously used `fold or generator`. `fold=0` silently used the generator; it is now rejected. That is an improvement.
4. **Server impact.** Verified by grep.
   - `orchestrator.py` L1013 always calls `tune_model(fold=int(tuning.folds or default))`. For server tuned trials the search CV is now the seeded shuffled splitter. Before, it was an unshuffled int.
   - Before this fix the per-fold metrics step failed silently, so `tune_result.metrics` was `None`. The `tuned_metrics` branch (L1054-1059) therefore never fired for tuned trials, and the leaderboard fell back to the untuned mean. After this fix `tuned_metrics` is populated. Server tuned trial metrics will change, and are now the tuned model's CV mean, which is the intended behaviour.
   - `api/runs.py` L1217-1251 (the tune action) forwards an int `fold`. This is the same case.
   - `dispatch.py` keeps `fold` in the per-trial `create_model` kwargs. An int `fold` in plan_params previously crashed and now works.
5. **Test quality: good, with gaps** (see Issues).
6. **Release note.** It is one appended `FIXED` line and nothing existing was changed, so it is append-only. The facts are accurate. It omits the behaviour change: scores for `tune_model`/`stack_models` with an int `fold` can differ from before (shuffled and seeded instead of sklearn's unshuffled), and server tuned trials now carry real tuned CV metrics. That is the point the brief asked to see.

## Strengths

- One resolver and one builder shared by setup and every verb remove the drift risk at its root.
- Setup behaviour is preserved bit for bit (same class, shuffle, seed).
- The docstring is clear and the error messages are specific. Bool is rejected explicitly, which matters because `True` is an `int`.
- The red-before-green evidence is credible: 20 failed before the fix, and the TS failure was shown with a sktime overlay.
- Tests assert splitter type, `n_splits`, `shuffle` and `random_state` for the supervised resolver.

## Issues

### Critical
None.

### Important
- `docs/revamp/release_notes_pycaret4.md` (the added line, ~L68): it does not say that scores change for `tune_model` and `stack_models` with an int `fold`, as the brief requires. It should also say that server tuned trials now report the tuned CV mean. It should not be left to the report's "Concerns" section.

### Minor
- `packages/engine/tests/test_fold_int_override.py` ~L121 (`test_tune_model_fold_int_keeps_metrics`): it checks only that metrics exist and have 3 folds. It does not check that the search used the shuffled seeded splitter, which is the behaviour change. A spy or a check on `res.search` would pin it.
- Same file, `test_stack_models_fold_int`: the `isinstance(...) or type(...).__name__ == ...` assertion is loose. It would be tighter as `StratifiedKFold` for classification and `KFold` for regression, plus `shuffle` and `random_state == 42`.
- Same file, TS tests: they skip in the dev env and are also marked `slow`, so no routine run exercises the TS path. The resolver TS branch (experiment.py ~L1359-1369) is unverified in CI. There is also no test for the custom-splitter fallback.
- `experiment.py` L1311: the helper's name and docstring say "Shuffled k-fold", but the method also reads `self.task`. If it is ever called before `task` is set (it is not today), it would build a `KFold`. This is low risk.
- No test for non-int, non-splitter input (for example `"3"` or `2.5`); the code handles it.

## Assessment

**Needs fixes** (documentation only; the code is sound).

## Must-fix list

1. Extend the release-note line: scores for `tune_model` and `stack_models` with an int `fold` can differ from before, because the splitter is now shuffled and seeded like setup's. Also say that Studio tuned trials now get real tuned CV mean metrics where before they got none.
