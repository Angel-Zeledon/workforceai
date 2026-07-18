# Final report — Additional export formats (Sub-project E)

Status: **done**. Worktree: `C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\export-formats`. Branch: `feature/export-formats` (branched from `main` @ `4d753421`, not merged/rebased/pushed).

## Commits (newest last)

1. `4de19328` — design doc + implementation plan
2. `14a3b2f7` — `services/api/pyproject.toml` + `uv.lock`: new `export` extra (`skl2onnx`, `onnx`)
3. `14783c1d` — `exports/` package + route wiring in `runs.py` + `test_exports.py`
4. `52bd5034` — release-notes entry (`docs/revamp/release_notes_pycaret4.md`)

## What already existed (audit, done before writing any code)

- `GET /api/v1/runs/{run_id}/trials/{trial_id}/download` (`services/api/pycaret_server/api/runs.py`) already served the fitted `sklearn.pipeline.Pipeline` as `<model_id>.pkl` — covering PORPUSE.md's "Pipeline completo de Scikit-Learn," "Modelo entrenado," and "Pickle" bullets. The bytes come from `RunOrchestrator._save_trial_artifact`/`_save_pipeline` (`services/api/pycaret_server/runs/orchestrator.py`) via `cloudpickle.dumps(model)`, not stdlib `pickle` — a pickle-protocol stream either way; `joblib.load()` (used elsewhere in `runs.py`) reads it back fine.
- `services/api/pycaret_server/api/notebooks.py` is a **different feature** — Phase 8's in-app live JupyterLab session manager (`Notebook`/`NotebookSession` DB rows, container lifecycle, editable `.ipynb` CRUD). Not reused or duplicated; this sub-project's notebook export is a throwaway download with no DB row.
- No MLflow integration exists anywhere. A repo-wide grep found only historical docstring commentary, plus the critical finding: **`docs/revamp/KILL_LIST.md` explicitly removed `mlflow` as a dependency** ("Out of scope for 4.0... No re-litigation; this file is the record"), and `AGENTS.md` rule 9 forbids reintroducing kill-listed dependencies. This directly shaped the MLflow-format design (see below).
- `nbformat` (5.10.4) and `nbconvert` (7.17.1) were already resolvable (existing `[notebook]` extras on both `pyproject.toml`s); `joblib` (1.5.3) and `cloudpickle` (3.1.2) are already core deps. `skl2onnx`, `onnx`, `onnxruntime`, `mlflow` were **not** installed.

**Genuinely new work**: `python_script`, `notebook`, `joblib`, `onnx`, `mlflow` export formats — all five built in this sub-project.

## What was built

One new additive endpoint (existing `/download` behavior untouched):

```
GET /api/v1/runs/{run_id}/trials/{trial_id}/export/{export_format}
```

`export_format` ∈ `python_script | notebook | joblib | onnx | mlflow`. Same auth/404 conventions as every other trial route (`_trial_access`). New package `services/api/pycaret_server/exports/` (`common.py` + one generator module per format), each a pure `render(ctx) -> bytes|str` function.

- **python_script / notebook**: load the already-fitted artifact and demonstrate `.predict()`/`.predict_proba()` against a real sample row from the run's holdout schema — deliberately **not** re-emitting constructor calls to "rebuild" the pipeline. Reasoning: a fitted model's learned parameters (coefficients, tree splits, learned encodings, scaler stats) cannot be reconstructed from hyperparameters alone; a script that tried would produce a different, *unfitted* look-alike, not the trained model. "Ready to run" is interpreted as "reproduces the exact deployed model with zero setup," which only loading the artifact guarantees. Full reasoning is in both files' docstrings/headers and in the design doc §2.1.
- **joblib**: `joblib.dump()` bytes — distinct from `/download`'s cloudpickle stream, since PORPUSE.md lists "Joblib" and "Pickle" as separate bullets.
- **onnx**: best-effort `skl2onnx` conversion, one typed input tensor per feature column (numeric → `FloatTensorType`, else `StringTensorType`) so mixed-dtype pipelines with a leading `ColumnTransformer` convert correctly, not just bare estimators. Known-incompatible model families (XGBoost/LightGBM/CatBoost/PyOD/sktime) are detected up front by module path and rejected with a clean `422` + actionable message; any other conversion failure is also caught and reported as `422`, never a `500`.
- **mlflow**: see the flagged decision below.

## Flagged decision — MLflow export does not import `mlflow`

PORPUSE.md asks for an "MLflow" export format. **`docs/revamp/KILL_LIST.md` explicitly forbids reintroducing `mlflow` as a dependency**, marked "no re-litigation," and `AGENTS.md`'s universal rule 9 echoes this. Rather than stop and ask (the two facts are reconcilable without an exception), `mlflow_export.py` hand-builds MLflow's documented on-disk model-directory contract — an `MLmodel` YAML manifest (`python_function` + `sklearn` flavors), a cloudpickle-serialized model file, and `conda.yaml`/`python_env.yaml`/`requirements.txt`, all zipped — using only `yaml` and `cloudpickle` (both already available). **Zero import of the `mlflow` package anywhere in this codebase, including tests.** A user who has real `mlflow` installed can unzip the bundle and run `mlflow models serve -m <dir>` or `mlflow.pyfunc.load_model(<dir>)` against it, since the loader only reads the YAML + pickle file, not a running MLflow process. The `mlflow_version` field is left `null` (not fabricated) since this was never validated against an actual MLflow install.

This is flagged explicitly because it's a judgment call this agent made unilaterally rather than something pre-approved: **if the maintainer would rather amend `KILL_LIST.md`/`DECISIONS.md` to permit `mlflow` as a lazy-imported, export-only, opt-in dependency instead**, that's a straightforward follow-up — this sub-project does not make that call. Full write-up in `docs/superpowers/specs/2026-07-18-export-formats-design.md` §3.

## New dependencies (for `docs/revamp/DECISIONS.md` — this agent could not edit that file)

| Package | Where | Why | On KILL_LIST? |
|---|---|---|---|
| `skl2onnx>=1.16` | `services/api/pyproject.toml` `[export]` extra, lazy-imported in `exports/onnx_export.py` | Only maintained sklearn→ONNX converter | No |
| `onnx>=1.16` | same extra, lazy-imported | `onnx.checker.check_model` validation of converted bytes (also a transitive dep of skl2onnx) | No |

No other new runtime dependencies. `mlflow` deliberately **not** added (see above). `onnxruntime` deliberately **not** added — validation uses `onnx.checker` (structural) rather than actual execution, keeping the new dependency surface to two packages.

## Tests

`services/api/tests/test_exports.py` — 8 tests, all passing, built on a real fitted trial (iris + `LogisticRegression` via the existing `create`-run flow), no mocking of conversion/serialization logic:

- 400 for an unknown `export_format`; 404 for an unknown trial id.
- `python_script`: response compiles as valid Python, contains `joblib.load` + the model id, contains no `.fit(` call.
- `notebook`: `nbformat.reads()`/`validate()` pass; has both markdown and code cells; code contains `joblib.load`, no `.fit(`.
- `joblib`: round-trips via `joblib.load()`, predictions match a live call to the existing `/predict` endpoint.
- `onnx`: real `skl2onnx.convert_sklearn()` call, output validated with `onnx.checker.check_model()`. Separate unit test on the family-detection guard (`_check_known_incompatible`) using a fake XGBoost-shaped module path — confirms the 422 short-circuit fires before conversion is even attempted.
- `mlflow`: unzips the response, validates `MLmodel` YAML shape (`flavors.sklearn.pickled_model`, `flavors.python_function.loader_module == "mlflow.sklearn"`), and unpickles `model.pkl` to confirm it's a working predictor.

Full run results:
- `services/api/tests/test_exports.py`: **8 passed**
- `services/api/tests/` (whole suite, regression check): **188 passed, 1 skipped** (the skip pre-dates this change), **0 failures**

## Lint

- `ruff check` on all touched/new files: **all checks passed**.
- `ruff format --check`: all new files (the `exports/` package, `test_exports.py`) are clean. **`services/api/pycaret_server/api/runs.py` already failed `ruff format --check` before this change** (confirmed via `git stash` — pre-existing formatting drift unrelated to this work); the new code added to that file was verified independently to introduce zero additional format-diff hunks (only the pre-existing unrelated hunks remain), so the file was not blanket-reformatted to avoid an unrelated, oversized diff.

## Files touched/added (absolute paths)

- `C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\export-formats\services\api\pycaret_server\exports\__init__.py`
- `...\exports\common.py`
- `...\exports\python_script.py`
- `...\exports\notebook.py`
- `...\exports\joblib_export.py`
- `...\exports\onnx_export.py`
- `...\exports\mlflow_export.py`
- `C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\export-formats\services\api\pycaret_server\api\runs.py` (additive route only)
- `C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\export-formats\services\api\tests\test_exports.py`
- `C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\export-formats\services\api\pyproject.toml` (+ `uv.lock`)
- `C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\export-formats\docs\superpowers\specs\2026-07-18-export-formats-design.md`
- `C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\export-formats\docs\superpowers\plans\2026-07-18-export-formats.md`
- `C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\export-formats\docs\revamp\release_notes_pycaret4.md` (release-notes entry only — this is the one file under `docs/revamp/` contributors are expected to append to every session, per `AGENTS.md`'s own workflow)

## Out of scope / explicit non-goals

- No frontend UI wiring (no sub-project B scope touched).
- No zip bundling of script+artifact together (see design doc §2.1 for why).
- No real `mlflow` dependency, anywhere.
- No `onnxruntime`.

## Fix round 1

Code-review finding: the implementation plan promised a test for "trial
without `stored_path`" returning a 404 from the export endpoint, alongside
the "unknown trial id" 404 case. `test_exports.py` only had the latter. The
production code in `export_trial` (`services/api/pycaret_server/api/runs.py`)
already handled the missing-`stored_path` case correctly (`if not
t.stored_path: raise HTTPException(404, ...)`); this was a pure coverage
gap, not a bug.

**Change**: added `test_export_trial_without_stored_path_is_404` to
`services/api/tests/test_exports.py`. It runs the existing fitted-trial flow
to get a valid `run_id`, then opens a direct DB session
(`pycaret_server.db.session.session_factory`) and inserts a second `Trial`
row on the same run/workspace with `stored_path=None` (mirroring the
existing trial's `workspace_id`/`experiment_id`, `model_id="lr"`,
`status="succeeded"`) — since the normal run-creation flow always produces a
trial with an artifact, a null `stored_path` can only be produced by
constructing the row directly, matching the task's own framing of this as a
DB-state case (legacy row / failed artifact write). The test then hits
`GET .../export/joblib` for that trial id and asserts `404`.

**Test results**:
- `uv run --package pycaret-server pytest services/api/tests/test_exports.py -v` — **9 passed** (was 8; new test included), 0 failures.
- `uv run --package pycaret-server pytest services/api/tests/ -q -n 4` (full regression) — **189 passed, 1 skipped**, 0 failures (baseline was 188 passed, 1 skipped; the +1 is exactly the new test — zero regressions).

**Lint**: `uv run ruff check services/api/tests/test_exports.py` — all checks passed. `uv run ruff format --check services/api/tests/test_exports.py` — already formatted, no changes needed.

**Files touched**: `services/api/tests/test_exports.py` only.
