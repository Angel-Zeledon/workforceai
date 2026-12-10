# Task 32 review: Neural networks (deep learning estimators)

Branch `feat/studio-v2-t32`, base `1b550e48`, head `3a17d666`. I read the diff once from
`review-1b550e48..3a17d666.diff` (2191 lines, `uv.lock` excluded). I looked at the `uv.lock` diff
separately: I checked its removed lines and the wheel lists for torch, tensorflow-cpu and tensorflow.

### Spec Compliance
- ✅ Spec compliant.
  - **WIP saved and landed.** The WIP is committed on `feat/deep-learning-estimators` as `669aab2c`, and `.worktrees/deep-learning` is clean (`git status --short` is empty). The parent of `669aab2c` is an ancestor of `1b550e48` (checked with `git merge-base --is-ancestor`). Merge `8c9814ad` therefore brings in only the WIP commit.
  - **Optional extras.** `deep-torch`, `deep-keras` and `deep` are in `packages/engine/pyproject.toml:1684-1705`, and `deep` is not part of `full`.
  - **Catalogue family only when the extra is present.** The "Neural networks" family rule now matches `pycaret.deep` (`api/catalogue.py:360`). Each container sets `active = False` when its framework is missing (`classification.py:170-173`, `regression.py:301-304`, and the keras versions). Tests cover both states, in the engine and in the API.
  - **Tests skip without the frameworks.** The real-fit tests use `importorskip` (`test_deep_estimators.py:2087-2088`, `2113-2114`).
  - **Lock regenerated, not copied.** `3a17d666` holds the regenerated lock. Its removed lines are only resolution-marker splits and the `provides-extras` line. No existing version pin moves.
  - **ADR and release-note text** are in the report, not in `docs/revamp/`, which follows the controller ruling.
- ⚠️ Cannot verify from the diff:
  - The real torch and keras fits, the joblib round trips and the torch `create_model` end-to-end test. The report says it ran them with the `.worktrees/deep-learning` venv (torch 2.13, keras 3.15.1). The lock resolves torch 2.15.0+cpu, so CI will run versions that were not exercised here.
  - The binary-classification path of `KerasMLPClassifier`: a 2-unit softmax with SciKeras' target encoder. The only real-fit data has 3 classes (`test_deep_estimators.py:2058`).

### Strengths
- **Framework imports stay lazy.**
  - The availability probes use `find_spec` and never import a framework. They catch broken installs (`_availability.py:474-485`) and require the sklearn bridge as well as the framework.
  - Every framework import is inside `fit`, and a test checks that constructing an estimator does not grow `sys.modules`.
- **The sklearn contract holds.**
  - Constructor arguments are stored verbatim, so `clone` and `get_params` round-trip (tested).
  - `TorchMLPClassifier` label-encodes `y` and passes `classes=np.arange(n)` to skorch. It sets `classes_` from the `LabelEncoder`, so the `predict_proba` columns follow `classes_`, and `predict` inverse-transforms back to the original labels (`torch_estimators.py:1468-1497`).
  - Keras takes `classes_` from SciKeras' encoder.
  - `float32` coercion happens once, and a NaN or inf input fails with a clear message.
- **Early stopping does not leak.**
  - The validation hold-out is carved only from the training fold the estimator receives, so the CV test fold is never seen.
  - With `early_stopping=False`, `train_split=None`, so torch trains on the whole fold (`torch_estimators.py:1351-1352`).
  - Keras only passes `validation_split` when early stopping is on.
- **Reproducibility.** Torch is seeded before the module is built, which fixes the initial weights. skorch's `ValidSplit` draws from the global numpy RNG, which `_seed_everything` seeds. Keras uses `keras.utils.set_random_seed` plus SciKeras' `random_state`.
- **`hidden_layers` string form.**
  - Parsing turns a bad string into a `ValueError` that names the parameter (`_common.py:598-609`).
  - Tests check 10 accepted spellings and 4 rejected ones, and the grid round-trips.
  - The JSON-scalar grid means the card becomes a real enum with default `"64,32"`.
- **Notes keyed by class.** Keying the effect notes by class (`param_knowledge.py:701-789`) correctly stops the family-level scikit-learn learning-rate schedule note from being applied to a step size. The conditions on `early_stopping_patience` and `validation_fraction` are right.
- **Turbo exclusion.** It goes through `_TURBO_EXCLUDE`, which is the set the native compare path actually reads (`core/supervised.py:252`). The flag on the card agrees with it. Studio's compare defaults are a hard-coded list (`runs/decompose.py:16`), so the deep models are never added to a default compare (checked).
- **API test.** The new test exercises the list and detail routes with the extra present and absent, including the detail route's 404.

### Issues

#### Critical (Must Fix)
None.

#### Important (Should Fix)
1. **The `deep-keras` extra breaks the documented `uv sync --all-packages --all-extras` on several supported platforms, and it makes every CI job install about 1.5 GB.** The lines involved are `packages/engine/pyproject.toml:1692-1697` and the `tensorflow-cpu` and `tensorflow` entries in `uv.lock`.
   - **Which platforms fail.** I checked the lock. `tensorflow-cpu` 2.21.0 has wheels only for `manylinux_2_27_x86_64` and `win_amd64` (cp311 to cp313), and `tensorflow` only for `macosx_12_0_arm64`. Neither package has a source distribution. Meanwhile `requires-python = ">=3.11"`, and the lock carries resolution markers up to Python 3.15. So `--all-extras` now has no installable distribution on:
     - Linux aarch64 (for example Docker or devcontainers on Apple Silicon, or Graviton);
     - Windows ARM64;
     - macOS x86_64 (torch 2.15 has no wheel there either);
     - Python 3.14 or later.
   - **Why it matters.** That command is the canonical install in `CLAUDE.md`, `CONTRIBUTING.md`, the plan's global constraints and the four `uv sync --all-packages --all-extras` steps in `.github/workflows/test.yml` (lines 72, 132, 189, 299). On those platforms it now fails outright, and the lock gives no warning, because there is no `required-environments`.
   - **CI.** Ubuntu and Windows x86_64 on Python 3.11 to 3.13 resolve, so CI stays green. But all 6 matrix jobs plus the integration, e2e and docs jobs now download CPU torch and TensorFlow, and they run the TensorFlow import and the real fits.
   - **Assessment.** CI cost alone would be a controller decision. The platform breakage is a regression to an existing workflow, and the extras design caused it.
   - **Fix, in the code:** gate `tensorflow-cpu` on `platform_machine` x86_64 or AMD64 and fall back to `tensorflow` elsewhere (it ships Linux aarch64 wheels), or declare `[tool.uv] required-environments` so the lock fails loudly instead of the install.
   - **Fix, by the controller:** record a decision either to add `--no-extra deep --no-extra deep-torch --no-extra deep-keras` to the CI syncs and the global constraints, plus one dedicated deep job, or to accept the cost and say so in the ADR.

#### Minor (Nice to Have)
1. **`device` defaults to `"auto"`, which picks CUDA whenever a CUDA build is present** (`torch_estimators.py:1279-1285`, 1310). This ignores the experiment's `use_gpu` and contradicts the card's `gpu_enabled=False` and the "CPU" intent. Defaulting to `"cpu"` would make `is_gpu_enabled=False` true by construction. (skorch does remap a pickled CUDA net to the CPU when it is loaded, so this is not a load failure.)
2. **Loading a fitted pipeline without the extra raises a bare `ModuleNotFoundError: No module named 'skorch'` (or `'scikeras'`).** The load sites are `pycaret/persistence.py:83`, the server's `exports/common.py:76`, `api/runs.py:1318/1424/1558` and `api/plots.py:168`, and none of them catches it. The error is truthful but does not name `pycaret[deep-torch]` or `pycaret[deep-keras]`. A small catch in `load_model` that maps `torch`, `skorch`, `keras`, `scikeras` and `tensorflow` to the missing-extra messages would make it clear.
3. **`coerce_hidden_layers` silently accepts some odd input** (`_common.py:599-607`):
   - `"64,,32"` becomes `(64, 32)`, because empty parts are dropped.
   - A whitespace-only string becomes `()`, a linear model.
   - A float width is truncated, so `(64.7,)` becomes `(64,)`.

   Studio can only send the enum choices, so this only affects Python and API callers.
4. **The `adamw` note is inaccurate in the torch case.** `adamw` is described as "Adam with a cleaner weight penalty" (`param_knowledge.py:70`).
   - In torch, `optimizer__weight_decay` is always passed and defaults to `0.0` (`torch_estimators.py:1376`). That overrides AdamW's own default of 0.01, so at the defaults `adamw` behaves exactly like `adam`.
   - Keras does not expose `weight_decay`, so its AdamW keeps the Keras default (0.004).

   The two backends therefore differ on a choice the tuning grid treats as shared vocabulary.
5. **Keras restores the best weights only when early stopping actually fires.** `EarlyStopping(restore_best_weights=True)` does not restore them if training reaches `epochs` first. skorch's `load_best=True` always does. So the `early_stopping` note's "keeping the best version" is not always true for keras.
6. **Keras' `validation_split` takes the last rows of the fold, without shuffling or stratifying** (`keras_estimators.py:1006`). This is acceptable because PyCaret shuffles at the train/test split, but it differs from torch's stratified `ValidSplit`.
7. **Torch's stratified `ValidSplit` raises on small, imbalanced folds.** With `validation_fraction=0.1`, a class with only one member in the training fold makes `StratifiedShuffleSplit` raise, and the trial fails rather than degrading.
8. **`_KERAS_OPTIMIZERS` (`keras_estimators.py:891-896`) is an identity map.** Its comment says it exists because Keras does not know "adamw" under that spelling in every version, yet the map uses the same spelling. Remove it or fix the comment.
9. **Two numpydoc sections are run together.** The `Attributes` heading has no blank line before it in both classifier docstrings (`keras_estimators.py:1057-1058`, `torch_estimators.py:1446-1447`).
10. **The intermediate merge commit `8c9814ad` contains the stale `uv.lock`,** as the report says. This only matters for bisecting, and squashing on merge removes it.
11. **The container comments point to an ADR that does not exist yet:** the "Neural-network estimators behind optional extras" entry in `docs/revamp/DECISIONS.md` (`classification.py:154-155`, `regression.py:285-286`). The controller needs to add the ADR text from the report so those references resolve.

**Pre-existing bug, confirmed: `create_model(fold=<int>)`.** At base `1b550e48`, `core/experiment.py:1423` passes the raw `fold` as `cv` (`cv = fold if fold is not None else ...`), and line 1539 then calls `cv.split(X, y)`. Only `TypeError` is caught there, so an int raises `AttributeError`. This diff does not touch `core/experiment.py`, so the bug is not from this task. It is worth a separate ticket.

**Pending follow-up:** `pycaret.deep.export` is tested but no route calls it yet. That is out of scope here.

### Assessment
**Task quality:** Needs fixes

**Reasoning:** The wrappers, availability gating, catalogue integration and tests are correct and well built. The one Important issue is the extras design: it makes the repo's canonical `--all-extras` install fail on Linux aarch64, Windows ARM64, macOS x86_64 and Python 3.14 or later, and it silently adds about 1.5 GB to every CI job. This needs a platform-marker or `required-environments` fix plus a recorded CI decision before merge.
