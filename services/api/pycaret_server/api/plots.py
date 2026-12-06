"""Plot rendering endpoints.

The engine's ``pycaret.plots.*`` modules return ``plotly.graph_objects.Figure``
objects. These endpoints expose them over HTTP as JSON the React UI's
``react-plotly.js`` component can consume directly.

Two render styles:

- **Run-bound** (``GET /runs/{run_id}/plots/{kind}``): for screens that
  show diagnostics for a fitted model from a recorded run. The route
  loads the most recently promoted Pipeline for the run + the holdout
  data referenced in the run snapshot, then generates the plot
  on-demand. (Disk caching is post-4.0 polish.)

- **Dataset-only** (``POST /datasets/{ds_id}/plots/eda``): for the EDA
  screen that doesn't need a fitted model — just the raw frame.

Both render styles return an envelope::

    {
        "kind": "<plot kind>",
        "task": "<classification|regression|...>",
        "figure": <plotly figure dict — pass directly to react-plotly>,
        "generated_at": <iso timestamp>,
    }
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import DataSource, Pipeline, Run, get_db, get_session
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.ratelimit import enforce_limit

_log = logging.getLogger(__name__)

# Plot kinds the API knows how to render. Maps task → list of kinds.
_PLOT_REGISTRY: dict[str, dict[str, dict[str, Any]]] = {
    "classification": {
        "confusion_matrix": {"requires": ["pipeline", "X_test", "y_test"]},
        "roc_curve": {"requires": ["pipeline", "X_test", "y_test"]},
        "pr_curve": {"requires": ["pipeline", "X_test", "y_test"]},
        "calibration_curve": {"requires": ["pipeline", "X_test", "y_test"], "binary_only": True},
        "threshold_curve": {"requires": ["pipeline", "X_test", "y_test"], "binary_only": True},
        "lift_curve": {"requires": ["pipeline", "X_test", "y_test"], "binary_only": True},
        "gain_curve": {"requires": ["pipeline", "X_test", "y_test"], "binary_only": True},
        "class_distribution": {"requires": ["y_train"]},
        "feature_importance": {"requires": ["pipeline"]},
        "permutation_importance": {"requires": ["pipeline", "X_test", "y_test"]},
    },
    "regression": {
        "residuals": {"requires": ["pipeline", "X_test", "y_test"]},
        "residuals_distribution": {"requires": ["pipeline", "X_test", "y_test"]},
        "prediction_error": {"requires": ["pipeline", "X_test", "y_test"]},
        "learning_curve": {"requires": ["pipeline", "X_train", "y_train"]},
        "feature_importance": {"requires": ["pipeline"]},
        "permutation_importance": {"requires": ["pipeline", "X_test", "y_test"]},
    },
    "clustering": {
        "elbow_curve": {"requires": ["pipeline", "X"]},
        "silhouette_curve": {"requires": ["pipeline", "X"]},
        "silhouette_plot": {"requires": ["pipeline", "X"]},
        "cluster_distribution": {"requires": ["pipeline"]},
        "embedding_2d": {"requires": ["pipeline", "X"]},
    },
    "anomaly": {
        "score_distribution": {"requires": ["pipeline", "X"]},
        "anomaly_map": {"requires": ["pipeline", "X"]},
    },
    "time_series": {
        "forecast": {"requires": ["y_true", "y_pred", "history"]},
        "decomposition": {"requires": ["y_train"]},
        "acf": {"requires": ["y_train"]},
        "pacf": {"requires": ["y_train"]},
        "residual_diagnostics": {"requires": ["y_true", "y_pred"]},
    },
    "eda": {
        "column_distribution": {"requires": ["data", "column"]},
        "correlation_heatmap": {"requires": ["data"]},
        "missingness_map": {"requires": ["data"]},
        "target_vs_feature": {"requires": ["data", "feature", "target"]},
        "profile_summary": {"requires": ["data"]},
    },
}


router = APIRouter(tags=["plots"])


# ---------------------------------------------------------------------------
# Discovery — what plots can I ask for?
# ---------------------------------------------------------------------------


@router.get("/plots/registry")
def plot_registry() -> dict[str, Any]:
    """Return the catalog of plot kinds per task.

    The UI uses this to populate the "Add chart" picker on the
    Model Card / Run Detail screens. Cheap; no auth needed.
    """
    return {
        "tasks": {task: list(kinds.keys()) for task, kinds in _PLOT_REGISTRY.items()},
        "details": _PLOT_REGISTRY,
    }


# ---------------------------------------------------------------------------
# Run-bound plots.
# ---------------------------------------------------------------------------


def _resolve_run_pipeline(run_id: str, db: Session) -> Pipeline:
    """Return the most recently promoted Pipeline for the run.

    Raises 404 if the run never produced a saved pipeline (i.e. the
    user hasn't called ``/promote`` yet).
    """
    pipe = db.scalar(
        select(Pipeline)
        .where(Pipeline.origin_run_id == run_id)
        .order_by(Pipeline.created_at.desc())
        .limit(1)
    )
    if pipe is None:
        raise ApiError(
            404,
            "no_saved_pipeline_for_this_run_call",
            "No saved pipeline for this run. Call POST /runs/{id}/promote "
            "to register the fitted model first.",
        )
    return pipe


def _load_pipeline_artifact(stored_path: str) -> Any:
    """Load the joblib-pickled pipeline from ``stored_path``.

    Accepts legacy bare paths and ``file://`` URIs. Other URIs (S3/MinIO)
    are fetched through the ObjectStore and loaded from memory, so no copy
    of the pickle is left behind in the temp dir.
    """
    from urllib.parse import urlparse

    import joblib

    from pycaret_server.agents.trust import refuse_quarantine

    refuse_quarantine(stored_path)
    path = stored_path
    if path.startswith("file://"):
        raw = urlparse(path).path
        if raw.startswith("/") and len(raw) > 3 and raw[2] == ":":
            raw = raw[1:]
        path = raw
    elif "://" in path:
        # Non-local URI: pull through the ObjectStore and load from memory.
        from pycaret_server.storage import get_object_store

        return joblib.load(io.BytesIO(get_object_store().get_bytes(stored_path)))
    return joblib.load(path)


def _resolve_run_task(run: Run) -> str:
    """Best-effort task derivation from the run snapshot."""
    snap = run.snapshot or {}
    task = (snap.get("task") or snap.get("task_type") or "").lower()
    if task in _PLOT_REGISTRY:
        return task
    # Fallback: experiment.task_type (some runs only carry that one).
    if run.experiment is not None and getattr(run.experiment, "task_type", None):
        return str(run.experiment.task_type).lower()
    raise ApiError(400, "could_not_determine_run_task_type", "Could not determine run task type.")


def load_run_frame(run: Any, db: Session) -> Any:
    """The holdout frame of ``run``, read only from the run's own workspace.

    A snapshot is stored JSON, so a ``data_source_id`` in it is only followed
    to a DataSource of the run's workspace (follow-up ORCHWS). ``None`` when
    the frame cannot be loaded, exactly as :func:`_load_dataset_frame`.
    """
    from pycaret_server.runs.orchestrator import _run_workspace_id

    workspace_id = _run_workspace_id(getattr(run, "id", None))
    if workspace_id is None:
        return None
    return _load_dataset_frame(run.snapshot or {}, db, workspace_id=workspace_id)


def _load_dataset_frame(
    snap: dict[str, Any], db: Session, *, workspace_id: str | None = None
) -> Any:
    """Load the run's holdout source frame.

    Tries (in order):
      1. ``snap['data_source_id']`` → re-read the CSV upload from disk
      2. ``snap['sklearn_dataset']`` → re-load via the same helper the
         orchestrator uses for sklearn datasets (iris/wine/etc.)
      3. ``snap['data_inline']`` → the inline rows the run was trained on,
         which ``dispatch_run`` keeps on the snapshot
      4. Otherwise returns None — callers raise 404

    ``workspace_id``, when given, is the workspace the read is for (a run's):
    a DataSource of any other workspace is not read. Run-based callers go
    through :func:`load_run_frame`, which always passes it.

    """
    import pandas as pd

    # Path 1: CSV upload via DataSource row. Resolved through the object
    # store, not the filesystem — on a MinIO deploy the upload has no local
    # path at all.
    data_source_id = snap.get("data_source_id")
    if data_source_id:
        ds = db.get(DataSource, data_source_id)
        # Only upload kinds carry a file: reading ``config.path`` of any other
        # kind let a connector config name a server file (audit DC-1).
        from pycaret_server.datasources.uploads import UPLOAD_KINDS

        if workspace_id is not None and ds is not None and ds.workspace_id != workspace_id:
            _log.warning("refused a run frame naming a data source of another workspace")
            ds = None
        if ds is not None and ds.kind in UPLOAD_KINDS:
            from pycaret_server.datasources.uploads import read_upload_bytes, upload_uri

            cfg = ds.config or {}
            uri = upload_uri(cfg)
            if uri:
                try:
                    blob = read_upload_bytes(cfg, workspace_id=ds.workspace_id, db=db)
                    if uri.endswith(".parquet"):
                        return pd.read_parquet(io.BytesIO(blob))
                    return pd.read_csv(io.BytesIO(blob))
                except Exception:
                    pass

    # Path 2: bundled sklearn dataset (iris / wine / breast_cancer / diabetes).
    sklearn_name = snap.get("sklearn_dataset")
    if sklearn_name:
        try:
            from pycaret_server.runs.plans import load_sklearn_dataset

            df, _target = load_sklearn_dataset(sklearn_name)
            return df
        except Exception:
            pass

    # Path 3: inline rows, stored on the snapshot by ``dispatch_run``.
    rows = snap.get("data_inline")
    if rows:
        from pycaret_server.runs.plans import load_inline

        try:
            return load_inline(list(rows))
        except ValueError:
            pass

    return None


#: 404 detail when a run's inline rows were not kept on its snapshot.
_INLINE_ROWS_MISSING = (
    "This run was created with inline rows (data_inline) that were not kept with "
    "the run, so its diagnostics cannot be computed. Re-run it to render them."
)


@router.get("/runs/{run_id}/trials/{trial_id}/plots/{kind}")
def render_trial_plot(
    run_id: str,
    trial_id: str,
    kind: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Generate a plot for one specific trial.

    Mirrors :func:`render_run_plot` but loads the trial's own pickle
    (resolved via the Trial's Run-1) instead of a promoted ``Pipeline``.
    Lets the UI render diagnostics for *any* candidate model — including
    runner-up trials the user might be comparing — without forcing a
    promote first.
    """
    from pycaret_server.api.runs import _trial_access  # late import: avoid cycle

    run, trial = _trial_access(run_id, trial_id, user, db, "viewer", loads=True)
    task = _resolve_run_task(run)

    if kind not in _PLOT_REGISTRY.get(task, {}):
        raise ApiError(
            400,
            "unknown_plot_kind_kind_for_task_task",
            f"Unknown plot kind {kind!r} for task {task!r}.",
            kind=kind,
            task=task,
        )
    if not trial.stored_path:
        raise ApiError(
            404,
            "trial_has_no_stored_pipeline_artifact_yet",
            "Trial has no stored pipeline artifact yet.",
        )
    # A trial's artifact never changes, so every rendered figure is cached per
    # (trial, kind): the Charts grid asks for the same chart of many models, and
    # a second visit costs a file read. Anomaly plots score every row, so they
    # are also bounded by a row cap (part of the key).
    cap = get_settings().anomaly_plot_max_rows if task == "anomaly" else None
    cache = _trial_plot_cache_path(trial, kind, cap or 0)
    # Everything the render needs from the database is read by now: give the
    # connection back before any wait, so a burst of requests queued for a
    # render slot cannot exhaust the pool.
    from types import SimpleNamespace

    run = SimpleNamespace(id=run.id, snapshot=dict(run.snapshot or {}))
    trial = SimpleNamespace(id=trial.id, stored_path=trial.stored_path, sha256=trial.sha256)
    db.close()
    if cache.is_file():
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass  # unreadable cache entry: recompute and overwrite it

    # Only renders that miss the cache count against the limit and take a slot.
    settings = get_settings()
    enforce_limit(
        request,
        "trial-plot",
        str(getattr(user, "id", "anon")),
        settings.rate_limit_trial_plots,
        settings.rate_limit_trial_plots_window_seconds,
    )
    with _render_slot(settings, str(getattr(user, "id", "anon"))):
        envelope = _render_trial_envelope(run, trial, task, kind, cap)
    envelope = jsonable_encoder(envelope)
    _write_plot_cache(cache, envelope)
    return envelope


_render_gate_lock = threading.Lock()
_render_gate: tuple[int, threading.BoundedSemaphore] | None = None
_render_inflight: dict[str, int] = {}


def _renderer_busy() -> ApiError:
    return ApiError(
        503,
        "chart_renderer_busy_try_again",
        "The chart renderer is busy, try again in a moment.",
        headers={"Retry-After": "2"},
    )


@contextlib.contextmanager
def _render_slot(settings: Any, user_key: str = "anon") -> Any:
    """At most ``plot_render_concurrency`` figures are computed at once.

    Each render loads a model and its holdout frame; a grid asking for 30 of
    them must not exhaust memory. One user may have ``plot_render_per_user``
    renders in flight, and a request waits at most ``plot_render_wait_seconds``
    (short) for a slot before being told to retry: the browser backs off.
    Callers hold no database connection here.
    """
    global _render_gate
    size = max(1, int(settings.plot_render_concurrency))
    per_user = max(1, int(settings.plot_render_per_user))
    with _render_gate_lock:
        if _render_gate is None or _render_gate[0] != size:
            _render_gate = (size, threading.BoundedSemaphore(size))
        gate = _render_gate[1]
        if _render_inflight.get(user_key, 0) >= per_user:
            raise _renderer_busy()
        _render_inflight[user_key] = _render_inflight.get(user_key, 0) + 1
    try:
        if not gate.acquire(timeout=float(settings.plot_render_wait_seconds)):
            raise _renderer_busy()
        try:
            yield
        finally:
            gate.release()
    finally:
        with _render_gate_lock:
            left = _render_inflight.get(user_key, 1) - 1
            if left > 0:
                _render_inflight[user_key] = left
            else:
                _render_inflight.pop(user_key, None)


def _render_trial_envelope(
    run: Any, trial: Any, task: str, kind: str, cap: int | None
) -> dict[str, Any]:
    """Compute one figure. Takes plain values; opens its own short session for the frame."""
    snap = run.snapshot or {}
    target = snap.get("target")
    with get_session() as db:  # closed before the (long) render
        df = load_run_frame(run, db)
    pipeline = _load_pipeline_artifact(trial.stored_path)
    if df is None:
        if snap.get("data_inline_rows"):
            detail = _INLINE_ROWS_MISSING
        else:
            detail = (
                "Could not load the holdout dataset referenced by the run "
                "snapshot. The original CSV may have been deleted from disk."
            )
        raise ApiError(404, "not_found", detail)

    if not target and snap.get("sklearn_dataset"):
        try:
            from pycaret_server.runs.plans import load_sklearn_dataset

            _, target = load_sklearn_dataset(snap["sklearn_dataset"])
        except Exception:  # noqa: BLE001
            pass

    rows_total = len(df)
    if cap is not None and rows_total > cap:
        df = df.sample(n=cap, random_state=_SAMPLE_SEED).sort_index()

    try:
        figure = _compute_run_plot(task, kind, pipeline, df, target, snap)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        # A chart one model cannot give must say so (the Charts grid shows the
        # reason on that model's card), not answer with a bare 500.
        _log.info("trial plot %s/%s failed: %s", task, kind, exc, exc_info=True)
        raise ApiError(
            400,
            "could_not_compute_the_kind_plot_exc",
            f"Could not compute the {kind} plot: {exc}",
            kind=kind,
            exc=str(exc)[:200],
        ) from exc
    return {
        "kind": kind,
        "task": task,
        "figure": figure.to_dict() if hasattr(figure, "to_dict") else figure,
        "generated_at": datetime.now(UTC).isoformat(),
        "rows_scored": len(df),
        "rows_total": rows_total,
    }


def _write_plot_cache(cache: Path, envelope: dict[str, Any]) -> None:
    """Atomically write ``envelope`` to ``cache`` (best-effort).

    Each write goes through its own temp file, so two requests that miss the
    cache at once never interleave their bytes; the last ``replace`` wins with
    a complete file.
    """
    tmp = cache.with_name(f"{cache.name}.{uuid.uuid4().hex}.tmp")
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(envelope), encoding="utf-8")
        tmp.replace(cache)
    except OSError:
        # Caching is best-effort; the response is still correct.
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        return
    from pycaret_server.storage.plot_cache import enforce_size_cap

    enforce_size_cap(cache.parent.parent, get_settings().plot_cache_max_bytes, keep=cache)


#: Fixed seed for the anomaly-plot row sample, so a capped plot is reproducible.
_SAMPLE_SEED = 0


def _trial_plot_cache_path(trial: Any, kind: str, cap: int) -> Path:
    """Cache file for one trial's plot, next to the artifacts.

    Keyed by the artifact's hash and the row cap, so a changed cap (or a
    different artifact) never serves a stale figure.
    """
    digest = (trial.sha256 or "nohash")[:16]
    root = Path(get_settings().artifact_dir) / "plot-cache" / str(trial.id)
    return root / f"{kind}-{digest}-{cap}.json"


@router.get("/runs/{run_id}/plots/{kind}")
def render_run_plot(
    run_id: str,
    kind: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Generate a plot for a recorded run.

    Reloads the promoted pipeline + holdout data, calls the matching
    function in ``pycaret.plots.<task>``, returns the Plotly figure as
    a dict. Heavy on the first request — caching is post-4.0.0 polish.
    """
    from pycaret_server.api.runs import _run_access  # late import to avoid cycle

    run = _run_access(run_id, user, db, "viewer")
    task = _resolve_run_task(run)

    if kind not in _PLOT_REGISTRY.get(task, {}):
        raise ApiError(
            400,
            "unknown_plot_kind_kind_for_task_task",
            f"Unknown plot kind {kind!r} for task {task!r}.",
            kind=kind,
            task=task,
        )

    pipe_row = _resolve_run_pipeline(run_id, db)
    pipeline = _load_pipeline_artifact(pipe_row.stored_path)

    # Recover the holdout frame from the run snapshot. Falls back across
    # data_source_id → sklearn_dataset → data_inline.
    snap = run.snapshot or {}
    target = snap.get("target")
    df = load_run_frame(run, db)
    if df is None:
        # Be specific so the frontend can surface a useful empty state.
        if snap.get("data_inline_rows"):
            detail = _INLINE_ROWS_MISSING
        else:
            detail = (
                "Could not load the holdout dataset referenced by the run "
                "snapshot. The original CSV may have been deleted from disk."
            )
        raise ApiError(404, "not_found", detail)

    # If the target wasn't pinned in the snapshot but we loaded a
    # sklearn dataset, the helper exposes the conventional target name
    # (e.g., "target" for iris). Re-derive only when missing.
    if not target and snap.get("sklearn_dataset"):
        try:
            from pycaret_server.runs.plans import load_sklearn_dataset

            _, target = load_sklearn_dataset(snap["sklearn_dataset"])
        except Exception:
            pass

    # Recompute a holdout split with the run's session_id for stability.
    figure = _compute_run_plot(task, kind, pipeline, df, target, snap)

    return {
        "kind": kind,
        "task": task,
        "figure": figure.to_dict() if hasattr(figure, "to_dict") else figure,
        "generated_at": datetime.now(UTC).isoformat(),
    }


def _repaired_frame(task: str, df: Any, target: str | None, snap: dict[str, Any]) -> Any:
    """``df`` with the repairs training made (rows without a target, text numbers, ...)."""
    from pycaret_server.runs.preflight import preflight_supervised

    if task not in ("classification", "regression"):
        return df
    try:
        return preflight_supervised(df, target, task, dict(snap.get("setup_params") or {})).df
    except ApiError:
        return df  # the plot itself will say what is wrong


def _compute_run_plot(
    task: str, kind: str, pipeline: Any, df: Any, target: str | None, snap: dict[str, Any]
) -> Any:
    """Dispatch to the right ``pycaret.plots.<task>.<kind>`` function.

    Splits the dataframe into holdout train/test using the snapshot's
    ``train_size`` + ``session_id`` so we re-derive what the engine had.
    """
    from pycaret import plots as p
    from sklearn.model_selection import train_test_split

    train_size = float(snap.get("train_size", 0.7))
    seed = int(snap.get("session_id") or 0)
    df = _repaired_frame(task, df, target, snap)

    if task == "classification":
        if target is None or target not in df.columns:
            raise ApiError(
                400,
                "run_snapshot_is_missing_the_target_column",
                "Run snapshot is missing the target column.",
            )
        y = df[target]
        if _PLOT_REGISTRY["classification"].get(kind, {}).get("binary_only") and y.nunique() > 2:
            raise ApiError(
                400,
                "plot_kind_needs_two_classes",
                f"The {kind} chart is only available when the target has two classes.",
                kind=kind,
            )
        X = df.drop(columns=[target])
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, train_size=train_size, random_state=seed, stratify=y
        )
        if kind == "confusion_matrix":
            return p.classification.confusion_matrix(pipeline, X_test, y_test)
        if kind == "roc_curve":
            return p.classification.roc_curve(pipeline, X_test, y_test)
        if kind == "pr_curve":
            return p.classification.pr_curve(pipeline, X_test, y_test)
        if kind == "calibration_curve":
            return p.classification.calibration_curve(pipeline, X_test, y_test)
        if kind == "threshold_curve":
            return p.classification.threshold_curve(pipeline, X_test, y_test)
        if kind == "lift_curve":
            return p.classification.lift_curve(pipeline, X_test, y_test)
        if kind == "gain_curve":
            return p.classification.gain_curve(pipeline, X_test, y_test)
        if kind == "class_distribution":
            return p.classification.class_distribution(y_train)
        if kind == "feature_importance":
            return p.regression.feature_importance(pipeline, feature_names=list(X_train.columns))
        if kind == "permutation_importance":
            return p.feature.permutation_importance(pipeline, X_test, y_test, n_repeats=5)

    if task == "regression":
        if target is None or target not in df.columns:
            raise ApiError(
                400,
                "run_snapshot_is_missing_the_target_column",
                "Run snapshot is missing the target column.",
            )
        y = df[target]
        X = df.drop(columns=[target])
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, train_size=train_size, random_state=seed
        )
        if kind == "residuals":
            return p.regression.residuals(pipeline, X_test, y_test)
        if kind == "residuals_distribution":
            return p.regression.residuals_distribution(pipeline, X_test, y_test)
        if kind == "prediction_error":
            return p.regression.prediction_error(pipeline, X_test, y_test)
        if kind == "learning_curve":
            return p.regression.learning_curve(pipeline, X_train, y_train, cv=3)
        if kind == "feature_importance":
            return p.regression.feature_importance(pipeline, feature_names=list(X_train.columns))
        if kind == "permutation_importance":
            return p.feature.permutation_importance(pipeline, X_test, y_test, n_repeats=5)

    if task == "clustering":
        if kind == "elbow_curve":
            return p.clustering.elbow_curve(pipeline, df)
        if kind == "silhouette_curve":
            return p.clustering.silhouette_curve(pipeline, df)
        if kind == "silhouette_plot":
            return p.clustering.silhouette_plot(pipeline, df)
        if kind == "cluster_distribution":
            return p.clustering.cluster_distribution(pipeline)
        if kind == "embedding_2d":
            return p.clustering.embedding_2d(pipeline, df)

    if task == "anomaly":
        if kind == "score_distribution":
            return p.anomaly.score_distribution(pipeline, df)
        if kind == "anomaly_map":
            return p.anomaly.anomaly_map(pipeline, df)

    if task == "time_series":
        return _compute_time_series_plot(kind, pipeline, df, target, snap)

    raise ApiError(
        501,
        "plot_task_kind_is_registered_but_its",
        f"plot {task!r}.{kind!r} is registered but its computation isn't wired yet.",
        task=task,
        kind=kind,
    )


def _compute_time_series_plot(
    kind: str, pipeline: Any, df: Any, target: str | None, snap: dict[str, Any]
) -> Any:
    """Forecast / decomposition / ACF / PACF / residual plots of a forecasting run.

    The series is rebuilt exactly as the run did (date column -> sorted time
    index); the holdout is its last ``fh`` points, which the engine's
    temporal split keeps out of training.
    """
    from pycaret import plots as p

    from pycaret_server.api.model_selection import DEFAULT_FH, time_series_choices
    from pycaret_server.runs.time_series import TimeSeriesDataError, prepare_time_series_frame

    setup = snap.get("setup_params") or {}
    if target is None or target not in df.columns:
        raise ApiError(
            400,
            "run_snapshot_is_missing_the_target_column",
            "Run snapshot is missing the target column.",
        )
    try:
        frame = prepare_time_series_frame(df, target, **time_series_choices(setup))
    except TimeSeriesDataError as exc:
        raise from_exception(400, exc, "bad_request") from exc
    y = frame[target].astype(float)
    try:
        fh = int(setup.get("fh", DEFAULT_FH))
    except (TypeError, ValueError):
        fh = DEFAULT_FH
    if fh < 1 or len(y) <= fh + 1:
        raise ApiError(
            400,
            "the_series_is_too_short_for_this",
            "The series is too short for this forecast horizon.",
        )
    y_train, y_test = y.iloc[:-fh], y.iloc[-fh:]

    def _predict() -> Any:
        import pandas as pd
        from sktime.forecasting.base import ForecastingHorizon

        horizon = ForecastingHorizon(list(range(1, fh + 1)), is_relative=True)
        exog = frame.drop(columns=[target])
        kwargs: dict[str, Any] = {"fh": horizon}
        if exog.shape[1] > 0:
            kwargs["X"] = exog.iloc[-fh:]
        pred = pipeline.predict(**kwargs)
        if isinstance(pred, pd.DataFrame):
            pred = pred.iloc[:, 0]
        return pred.set_axis(y_test.index) if len(pred) == len(y_test) else pred

    try:
        if kind == "forecast":
            return p.time_series.forecast(y_test, _predict(), history=y_train)
        if kind == "residual_diagnostics":
            return p.time_series.residual_diagnostics(y_test, _predict())
        if kind == "decomposition":
            period = setup.get("seasonal_period")
            return p.time_series.decomposition(
                y, period=period if isinstance(period, int) and period > 1 else None
            )
        if kind == "acf":
            return p.time_series.acf(y)
        if kind == "pacf":
            return p.time_series.pacf(y)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            400,
            "could_not_compute_the_kind_plot_exc",
            f"Could not compute the {kind} plot: {exc}",
            kind=kind,
            exc=exc,
        ) from exc
    raise ApiError(
        400,
        "unknown_time_series_plot_kind_kind",
        f"Unknown time-series plot kind {kind!r}.",
        kind=kind,
    )


# ---------------------------------------------------------------------------
# Dataset-only plots (EDA).
# ---------------------------------------------------------------------------


@router.get("/datasets/{data_source_id}/plots/eda/{kind}")
def render_eda_plot(
    data_source_id: str,
    kind: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    column: str | None = None,
    feature: str | None = None,
    target: str | None = None,
) -> dict[str, Any]:
    """Generate an EDA plot from a stored dataset.

    Used by the EDA screen — no fitted model required; just the raw
    frame. Per-plot params (``column`` / ``feature`` / ``target``) come
    from query string for stateless caching.
    """
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(404, "dataset_not_found_or_unreadable", "Dataset not found or unreadable.")
    # Data sources are workspace-scoped: membership of that workspace suffices.
    from pycaret_server.api.workspaces import _require_access

    _require_access(user, db, ds.workspace_id)
    if kind not in _PLOT_REGISTRY["eda"]:
        raise ApiError(
            400, "unknown_eda_plot_kind_kind", f"Unknown EDA plot kind {kind!r}.", kind=kind
        )
    df = _load_dataset_frame({"data_source_id": data_source_id}, db)
    if df is None:
        raise ApiError(404, "dataset_not_found_or_unreadable", "Dataset not found or unreadable.")

    from pycaret import plots as p

    if kind == "column_distribution":
        if not column:
            raise ApiError(400, "column_name_required", "?column=<name> required.")
        figure = p.eda.column_distribution(df, column)
    elif kind == "correlation_heatmap":
        figure = p.eda.correlation_heatmap(df)
    elif kind == "missingness_map":
        figure = p.eda.missingness_map(df)
    elif kind == "target_vs_feature":
        if not feature or not target:
            raise ApiError(
                400, "feature_a_target_b_both_required", "?feature=<a>&target=<b> both required."
            )
        figure = p.eda.target_vs_feature(df, feature, target)
    elif kind == "profile_summary":
        figure = p.eda.profile_summary(df)
    else:
        raise ApiError(
            501, "eda_kind_kind_not_yet_wired", f"EDA kind {kind!r} not yet wired.", kind=kind
        )

    return {
        "kind": kind,
        "task": "eda",
        "figure": figure.to_dict(),
        "generated_at": datetime.now(UTC).isoformat(),
    }
