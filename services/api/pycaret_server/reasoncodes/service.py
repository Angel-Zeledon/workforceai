"""Reason codes for a deployment: load the table, build the baseline, explain adverse rows.

The three outputs (the online predict response, batch files and scheduled lists)
all go through :func:`explain_frame`; the online one and the table one only differ
in how the rows come in and the reasons go out.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import Deployment, DeploymentReasonCodes, Pipeline, Run, Trial
from pycaret_server.errors import ApiError
from pycaret_server.reasoncodes import select as sel
from pycaret_server.reasoncodes import table as tbl
from pycaret_server.reasoncodes.engine import (
    SEED,
    Budget,
    Reference,
    adverse_score,
    contributions,
)

_log = logging.getLogger(__name__)

HOLDOUT_ROWS = 1000
MIN_APPROVED_REFERENCE = 30
CACHE_TTL_SECONDS = 3600
CACHE_SIZE = 24
_cache: OrderedDict[str, tuple[float, Any]] = OrderedDict()
_lock = threading.Lock()


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def _cached(key: str) -> Any | None:
    with _lock:
        hit = _cache.get(key)
        if hit is None or time.monotonic() - hit[0] > CACHE_TTL_SECONDS:
            _cache.pop(key, None)
            return None
        _cache.move_to_end(key)
        return hit[1]


def _store(key: str, value: Any) -> None:
    with _lock:
        _cache[key] = (time.monotonic(), value)
        _cache.move_to_end(key)
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)


# ----------------------------------------------------------------------------- config


def load(db: Session, deployment_id: str) -> DeploymentReasonCodes | None:
    return db.scalar(
        select(DeploymentReasonCodes).where(DeploymentReasonCodes.deployment_id == deployment_id)
    )


def cfg_of(row: DeploymentReasonCodes) -> dict[str, Any]:
    """The table and settings of a saved row as one plain dict."""
    st = row.settings or {}
    return {
        "enabled": bool(row.enabled),
        "adverse_decision": row.adverse_decision,
        "top_n": int(row.top_n),
        "method": row.method,
        "baseline": row.baseline,
        "language": row.language,
        "min_contribution": float(st.get("min_contribution", tbl.DEFAULT_MIN_CONTRIBUTION)),
        "dominant_share": float(st.get("dominant_share", tbl.DEFAULT_DOMINANT_SHARE)),
        "entries": list(row.entries or []),
        "version": int(row.version or 1),
    }


def default_cfg(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "enabled": False,
        "adverse_decision": "yes",
        "top_n": tbl.TOP_N_DEFAULT,
        "method": "shapley",
        "baseline": "approved",
        "language": "en",
        "min_contribution": tbl.DEFAULT_MIN_CONTRIBUTION,
        "dominant_share": tbl.DEFAULT_DOMINANT_SHARE,
        "entries": entries,
        "version": 0,
    }


def active(db: Session, d: Deployment) -> dict[str, Any] | None:
    """The deployment's reason code config when it is on and the action rule is live, else ``None``."""
    from pycaret_server.api.decision import active_rule

    row = load(db, d.id)
    if row is None or not row.enabled or active_rule(d) is None:
        return None
    return cfg_of(row)


# ----------------------------------------------------------------------------- context


@dataclass
class Ctx:
    """Everything needed to explain rows of one deployment."""

    pipe: Any
    uri: str
    features: list[str]
    holdout: pd.DataFrame
    p_pos: np.ndarray
    ref: Reference
    positive: str
    threshold: float


def _artifact(db: Session, d: Deployment) -> str:
    from pycaret_server.batch_predictions import BatchError, _artifact_uri

    try:
        return _artifact_uri(db, d)
    except BatchError as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "reasoncodes_no_reference",
            "the deployment's model could not be found",
        ) from exc


def _run_of(db: Session, d: Deployment) -> Run | None:
    if d.run_id:
        run = db.get(Run, d.run_id)
        if run is not None:
            return run
    pipe_row = db.get(Pipeline, d.pipeline_id) if d.pipeline_id else None
    if pipe_row is None:
        return None
    trial = db.scalar(select(Trial).where(Trial.fitted_pipeline_id == pipe_row.id).limit(1))
    run_id = trial.run_id if trial is not None else pipe_row.origin_run_id
    return db.get(Run, run_id) if run_id else None


def model_features(db: Session, d: Deployment) -> list[str]:
    """Inputs of the deployed model (what a reason can be about)."""
    from pycaret_server.serving import get_registry, pipeline_input_columns

    uri = _artifact(db, d)
    pipe = get_registry().get(d.endpoint_slug, uri)
    cols = pipeline_input_columns(pipe)
    if cols is not None:
        return cols
    return list(_holdout(db, d, pipe, uri).columns)


def _holdout(db: Session, d: Deployment, pipe: Any, uri: str) -> pd.DataFrame:
    key = f"hold:{d.id}:{uri}"
    hit = _cached(key)
    if hit is not None:
        return hit
    from pycaret_server.api.impact import _holdout_frame, _split
    from pycaret_server.serving import conform_input

    run = _run_of(db, d)

    def no_ref(why: str) -> ApiError:
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "reasoncodes_no_reference",
            "the model's holdout data is not available, so there is nothing to compare a person with",
            why=why[:200],
        )

    if run is None:
        raise no_ref("no run")
    try:
        df, target, snap = _holdout_frame(run, db)
        _, x_test, _, _ = _split("classification", df, target, snap)
        x = conform_input(pipe, x_test)
    except ApiError as exc:
        raise no_ref(str(exc.detail)) from exc
    except Exception as exc:  # noqa: BLE001
        raise no_ref(f"{type(exc).__name__}: {exc}") from exc
    if len(x) == 0:
        raise no_ref("empty holdout")
    x = x.sample(n=min(len(x), HOLDOUT_ROWS), random_state=SEED).reset_index(drop=True)
    _store(key, x)
    return x


def build_ctx(db: Session, d: Deployment, cfg: dict[str, Any]) -> Ctx:
    """Pipeline, holdout and the baseline for ``cfg`` (cached per deployment, model and settings)."""
    from pycaret_server.api.decision import active_rule
    from pycaret_server.serving import get_registry, pipeline_input_columns

    rule = active_rule(d)
    if rule is None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "reasoncodes_needs_decision_rule",
            "reason codes need the deployment's yes/no decision turned on first",
        )
    positive, threshold = str(rule["positive_class"]), float(rule["threshold"])
    uri = _artifact(db, d)
    n_ref = get_settings().reasoncodes_reference_rows
    key = f"ctx:{d.id}:{uri}:{positive}:{threshold}:{cfg['adverse_decision']}:{cfg['baseline']}:{n_ref}"
    hit = _cached(key)
    if hit is not None:
        return hit
    pipe = get_registry().get(d.endpoint_slug, uri)
    hold = _holdout(db, d, pipe, uri)
    features = pipeline_input_columns(pipe) or [str(c) for c in hold.columns]
    hold = hold[features]
    p_pos = adverse_score(pipe, hold, positive, "yes")
    yes = p_pos >= threshold
    adverse_mask = yes if cfg["adverse_decision"] == "yes" else ~yes
    score = p_pos if cfg["adverse_decision"] == "yes" else 1.0 - p_pos
    keep = ~adverse_mask if cfg["baseline"] == "approved" else np.ones(len(hold), dtype=bool)
    fallback = False
    if cfg["baseline"] == "approved" and int(keep.sum()) < MIN_APPROVED_REFERENCE:
        keep = np.ones(len(hold), dtype=bool)
        fallback = True
    ref_x = hold[keep].head(n_ref).reset_index(drop=True)
    ref_s = score[keep][:n_ref]
    info = {
        "baseline": "all" if fallback else cfg["baseline"],
        "baseline_requested": cfg["baseline"],
        "fallback_to_all": fallback,
        "rows": int(len(ref_x)),
        "holdout_rows": int(len(hold)),
        "source": "holdout",
        "mean_adverse_score": round(float(np.mean(ref_s)), 4) if len(ref_s) else None,
        "method": cfg["method"],
    }
    ctx = Ctx(
        pipe=pipe,
        uri=uri,
        features=features,
        holdout=hold,
        p_pos=p_pos,
        ref=Reference(X=ref_x, scores=np.asarray(ref_s, dtype=float), info=info),
        positive=positive,
        threshold=threshold,
    )
    _store(key, ctx)
    return ctx


def new_budget() -> Budget:
    s = get_settings()
    return Budget(s.reasoncodes_max_evals, s.reasoncodes_max_seconds)


# ----------------------------------------------------------------------------- explain


def explain_frame(
    ctx: Ctx, X: pd.DataFrame, cfg: dict[str, Any], budget: Budget | None = None
) -> tuple[list[list[dict[str, Any]]], np.ndarray, np.ndarray]:
    """``(reasons per row, contributions, adverse scores)`` for the rows of ``X`` (conformed inputs)."""
    X = X[ctx.features]
    contrib, f_x = contributions(
        ctx.pipe,
        X,
        ctx.ref,
        positive=ctx.positive,
        adverse=cfg["adverse_decision"],
        method=cfg["method"],
        budget=budget or new_budget(),
    )
    picked = sel.pick(
        contrib,
        ctx.features,
        cfg["entries"],
        top_n=cfg["top_n"],
        min_contribution=cfg["min_contribution"],
    )
    return [sel.with_texts(r, cfg["entries"], cfg["language"]) for r in picked], contrib, f_x


def rule_info(cfg: dict[str, Any], ctx: Ctx | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "table_version": cfg["version"],
        "adverse_decision": cfg["adverse_decision"],
        "top_n": cfg["top_n"],
        "method": cfg["method"],
        "baseline": cfg["baseline"],
        "language": cfg["language"],
    }
    if ctx is not None:
        out["baseline_rows"] = ctx.ref.info["rows"]
        if ctx.ref.info.get("fallback_to_all"):
            out["baseline"] = "all"
    return out


def error_info(cfg: dict[str, Any], exc: BaseException) -> dict[str, Any]:
    """The ``reason_codes_error`` body: never a silent gap in a notice."""
    if isinstance(exc, ApiError):
        err = {"code": exc.code, "message": str(exc.detail), "params": dict(exc.params)}
    else:
        err = {
            "code": "reasoncodes_scoring_failed",
            "message": f"{type(exc).__name__}: {exc}"[:300],
            "params": {},
        }
    return {**rule_info(cfg), "error": err}


def annotate_online(
    db: Session,
    d: Deployment,
    rows: list[dict[str, Any]],
    preds: list[dict[str, Any]],
    *,
    challenger_served: bool = False,
) -> dict[str, Any] | None:
    """Add ``reasons`` to the adverse rows of an online response; the info for ``reason_codes``.

    ``None`` when reason codes are off. Never raises: a failure comes back as an ``error`` in the info
    and the predictions are returned as they are.
    """
    cfg = active(db, d)
    if cfg is None:
        return None
    try:
        if challenger_served:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "reasoncodes_challenger_answered",
                "a challenger model answered this request; its reasons are not computed",
            )
        idx = [i for i, p in enumerate(preds) if p.get("decision") == cfg["adverse_decision"]]
        ctx = build_ctx(db, d, cfg)
        info = rule_info(cfg, ctx)
        info["adverse_rows"] = len(idx)
        if not idx:
            return info
        from pycaret_server.serving import conform_input

        frame = conform_input(ctx.pipe, pd.DataFrame.from_records(rows)).iloc[idx]
        reasons, _c, _f = explain_frame(ctx, frame, cfg)
    except Exception as exc:  # noqa: BLE001
        if not isinstance(exc, ApiError):
            _log.warning("reason codes failed for deployment %s", d.id, exc_info=True)
        return error_info(cfg, exc)
    for i, r in zip(idx, reasons, strict=True):
        preds[i]["reasons"] = [{k: v for k, v in x.items()} for x in r]
    return info


# ----------------------------------------------------------------------------- tables


def flatten(reasons: list[dict[str, Any]], top_n: int) -> dict[str, Any]:
    """One row of a file: ``reason_1_code``, ``reason_1_text``, ..., ``reason_codes``.

    This is also the field set a CRM push should carry (the base has no CRM module: a later one
    reads these names from the scheduled list or batch file).
    """
    out: dict[str, Any] = {}
    for k in range(top_n):
        r = reasons[k] if k < len(reasons) else None
        out[f"reason_{k + 1}_code"] = r["code"] if r else ""
        out[f"reason_{k + 1}_text"] = r["text"] if r else ""
    out["reason_codes"] = "|".join(r["code"] for r in reasons)
    return out


crm_fields = flatten


def frame_columns(
    db: Session, d: Deployment, model_input: pd.DataFrame, scored: pd.DataFrame, decision_col: str
) -> tuple[pd.DataFrame, dict[str, Any]] | None:
    """Reason columns for a scored table (batch file or scheduled list), row for row.

    ``None`` when reason codes are off. Raises the coded ``ApiError`` of a cap or a failure: a denial
    list without its reasons would be wrong, so the run fails and says why.
    """
    cfg = active(db, d)
    if cfg is None:
        return None
    adverse = scored[decision_col].to_numpy() == cfg["adverse_decision"]
    ctx = build_ctx(db, d, cfg)
    from pycaret_server.serving import conform_input

    mi = conform_input(ctx.pipe, model_input.reset_index(drop=True))
    cols: dict[str, list[Any]] = {}
    names = flatten([], cfg["top_n"])
    for k in names:
        cols[k] = [""] * len(scored)
    idx = np.flatnonzero(adverse)
    info = rule_info(cfg, ctx)
    info["adverse_rows"] = int(len(idx))
    if len(idx):
        reasons, _c, _f = explain_frame(ctx, mi.iloc[idx], cfg)
        for i, r in zip(idx, reasons, strict=True):
            for k, v in flatten(r, cfg["top_n"]).items():
                cols[k][int(i)] = v
    return pd.DataFrame(cols, index=scored.index), info


def add_columns(out: pd.DataFrame, extra: pd.DataFrame) -> dict[str, str]:
    """Append ``extra`` to ``out`` without overwriting a column of the data (``_predicted`` suffix)."""
    names: dict[str, str] = {}
    for col in extra.columns:
        name = str(col)
        while name in out.columns:
            name = f"{name}_predicted"
        out[name] = extra[col].to_numpy()
        names[str(col)] = name
    return names
