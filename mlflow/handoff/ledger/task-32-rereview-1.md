# Task 32 re-review 1 (fix round 1)

Scope: `3a17d666..2644a049`, which is `e0d99f30`, `937c3904` and `2644a049`. I read the diff once from `review-3a17d666..2644a049.diff` (1357 lines, lock excluded). I spot-checked the lock separately. I also ran two short Python probes in the sv2-t32 venv, which has no deep-learning frameworks; both are described below.

### Spec Compliance
- ✅ **The controller rulings are applied.**
  - **Install markers.** Platform and Python markers on every deep requirement (`packages/engine/pyproject.toml:921-949`).
  - **CI.** All four CI syncs add `--no-extra deep --no-extra deep-torch --no-extra deep-keras` (`.github/workflows/test.yml:75,135,192,303`).
  - **Opt-in real-training tests.** Real training runs only with `PYCARET_RUN_DEEP_TESTS=1`, through `_require_frameworks` (`test_deep_estimators.py:1001-1006`).
- ⚠️ **Cannot verify from the diff:**
  - **Real training runs.** Fit and predict, the binary case, the singleton class, and joblib loading of the nested-bytes format with the real frameworks. The report says it ran these in the old deep-learning venv: torch 4 passed, keras 3 passed.
  - **The keras best-weights restore.** It assumes SciKeras hands the same `EarlyStopping` instance to `keras.Model.fit`, so that `callback.best_weights` is set afterwards (`keras_estimators.py:585-599`). If SciKeras copies its callbacks, the loop silently does nothing. No test asserts that the restore happened.

### Strengths
- **Round-0 Important resolved: the install no longer breaks.**
  - The lock markers match the wheels exactly. tensorflow-cpu covers cp311-313 on manylinux x86_64 and win_amd64, and its marker is `python<3.14` plus Linux x86_64 or Windows AMD64. tensorflow covers cp311-313 on macOS arm64, and its marker is `python<3.14` plus darwin arm64.
  - keras and scikeras carry the union of those two markers.
  - Torch 2.15 has cp311-cp315 wheels for Linux x86_64/aarch64, Windows AMD64 and macOS arm64, and cp311-313 for win_arm64. Its marker matches this, including the `python<3.14` bound on Windows ARM64.
  - skorch follows the torch marker (`uv.lock:3328-3343`).
  - The lock diff is only 20 insertions and 173 deletions, which are forks collapsing.
- **The root pyproject matches Task 33 byte for byte.** `git show 2644a049:pyproject.toml` and sv2-t33 `HEAD:pyproject.toml` are identical (whole-file `diff` is empty, and the `[tool.uv*]` block hashes match). The fix round did not touch the root pyproject.
- **Nested-bytes pickling** (`_common.py:424-463`):
  - **No mutation of the live estimator.** `dict(super().__getstate__())` copies the state, so pickling never changes the live object. `BaseEstimator.__getstate__/__setstate__` are reached correctly through the MRO, which I checked: `FrameworkStateMixin` comes before `BaseEstimator`.
  - **Old pickles still load.** Pickles made before this change carry `net_` directly. They have no `_net_pickle_` key, so `__setstate__` passes them through unchanged.
  - **Clear error only for deep-learning modules.** A `ModuleNotFoundError` for an unrelated module is re-raised untouched. One for torch/skorch/keras/scikeras/tensorflow is re-raised with the `pip install 'pycaret[...]'` command and keeps `name=`. The fake-module tests exercise both cases through `joblib.load`.
  - **Security is unchanged.** The nested `pickle.loads` runs at the same trust level as the outer `joblib.load`, and loading an untrusted joblib file is already arbitrary code execution. No new trust boundary or input source is added.
- **The KERAS_BACKEND check** requires the backend that `KERAS_BACKEND` names (TensorFlow by default). This keeps the Keras models out of the catalogue on platforms where the extra installs keras without TensorFlow. Both the default case and the jax case are tested.
- **weight_decay.**
  - `None` now means 0.01 for adamw and 0 for everything else, through one helper. The helper rejects negative and non-finite values (`_common.py:368-379`), and both backends use it. Keras is given `None` when the value is 0.
  - The card default is `None`, and the adamw note says 0.01.
  - weight_decay is now in the shared grid, and a test checks that the grid keys are constructor arguments of all four estimators.
  - Behaviour change: before, torch forced 0.0. The branch is unmerged, so nobody has saved a model under the old default.
- **Device.** It defaults to `"cpu"`. The container maps the experiment's `gpu_param` to cpu, auto or cuda. I confirmed that `_ContainerContext` really carries `gpu_param` (`core/experiment.py:82,94`). `is_gpu_enabled` follows that setting.
- **Strict `hidden_layers` parsing.** 15 rejected spellings are tested, including `"64,,32"`, blank strings, `"64.5"`, `"1e2"`, booleans and `";"`.
- **Stratification fallback.** `can_stratify` and `validation_last_order` give a stratified hold-out when possible and fall back otherwise.
  - The Keras hold-out size matches Keras' own `floor` arithmetic exactly. The torch side uses `ceil`, which matches `StratifiedShuffleSplit`.
  - `ValidSplit` now gets `random_state`.
- **Small clean-ups.** The identity map is gone, the numpydoc blank lines are fixed, and the tuning grid is one function.

### Issues

#### Critical (Must Fix)
None.

#### Important (Should Fix)
1. **All four estimators report the wrong sklearn estimator type. `is_classifier` and `is_regressor` are False, so tuning on AUC silently scores every candidate 0.** This dates from round 0; I missed it in the first review.
   - **Where.** The class declarations put the mixin after the base: `class TorchMLPClassifier(_BaseTorchMLP, ClassifierMixin)` (`torch_estimators.py:231`). The same applies to `TorchMLPRegressor` (:330), `KerasMLPClassifier` (`keras_estimators.py:215`) and `KerasMLPRegressor` (:308).
   - **Why it happens.** In sklearn 1.7, `BaseEstimator.__sklearn_tags__` does not call `super()`. With `BaseEstimator` ahead of `ClassifierMixin` in the MRO, the mixin's `estimator_type = "classifier"` is never applied.
   - **Probe 1, run in the sv2-t32 venv.** On sklearn 1.7.2, `is_classifier(TorchMLPClassifier())` is False and `is_classifier(KerasMLPClassifier())` is False. `is_regressor` is False for both regressors. `is_classifier(Pipeline([..., clf]))` is also False.
   - **Probe 2.** A stub subclass with `fit`/`predict_proba` overridden, so no framework is needed, scored with `get_scorer("roc_auc")`, raises `ValueError: ... should either be a classifier to be used with response_method=predict_proba ... Got a regressor`.
   - **Effect in the engine.** `tune_model(..., optimize="AUC")` maps to `"roc_auc"` (`core/supervised.py:437, 647`). The searches run with `error_score=0.0` (`core/supervised.py:665, 677`). So every candidate scores 0 and the "best" parameters are arbitrary, with no error shown.
   - **Effect elsewhere.** Anything that goes through sklearn's `_get_response_values` breaks on these models. That includes `CalibratedClassifierCV` and the sklearn display/plot helpers, which need `is_classifier`.
   - **Fix.** Put the mixin first: `class TorchMLPClassifier(ClassifierMixin, _BaseTorchMLP)`, and likewise `RegressorMixin` first for the regressors. The MRO then still puts `FrameworkStateMixin` before `BaseEstimator`. Add a framework-free test asserting `is_classifier`/`is_regressor` for all four, and `get_scorer("roc_auc")` on a stub-fitted classifier.

#### Minor (Nice to Have)
1. **`weight_decay` means different things on the two backends for non-adamw optimizers.** Torch Adam, SGD and RMSprop apply it as a coupled L2 term in the gradient. Keras 3 applies decoupled decay on every optimizer. The vocabulary is shared but the semantics are not. The notes are generic enough to stay true, but the ADR could mention it.
2. **The Keras probe reads only `KERAS_BACKEND` and ignores `~/.keras/keras.json`** (`_availability.py:220`).
   - If keras.json selects a backend that is not installed while TensorFlow is present, the probe says available and the fit fails.
   - In the reverse case the probe is just conservative.

   This is an edge case.
3. **`is_gpu_enabled=bool(gpu_param)` reports GPU even on the CPU-only torch build this repo installs.** `"auto"` then quietly trains on the CPU. That is harmless, but the flag over-promises.
4. **`copy.deepcopy` of a fitted estimator now round-trips the network through `pickle`,** because deepcopy uses `__getstate__`/`__setstate__`. It is correct but slower for Keras, since SciKeras serialises the model archive. The per-fold copies are of unfitted estimators, so this only matters where a fitted pipeline is deep-copied.
5. **No test asserts that the Keras best-weights restore happened.** See the ⚠️ above. A real-fit assertion comparing the final weights with `callback.best_weights`, recorded before it is cleared, would close this.
6. **Carried over from round 0.** Merge commit `8c9814ad` still has the stale lock (a squash merge removes it). The ADR text, plus the marker addendum, still needs to be added to `docs/revamp/DECISIONS.md` by the controller.

**Checked with no finding:**
- **Round-0 fixes.** Every round-0 Minor that had a code fix asked for was addressed and is correct: device, missing-extra load error, strict parsing, adamw, Keras hold-out and restore, torch stratify fallback, identity map, docstrings.
- **The `create_model(fold=int)` bug** is still pre-existing and still out of scope.

### Assessment
**Task quality:** Changes requested

**Reasoning:** The round-0 Important and every Minor that needed a code fix are fixed correctly. The markers match the lock's wheels and the root pyproject matches Task 33. The nested-bytes pickling is sound, keeps old pickles loading and adds no new trust boundary. One must-fix remains: the estimators carry the wrong sklearn estimator type, so tuning on AUC (and calibration) silently produces scores of 0 or fails.

**Must-fix list:**
1. Put the mixin before the base on all four estimators: `ClassifierMixin` / `RegressorMixin` first (`torch_estimators.py:231,330`, `keras_estimators.py:215,308`).
2. Add framework-free tests for `is_classifier`/`is_regressor` on all four, and for a `roc_auc` scorer on a stub-fitted classifier.
