# Task 32 report: Neural networks (deep learning estimators)

**Status:** DONE_WITH_CONCERNS (the code is complete and tested. The concerns are about CI and dev-setup cost, plus one merge commit whose lock file is stale. See Concerns.)

Worktree `.worktrees/sv2-t32`, branch `feat/studio-v2-t32`, base `1b550e48`. Nothing pushed or merged into `feat/studio-v2`.

## Commits

| SHA | Branch | What |
|---|---|---|
| `669aab2c` | `feat/deep-learning-estimators` (in `.worktrees/deep-learning`) | The uncommitted WIP, committed as it was so it is safe (`pycaret/deep/`, the 4 containers, the turbo exclusion, the extras, the old lock). |
| `8c9814ad` | `feat/studio-v2-t32` | Merge of `feat/deep-learning-estimators`. The WIP base `d2517852` is an ancestor of `1b550e48`, so the merge brings in only the WIP commit and no unrelated history. Root `pyproject.toml` conflict resolved by keeping both the `pycaret-monitor` source and the CPU torch index. **This commit still has the pre-merge `uv.lock`** (see `3a17d666`). |
| `c6596f12` | `feat/studio-v2-t32` | feat(engine): `hidden_layers` string form, full docstrings, library name, stale references fixed. |
| `3e07f267` | `feat/studio-v2-t32` | feat(catalogue): "Neural networks" family rule for `pycaret.deep`, tags, effect notes keyed by class. |
| `2af15904` | `feat/studio-v2-t32` | test(deep): engine tests plus one API test. |
| `3a17d666` | `feat/studio-v2-t32` | build(deps): `uv.lock` regenerated with `uv lock` against the current tree. `uv lock --check` is clean, and no existing pin moves: only additions and resolution-marker splits. |

## Design

- **Extras** (in `packages/engine/pyproject.toml`, carried over from the WIP):
  - `deep-torch` = `torch>=2.2`, `skorch>=1.0`
  - `deep-keras` = `keras>=3.4`, `scikeras>=0.13`, plus `tensorflow-cpu>=2.16` (`tensorflow` on macOS)
  - `deep` = both
  - `deep` is not in `full`.
  - The root `[tool.uv.sources]` sends `torch` to the explicit `pytorch-cpu` index, so Linux does not pull the roughly 2.5 GB of CUDA wheels.
- **Availability.** `pycaret.deep._availability` uses `importlib.util.find_spec` and never imports a framework.
  - Torch counts as available only when `torch` and `skorch` are both installed.
  - Keras counts as available only when `keras` and `scikeras` are both installed.
  - When the pair is missing, each container sets `active = False` and returns, so the catalogue (`catalogue.model_containers`) leaves the model out. This is the same mechanism XGBoost, LightGBM and CatBoost already use. Nothing in `import pycaret` touches a framework, and constructing an estimator does not either: every framework import is inside `fit`.
- **Catalogue (Task 1 contract):**
  - `_FAMILY_RULES` "Neural networks" now matches `pycaret.deep` as well as `sklearn.neural_network`.
  - Model ids are `torch_mlp` and `keras_mlp` for both classification and regression.
  - Tags are `["neural", "deep learning"]`.
  - `library` is `torch` or `keras`, through a `get_package_name` override on the container.
  - `is_turbo` is False, and both ids are also in `SupervisedExperiment._TURBO_EXCLUDE`. The native compare path reads that set, not the flag.
- **Hyperparameter cards:**
  - `hidden_layers` also accepts a comma-separated string (`"64,32"`). The tuning grid and the containers' default use the string spelling. Without this, the catalogue (which carries JSON scalars only) would drop the tuple default and the tuple grid, and the field would render as "unknown, no default". It is now an enum with 5 architectures and default `"64,32"`. Tuples still work from Python.
  - All four estimators now have full numpydoc `Parameters` sections; the regressors had none before. Every searched parameter therefore has help text.
  - Effect notes are keyed by class (`_DEEP_MLP_NOTES` in `param_knowledge.py`), because the family-level `learning_rate` note is scikit-learn's schedule enum ("constant / invscaling / adaptive"). Without the class override, the step-size field would have shown those options.
  - Notes cover activation (5 options), optimizer (4), dropout, weight_decay, epochs, early_stopping (a toggle), patience and validation_fraction (both with the condition "Only used when early_stopping is on"), device and hidden_layers.
- **API and web.** `/describe/models` and `/describe/models/{id}` proxy the catalogue unchanged.
  - The web groups by `family` dynamically (`AlgorithmsStep.helpers.ts` `groupByFamily`, with "Other" last) and hard-codes no family name, so a missing "Neural networks" group needs no handling.
  - The model library (`model_library._sync_task`) seeds rows lazily from `list_models`. Rows for a model that later becomes unavailable stay in the table, the same as for XGBoost today.
- **Not wired (unchanged from the WIP):** `pycaret.deep.export` (native `.pth` / `.keras` export, which carries a warning that the weights alone are not enough to predict). It is tested, but no bundle or download route calls it yet. That could be a follow-up.

## ADR text (for the top of `docs/revamp/DECISIONS.md`)

```markdown
## 2026-11-12 · Neural-network estimators behind optional extras

- **Decision:** `pycaret` gains PyTorch and Keras multi-layer perceptrons (`torch_mlp`, `keras_mlp`, classification and regression) in `pycaret.deep`, behind three optional extras: `deep-torch` (`torch>=2.2`, `skorch>=1.0`), `deep-keras` (`keras>=3.4`, `scikeras>=0.13`, `tensorflow-cpu>=2.16`, or `tensorflow` on macOS) and `deep` (both). `deep` is not part of `full`. The workspace pins `torch` to the explicit `https://download.pytorch.org/whl/cpu` index through `[tool.uv.sources]`. The models appear in the catalogue (family "Neural networks") only when the framework and its sklearn bridge are importable. Availability is probed with `importlib.util.find_spec`, so the catalogue never imports a framework, and the containers deactivate themselves otherwise.
- **Alternatives considered:**
  - **Core dependency** (rejected: CPU torch takes about 500 MB installed, measured on Windows with torch 2.13+cpu. TensorFlow adds more, and the CUDA build of torch on Linux is several GB. Most users never train a network on tabular data).
  - **Only scikit-learn's `MLPClassifier`** (kept, but not enough: no dropout, no modern optimizers, no GPU, no export to a framework-native format).
  - **Register `skorch.NeuralNet` / SciKeras directly** (rejected: their nested `module__…` / `optimizer__…` parameter names would leak into the tuning grid and the Studio form. Thin wrappers give a flat namespace shared by both backends, and keep the framework imports inside `fit`).
  - **One backend only** (rejected: the WIP already shipped both behind separate extras, so a user can install either one. The tuning grids are shared, so the two compare like for like).
  - **Hide the models with a flag instead of deactivating the containers** (rejected: the catalogue already treats "container inactive" as "not trainable here" for XGBoost, LightGBM and CatBoost).
- **Why:**
  - Users can rank a neural net on the same folds and metrics as the classical models, while the default install stays the same size.
  - CPU-only by default keeps the extra at a few hundred MB on every platform. Users who want CUDA install torch themselves.
  - `torch_mlp` and `keras_mlp` are left out of turbo `compare_models()`, because training N epochs on every fold would dominate the runtime. Pass them with `include=[...]`.
```

## Tests

Engine, in the worktree venv (no frameworks installed): `uv run pytest packages/engine/tests/test_deep_estimators.py -q` gives **38 passed, 3 skipped**. The skips are the real-fit tests (torch and keras) and the torch `create_model` end-to-end test.

- Framework-free: hidden-layer parsing (10 spellings, 4 rejects), round trip of the string form, float32 coercion and the NaN error, the shared vocabulary of the tuning grids, the turbo exclusion, the sklearn `get_params` / `clone` contract for all 4 estimators (constructing one imports no framework), native export ignoring classical and unfitted models, the availability probes with `find_spec` mocked (including a broken install, and a framework present without its bridge), and the missing-extra messages.
- Catalogue with the probes forced:
  - Probes off: the deep ids are absent from `model_cards`, `model_card` and `tuning_space`, and the sklearn `mlp` stays.
  - Probes on: both ids are present with family "Neural networks", library `torch`/`keras`, `is_turbo` False.
  - Hyperparameter cards (task x model): `hidden_layers` is an enum with default `"64,32"`, `learning_rate` is a float with a numeric note, the activation and optimizer options match their choices, the bool, int and condition fields are right, and weight_decay and device appear only for torch.
  - `tuning_space` honours the parameters the user fixed.
  - I confirmed the "probes on" listing test fails when the `pycaret.deep` family rule is removed.
- Existing tests: `test_catalogue.py` + `test_param_help.py` give **28 passed**.

API: `uv run --package pycaret-server pytest services/api/tests/test_api.py -q -k describe` gives **7 passed**. That includes the new `test_describe_models_neural_networks_follow_the_deep_extra[True/False]`: list and detail routes with the extra present and absent (detail returns 404 when absent).

Real frameworks. These were not installed into sv2-t32. To check them, I ran the test file once with the **existing** `.worktrees/deep-learning/.venv` interpreter (torch 2.13+cpu, skorch 1.4, keras 3.15.1, scikeras 0.13, tensorflow-cpu 2.21), with `PYTHONPATH` set to sv2-t32's engine:
- torch real fit, predict, joblib round trip and `.pth` export: passed.
- keras real fit, predict, joblib round trip and `.keras` export: passed.
- `ClassificationExperiment(...).create_model("torch_mlp", epochs=3, hidden_layers="16")` end to end: passed.

The lock resolves torch 2.15, so the versions are not identical to what CI will install.

Ruff: `pycaret/deep/`, `api/catalogue.py`, `api/param_knowledge.py`, the new test file and `test_api.py` are clean on check and format. `containers/models/{classification,regression}.py` and `core/supervised.py` have the same ruff findings and formatting differences as at base (legacy code), and none of them fall in the lines this task touched.

## Concerns

1. **`--all-extras` now installs torch and TensorFlow.** CI (`.github/workflows/test.yml`, 4 jobs), `CLAUDE.md`, `CONTRIBUTING.md` and the global constraints of this plan all use `uv sync --all-packages --all-extras`.
   - From now on that pulls in the deep stack: CPU torch plus tensorflow-cpu, roughly 1+ GB.
   - In CI this means the real-fit tests run. That is good for coverage, but it costs time and disk.
   - On this low-memory machine, new worktrees should use `uv sync --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras`. That is how sv2-t32's venv was created, and it works. The controller may want to put this in the ledger or the global constraints.
   - I did not edit CI or the contributor docs.
2. **The merge commit `8c9814ad` has the stale `uv.lock`.** I staged the lock before regenerating it, so the merge commit does not contain the new one. `3a17d666` fixes it. Only that intermediate commit is inconsistent, but it is wrong if anyone bisects onto it.
3. **`create_model(..., fold=<int>)` raises `AttributeError: 'int' object has no attribute 'split'`** in `Experiment._cv_metrics` (`core/experiment.py:1539`). This is existing engine behaviour that has nothing to do with this task; I found it while writing the e2e test, which now sets `fold` on the experiment instead. It may be worth a ticket.
4. `pycaret.deep.export` is not wired into any download or bundle route (out of scope for this task).

## Release-note text (Session 2026-11-11, Studio v2 block)

```markdown
- **ADDED** — Neural-network estimators: `torch_mlp` (PyTorch via skorch) and `keras_mlp` (Keras 3 via SciKeras) for classification and regression, in `pycaret.deep`. They are installed with the new optional extras `pycaret[deep-torch]`, `pycaret[deep-keras]` or `pycaret[deep]`; torch comes from the CPU-only index in this workspace. The models are listed in the model catalogue under "Neural networks", with hyperparameter cards (architecture, activation, dropout, optimizer, learning rate, epochs, batch size, early stopping), only when the extra is importable. They are excluded from turbo `compare_models()`. (Task 32)
- **DEPS** — Optional: `torch>=2.2`, `skorch>=1.0`, `keras>=3.4`, `scikeras>=0.13`, `tensorflow-cpu>=2.16` (`tensorflow` on macOS). `uv.lock` regenerated. See the ADR "Neural-network estimators behind optional extras".
- **TESTS** — `packages/engine/tests/test_deep_estimators.py` (framework-free, catalogue with the probes mocked, real fits that skip without the extra) and `/describe/models` with and without the extra.
```

## Fix round 1

**Status:** DONE. FIX_BASE is `3a17d666`. Commits:
- `e0d99f30` build(deps): platform markers on the deep extras, and CI skips them.
- `937c3904` fix(deep): estimator fixes for review round 1.
- `2644a049` test(deep): coverage for the round-1 fixes; real training is now opt-in.

### Addressed

- **Important: `--all-extras` breakage.** Every deep requirement now has an environment marker that lists only platforms with a wheel. Torch, TensorFlow and tensorflow-cpu have no sdist, so a platform without a wheel cannot install them.
  - **`deep-torch`** (torch, skorch) installs on:
    - Linux x86_64 and aarch64
    - Windows AMD64
    - Windows ARM64 with Python below 3.14
    - macOS arm64

    torch no longer ships macOS Intel wheels, so it is skipped there.
  - **`deep-keras`:**
    - `tensorflow-cpu` installs only on Linux x86_64 and Windows AMD64.
    - `tensorflow` installs only on macOS arm64.
    - Both require Python below 3.14.
    - `keras` and `scikeras` carry the union of those markers, because Keras 3 cannot import without its backend. On every other platform the extra installs nothing, and the Keras models report unavailable.
  - **Probe.** `keras_available()` now also requires the backend named by `KERAS_BACKEND` (TensorFlow by default), so a Keras install without a backend never reaches the catalogue.
  - **Relock.** `uv lock --check` is clean, and no version moved; the lock is 193 lines shorter because there are fewer forks.
  - **Checked against the lock.** I exported the resolved requirements and evaluated every no-sdist package's markers against its lock wheels. That covered 30 environments: Linux x86_64/aarch64, Windows AMD64/ARM64 and macOS arm64/x86_64, each on Python 3.11 to 3.15. No deep package lacks a wheel anywhere its marker is true.
  - **Existing gaps, not from this task.** The same check finds `onnxruntime==1.28.0` with no wheel on macOS x86_64 or on Python 3.15, and `psycopg-binary==3.3.3` with none on Windows ARM64 or Python 3.15. So `--all-extras` already fails on macOS Intel and Python 3.15 because of other extras. I left those alone (out of scope) and flag them to the controller.
- **CI.** All four `--all-extras` syncs in `.github/workflows/test.yml` (lines 75, 135, 192, 303) now add `--no-extra deep --no-extra deep-torch --no-extra deep-keras`. I dry-ran both command forms locally: they resolve and work. The YAML still parses.
- **Real-training tests are opt-in.** They run only when `PYCARET_RUN_DEEP_TESTS=1` is set *and* the framework imports; otherwise they skip.
- **Device.** Torch defaults to `"cpu"`. The container passes `"auto"` when the experiment sets `use_gpu=True` and `"cuda"` when it sets `"force"`, and `is_gpu_enabled` follows that setting. The catalogue card shows `device=cpu` and `gpu_enabled=False`.
- **Loading without the extra.** `FrameworkStateMixin` pickles `net_` as nested bytes and unpickles them in `__setstate__`.
  - A missing `torch`, `skorch`, `keras`, `scikeras` or `tensorflow` raises `ModuleNotFoundError: ... Install it with pip install 'pycaret[deep-torch]'` (or `[deep-keras]`).
  - This happens at every load site (`joblib`, `cloudpickle`, `load_model`, and the server's downloads, plots and runs) with no server change.
  - A missing module unrelated to the deep frameworks re-raises unchanged.
  - Pickling never changes the live estimator.
- **Strict `hidden_layers` parsing.** These now raise a clear `ValueError`:
  - empty segments (`"64,,32"`, `"64,"`)
  - an empty or whitespace-only string
  - fractional widths (`"64.5"`, `64.7`), `"1e2"`, booleans
  - zero or negative widths
  - the `;` separator

  `None` or `()` still mean a linear model, and `64.0` is still accepted.
- **adamw.**
  - Both backends now expose `weight_decay`, and it is in the shared tuning grid.
  - Leaving it unset gives 0.01 for `adamw` and 0 for the other optimizers, resolved in one shared helper, so the backends agree. Previously torch forced 0 (making adamw the same as adam) and Keras used its own 0.004.
  - The adamw, weight_decay and device notes now describe this.
- **Keras early stopping.**
  - The rows are reordered so the tail Keras holds out is a shuffled sample, stratified for classifiers when possible. Its size matches Keras' own arithmetic (`n - floor(n*(1-f))`), and `sample_weight` is reordered with the rows.
  - Best weights are restored explicitly after `fit`, so a run that reaches `epochs` before early stopping fires still ends on its best epoch. The copy kept by the callback is then cleared so it is not pickled twice.
- **Torch stratified split.** Stratification is used only when `can_stratify` holds (every class has at least 2 members, and both sides are at least as large as the number of classes). Otherwise the hold-out falls back to a plain random one, and `ValidSplit` gets `random_state`.
- **Clean-ups.**
  - Removed the identity `_KERAS_OPTIMIZERS` map.
  - Added a blank line before `Attributes` in both classifier docstrings.
  - The tuning grid is now one function with no backend flag.
- **2-class tests.** `test_real_fit_binary_classification` runs on keras and torch (with adamw at its default decay). `test_real_fit_survives_a_singleton_class` also runs on both. Both skip without the extra or the opt-in flag.

### Open

- **The stale lock in merge commit `8c9814ad`.** Fixing it needs a history rewrite, so I left it; a squash merge removes it.
- **The ADR text in the report** still has to be added to `docs/revamp/DECISIONS.md` by the controller; the container comments point to it. One addition for the ADR: the extras carry platform markers, and the Python bound on TensorFlow should be lifted once TensorFlow ships 3.14 wheels.
- **The `create_model(fold=int)` bug** that predates this task is left for a separate ticket, as you ruled.
- **Linux aarch64 Keras.** The review said `tensorflow` may ship Linux aarch64 wheels. I followed the ruling and did not include it; it can be added later as `tensorflow; sys_platform == 'linux' and platform_machine == 'aarch64'` after checking the wheel.

### Recommended dev sync command (for the global constraints and CLAUDE.md)

```
uv sync --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras
```

To work on the neural networks themselves, add `--extra deep-torch` and/or `--extra deep-keras` to a normal sync. Run the real-training tests with `PYCARET_RUN_DEEP_TESTS=1 uv run pytest packages/engine/tests/test_deep_estimators.py -q`.

### Tests (fix round)

- **Engine, sv2-t32 venv (no frameworks):** `uv run pytest packages/engine/tests/test_deep_estimators.py -q` gives **67 passed, 7 skipped**. The 7 skips are the opt-in real-training tests.
- **Existing tests:** `test_catalogue.py` + `test_param_help.py` give **28 passed**.
- **API:** `test_api.py -k describe` gives **7 passed**.
- **Real frameworks.** I did not install them into sv2-t32. I used the existing `.worktrees/deep-learning/.venv` (torch 2.13+cpu, keras 3.15.1, TensorFlow 2.21), with `PYTHONPATH` pointing at sv2-t32's engine and `PYCARET_RUN_DEEP_TESTS=1`:
  - torch: **4 passed**. These are fit/predict/joblib/`.pth`, binary with adamw, singleton class, and the `create_model` end-to-end test.
  - keras: **3 passed**. These are fit/predict/joblib/`.keras`, binary 2-class softmax, and singleton class.
- **Ruff:** check and format are clean on `pycaret/deep/`, `api/`, the test file and `test_api.py`. The legacy container files have the same counts and hunks as at base, none in the lines this task touched.
