"""Shared context-building for the trial export formats.

Deliberately does **not** import from ``pycaret_server.api.runs`` (which
mounts the same route family this package's generators are called from) to
avoid a circular import — ``runs.py`` imports the ``render`` functions from
this package's siblings, so those siblings (and this module) must not import
anything back from ``runs.py``. The small pieces of logic that would
otherwise be shared (URI → local path, input-schema resolution) are
duplicated here in miniature; both copies are short, read-only, and unlikely
to drift.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from pycaret_server.db import Run, Trial


class ExportDependencyError(Exception):
    """An export format's optional dependency is missing on this install.

    Distinct from a bad request: the caller asked for something legitimate
    that this particular deployment cannot produce. The route layer turns
    it into a 422 with the ``pip install`` hint in the body, which is the
    same treatment ``OnnxNotSupportedError`` already gets — without it a
    core-only install answers with a 500 and a stack trace, which reads as
    "the server is broken" rather than "install the extra".
    """


@dataclass
class ExportContext:
    """Everything a format generator needs, resolved once per request."""

    run_id: str
    trial_id: str
    model_id: str
    task: str | None
    target: str | None
    metrics: dict[str, Any]
    params: dict[str, Any]
    pipeline: Any
    """The loaded fitted estimator/Pipeline (via joblib)."""
    columns: list[dict[str, str]] = field(default_factory=list)
    """``[{"name": ..., "dtype": ...}, ...]`` for the feature columns."""
    sample_row: dict[str, Any] = field(default_factory=dict)
    """One real feature row from the holdout dataset, JSON-safe."""
    frame: Any = None
    """Up to ``FRAME_ROWS`` real feature rows (a DataFrame) the ONNX export checks itself against."""
    setup_params: dict[str, Any] = field(default_factory=dict)
    """The run's setup (split, folds, seed, scaling) — read by the training notebook."""
    steps: list[dict[str, Any]] = field(default_factory=list)
    """The run's data-preparation steps (Pipeline Studio), when it had any."""


def uri_to_local_path(uri: str) -> str:
    """Turn a ``stored_path`` URI into a filesystem path.

    Accepts ``file://`` URIs and bare absolute paths (pre-Phase-2 rows).
    Mirrors ``pycaret_server.api.runs._uri_to_local_path``.
    """
    if uri.startswith("file://"):
        from urllib.parse import urlparse

        raw = urlparse(uri).path
        if raw.startswith("/") and len(raw) > 3 and raw[2] == ":":
            # Windows: ``file:///C:/foo`` → urlparse path is ``/C:/foo``
            raw = raw[1:]
        return raw
    return uri


def load_pipeline(stored_path: str) -> Any:
    """Load a trial's fitted pipeline from its stored artifact URI.

    Raises ``FileNotFoundError`` when the artifact is gone.
    """
    import joblib

    from pycaret_server.agents.trust import refuse_quarantine

    refuse_quarantine(stored_path)
    if "://" in stored_path and not stored_path.startswith("file://"):
        # An object-store URI is not a path.
        import io

        from pycaret_server.storage import get_object_store

        try:
            blob = get_object_store().get_bytes(stored_path)
        except Exception as exc:  # noqa: BLE001 - driver-specific "no such key"
            raise FileNotFoundError(stored_path) from exc
        return joblib.load(io.BytesIO(blob))
    return joblib.load(uri_to_local_path(stored_path))


#: Rows kept on the context for the ONNX self-check.
FRAME_ROWS = 400


def _input_schema(run: Run, db: Session) -> tuple[list[dict[str, str]], dict[str, Any], Any]:
    """Resolve ``(columns, sample_row, frame)`` for the run's feature schema.

    Mirrors ``pycaret_server.api.runs._input_schema_for_run`` closely enough
    to serve the same purpose (prefilling a working example), without
    importing that module.
    """
    from pycaret_server.api.plots import load_run_frame

    snap = run.snapshot or {}
    df = load_run_frame(run, db)
    if df is None:
        return [], {}, None
    target = snap.get("target")
    if not target and snap.get("sklearn_dataset"):
        try:
            from pycaret_server.runs.plans import load_sklearn_dataset

            _, target = load_sklearn_dataset(snap["sklearn_dataset"])
        except Exception:  # noqa: BLE001
            pass
    feature_df = df.drop(columns=[target]) if target and target in df.columns else df

    columns: list[dict[str, str]] = []
    sample_row: dict[str, Any] = {}
    for col in feature_df.columns:
        s = feature_df[col]
        columns.append({"name": str(col), "dtype": str(s.dtype)})
        if len(s) > 0:
            v = s.dropna().iloc[0] if s.dropna().shape[0] else s.iloc[0]
            sample_row[str(col)] = _jsonable(v)
    return columns, sample_row, feature_df.head(FRAME_ROWS).reset_index(drop=True)


def _jsonable(v: Any) -> Any:
    """Coerce a single value to a JSON-safe primitive (mirrors runs.py)."""
    try:
        import numpy as np

        if isinstance(v, np.generic):
            return v.item()
        if isinstance(v, np.ndarray):
            return v.tolist()
    except Exception:  # noqa: BLE001
        pass
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


def build_export_context(run: Run, trial: Trial, db: Session) -> ExportContext:
    """Assemble an :class:`ExportContext` for one trial."""
    snap = run.snapshot or {}
    task = (snap.get("task") or snap.get("task_type") or "").lower() or None
    target = snap.get("target")
    if not target and snap.get("sklearn_dataset"):
        try:
            from pycaret_server.runs.plans import load_sklearn_dataset

            _, target = load_sklearn_dataset(snap["sklearn_dataset"])
        except Exception:  # noqa: BLE001
            pass

    columns, sample_row, frame = _input_schema(run, db)

    return ExportContext(
        run_id=run.id,
        trial_id=trial.id,
        model_id=trial.model_id,
        task=task,
        target=target,
        metrics=dict(trial.metrics or {}),
        params=dict(trial.params or {}),
        pipeline=load_pipeline(trial.stored_path),
        columns=columns,
        sample_row=sample_row,
        frame=frame,
        setup_params=dict(snap.get("setup_params") or {}),
        steps=[
            dict(st)
            for st in (snap.get("pipeline_spec_steps") or [])
            if isinstance(st, dict) and st.get("enabled", True)
        ],
    )
