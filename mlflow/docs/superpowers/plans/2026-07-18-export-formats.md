# Implementation plan — Additional export formats (Sub-project E)

Spec: `docs/superpowers/specs/2026-07-18-export-formats-design.md`

## Steps

1. **Dependencies** — add `export = ["skl2onnx>=1.16", "onnx>=1.16"]` to
   `services/api/pyproject.toml` `[project.optional-dependencies]`; run
   `uv sync --all-packages --all-extras` in the worktree so the test env
   actually has them (needed for real, non-mocked ONNX conversion tests).

2. **`services/api/pycaret_server/exports/` package**
   - `__init__.py` — re-export the five `render` entry points.
   - `common.py` — `ExportContext` dataclass + `build_export_context(run,
     trial, db) -> ExportContext` (loads the pipeline via joblib, resolves
     input schema by calling into `pycaret_server.api.plots` helpers the
     same way `runs.py` does, avoids importing `runs.py` itself to dodge
     a circular import) + `load_pipeline(stored_path) -> Any`.
   - `python_script.py::render(ctx) -> str`
   - `notebook.py::render(ctx) -> bytes`
   - `joblib_export.py::render(ctx) -> bytes`
   - `onnx_export.py::render(ctx) -> bytes` + `OnnxNotSupportedError`
   - `mlflow_export.py::render(ctx) -> bytes`

3. **Route wiring** — add one route to `services/api/pycaret_server/api/runs.py`
   directly below `download_trial` (matches existing convention of a fat
   single-file router per resource):
   `GET /runs/{run_id}/trials/{trial_id}/export/{export_format}`.
   Dispatch via a small `dict[str, Callable]` keyed by format string;
   unknown format → 400; `OnnxNotSupportedError` → 422; anything else
   bubbles as a normal 500 (shouldn't happen given the try/excepts inside
   each generator).

4. **Tests** — `services/api/tests/test_exports.py`, built on the same
   `client` fixture + `_bootstrap`/`_make_classification_experiment`
   helpers as `test_runs.py` (copy the helpers locally rather than import
   private test helpers cross-file, matching existing test-file
   conventions — each test file is self-contained). Real flow: submit a
   `create` run (`model_id="lr"`, `sklearn_dataset="iris"`), wait for it,
   get the trial id, then hit each of the five export endpoints and
   assert on:
   - `python_script`: valid Python (`compile(text, "<export>", "exec")`
     doesn't raise), contains the trial's `model_id` and a `joblib.load`
     call, no `.fit(` call anywhere (proves we didn't fabricate a refit).
   - `notebook`: `nbformat.reads()` parses it and `nbformat.validate()`
     passes; has both markdown and code cells.
   - `joblib`: round-trips via `joblib.load(BytesIO(...))` back to a
     working pipeline whose `.predict()` matches the original trial's
     predictions on the schema's sample row.
   - `onnx`: real `LogisticRegression` trial → conversion succeeds,
     `onnx.checker.check_model()` passes on the bytes. Separately, a unit
     test on `onnx_export.py`'s family-detection helper feeding a
     fake/mocked xgboost-shaped estimator path string → raises
     `OnnxNotSupportedError` (this part *is* fine to unit-test in
     isolation since it's pure string/module-path logic, not the
     conversion itself).
   - `mlflow`: unzip the response bytes in-memory, assert `MLmodel`
     parses as YAML with `flavors.sklearn.pickled_model` and
     `flavors.python_function.loader_module == "mlflow.sklearn"`, and
     that unpickling the bundled model file reproduces working
     predictions.
   - 404 paths: unknown trial id, trial without `stored_path`.
   - 400 path: unknown `export_format` value.

5. **Lint** — `uv run ruff check <touched files>` and
   `uv run ruff format --check <touched files>` (services/api scope,
   line-length 100, target py313 per that package's ruff config).

6. **Release notes** — append an entry to
   `docs/revamp/release_notes_pycaret4.md` under today's session block
   (`ADDED` tag) noting the five new export formats + the two new
   optional deps. This file is explicitly *not* under `docs/revamp/`'s
   do-not-touch scope per `AGENTS.md`'s own workflow step 4 ("Append a
   release-notes entry ... You'll append to this") — it's the one file
   under that directory contributors are expected to edit every session.

7. **Commit incrementally**: (a) deps + exports package + route + tests
   green, (b) release-notes entry, as at least two commits — smaller if
   natural seams appear (e.g. python_script+notebook as one commit,
   joblib+onnx+mlflow as another).

## Explicitly out of scope

- No frontend UI for triggering these downloads (sub-project B territory
  if ever wired into the drag-and-drop editor; today's UI already has
  ad-hoc download buttons elsewhere that a follow-up could wire to these
  five routes the same way).
- No zip bundling script+artifact together (see design doc §2.1).
- No real `mlflow` dependency, anywhere (see design doc §3).
- No `onnxruntime` — validation is via `onnx.checker`, not execution.
