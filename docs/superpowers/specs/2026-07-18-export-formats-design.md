# Additional export formats (Sub-project E)

Status: draft, pending user review
Origin: `PORPUSE.md` §12 (repo root) — the full "visual ML platform" vision.
This is sub-project **E** of five independent sub-projects decomposed from
that vision (A: Pipeline Studio engine, B: drag & drop editor, C:
recommendation engine, D: data connectors, **E: export formats — this
document**).

## 1. Audit — what already existed

Before writing any code, the following was verified against
`services/api/pycaret_server/api/runs.py`,
`services/api/pycaret_server/runs/orchestrator.py`, and a repo-wide grep
for `mlflow`:

| PORPUSE.md §12 bullet | Status before this sub-project |
|---|---|
| Pipeline completo de Scikit-Learn | **Already covered.** `GET /runs/{run_id}/trials/{trial_id}/download` streams the trial's fitted `sklearn.pipeline.Pipeline` (or bare estimator) as `<model_id>.pkl`. |
| Modelo entrenado | Same endpoint — the "trained model" *is* the fitted Pipeline. |
| Pickle | Same endpoint. The bytes are produced by `RunOrchestrator._save_trial_artifact` / `_save_pipeline` via `cloudpickle.dumps(model)` (falls back to stdlib `pickle` only if `cloudpickle` is missing, which it never is — it's already resolvable in this environment: `cloudpickle 3.1.2`). So "Pickle" was already served, just via `cloudpickle` rather than stdlib `pickle` — functionally a pickle-protocol stream either way, and `joblib.load()` (used elsewhere in `runs.py` to reload it, e.g. `_extract_pipeline_tree`, `predict_trial`, `trial_cv`) reads it back fine because joblib falls back to plain unpickling when the bytes aren't joblib's own numpy-memmap format. |
| Código Python listo para ejecutar | **New — built in this sub-project.** |
| Notebook Jupyter | **New — built in this sub-project.** |
| Joblib | **New — built in this sub-project.** The existing `/download` endpoint's bytes are a *cloudpickle* stream, not a canonical `joblib.dump()` stream (joblib's own format adds a numpy-array-aware container + optional compression). Distinct enough from "Pickle" to warrant its own endpoint, per PORPUSE.md listing them as two separate bullets. |
| MLflow | **New — built in this sub-project, with a scope change. See §3.** |
| ONNX cuando sea compatible | **New — built in this sub-project. Best-effort, per §4.** |

**`services/api/pycaret_server/api/notebooks.py`** was also read in full.
It is **not** related to this feature — it is Phase 8's in-app JupyterLab
session manager (`Notebook`/`NotebookSession` DB rows, live container
lifecycle, `.ipynb` content CRUD for an editable in-platform notebook).
Nothing there is reused or duplicated; "export a trained pipeline as a
notebook" (this sub-project) produces a throwaway `.ipynb` file for
download, with no DB row and no live kernel.

**MLflow integration**: a repo-wide case-insensitive grep for `mlflow`
turned up zero functional integration. Every hit is either historical
commentary (a docstring in `pycaret/core/experiment.py` explaining that
*legacy* MLflow artifact-logging code was intentionally dropped; a
docstring in `pycaret/logging/base.py` noting a *future* subclass could
forward events to MLflow) or — critically — **`docs/revamp/KILL_LIST.md`**,
which explicitly and deliberately removed `mlflow` as a runtime dependency
in the 4.0 rewrite ("Out of scope for 4.0; React UI owns tracking.") and
states "No re-litigation; this file is the record." `AGENTS.md`'s
universal rule 9 says the same: "No reintroducing kill-listed
dependencies." See §3 for how this shapes the MLflow export design.

`nbformat` (5.10.4) and `nbconvert` (7.17.1) are already resolvable in
this environment (pulled in via `pycaret[notebook]` / `pycaret-server[notebook]`
optional extras already declared in both `pyproject.toml`s) — no new
dependency needed for notebook export. `joblib` (1.5.3) is a core engine
dependency already. `skl2onnx`, `onnx`, `onnxruntime`, and `mlflow` are
**not** installed.

## 2. What this sub-project adds

One new endpoint family, additive only (the existing `/download` route's
behavior is untouched):

```
GET /api/v1/runs/{run_id}/trials/{trial_id}/export/{export_format}
```

`export_format` ∈ `{python_script, notebook, joblib, onnx, mlflow}`.
Same auth path as every other trial route (`_trial_access` → `_run_access`
→ `_require_access`); same 404/400 conventions. Response is a raw
`fastapi.Response` with the right `media_type` and a
`Content-Disposition: attachment; filename=...` header (not
`FileResponse`, since every format is generated in-memory, not read off
disk).

New module: `services/api/pycaret_server/exports/` — one generator per
format, each pure-function-shaped (`bytes` or `str` in, `bytes`/`str`
out) so they're unit-testable without spinning up the FastAPI app:

- `common.py` — `ExportContext` dataclass (loaded pipeline, model_id,
  run/trial ids, task, target, input schema + sample row) and the shared
  `_uri_to_local_path` / pipeline-loading helper (duplicated in miniature
  from `runs.py` rather than imported, to avoid a circular import between
  `exports/` and `api/runs.py`; both copies are ~10 lines and read-only).
- `python_script.py` — `render(ctx) -> str`
- `notebook.py` — `render(ctx) -> bytes` (via `nbformat`, not hand-built JSON)
- `joblib_export.py` — `render(ctx) -> bytes` (via `joblib.dump` into a `BytesIO`)
- `onnx_export.py` — `render(ctx) -> bytes`, raises `OnnxNotSupportedError`
  for known-incompatible model families
- `mlflow_export.py` — `render(ctx) -> bytes` (a zip of an MLmodel-format
  directory — see §3)

### 2.1 Python-script export — design decision

A fitted pipeline's *learned parameters* (coefficients, tree splits,
learned category encodings, scaler means/stds, ...) cannot be
reconstructed from source code — only from the original training data,
random seed, and enough compute to refit. A "ready to run" script that
tries to re-emit constructor calls for every step (`LogisticRegression(C=...)`,
`StandardScaler()`, ...) would produce a **different, unfitted** model
that happens to share hyperparameters — actively misleading, since a user
who runs it expecting "the model I trained" would silently get random
noise from an unfitted `.predict()` call (which actually raises
`NotFittedError`, but the deception is in the premise, not just the crash).

So this sub-project takes the "simpler and more robust" option the task
brief flagged: the generated script `joblib.load()`s the **already
fitted** artifact and demonstrates `.predict()` / `.predict_proba()`
against a real sample row (pulled from the run's holdout schema, the same
`input_schema` helper `runs.py` already uses to prefill the UI's Predict
tab). This is genuinely "ready to execute" — `python run_model.py` works
out of the box using the embedded sample row, and reproduces the *exact*
deployed model bit-for-bit, which re-emitting constructor calls could
never guarantee. The script's header comment states this reasoning
explicitly so a reader isn't confused about why there's no
`LogisticRegression(...).fit(...)` in the file.

The script expects the pipeline artifact at `./pipeline.joblib` by
default (overridable with `--pipeline <path>`) — the user downloads it
separately via the new `.../export/joblib` (or the pre-existing
`.../download`) endpoint. Bundling script + artifact into one zip was
considered and rejected for v1: it complicates the single-`Response`
per-format contract the other four formats share, and the two-step
download (script now, artifact whenever) matches how a user would
actually deploy this (script goes in a repo, artifact goes in a model
store). Can be revisited if requested.

### 2.2 Notebook export

Same content as the script, restructured as an `.ipynb` with markdown
cells narrating each section (title/context → load pipeline → load
sample data → predict → interpret metrics, using the trial's stored
`metrics` dict so the notebook shows real numbers, not placeholders).
Built with `nbformat.v4.new_notebook()` / `new_code_cell()` /
`new_markdown_cell()` — never hand-templated JSON — mirroring the style
of `notebooks/01_classification.ipynb` through `05_time_series.ipynb`.

### 2.3 Joblib export

`joblib.dump(pipeline, buf)` into an in-memory buffer, served as
`<model_id>.joblib`. Distinct from the existing `/download` (cloudpickle
stream named `.pkl`) per PORPUSE.md listing "Joblib" and "Pickle" as two
separate bullets.

## 3. MLflow export — scope decision (read before reviewing the code)

**PORPUSE.md asks for an "MLflow" export. `docs/revamp/KILL_LIST.md`
forbids reintroducing the `mlflow` package as a dependency, with no
re-litigation.** These two facts are reconciled as follows, without
touching `docs/revamp/` (which this agent cannot edit) or asking for an
exception to a rule marked "no re-litigation":

**Decision: implement MLflow's *model directory format* by hand — zero
import of the `mlflow` PyPI package, anywhere, including tests.**

MLflow's on-disk model contract (what `mlflow.sklearn.save_model` writes,
and what `mlflow models serve` / `mlflow.pyfunc.load_model` read) is a
plain directory: an `MLmodel` YAML manifest describing "flavors" +
loader module + serialization format, a pickled model file, and
environment-reproduction files (`conda.yaml`, `python_env.yaml`,
`requirements.txt`). None of that requires the `mlflow` package at
*write* time — it's a documented, stable YAML/file-layout contract. This
sub-project's `mlflow_export.render()` writes that directory (zipped for
single-file download) using only `yaml`/`json` + `cloudpickle`, matching
the shape a real `mlflow.sklearn.save_model()` call would produce for a
scikit-learn `Pipeline`, so a user who *does* have `mlflow` installed
locally can `mlflow models serve -m ./<unzipped-dir>` or
`mlflow.pyfunc.load_model(...)` against it. A `README.txt` inside the zip
says plainly that this bundle was generated by pycaret-server without a
running MLflow install, and gives the two load commands above. The
`mlflow_version` field in the YAML is left `null` (with a comment)
rather than fabricated, since this project never runs a real MLflow to
verify against a specific version.

This resolves the PORPUSE.md ask ("package the fitted pipeline in
MLflow's model format... without requiring an actual MLflow server
dependency at runtime") **more strictly** than the task brief's own
fallback ("lazy-import `mlflow` inside the function") would have —
zero `mlflow` import anywhere in this codebase, so the KILL_LIST
constraint is fully honored rather than worked around.

**This was flagged as a judgment call rather than silently decided** —
see the final report for the explicit callout. If the maintainer would
rather formally amend `DECISIONS.md`/`KILL_LIST.md` to permit `mlflow`
as a lazy-imported, export-only, opt-in dependency instead of a
hand-rolled format, that's a straightforward follow-up; this sub-project
does not make that call unilaterally.

## 4. ONNX export — best-effort scope

`skl2onnx` (+ `onnx` for `onnx.checker.check_model` validation) are
**new dependencies**, added to `services/api/pyproject.toml` as an
`export` optional-extra (`pycaret-server[export]`), lazy-imported inside
`onnx_export.render()` only — never at module top level, per this repo's
lazy-import convention for optional heavy deps. Neither package is on
`KILL_LIST.md`.

Conversion strategy: build one `skl2onnx` `initial_type` entry per input
column (from the same `input_schema` helper as the Predict tab),
typed `FloatTensorType([None, 1])` for numeric columns and
`StringTensorType([None, 1])` for everything else — the standard
per-column-input idiom for converting a full `Pipeline` that starts with
a `ColumnTransformer`/mixed-dtype preprocessing step, not just a bare
estimator. Then `skl2onnx.convert_sklearn(pipeline, initial_types=...)`.

Before attempting conversion, the final estimator's module path is
checked against a known-incompatible list (`xgboost.*`, `lightgbm.*`,
`catboost.*`, `pyod.*`/anomaly models, `sktime.*`/time-series models) —
these need separate converter packages (`onnxmltools`, model-specific
plugins) this sub-project does not add, so we fail fast with a clear
"not convertible: <family> requires <converter-package>, not installed"
message (HTTP 422) rather than letting `skl2onnx` throw an opaque
internal error. Any other conversion failure (unsupported transformer
step, etc.) is also caught and reported as 422 with the underlying
exception's message — never a 500.

Tested against a **real fitted `LogisticRegression`** (via the existing
`create`-run flow against the bundled iris dataset) — not mocked — and
validated with `onnx.checker.check_model()` on the actual converted
bytes, so a real skl2onnx incompatibility would surface as a real test
failure. `onnxruntime` (execution-time inference) is deliberately **not**
added — `onnx.checker` validates the protobuf structure is a legitimate,
loadable ONNX model without needing a full runtime, keeping the new
dependency surface to two packages instead of three.

## 5. New dependencies summary (for `docs/revamp/DECISIONS.md` — this
agent cannot edit that file; surfacing here + in the final report per
the task brief)

| Package | Where | Why | On KILL_LIST? |
|---|---|---|---|
| `skl2onnx>=1.16` | `services/api/pyproject.toml` `[export]` extra, lazy-imported in `exports/onnx_export.py` | Only maintained sklearn→ONNX converter | No |
| `onnx>=1.16` | same extra, lazy-imported | `onnx.checker.check_model` validation of converted bytes; also a transitive dep of `skl2onnx` | No |

No other new runtime dependencies. `mlflow` is deliberately **not**
added (§3). `nbformat`/`nbconvert`/`joblib` were already present.

## 6. Endpoint contract details

- `GET /api/v1/runs/{run_id}/trials/{trial_id}/export/python_script` →
  `200`, `text/x-python`, `Content-Disposition: attachment; filename="<model_id>_export.py"`.
- `.../export/notebook` → `200`, `application/x-ipynb+json`,
  filename `<model_id>_export.ipynb`.
- `.../export/joblib` → `200`, `application/octet-stream`,
  filename `<model_id>.joblib`.
- `.../export/mlflow` → `200`, `application/zip`,
  filename `<model_id>_mlflow_model.zip`.
- `.../export/onnx` → `200`, `application/octet-stream`,
  filename `<model_id>.onnx` **or** `422` with
  `{"detail": "not convertible: ..."}` when the model family is known-
  or turns-out-to-be unsupported.
- Unknown `export_format` value → `400`.
- All five reuse `_trial_access` (404 if trial/run not found or trial
  has no `stored_path`) — same shape as `/download`.
