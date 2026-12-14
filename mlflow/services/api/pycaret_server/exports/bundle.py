"""Portable model bundle — one zip that runs the model somewhere else.

The problem this solves: handing a trained model to another application
previously took six authenticated calls and manual reassembly (the pipeline
from one route, the script from another, the schema from a third, and the
dependency versions from nowhere at all). ``GET .../export/bundle`` returns
all of it at once.

**Every artifact in here is produced by the same generator the per-format
routes use** — ``joblib_export.render``, ``python_script.render``,
``onnx_export.render`` — and the schema comes off the shared
:class:`~pycaret_server.exports.common.ExportContext`, the same object
behind ``GET /pipelines/{id}/input-schema``. Nothing is re-derived here.
That matters more than the code saving: a bundle whose script was generated
by a *second* implementation would be a format nobody's tests cover.

``requirements.txt`` is pinned from the versions actually installed on the
server that produced the artifact, and only for the distributions the
artifact's own objects come from (walked off the fitted pipeline, not
guessed) — an unpickle is a version-sensitive operation, and a bundle that
said ``scikit-learn`` unpinned would be telling the user something it does
not know to be true.

ONNX is included **only when the conversion succeeds**. A missing
``model.onnx`` is recorded in the README with the converter's own reason,
because silently omitting it would leave the user believing their model
family is convertible when it is not.
"""

from __future__ import annotations

import io
import json
import zipfile
from typing import TYPE_CHECKING, Any

from pycaret_server.exports import joblib_export, python_script
from pycaret_server.exports.onnx_export import OnnxNotSupportedError

if TYPE_CHECKING:
    from pycaret_server.exports.common import ExportContext

# Imported by the generated script itself, so they belong in the pinned set
# whether or not the fitted pipeline happens to reference them directly.
_ALWAYS_PINNED_MODULES = ("joblib", "pandas", "numpy", "sklearn")

# Depth cap for the walk over a fitted estimator's children. Three levels
# reaches a ColumnTransformer's transformers inside a Pipeline inside a
# meta-estimator, which is as deep as anything this platform produces; the
# cap exists so a self-referential estimator can't spin the walk forever.
_WALK_MAX_DEPTH = 3


def _child_estimators(obj: Any) -> list[Any]:
    """Return the sub-estimators of ``obj`` for the dependency walk.

    Covers the three containers sklearn actually uses to nest estimators;
    anything else contributes only its own module, which is the
    conservative outcome (a missed pin is visible as an ImportError, a
    wrong pin is not).
    """
    children: list[Any] = []
    steps = getattr(obj, "steps", None)
    if isinstance(steps, list):
        children.extend(step[1] for step in steps if isinstance(step, tuple) and len(step) > 1)
    transformers = getattr(obj, "transformers", None) or getattr(obj, "transformers_", None)
    if isinstance(transformers, list):
        children.extend(t[1] for t in transformers if isinstance(t, tuple) and len(t) > 1)
    for attr in ("estimator", "base_estimator", "estimator_", "final_estimator"):
        child = getattr(obj, attr, None)
        if child is not None and hasattr(child, "__module__"):
            children.append(child)
    return children


def _artifact_modules(pipeline: Any) -> set[str]:
    """Top-level module names every object inside the fitted pipeline needs.

    Walked rather than assumed: whether a PyCaret pipeline unpickles
    without the ``pycaret`` package installed depends on which steps the
    run produced, and the honest answer for a given artifact is only
    knowable by looking at that artifact.
    """
    found: set[str] = set(_ALWAYS_PINNED_MODULES)
    seen: set[int] = set()

    def walk(obj: Any, depth: int) -> None:
        if depth > _WALK_MAX_DEPTH or id(obj) in seen:
            return
        seen.add(id(obj))
        module = type(obj).__module__.split(".")[0]
        if module not in ("builtins", "__main__"):
            found.add(module)
        for child in _child_estimators(obj):
            walk(child, depth + 1)

    walk(pipeline, 0)
    return found


def _pinned_requirements(pipeline: Any) -> str:
    """Render ``requirements.txt`` pinning the installed version of each dep."""
    import sys
    from importlib.metadata import PackageNotFoundError, packages_distributions, version

    mapping = packages_distributions()
    pins: dict[str, str] = {}
    unresolved: list[str] = []
    for module in sorted(_artifact_modules(pipeline)):
        dists = mapping.get(module)
        if not dists:
            unresolved.append(module)
            continue
        for dist in dists:
            try:
                pins[dist] = version(dist)
            except PackageNotFoundError:  # pragma: no cover - defensive
                unresolved.append(dist)

    py = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    lines = [
        "# Generated by mymlflow's portable model bundle export.",
        "# Versions are the ones installed on the server that produced",
        f"# pipeline.joblib, under Python {py}. Unpickling is version-sensitive,",
        "# so these are pinned exactly rather than lower-bounded.",
        f"# python=={py}",
    ]
    lines += [f"{name}=={ver}" for name, ver in sorted(pins.items())]
    if unresolved:
        lines.append(
            "# Not resolvable to a distribution on the exporting server "
            f"(stdlib or namespace package): {', '.join(sorted(set(unresolved)))}"
        )
    return "\n".join(lines) + "\n"


def _readme(ctx: ExportContext, onnx_note: str, requirements: str) -> str:
    """Render the bundle README.

    Written for someone who has this zip and no access to the control
    plane — so it states what each file is, the exact commands, and the
    two things that will otherwise bite them: the schema the pipeline
    expects, and the ONNX input tensors.
    """
    columns = "\n".join(f"| `{c['name']}` | `{c['dtype']}` |" for c in ctx.columns) or (
        "| _(schema unavailable at export time)_ | |"
    )
    metrics = (
        "\n".join(f"- **{k}**: {v}" for k, v in ctx.metrics.items())
        or "_(no metrics recorded for this trial)_"
    )
    sample = json.dumps(ctx.sample_row, indent=2)
    return f"""# Portable model bundle — `{ctx.model_id}`

Everything needed to run this model inside your own application. Exported
from mymlflow, run `{ctx.run_id}`, trial `{ctx.trial_id}`.

- **Task**: {ctx.task or "unknown"}
- **Target column**: {ctx.target or "unknown"}

## Contents

| File | What it is |
|---|---|
| `pipeline.joblib` | The fitted scikit-learn Pipeline — preprocessing and estimator together. This is the model. |
| `predict.py` | A runnable inference script. Loads `pipeline.joblib`, predicts, prints JSON. |
| `requirements.txt` | Pinned versions of everything the pipeline needs to unpickle and run. |
| `input_schema.json` | The feature columns the pipeline expects, plus one real row from the holdout set. |
| `model.onnx` | The same model as an ONNX graph, for runtimes without Python. {onnx_note} |

## Run it

```bash
python -m venv .venv && . .venv/bin/activate    # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
python predict.py                                # predicts on the embedded sample row
python predict.py --input your_rows.csv          # predicts on your own data
```

`predict.py` prints one JSON object per line: `{{"predictions": [...]}}` and,
for classifiers, `{{"probabilities": [[...]]}}`. That is the contract to parse
from your application.

## Use it from your own code

```python
import joblib
import pandas as pd

pipeline = joblib.load("pipeline.joblib")
frame = pd.DataFrame.from_records([{{...}}])   # columns per input_schema.json
predictions = pipeline.predict(frame)
```

Pass a **pandas DataFrame with the column names below**, not a bare array —
the pipeline's preprocessing selects columns by name and will either raise
or, worse, transform the wrong column if the order is guessed.

## Input schema

| Column | dtype |
|---|---|
{columns}

One real row from the holdout set (also embedded in `predict.py` and
`input_schema.json`):

```json
{sample}
```

## Metrics recorded when this model was trained

{metrics}

Measured on the run's own held-out split at training time — not a promise
about your data.

## Notes on `model.onnx`

The ONNX graph is the whole pipeline: it takes **one input tensor per original
feature column**, each of shape `[None, 1]`, and does the preprocessing
(missing-value filling, encoding, scaling, date parts ...) itself. Input names
are the column names; numbers are `double` (float64), text is `string`. Bind by name, or
by the order in `input_schema.json`:

```python
import numpy as np, onnxruntime as ort

session = ort.InferenceSession("model.onnx")
feed = {{}}
for inp, col in zip(session.get_inputs(), frame.columns):
    if "string" in inp.type:
        feed[inp.name] = frame[col].fillna("").astype(str).to_numpy(dtype=object).reshape(-1, 1)
    else:
        feed[inp.name] = frame[col].to_numpy(dtype=np.float64).reshape(-1, 1)
labels, probabilities = session.run(None, feed)  # regression: one output, the value
```

Missing values: send `NaN` for a number and the empty string for text; the
graph fills and encodes them exactly as the pipeline does, and a category it
never saw is handled like the pipeline handles it. Dates are sent as ISO-8601
text (`2024-03-05` or `2024-03-05 14:30:00`). A classifier answers with the
original labels of your data.

Before the file was handed over, the graph was run on rows of your own data
(plus the same rows with gaps and with unseen categories) and compared with
`pipeline.joblib`: same labels, probabilities within 1e-4. Tree models split on
float32 values (as scikit-learn does) and the other models compute in float64,
so expect agreement to about 1e-6, not bit-identity. A model that did not match
is not exported.

## Reproducibility

```
{requirements.strip()}
```
"""


def render(ctx: ExportContext) -> bytes:
    """Return zip bytes for the portable bundle.

    ONNX failures are caught rather than propagated: the bundle's value is
    the pipeline plus the script, and a model family with no ONNX converter
    (XGBoost, LightGBM, PyOD, sktime — see ``onnx_export``) is a normal
    outcome, not a failed export.
    """
    requirements = _pinned_requirements(ctx.pipeline)

    onnx_bytes: bytes | None = None
    onnx_note = ""
    try:
        from pycaret_server.exports import onnx_export

        onnx_bytes = onnx_export.render(ctx)
        onnx_note = "Present in this bundle."
    except OnnxNotSupportedError as exc:
        onnx_note = f"**Not included** — {exc}"
    except Exception as exc:  # noqa: BLE001 — never fail the bundle over ONNX
        onnx_note = f"**Not included** — conversion failed unexpectedly: {exc}"

    schema = {
        "columns": ctx.columns,
        "sample_row": ctx.sample_row,
        "target": ctx.target,
        "task": ctx.task,
        "model_id": ctx.model_id,
        "run_id": ctx.run_id,
        "trial_id": ctx.trial_id,
    }

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("README.md", _readme(ctx, onnx_note, requirements))
        zf.writestr("pipeline.joblib", joblib_export.render(ctx))
        zf.writestr("predict.py", python_script.render(ctx))
        zf.writestr("requirements.txt", requirements)
        zf.writestr("input_schema.json", json.dumps(schema, indent=2) + "\n")
        if onnx_bytes is not None:
            zf.writestr("model.onnx", onnx_bytes)
    return buf.getvalue()
