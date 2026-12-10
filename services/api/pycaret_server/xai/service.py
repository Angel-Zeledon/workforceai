"""Explanations as the API serves them: on demand (routes, ``explain=true`` on predict) and sampled in production.

Shared by the RAI routes, the deployment explain route, the predict integration and the
background sampler, so every surface returns the same shape:

``{"index", "class", "value", "base_value", "method", "contributions": [{feature, value, contribution}...],
"additivity_gap", "exact"}``.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

import numpy as np

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.xai.shapley import Budget, ExplainError, explain, top_contributions

_log = logging.getLogger(__name__)

_executor: ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()
MAX_PENDING = 64
_pending = 0


def budget() -> Budget:
    s = get_settings()
    return Budget(max_evals=s.explain_max_evals, max_seconds=s.explain_max_seconds)


def as_api_error(exc: ExplainError) -> ApiError:
    from fastapi import status

    http = (
        status.HTTP_504_GATEWAY_TIMEOUT
        if exc.code == "explain_timeout"
        else status.HTTP_422_UNPROCESSABLE_CONTENT
    )
    code = exc.code  # raised with a literal code (ExplainError is a scanned helper)
    return ApiError(http, code, str(exc), **exc.params)


def lenient_row(ctx: Any, row: Any) -> dict[str, Any] | None:
    """A request row as model inputs (unknown keys dropped); ``None`` when a value cannot be used."""
    from pycaret_server.whatif.engine import coerce_row

    if not isinstance(row, dict):
        return None
    try:
        return coerce_row(ctx, {k: v for k, v in row.items() if k in ctx.profiles})
    except ApiError:
        return None


def explain_dicts(
    md: Any,
    rows: list[dict[str, Any]],
    *,
    cls: str | None = None,
    method: str = "auto",
    top: int | None = None,
    bud: Budget | None = None,
) -> list[dict[str, Any]]:
    """Explain already-coerced rows (dicts of model inputs). Raises :class:`ExplainError`."""
    s = get_settings()
    if not rows:
        return []
    values = np.array([[r.get(f) for f in md.features] for r in rows], dtype=object)
    res = explain(
        md,
        values,
        cls=cls,
        method=method,
        budget=bud or budget(),
        background_rows=s.explain_background_rows,
    )
    k = top or s.explain_top_features
    out = []
    for i, (row, r) in enumerate(zip(rows, res, strict=True)):
        out.append(
            {
                "index": i,
                "class": r.get("class"),
                "value": float(r["value"]),
                "base_value": float(r["base_value"]),
                "method": r["method"],
                "exact": bool(r.get("exact", False)),
                "additivity_gap": float(r.get("additivity_gap") or 0.0),
                "contributions": top_contributions(r["contributions"], row, k),
                "_raw": r["contributions"],
            }
        )
    return out


def public(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in it.items() if not k.startswith("_")} for it in items]


# ───────────────────────────────────────────────────────────── predict integration


def for_prediction(db: Any, d: Any, rows: list[Any], *, cls: str | None = None) -> dict[str, Any]:
    """``explain=true`` on /predict: explanations of the first ``explain_max_rows`` rows.

    Never raises: problems come back as ``{"error": {code, detail}}`` so the prediction stands.
    """
    from pycaret_server.billing.account_limits import claim_explained_rows
    from pycaret_server.rai.service import deployment_model_data

    s = get_settings()
    n = min(len(rows), s.explain_max_rows)
    try:
        md = deployment_model_data(db, d)
        coerced = [lenient_row(md.ctx, r) for r in rows[:n]]
        usable = [(i, r) for i, r in enumerate(coerced) if r is not None]
        if not usable:
            return {
                "error": {"code": "explain_rows_unusable", "detail": "no row could be explained"}
            }
        if not claim_explained_rows(db, d.workspace_id, len(usable)):
            db.rollback()
            return {
                "error": {
                    "code": "explain_daily_limit",
                    "detail": "the daily number of explained rows is used up",
                }
            }
        db.commit()
        items = explain_dicts(md, [r for _, r in usable], cls=cls)
    except ExplainError as exc:
        return {"error": {"code": exc.code, "detail": str(exc)}}
    except ApiError as exc:
        return {"error": {"code": exc.code, "detail": str(exc.detail)}}
    except Exception as exc:  # noqa: BLE001 - never fail the prediction
        _log.exception("explain on predict failed for %s", d.id)
        return {"error": {"code": "explain_failed", "detail": type(exc).__name__}}
    by_index: dict[int, dict[str, Any]] = {}
    for (i, _), it in zip(usable, items, strict=True):
        it["index"] = i
        by_index[i] = {k: v for k, v in it.items() if not k.startswith("_")}
    return {
        "by_index": by_index,
        "info": {
            "method": items[0]["method"] if items else None,
            "rows_explained": len(items),
            "rows": len(rows),
            "truncated": len(rows) > n,
            "max_rows": s.explain_max_rows,
            "background_rows": s.explain_background_rows,
        },
    }


# ───────────────────────────────────────────────────────────── production sampling


def chosen(prediction_id: str, rate: float) -> bool:
    """Deterministic sample: the same prediction id is always in or out at a given rate."""
    if rate <= 0:
        return False
    h = int(hashlib.sha256(prediction_id.encode("utf-8")).hexdigest()[:8], 16)
    return h / 0xFFFFFFFF < rate


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="explain-sample")
        return _executor


def maybe_sample(db: Any, d: Any, request_id: str, rows: list[Any], ids: list[Any] | None) -> int:
    """Queue the sampled rows of a served call for a background explanation; returns how many."""
    global _pending
    from pycaret_server.monitor2.config import merged
    from pycaret_server.monitor2.engine import get_monitor

    try:
        mon = get_monitor(db, d.id)
    except Exception:  # noqa: BLE001 - the table may not exist on an old database
        return 0
    if mon is None or not mon.enabled:
        return 0
    cfg = merged(mon.config)
    rate = float(cfg.get("explain_sample_rate") or 0.0)
    if rate <= 0 or int(cfg.get("explain_max_per_day") or 0) <= 0:
        return 0
    picked = []
    for i, r in enumerate(rows[:50]):
        pid = f"{request_id}:{i}"
        if chosen(pid, rate):
            cid = ids[i] if ids and i < len(ids) and ids[i] is not None else None
            picked.append((str(cid) if cid is not None else pid, r))
    if not picked:
        return 0
    with _executor_lock:
        if _pending >= MAX_PENDING:
            return 0
        _pending += 1
    _get_executor().submit(_sample_job, d.id, picked, int(cfg["explain_max_per_day"]))
    return len(picked)


def _sample_job(deployment_id: str, picked: list[tuple[str, Any]], per_day: int) -> None:
    global _pending
    try:
        run_sample(deployment_id, picked, per_day)
    except Exception:  # noqa: BLE001
        _log.exception("production explanation sample failed for %s", deployment_id)
    finally:
        with _executor_lock:
            _pending -= 1


def run_sample(
    deployment_id: str, picked: list[tuple[str, Any]], per_day: int, *, db: Any = None
) -> int:
    """Explain and store sampled rows (own session unless one is given); returns rows stored."""
    from sqlalchemy import func, select

    from pycaret_server.billing.account_limits import claim_explained_rows
    from pycaret_server.db import Deployment, PredictionExplanation, get_session
    from pycaret_server.rai.service import deployment_model_data

    own = db is None
    db = db or get_session()
    try:
        d = db.get(Deployment, deployment_id)
        if d is None:
            return 0
        day = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        done = (
            db.scalar(
                select(func.count())
                .select_from(PredictionExplanation)
                .where(
                    PredictionExplanation.deployment_id == d.id,
                    PredictionExplanation.created_at >= day,
                )
            )
            or 0
        )
        room = max(0, per_day - done)
        if room == 0:
            return 0
        md = deployment_model_data(db, d)
        rows = [(pid, lenient_row(md.ctx, r)) for pid, r in picked[:room]]
        rows = [(pid, r) for pid, r in rows if r is not None]
        if not rows or not claim_explained_rows(db, d.workspace_id, len(rows)):
            db.rollback()
            return 0
        db.commit()
        try:
            items = explain_dicts(md, [r for _, r in rows], top=len(md.features))
        except ExplainError:
            return 0
        for (pid, _), it in zip(rows, items, strict=True):
            db.add(
                PredictionExplanation(
                    workspace_id=d.workspace_id,
                    deployment_id=d.id,
                    prediction_id=pid[:200],
                    method=it["method"],
                    explained_class=None if it["class"] is None else str(it["class"])[:200],
                    base_value=it["base_value"],
                    value=it["value"],
                    contributions={k: round(float(v), 8) for k, v in it["_raw"].items()},
                )
            )
        db.commit()
        return len(items)
    finally:
        if own:
            db.close()
