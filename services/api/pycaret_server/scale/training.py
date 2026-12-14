"""Training on large data: a sample for the model search, all rows for the final fit.

Model search (compare / tune) runs on a sample drawn out of core
(:mod:`scale.sampling`), written as a CSV upload of the workspace so the
existing run path (orchestrator, compute agents, notebooks) reads it unchanged.
The run snapshot records how the sample was drawn (``snapshot["scale"]``).

The final fit can then see every row for the algorithms that learn
incrementally or distributed (:data:`SUPPORT`):

``partial_fit``
    scikit-learn estimators that learn batch by batch (SGD, Passive-Aggressive,
    naive Bayes, MLP); the partitions are streamed for ``epochs`` passes.
``xgboost_external``
    XGBoost reads the partitions through its external-memory iterator, or
    ``xgboost.dask`` when a Dask scheduler is configured.
``lightgbm_dask``
    LightGBM distributed over a Dask cluster (``scale_dask_scheduler``).

The preprocessing stays the one fitted during the model search (it is applied
with ``transform``), so the full-data model is the searched pipeline with its
estimator refit. A deterministic ~10 % of the rows (capped) is held out and
scored, so the new trial reports honest metrics.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import logging
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from pycaret_server.scale.errors import ScaleError

_log = logging.getLogger("pycaret.scale")

#: model id (leaderboard) -> how the full-data refit trains it.
SUPPORT: dict[str, dict[str, str]] = {
    "classification": {
        "svm": "partial_fit",  # SGDClassifier
        "nb": "partial_fit",
        "mlp": "partial_fit",
        "xgboost": "xgboost_external",
        "lightgbm": "lightgbm_dask",
    },
    "regression": {
        "par": "partial_fit",
        "mlp": "partial_fit",
        "xgboost": "xgboost_external",
        "lightgbm": "lightgbm_dask",
    },
}
#: Estimators that must see each row exactly once (counts, not gradients).
_ONE_PASS = ("GaussianNB", "MultinomialNB", "BernoulliNB", "ComplementNB", "CategoricalNB")
VALIDATION_FRACTION = 0.1
_NULL_SEED = 7919


def _settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


def method_for(task: str, model_id: str | None) -> str | None:
    return SUPPORT.get(str(task), {}).get(str(model_id or ""))


def support_table(task: str) -> list[dict[str, Any]]:
    """Which algorithms the full-data refit supports, and how (for the UI)."""
    s = _settings()
    out = []
    for mid, method in SUPPORT.get(str(task), {}).items():
        available = True
        if method == "lightgbm_dask":
            available = bool(s.scale_dask_scheduler)
        out.append({"model_id": mid, "method": method, "available": available})
    return out


# ------------------------------------------------------------------ the sample


def training_copy(db: Any, ds: Any, options: dict[str, Any] | None) -> Any | None:
    """The partitioned copy a run on ``ds`` should sample, or ``None`` (normal path)."""
    from pycaret_server.scale import service

    if ds.kind == "parquet_dataset":
        sid = (ds.config or {}).get("scale_dataset_id")
        row = service.get_dataset(db, str(sid or ""), ds.workspace_id)
        if row.status != "ready":
            raise ScaleError(
                "scale_dataset_not_ready", "This large dataset is not ready yet.", status=409
            )
        return row
    row = service.active_dataset(db, ds)
    if row is None and options:
        raise ScaleError(
            "scale_sample_needs_large_copy",
            "Prepare this data source for large data before training on a sample of it.",
            status=409,
        )
    return row


def _sample_key(dataset_id: str, request: dict[str, Any]) -> str:
    raw = json.dumps(
        {k: request.get(k) for k in ("strategy", "sample_rows", "target", "time_column", "seed")}
        | {"dataset": dataset_id},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def _request(row: Any, task: str, target: str | None, options: dict[str, Any] | None) -> dict[str, Any]:
    """What the user asked for, resolved without reading any data (so a cache hit is cheap)."""
    from pycaret_server.scale import sampling

    opts = dict(options or {})
    rows = int(opts.get("rows") or _settings().scale_automl_sample_rows)
    strategy = str(opts.get("strategy") or "auto")
    time_column = opts.get("time_column")
    chosen = sampling.choose_strategy(str(task), target, time_column) if strategy == "auto" else strategy
    return {
        "rows": rows,
        "strategy": strategy,
        "sample_rows": min(rows, int(row.n_rows or 0)),
        "resolved": chosen,
        "target": target,
        "time_column": time_column,
        "seed": int(opts.get("seed") or 0),
    }


def _cached(row: Any, key: str) -> tuple[str, dict[str, Any]] | None:
    from pycaret_server.storage import get_object_store

    hit = ((row.stats_json or {}).get("samples") or {}).get(key)
    if not (isinstance(hit, dict) and hit.get("uri") and isinstance(hit.get("info"), dict)):
        return None
    try:
        if get_object_store().exists(str(hit["uri"])):
            return str(hit["uri"]), dict(hit["info"])
    except Exception:  # noqa: BLE001 - redraw
        return None
    return None


def sample_ready(row: Any, *, task: str, target: str | None, options: dict[str, Any] | None) -> bool:
    """Is the training sample for this request already drawn (no data is read)?"""
    req = _request(row, task, target, options)
    return _cached(row, _sample_key(row.id, req | {"strategy": req["resolved"]})) is not None


def sync_draw_allowed(row: Any) -> bool:
    """Small datasets are sampled inside the request; big ones need the sample job first."""
    return int(row.n_rows or 0) <= int(_settings().scale_sync_sample_max_rows)


def prepare_training_sample(
    db: Any,
    ds: Any,
    row: Any,
    *,
    task: str,
    target: str | None,
    options: dict[str, Any] | None,
    allow_draw: bool = True,
) -> tuple[str, dict[str, Any]]:
    """Draw (or reuse) the training sample; returns ``(csv_uri, snapshot_info)``.

    With ``allow_draw=False`` a missing sample is not drawn here: the caller gets a coded 409
    and starts :func:`start_sample` (a job) first, so a request never blocks on a huge table.
    """
    from pycaret_server.datasources.uploads import upload_key
    from pycaret_server.scale import sampling
    from pycaret_server.scale.service import partitioned
    from pycaret_server.storage import get_object_store

    req = _request(row, task, target, options)
    key = _sample_key(row.id, req | {"strategy": req["resolved"]})
    hit = _cached(row, key)
    if hit is not None:
        return hit
    if not allow_draw:
        raise ScaleError(
            "scale_sample_not_ready",
            "This dataset is large: prepare the training sample first, then start the run.",
            status=409,
            rows=int(row.n_rows or 0),
        )
    pds = partitioned(row)
    plan = sampling.plan(
        pds,
        rows=req["rows"],
        strategy=req["strategy"],
        task=str(task),
        target=target,
        time_column=req["time_column"],
        seed=req["seed"],
    )
    frame = sampling.draw(pds, plan)
    buf = io.BytesIO()
    frame.to_csv(buf, index=False)
    uri = get_object_store().put_bytes(
        upload_key(row.workspace_id, str(uuid.uuid4()), ".csv"), buf.getvalue()
    )
    info = sampling.public_plan(plan)
    info.update(
        {
            "dataset_id": row.id,
            "partitions": int(row.n_partitions or 0),
            "size_bytes": int(row.size_bytes or 0),
            "full_data_models": support_table(str(task)),
        }
    )
    stats = dict(row.stats_json or {})
    cache = dict(stats.get("samples") or {})
    cache[key] = {"uri": uri, "rows": int(len(frame)), "info": info}
    # Keep the five most recent samples per dataset.
    stats["samples"] = dict(list(cache.items())[-5:])
    row.stats_json = stats
    db.commit()
    return uri, info


JOB_SAMPLE = "scale_sample"


def start_sample(
    db: Any, row: Any, *, task: str, target: str | None, options: dict[str, Any] | None
) -> dict[str, Any]:
    """Queue the draw of a training sample as a job (or say it is ready); never blocks."""
    from pycaret_server.db import Job
    from pycaret_server.scale import service

    if row.status != "ready":
        raise ScaleError("scale_dataset_not_ready", "This large dataset is not ready yet.", status=409)
    if sample_ready(row, task=task, target=target, options=options):
        return {"ready": True, "job_id": None}
    service.check_active_jobs(db, row.workspace_id)
    job = Job(
        kind=JOB_SAMPLE,
        status="queued",
        queue="cpu-heavy",
        payload={
            "scale_dataset_id": row.id,
            "task": str(task),
            "target": target,
            "options": dict(options or {}),
        },
        max_attempts=1,
    )
    db.add(job)
    db.commit()
    service.submit(JOB_SAMPLE, job.id, job.id)
    return {"ready": False, "job_id": job.id}


def run_sample(job_id: str) -> str:
    """Execute a sample job; never raises (the job row records a failure)."""
    from pycaret_server.db import Job, ScaleDataset, get_session
    from pycaret_server.scale.errors import as_dict

    session = get_session()
    try:
        job = session.get(Job, job_id)
        if job is None:
            return "skipped"
        p = dict(job.payload or {})
        try:
            row = session.get(ScaleDataset, str(p.get("scale_dataset_id") or ""))
            if row is None:
                raise ScaleError("scale_dataset_not_found", "Large dataset not found.", status=404)
            prepare_training_sample(
                session,
                None,
                row,
                task=str(p.get("task") or ""),
                target=p.get("target"),
                options=p.get("options"),
            )
            return "succeeded"
        except ScaleError as exc:
            job.payload = {**p, "error": as_dict(exc)}
            session.commit()
            return f"failed: {exc.code}"
    finally:
        session.close()


def sample_uris(row: Any) -> list[str]:
    return [
        str(v["uri"])
        for v in ((row.stats_json or {}).get("samples") or {}).values()
        if isinstance(v, dict) and v.get("uri")
    ]


# ------------------------------------------------------------------ full fit


@dataclass
class FullFitResult:
    pipeline: Any
    metrics: dict[str, float]
    info: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Parts:
    """The fitted pieces of a saved trial."""

    base: Any  # plain Pipeline (or a bare estimator)
    transforms: list[Any]
    estimator: Any
    labels: Any  # original class labels (LabelPipeline) or None
    features: list[str] | None


def _split(model: Any) -> _Parts:
    from sklearn.pipeline import Pipeline

    labels = model.__dict__.get("target_labels_") if hasattr(model, "__dict__") else None
    try:
        from pycaret.core.label_pipeline import without_labels

        base = without_labels(model)
    except ImportError:  # engine not importable: only plain pipelines then
        base = model
    if isinstance(base, Pipeline):
        transforms = [
            step
            for _name, step in base.steps[:-1]
            if step not in (None, "passthrough") and not hasattr(step, "fit_resample")
        ]
        est = base.steps[-1][1]
    else:
        transforms, est = [], base
    feats = getattr(base, "feature_names_in_", None)
    return _Parts(
        base=base,
        transforms=transforms,
        estimator=est,
        labels=None if labels is None else np.asarray(labels),
        features=None if feats is None else [str(c) for c in feats],
    )


def _classes(parts: _Parts) -> np.ndarray:
    if parts.labels is not None:
        return parts.labels
    cls = getattr(parts.estimator, "classes_", None)
    if cls is None:
        raise ScaleError(
            "scale_full_fit_unsupported",
            "This model cannot be refit on all rows.",
            model=type(parts.estimator).__name__,
        )
    return np.asarray(cls)


@dataclass
class _Batch:
    X: Any
    y: np.ndarray
    is_val: np.ndarray


class _Stream:
    """Partitions as transformed ``(X, y)`` batches, with a fixed validation slice."""

    def __init__(self, ds: Any, parts: _Parts, *, task: str, target: str, seed: int) -> None:
        if target not in ds.column_names:
            raise ScaleError(
                "scale_column_not_found",
                f"The column {target!r} (target) is not in this dataset.",
                column=target,
                what="target",
            )
        self.ds = ds
        self.parts = parts
        self.task = task
        self.target = target
        self.seed = int(seed)
        self.features = parts.features or [c for c in ds.column_names if c != target]
        missing = [c for c in self.features if c not in ds.column_names]
        if missing:
            raise ScaleError(
                "scale_full_fit_columns_missing",
                "The large dataset lacks columns the model was trained on: "
                + ", ".join(missing[:5]),
                columns=", ".join(missing[:5]),
            )
        self.class_index: dict[Any, int] | None = None
        if task == "classification":
            classes = _classes(parts)
            self.class_index = {_norm(v): i for i, v in enumerate(classes.tolist())}
            self.n_classes = len(classes)
        self.val_cap = int(_settings().scale_full_fit_validation_rows)
        self.dropped_unknown = 0
        self.dropped_missing = 0

    def batches(self) -> Iterator[_Batch]:
        import pandas as pd

        val_taken = 0
        self.dropped_unknown = 0  # counted per pass, so epochs do not add up
        self.dropped_missing = 0
        for i, frame in enumerate(self.ds_frames()):
            y_raw = frame[self.target]
            if self.class_index is not None:
                y = y_raw.map(lambda v: self.class_index.get(_norm(v), -1))  # type: ignore[union-attr]
                known = (y >= 0) & y_raw.notna()
                self.dropped_unknown += int((~known & y_raw.notna()).sum())
            else:
                y = pd.to_numeric(y_raw, errors="coerce")
                known = y.notna()
            self.dropped_missing += int(y_raw.isna().sum())
            if not known.all():
                frame, y = frame[known], y[known]
            if not len(frame):
                continue
            X = frame[self.features]
            for t in self.parts.transforms:
                X = t.transform(X)
            rng = np.random.default_rng([self.seed, i])
            is_val = rng.random(len(frame)) < VALIDATION_FRACTION
            if val_taken + int(is_val.sum()) > self.val_cap:
                room = max(0, self.val_cap - val_taken)
                idx = np.flatnonzero(is_val)[room:]
                is_val[idx] = False
            val_taken += int(is_val.sum())
            yv = y.to_numpy(dtype="int64" if self.class_index is not None else "float64")
            yield _Batch(X=X, y=yv, is_val=is_val)

    def ds_frames(self) -> Iterator[Any]:
        from pycaret_server.scale.store import iter_frames

        yield from iter_frames(self.ds, columns=[*self.features, self.target])


def _norm(v: Any) -> Any:
    """Labels compared across CSV round trips: ``1`` == ``1.0`` == ``"1"``."""
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, float, np.integer, np.floating)):
        f = float(v)
        return int(f) if f.is_integer() else f
    s = str(v)
    try:
        f = float(s)
        return int(f) if f.is_integer() else f
    except ValueError:
        return s


def _take(X: Any, mask: np.ndarray) -> Any:
    if hasattr(X, "iloc"):
        return X.iloc[mask]
    return X[mask]


def _concat(chunks: list[Any]) -> Any:
    import pandas as pd

    if not chunks:
        return None
    if hasattr(chunks[0], "iloc"):
        return pd.concat(chunks, ignore_index=True)
    try:
        import scipy.sparse as sp

        if sp.issparse(chunks[0]):
            return sp.vstack(chunks)
    except ImportError:
        pass
    return np.concatenate(chunks)


class _Validation:
    def __init__(self) -> None:
        self.X: list[Any] = []
        self.y: list[np.ndarray] = []

    def add(self, b: _Batch) -> None:
        if b.is_val.any():
            self.X.append(_take(b.X, b.is_val))
            self.y.append(b.y[b.is_val])

    def frame(self) -> tuple[Any, np.ndarray | None]:
        if not self.y:
            return None, None
        return _concat(self.X), np.concatenate(self.y)


def _fit_partial(est: Any, stream: _Stream, *, epochs: int, task: str) -> tuple[Any, dict]:
    from sklearn.base import clone

    model = clone(est)
    name = type(model).__name__
    passes = 1 if name in _ONE_PASS else max(1, int(epochs))
    classes = np.arange(stream.n_classes) if task == "classification" else None
    val = _Validation()
    seen = 0
    for epoch in range(passes):
        for b in stream.batches():
            train = ~b.is_val
            if epoch == 0:
                val.add(b)
            if not train.any():
                continue
            Xt, yt = _take(b.X, train), b.y[train]
            if classes is not None:
                model.partial_fit(Xt, yt, classes=classes)
            else:
                model.partial_fit(Xt, yt)
            if epoch == 0:
                seen += int(train.sum())
    if seen == 0:
        raise ScaleError("scale_full_fit_no_rows", "No rows were left to train on.")
    return model, {"epochs": passes, "train_rows": seen, "_val": val.frame()}


def _xgb_params(est: Any, task: str, n_classes: int | None) -> dict[str, Any]:
    drop = {
        "n_estimators", "early_stopping_rounds", "callbacks", "enable_categorical",
        "max_cat_to_onehot", "feature_types", "importance_type", "kwargs",
        "use_label_encoder", "eval_metric", "missing", "feature_weights",
    }
    params = {k: v for k, v in est.get_xgb_params().items() if v is not None and k not in drop}
    if task == "classification":
        if (n_classes or 2) > 2:
            params["objective"] = "multi:softprob"
            params["num_class"] = int(n_classes or 2)
        else:
            params["objective"] = "binary:logistic"
            params.pop("num_class", None)
    return params


def _fit_xgboost_external(est: Any, stream: _Stream, *, task: str) -> tuple[Any, dict]:
    """XGBoost over an external-memory iterator: one partition in memory at a time."""
    import tempfile

    import xgboost as xgb

    val = _Validation()
    counted = {"rows": 0}

    class _It(xgb.DataIter):  # type: ignore[misc]
        def __init__(self, cache: str) -> None:
            self._gen: Iterator[_Batch] | None = None
            self._first = True
            super().__init__(cache_prefix=cache)

        def next(self, input_data: Any) -> bool:  # noqa: A003 - xgboost's name
            if self._gen is None:
                self._gen = stream.batches()
            for b in self._gen:
                train = ~b.is_val
                if self._first:
                    val.add(b)
                    counted["rows"] += int(train.sum())
                if train.any():
                    input_data(data=_take(b.X, train), label=b.y[train])
                    return True
            return False

        def reset(self) -> None:
            if self._gen is not None:
                self._first = False
            self._gen = None

    n_classes = getattr(stream, "n_classes", None)
    with tempfile.TemporaryDirectory(prefix="pc-xgb-") as tmp:
        it = _It(f"{tmp}/cache")
        dtrain = xgb.DMatrix(it)
        booster = xgb.train(
            _xgb_params(est, task, n_classes),
            dtrain,
            num_boost_round=int(getattr(est, "n_estimators", None) or 100),
        )
    model = _xgb_sklearn(est, booster)
    return model, {"train_rows": counted["rows"], "_val": val.frame()}


def _xgb_sklearn(est: Any, booster: Any) -> Any:
    """A fitted scikit-learn XGBoost estimator around ``booster``."""
    model = type(est)(**est.get_params())
    model.load_model(bytearray(booster.save_raw("json")))
    return model


def _dask_client() -> Any:
    s = _settings()
    if not s.scale_dask_scheduler:
        raise ScaleError(
            "scale_full_fit_needs_dask",
            "This algorithm trains on all rows over a Dask cluster; none is configured.",
            status=409,
        )
    try:
        from dask.distributed import Client
    except ImportError as exc:
        raise ScaleError(
            "scale_backend_unavailable",
            "The distributed backend is not installed on this server (pycaret-server[scale-distributed]).",
            status=501,
            backend="dask",
        ) from exc
    return Client(s.scale_dask_scheduler, timeout="30s", set_as_default=False)


def _fit_dask(est: Any, stream: _Stream, *, task: str, library: str) -> tuple[Any, dict]:
    """LightGBM / XGBoost over Dask: partitions become Dask partitions."""
    import dask
    import dask.dataframe as dd
    import pandas as pd

    client = _dask_client()
    try:
        val = _Validation()
        frames_X, frames_y = [], []
        rows = 0
        for b in stream.batches():
            val.add(b)
            train = ~b.is_val
            Xt = _take(b.X, train)
            Xt = Xt if hasattr(Xt, "iloc") else pd.DataFrame(np.asarray(Xt))
            Xt.columns = [str(c) for c in Xt.columns]
            frames_X.append(client.scatter(Xt.reset_index(drop=True)))
            frames_y.append(client.scatter(pd.Series(b.y[train])))
            rows += int(train.sum())
        X = dd.from_delayed([dask.delayed(f) for f in frames_X])
        y = dd.from_delayed([dask.delayed(f) for f in frames_y])
        params = est.get_params()
        if library == "lightgbm":
            import lightgbm as lgb

            cls = lgb.DaskLGBMClassifier if task == "classification" else lgb.DaskLGBMRegressor
            params.pop("n_jobs", None)
            dmodel = cls(client=client, **params)
            dmodel.fit(X, y)
            model = dmodel.to_local()
        else:
            from xgboost import dask as dxgb

            cls = dxgb.DaskXGBClassifier if task == "classification" else dxgb.DaskXGBRegressor
            dmodel = cls(**params)
            dmodel.client = client
            dmodel.fit(X, y)
            model = _xgb_sklearn(est, dmodel.get_booster())
        return model, {"train_rows": rows, "_val": val.frame(), "backend": "dask"}
    finally:
        client.close()


def _metrics(model: Any, X: Any, y: np.ndarray | None, task: str) -> dict[str, float]:
    if X is None or y is None or not len(y):
        return {}
    from sklearn import metrics as m

    out: dict[str, float] = {}
    pred = model.predict(X)
    if task == "classification":
        out["Accuracy"] = float(m.accuracy_score(y, pred))
        avg = "binary" if len(np.unique(y)) <= 2 and set(np.unique(y)) <= {0, 1} else "weighted"
        out["F1"] = float(m.f1_score(y, pred, average=avg, zero_division=0))
        out["Recall"] = float(m.recall_score(y, pred, average=avg, zero_division=0))
        out["Prec."] = float(m.precision_score(y, pred, average=avg, zero_division=0))
        if hasattr(model, "predict_proba"):
            try:
                proba = model.predict_proba(X)
                if proba.shape[1] == 2:
                    out["AUC"] = float(m.roc_auc_score(y, proba[:, 1]))
                else:
                    out["AUC"] = float(
                        m.roc_auc_score(y, proba, multi_class="ovr", labels=list(range(proba.shape[1])))
                    )
            except ValueError:
                pass
    else:
        pred = np.asarray(pred, dtype="float64")
        out["MAE"] = float(m.mean_absolute_error(y, pred))
        mse = float(m.mean_squared_error(y, pred))
        out["MSE"] = mse
        out["RMSE"] = float(np.sqrt(mse))
        out["R2"] = float(m.r2_score(y, pred))
    return {k: round(v, 6) for k, v in out.items() if np.isfinite(v)}


def _rebuild(parts: _Parts, est: Any) -> Any:
    from sklearn.pipeline import Pipeline

    if isinstance(parts.base, Pipeline):
        out = copy.copy(parts.base)
        out.steps = [*parts.base.steps[:-1], (parts.base.steps[-1][0], est)]
    else:
        out = est
    if parts.labels is not None and isinstance(out, Pipeline):
        from pycaret.core.label_pipeline import LabelPipeline

        lp = LabelPipeline.__new__(LabelPipeline)
        lp.__dict__.update(out.__dict__)
        lp.target_labels_ = parts.labels
        return lp
    return out


def full_fit(
    model: Any,
    ds: Any,
    *,
    task: str,
    target: str,
    model_id: str | None,
    epochs: int | None = None,
    seed: int = 0,
) -> FullFitResult:
    """Refit ``model``'s estimator on every row of ``ds`` (see the module docstring)."""
    method = method_for(task, model_id)
    if method is None:
        raise ScaleError(
            "scale_full_fit_unsupported",
            "This model cannot be refit on all rows.",
            model=str(model_id or "")[:40],
        )
    parts = _split(model)
    stream = _Stream(ds, parts, task=task, target=target, seed=seed)
    est = parts.estimator
    s = _settings()
    if method == "partial_fit":
        if not hasattr(est, "partial_fit"):
            raise ScaleError(
                "scale_full_fit_unsupported",
                "This model cannot be refit on all rows.",
                model=type(est).__name__,
            )
        max_epochs = int(s.scale_full_fit_max_epochs)
        n = max(1, min(int(epochs or max_epochs), max_epochs))
        fitted, info = _fit_partial(est, stream, epochs=n, task=task)
    elif method == "xgboost_external":
        if s.scale_dask_scheduler:
            fitted, info = _fit_dask(est, stream, task=task, library="xgboost")
        else:
            fitted, info = _fit_xgboost_external(est, stream, task=task)
    else:
        fitted, info = _fit_dask(est, stream, task=task, library="lightgbm")
    Xv, yv = info.pop("_val")
    pipeline = _rebuild(parts, fitted)
    metrics = _metrics(fitted, Xv, yv, task)
    info.update(
        {
            "method": method,
            "backend": info.get("backend") or "server",
            "dataset_id": ds.dataset_id,
            "total_rows": ds.rows,
            "validation_rows": 0 if yv is None else int(len(yv)),
            "dropped_unknown_class_rows": stream.dropped_unknown,
            "dropped_missing_target_rows": stream.dropped_missing,
        }
    )
    return FullFitResult(pipeline=pipeline, metrics=metrics, info=info)
