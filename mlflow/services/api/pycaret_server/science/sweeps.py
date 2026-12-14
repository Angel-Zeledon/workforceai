"""Parameter sweeps: expand the axes into points, run them locally (bounded) or let agents lease them."""

from __future__ import annotations

import itertools
import logging
import math
import random
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.science import catalog, service
from pycaret_server.science.errors import ToolError
from pycaret_server.science.models import ScienceSweep, ScienceSweepPoint

log = logging.getLogger(__name__)
NUMERIC = ("number", "integer")
METHODS = ("grid", "lhs", "sobol", "random")
BACKENDS = ("local", "agents")


def _invalid(reason: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "science_sweep_invalid",
                    f"the sweep is not valid ({reason})", reason=reason, **params)


def _levels(ax: dict[str, Any], integer: bool) -> list[float]:
    mode = ax.get("mode", "values")
    if mode == "values":
        vals = ax.get("values")
        if not isinstance(vals, list) or not vals:
            raise _invalid("axis_values", param=ax.get("param"))
        try:
            out = [float(v) for v in vals]
        except (TypeError, ValueError):
            raise _invalid("axis_values", param=ax.get("param")) from None
    else:
        try:
            a, b, n = float(ax["start"]), float(ax["stop"]), int(ax.get("count", 2))
        except (KeyError, TypeError, ValueError):
            raise _invalid("axis_range", param=ax.get("param")) from None
        if n < 1 or n > 1000:
            raise _invalid("axis_count", param=ax.get("param"))
        if mode == "log":
            if a <= 0 or b <= 0:
                raise _invalid("axis_log_positive", param=ax.get("param"))
            out = [a * (b / a) ** (i / max(n - 1, 1)) for i in range(n)]
        elif mode == "linear":
            out = [a + (b - a) * i / max(n - 1, 1) for i in range(n)]
        else:
            raise _invalid("axis_mode", param=ax.get("param"))
    if not all(math.isfinite(v) for v in out):
        raise _invalid("axis_values", param=ax.get("param"))
    return [float(round(v)) if integer else v for v in out]


def _bounds(ax: dict[str, Any], integer: bool) -> tuple[float, float, bool]:
    try:
        a, b = float(ax["start"]), float(ax["stop"])
    except (KeyError, TypeError, ValueError):
        raise _invalid("axis_range", param=ax.get("param")) from None
    log_mode = ax.get("mode") == "log"
    if log_mode and (a <= 0 or b <= 0):
        raise _invalid("axis_log_positive", param=ax.get("param"))
    return a, b, log_mode


def expand(tool_id: str, axes: list[dict[str, Any]], method: str, samples: int | None, seed: int, cap: int) -> list[dict[str, Any]]:
    """The varied parameter values of every point (at most ``cap``)."""
    tool = catalog.get(tool_id)
    if tool is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "science_tool_not_found", "that tool does not exist",
                       detail="That tool does not exist.", detail_es="Esa herramienta no existe.")
    kinds = {p.name: p.kind for p in tool.params}
    if method not in METHODS:
        raise _invalid("method")
    if not axes or len(axes) > 6:
        raise _invalid("axes_count")
    names = [str(a.get("param")) for a in axes]
    if len(set(names)) != len(names):
        raise _invalid("axes_duplicate")
    for n in names:
        if kinds.get(n) not in NUMERIC:
            raise _invalid("axis_param_not_numeric", param=n)
    integer = [kinds[n] == "integer" for n in names]
    if method == "grid":
        grids = [_levels(a, i) for a, i in zip(axes, integer, strict=True)]
        total = 1
        for g in grids:
            total *= len(g)
            if total > cap:
                raise service.cap_error("sweep points", cap)
        return [dict(zip(names, combo, strict=True)) for combo in itertools.product(*grids)]
    n = int(samples or 0)
    if n < 2:
        raise _invalid("samples")
    if n > cap:
        raise service.cap_error("sweep points", cap)
    ranges = [_bounds(a, i) for a, i in zip(axes, integer, strict=True)]
    unit: list[list[float]]
    d = len(axes)
    if method == "random":
        rng = random.Random(seed)  # noqa: S311 - reproducible design, not security
        unit = [[rng.random() for _ in range(d)] for _ in range(n)]
    elif method == "lhs":
        rng = random.Random(seed)  # noqa: S311
        cols = []
        for _ in range(d):
            perm = list(range(n))
            rng.shuffle(perm)
            cols.append([(p + rng.random()) / n for p in perm])
        unit = [[cols[j][i] for j in range(d)] for i in range(n)]
    else:
        try:
            from scipy.stats import qmc
        except ImportError:  # pragma: no cover
            raise ApiError(status.HTTP_501_NOT_IMPLEMENTED, "science_missing_dependency",
                           "the optional library 'scipy' is not installed", package="scipy",
                           detail="The optional library 'scipy' is not installed.", detail_es="La biblioteca opcional 'scipy' no está instalada.") from None
        unit = qmc.Sobol(d=d, scramble=True, seed=seed).random(n).tolist()
    pts = []
    for row in unit:
        p: dict[str, Any] = {}
        for j, (a, b, lg) in enumerate(ranges):
            v = math.exp(math.log(a) + row[j] * (math.log(b) - math.log(a))) if lg else a + row[j] * (b - a)
            p[names[j]] = float(round(v)) if integer[j] else v
        pts.append(p)
    return pts


def create(db: Session, user: Any, workspace_id: str, body: dict[str, Any], base_params: dict[str, Any]) -> ScienceSweep:
    method = str(body.get("method") or "grid")
    backend = str(body.get("backend") or "local")
    if backend not in BACKENDS:
        raise _invalid("backend")
    cap = service.sweep_point_cap(db, workspace_id)
    pts = expand(str(body.get("tool")), list(body.get("axes") or []), method, body.get("samples"), int(body.get("seed") or 0), cap)
    sw = ScienceSweep(
        workspace_id=workspace_id, name=str(body.get("name") or "")[:120], tool=str(body["tool"]), backend=backend,
        method=method, axes=list(body["axes"]), base_params=base_params,
        output_metric=(str(body["output_metric"])[:120] if body.get("output_metric") else None),
        seed=int(body.get("seed") or 0), status="queued", total=len(pts), done=0, failed=0,
        cancel_requested=False, created_by=getattr(user, "id", None),
    )
    db.add(sw)
    db.flush()
    for i, p in enumerate(pts):
        db.add(ScienceSweepPoint(sweep_id=sw.id, idx=i, params=p, status="queued", metrics={}, attempts=0))
    db.commit()
    db.refresh(sw)
    return sw


def points_view(db: Session, sweep_id: str) -> list[dict[str, Any]]:
    rows = db.scalars(select(ScienceSweepPoint).where(ScienceSweepPoint.sweep_id == sweep_id).order_by(ScienceSweepPoint.idx)).all()
    return [{"index": p.idx, "params": p.params, "status": p.status, "metrics": p.metrics, "error": p.error} for p in rows]


def _refresh_counts(db: Session, sw: ScienceSweep) -> None:
    rows = dict(db.execute(select(ScienceSweepPoint.status, func.count()).where(ScienceSweepPoint.sweep_id == sw.id).group_by(ScienceSweepPoint.status)).all())
    sw.done = int(rows.get("succeeded", 0))
    sw.failed = int(rows.get("failed", 0))
    open_ = int(rows.get("queued", 0)) + int(rows.get("running", 0))
    if sw.status in ("cancelled",):
        return
    if open_ == 0:
        sw.status = "failed" if sw.failed == sw.total else "succeeded"
        sw.finished_at = datetime.now(UTC)
    elif sw.status == "queued" and (sw.done or sw.failed or rows.get("running")):
        sw.status = "running"


def finish_point(db: Session, point: ScienceSweepPoint, *, metrics: dict[str, Any] | None, error: ToolError | dict[str, Any] | None) -> None:
    sw = db.get(ScienceSweep, point.sweep_id)
    if metrics is not None:
        point.status = "succeeded"
        point.metrics = {str(k)[:120]: float(v) for k, v in list(metrics.items())[:100] if isinstance(v, (int, float))}
        point.error = None
    else:
        point.status = "failed"
        if isinstance(error, ToolError):
            point.error = {"code": error.code, "detail": error.en, "detail_es": error.es}
        else:
            point.error = error or {"code": "science_tool_failed", "detail": "failed", "detail_es": "falló"}
    point.lease_expires_at = None
    db.flush()
    if sw is not None:
        _refresh_counts(db, sw)
    db.commit()


def point_params(sw: ScienceSweep, point: ScienceSweepPoint) -> dict[str, Any]:
    return {**sw.base_params, **point.params}


def cancel(db: Session, sw: ScienceSweep) -> None:
    sw.cancel_requested = True
    if sw.status in ("queued", "running"):
        db.execute(update(ScienceSweepPoint).where(ScienceSweepPoint.sweep_id == sw.id, ScienceSweepPoint.status == "queued").values(status="failed", error={"code": "science_cancelled", "detail": "cancelled", "detail_es": "cancelado"}))
        sw.status = "cancelled"
        sw.finished_at = datetime.now(UTC)
    db.commit()


# ------------------------------------------------------------------ local execution
_LOCAL: dict[str, threading.Thread] = {}
_LOCK = threading.Lock()


def start_local(sweep_id: str, seconds: int) -> None:
    """Run a local sweep in a daemon thread (each point is one bounded child process)."""
    with _LOCK:
        if sweep_id in _LOCAL and _LOCAL[sweep_id].is_alive():
            return
        t = threading.Thread(target=_run_local, args=(sweep_id, seconds), daemon=True, name=f"science-sweep-{sweep_id[:8]}")
        _LOCAL[sweep_id] = t
        t.start()


def _run_local(sweep_id: str, seconds: int) -> None:
    from pycaret_server.db import session as session_mod
    from pycaret_server.science.runner import run_tool

    s = get_settings()
    with session_mod.session_factory() as db:
        sw = db.get(ScienceSweep, sweep_id)
        if sw is None:
            return
        tool_id = sw.tool
        jobs = [(p.idx, point_params(sw, p)) for p in db.scalars(select(ScienceSweepPoint).where(ScienceSweepPoint.sweep_id == sweep_id, ScienceSweepPoint.status == "queued").order_by(ScienceSweepPoint.idx)).all()]
        sw.status = "running"
        db.commit()

    def one(item: tuple[int, dict[str, Any]]) -> None:
        idx, params = item
        with session_mod.session_factory() as db:
            sw = db.get(ScienceSweep, sweep_id)
            point = db.scalar(select(ScienceSweepPoint).where(ScienceSweepPoint.sweep_id == sweep_id, ScienceSweepPoint.idx == idx))
            if sw is None or point is None or sw.cancel_requested or point.status != "queued":
                return
            point.status = "running"
            point.runner = "local"
            db.commit()
        metrics: dict[str, Any] | None = None
        err: ToolError | None = None
        try:
            metrics = run_tool(tool_id, params, seconds=seconds)["metrics"]
        except ToolError as exc:
            err = exc
        except Exception:  # noqa: BLE001
            log.exception("science sweep point failed")
            err = ToolError("science_tool_failed", "The calculation failed unexpectedly.", "El cálculo falló de forma inesperada.")
        with session_mod.session_factory() as db:
            point = db.scalar(select(ScienceSweepPoint).where(ScienceSweepPoint.sweep_id == sweep_id, ScienceSweepPoint.idx == idx))
            if point is not None:
                finish_point(db, point, metrics=metrics if err is None else None, error=err)

    with ThreadPoolExecutor(max_workers=s.science_sweep_local_parallelism) as pool:
        list(pool.map(one, jobs))
    with session_mod.session_factory() as db:
        sw = db.get(ScienceSweep, sweep_id)
        if sw is not None:
            _refresh_counts(db, sw)
            db.commit()
