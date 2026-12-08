"""Text classification: prepare a text column, train, and read the results.

A text source is an ordinary uploaded CSV. The user names the column holding the
text to classify and the column holding the label; a worker job turns the text
into sentence embeddings (``texts/``) and registers a numeric ``csv_upload``
table, which the existing ranking, charts, report and deployment run on.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import (
    Dataset,
    DataSource,
    Experiment,
    Job,
    PipelineSpec,
    Project,
    ProjectMember,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.texts import service
from pycaret_server.texts.errors import TextError

_log = logging.getLogger(__name__)
router = APIRouter(tags=["text"])

JOB_KIND = "text_embed"
#: Algorithms suited to dense embeddings: linear models, kNN, a small MLP, boosting.
TEXT_ALGORITHMS = ("lr", "svm", "knn", "mlp", "lightgbm")
STALE_AFTER_SECONDS = 180
PREVIEW_CHARS = 240
TOP_CLASSES = 3


class TextFeaturesRequest(BaseModel):
    """Which columns of the uploaded CSV to use."""

    text_column: str = Field(min_length=1, max_length=256, description="Column with the text to classify.")
    target_column: str = Field(min_length=1, max_length=256, description="Column with the label (the class).")


def source_for(db: Session, user: Any, source_id: str, *, write: bool = False) -> DataSource:
    """The uploaded CSV ``source_id`` as seen by ``user`` (another workspace's is a 404)."""
    ds = db.get(DataSource, source_id)
    gone = ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    if ds is None or ds.kind != "csv_upload":
        raise gone
    try:
        _require_access(user, db, ds.workspace_id)
    except ApiError as exc:
        if exc.status_code == status.HTTP_403_FORBIDDEN:
            raise gone from exc  # a stranger never learns the source exists
        raise
    if write:
        require_workspace_writer(user, db, ds.workspace_id)  # a member below editor: 403
    return ds


def _prep(cfg: dict[str, Any]) -> dict[str, Any] | None:
    p = cfg.get("text_prep")
    return dict(p) if isinstance(p, dict) else None


def _stalled(p: dict[str, Any]) -> bool:
    raw = p.get("updated_at")
    if not raw or p.get("status") != "running":
        return False
    try:
        beat = datetime.fromisoformat(str(raw))
    except ValueError:
        return False
    return (datetime.now(UTC) - beat).total_seconds() > STALE_AFTER_SECONDS


def _sync_job_state(db: Session, ds: DataSource) -> None:
    """A queued/running state whose job is gone, dead or silent is reported as failed."""
    p = _prep(ds.config or {})
    if not p or p.get("status") not in ("queued", "running"):
        return
    job = db.get(Job, p.get("job_id")) if p.get("job_id") else None
    if (job is not None and job.status in ("failed", "cancelled")) or (
        job is not None and job.status in ("queued", "running") and _stalled(p)
    ):
        cfg = dict(ds.config)
        cfg["text_prep"] = {
            **p,
            "status": "failed",
            "error": p.get("error")
            or {"code": "text_embed_failed", "message": "the texts could not be prepared"},
        }
        ds.config = cfg
        db.commit()


# ----------------------------------------------------------- capabilities


@router.get(
    "/workspaces/{workspace_id}/text-features/capabilities",
    summary="Whether text classification works here, and its limits",
)
def text_capabilities(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The model, the caps of this workspace's plan and the algorithms that will be ranked."""
    from pycaret_server.images.limits import workspace_caps

    _require_access(user, db, workspace_id)
    s = get_settings()
    caps = workspace_caps(db, workspace_id)
    out: dict[str, Any] = {
        "enabled": bool(s.texts_enabled),
        "model_available": service.model_available(),
        "max_rows": min(caps["max_images"], s.texts_max_rows),
        "max_chars": s.texts_max_chars,
        "max_tokens": s.texts_max_tokens,
        "max_classes": s.texts_max_classes,
        "embed_minutes": max(1, caps["embed_seconds"] // 60),
        "algorithms": list(TEXT_ALGORITHMS),
        "predict": {"max_rows": s.texts_predict_max_rows, "max_chars": s.texts_max_chars},
        "languages": ["es", "en"],
        "model": None,
    }
    if out["model_available"]:
        try:
            i = service.model_info()
            out["model"] = {"id": i.model_id, "name": i.name, "licence": i.licence, "dim": i.dim}
        except TextError:
            out["model_available"] = False
    return out


# ----------------------------------------------------------- features


def _check_columns(ds: DataSource, db: Session, body: TextFeaturesRequest) -> None:
    import pandas as pd

    from pycaret_server.datasources.uploads import open_upload

    try:
        with open_upload(ds.config, workspace_id=ds.workspace_id, db=db) as fh:
            header = list(pd.read_csv(fh, nrows=0).columns)
    except Exception as exc:  # noqa: BLE001 - the detail can name paths: log only
        _log.warning("text source %s: header unreadable: %s", ds.id, exc)
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "could_not_read_the_uploaded_csv_check",
            "could not read the uploaded CSV; check the file or upload it again",
        ) from exc
    if body.text_column not in header:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "text_column_invalid",
            "the text column is not in this file",
        )
    if body.target_column not in header or body.target_column == body.text_column:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "text_target_invalid",
            "choose a label column that is not the text column",
        )


def _check_embed_capacity(db: Session, ds: DataSource) -> None:
    """Per-workspace and global caps, counted together with photo preparation."""
    from pycaret_server.api.image_sources import _features, _stalled as _img_stalled

    s = get_settings()
    busy = ("queued", "running")
    mine = 0
    for other in db.scalars(
        select(DataSource).where(
            DataSource.workspace_id == ds.workspace_id, DataSource.id != ds.id
        )
    ):
        cfg = other.config or {}
        if other.kind == "images":
            f = _features(cfg) or {}
            if f.get("status") in busy and not _img_stalled(f):
                mine += 1
        elif other.kind == "csv_upload" and isinstance(cfg.get("text_prep"), dict):
            p = cfg["text_prep"]
            if p.get("status") in busy and not _stalled(p):
                mine += 1
    cutoff = datetime.now(UTC) - timedelta(seconds=s.images_max_embed_seconds * 2 + 600)
    total = db.scalar(
        select(func.count())
        .select_from(Job)
        .where(
            Job.kind.in_((JOB_KIND, "image_embed")), Job.status.in_(busy), Job.created_at > cutoff
        )
    )
    if mine >= s.images_embed_per_workspace or int(total or 0) >= s.images_embed_global:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "text_embed_busy",
            "other texts or photos are being prepared; try again when one has finished",
            headers={"Retry-After": "60"},
        )


@router.post(
    "/data-sources/{source_id}/text-features",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Prepare a text column for classification",
)
def start_text_features(
    source_id: str,
    body: TextFeaturesRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Queue the job that turns every text of the CSV into a vector (see ``GET`` for progress).

    Needs the editor role. The text is embedded on CPU with a small multilingual
    model (Spanish and English); long texts are cut and counted.
    """
    ds = source_for(db, user, source_id, write=True)
    if (ds.config or {}).get("text_features"):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "text_column_invalid",
            "this table already holds text features; use the file it was made from",
        )
    if not service.model_available():
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "text_model_unavailable",
            "the text model is not installed on this server",
        )
    demo.check_dataset_quota(db, ds.workspace_id)
    s = get_settings()
    enforce_limit(
        request,
        "text-features",
        user.id,
        s.rate_limit_text_features_user,
        s.rate_limit_text_features_window_seconds,
    )
    _check_columns(ds, db, body)
    _check_embed_capacity(db, ds)
    cfg = dict(ds.config or {})
    cur = _prep(cfg) or {}
    if cur.get("status") in ("queued", "running"):
        job = db.get(Job, cur.get("job_id")) if cur.get("job_id") else None
        if job is not None and job.status in ("queued", "running") and not _stalled(cur):
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "text_features_already_running",
                "the texts of this file are already being prepared",
            )
    job = Job(kind=JOB_KIND, status="queued", payload={"data_source_id": ds.id}, max_attempts=1)
    db.add(job)
    db.flush()
    cfg["text_prep"] = {
        **{k: v for k, v in cur.items() if k == "data_source_id"},
        "status": "queued",
        "job_id": job.id,
        "text_column": body.text_column,
        "target": body.target_column,
        "done": 0,
        "total": 0,
        "error": None,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    ds.config = cfg
    db.commit()
    from pycaret_server.texts.jobs import submit

    submit(job.id)
    return {"job_id": job.id, "text_features": cfg["text_prep"]}


@router.get(
    "/data-sources/{source_id}/text-features",
    summary="Progress and result of preparing a text column",
)
def get_text_features(
    source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """``null`` until a preparation was started; then its status, counts and notes."""
    ds = source_for(db, user, source_id)
    _sync_job_state(db, ds)
    return {"text_features": _prep(ds.config or {})}


# ----------------------------------------------------------- train


def _unique_project_name(db: Session, workspace_id: str, base: str) -> str:
    taken = set(db.scalars(select(Project.name).where(Project.workspace_id == workspace_id)))
    if base[:128] not in taken:
        return base[:128]
    for n in range(2, 500):
        cand = f"{base[:118]} ({n})"
        if cand not in taken:
            return cand
    return f"{base[:100]}-{uuid.uuid4().hex[:8]}"


@router.post(
    "/data-sources/{source_id}/text-train",
    status_code=status.HTTP_201_CREATED,
    summary="Train a text classifier",
)
def train_text_classifier(
    source_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Create a project and pipeline on the prepared features and start the ranking run.

    Everything after this is the normal flow: results, charts, report, deploy.
    The features must be ready (``text_features.status == "ready"``).
    """
    from pycaret_server.api.pipeline_specs import execute_pipeline_spec
    from pycaret_server.api.schemas import PipelineSpecExecuteRequest
    from pycaret_server.billing.account_limits import check_project_create

    ds = source_for(db, user, source_id, write=True)
    p = _prep(ds.config or {}) or {}
    feat = db.get(DataSource, p.get("data_source_id")) if p.get("data_source_id") else None
    if p.get("status") != "ready" or feat is None or feat.workspace_id != ds.workspace_id:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "text_features_not_ready",
            "prepare the texts of this file first",
        )
    check_project_create(db, ds.workspace_id)
    cols = list((feat.config or {}).get("columns") or [])
    prior = db.scalar(
        select(Dataset.version)
        .where(Dataset.data_source_id == feat.id)
        .order_by(Dataset.version.desc())
        .limit(1)
    )
    dataset = Dataset(
        workspace_id=ds.workspace_id,
        data_source_id=feat.id,
        version=(prior or 0) + 1,
        name=feat.name,
        schema_json={"columns": [{"name": c} for c in cols], "sample_rows": []},
        row_count=(feat.config or {}).get("rows"),
        byte_count=(feat.config or {}).get("size_bytes"),
        created_by=user.id,
    )
    db.add(dataset)
    project = Project(
        workspace_id=ds.workspace_id,
        name=_unique_project_name(db, ds.workspace_id, ds.name),
        description=f"Text classifier from {ds.name}",
        created_by=user.id,
    )
    db.add(project)
    db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=user.id, role="owner"))
    pipeline_name = f"{ds.name} text classifier"[:200]
    experiment = Experiment(
        project_id=project.id,
        name=f"pipeline-studio:{pipeline_name}",
        task="classification",
        target="label",
        setup_params={},
        created_by=user.id,
    )
    db.add(experiment)
    db.flush()
    spec = PipelineSpec(
        experiment_id=experiment.id,
        dataset_id=dataset.id,
        name=pipeline_name,
        family_id=str(uuid.uuid4()),
        version=1,
        steps_json=[
            {
                "id": "drop-row",
                "type": "drop_columns",
                "columns": ["source_row"],
                "params": {},
                "enabled": True,
            }
        ],
        model_selection_json={
            "models": [{"id": m, "mode": "auto", "params": {}} for m in TEXT_ALGORITHMS],
            "validation": {"fold": 5},
            "sort": "Accuracy",
        },
        created_by=user.id,
    )
    db.add(spec)
    db.commit()
    run = execute_pipeline_spec(
        spec.id, PipelineSpecExecuteRequest(data_source_id=feat.id), user, db, request
    )
    return {
        "project_id": project.id,
        "pipeline_spec_id": spec.id,
        "experiment_id": experiment.id,
        "run_id": run.id,
        "features_data_source_id": feat.id,
    }


# ----------------------------------------------------------- results

_RESULT_CACHE: dict[str, dict[str, Any]] = {}
SAMPLES_WRONG = 6
SAMPLES_RIGHT = 6


@router.get(
    "/runs/{run_id}/trials/{trial_id}/text-results",
    summary="Text view of a run: confusion matrix and sample predictions",
)
def text_results(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Holdout confusion matrix, sample predictions with their top classes and the cut notes.

    Computed on the same holdout the Results charts use. Excerpts of the texts are
    read back from the original CSV while it exists (``source_available``).
    """
    from pycaret_server.api.runs import _trial_access

    run, trial = _trial_access(run_id, trial_id, user, db, "viewer")
    snap = run.snapshot or {}
    info = snap.get("text_features")
    if not isinstance(info, dict):
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "text_run_not_text", "this run was not trained on text"
        )
    if not trial.stored_path:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "trial_has_no_stored_pipeline_artifact_yet",
            "Trial has no stored pipeline artifact yet.",
        )
    key = f"{trial.id}:{trial.sha256}"
    if key in _RESULT_CACHE:
        return _RESULT_CACHE[key]
    from pycaret_server.runs.orchestrator import _run_workspace_id

    ws = _run_workspace_id(run.id)
    src = db.get(DataSource, info.get("source_id")) if info.get("source_id") else None
    source_ok = src is not None and src.kind == "csv_upload" and src.workspace_id == ws
    out = _compute_results(run, trial.stored_path, db, info, src if source_ok else None)
    out["source_id"] = src.id if source_ok and src is not None else None
    out["source_available"] = bool(source_ok)
    out["prep"] = _public_prep((src.config or {}).get("text_prep")) if source_ok and src else None
    if len(_RESULT_CACHE) >= 32:
        _RESULT_CACHE.pop(next(iter(_RESULT_CACHE)))
    _RESULT_CACHE[key] = out
    return out


def _public_prep(p: Any) -> dict[str, Any] | None:
    if not isinstance(p, dict):
        return None
    keep = (
        "text_column", "target", "rows", "unique_texts", "tokens_truncated", "chars_truncated",
        "rows_capped", "skipped_empty", "skipped_label", "dropped_classes", "max_tokens",
        "max_chars", "seconds", "texts_per_s",
    )  # fmt: skip
    return {k: p[k] for k in keep if k in p}


def _excerpts(db: Session, src: DataSource | None, info: dict[str, Any], rows: list[int]) -> dict[int, str]:
    if src is None or not rows:
        return {}
    from pycaret_server.datasources.uploads import read_upload_bytes
    from pycaret_server.texts.features import read_columns

    try:
        data = read_upload_bytes(src.config, workspace_id=src.workspace_id, db=db)
        col = str(info.get("text_column"))
        texts, _labels, _n = read_columns(
            data, col, str((src.config.get("text_prep") or {}).get("target")), max(rows) + 1
        )
    except Exception:  # noqa: BLE001 - the file may be gone or changed: no excerpts
        return {}
    out: dict[int, str] = {}
    for r in rows:
        if 0 <= r < len(texts):
            t, _ = service.clean_text(texts[r], 100_000)
            out[r] = t[:PREVIEW_CHARS] + ("..." if len(t) > PREVIEW_CHARS else "")
    return out


def _compute_results(
    run: Any, stored_path: str, db: Session, info: dict[str, Any], src: DataSource | None
) -> dict[str, Any]:
    import numpy as np
    from sklearn.model_selection import train_test_split

    from pycaret_server.api.plots import _load_pipeline_artifact, _repaired_frame, load_run_frame

    snap = run.snapshot
    target = snap.get("target")
    df = load_run_frame(run, db)
    if df is None or not target or target not in df.columns:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "not_found",
            "Could not load the holdout dataset referenced by the run snapshot.",
        )
    df = _repaired_frame("classification", df, target, snap)
    y = df[target]
    X = df.drop(columns=[target])
    _xtr, x_te, _ytr, y_te = train_test_split(
        X,
        y,
        train_size=float(snap.get("train_size", 0.7)),
        random_state=int(snap.get("session_id") or 0),
        stratify=y,
    )
    pipe = _load_pipeline_artifact(stored_path)
    pred = np.asarray(pipe.predict(x_te)).astype(str)
    actual = y_te.astype(str).to_numpy()
    proba = None
    pclasses: list[str] = []
    if hasattr(pipe, "predict_proba"):
        try:
            proba = np.asarray(pipe.predict_proba(x_te))
            pclasses = [str(c) for c in getattr(pipe, "classes_", [])]
        except Exception:  # noqa: BLE001
            proba = None
    classes = sorted({*actual.tolist(), *pred.tolist()})
    pos = {c: i for i, c in enumerate(classes)}
    matrix = [[0] * len(classes) for _ in classes]
    for a, p in zip(actual.tolist(), pred.tolist(), strict=True):
        matrix[pos[a]][pos[p]] += 1

    def top(r: int) -> list[dict[str, Any]]:
        if proba is None or not pclasses:
            return []
        order = np.argsort(-proba[r])[:TOP_CLASSES]
        return [{"label": pclasses[i], "p": round(float(proba[r][i]), 4)} for i in order]

    conf = [(top(r)[0]["p"] if proba is not None and pclasses else 0.0) for r in range(len(pred))]
    wrong = [r for r in range(len(pred)) if actual[r] != pred[r]]
    right = [r for r in range(len(pred)) if actual[r] == pred[r]]
    wrong.sort(key=lambda r: -conf[r])
    chosen = wrong[:SAMPLES_WRONG] + right[:SAMPLES_RIGHT]
    rows_idx = (
        x_te["source_row"].astype(int).tolist() if "source_row" in x_te.columns else [-1] * len(pred)
    )
    texts = _excerpts(db, src, info, [rows_idx[r] for r in chosen if rows_idx[r] >= 0])
    samples = [
        {
            "text": texts.get(rows_idx[r]),
            "actual": actual[r],
            "predicted": pred[r],
            "correct": bool(actual[r] == pred[r]),
            "top": top(r),
        }
        for r in chosen
    ]
    total = int(sum(sum(r) for r in matrix))
    correct = int(sum(matrix[i][i] for i in range(len(classes))))
    return {
        "classes": classes,
        "matrix": matrix,
        "rows": total,
        "accuracy": round(correct / total, 4) if total else None,
        "samples": samples,
    }

