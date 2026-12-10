"""Responsible AI for a trained model: explanations, PDP / ICE, error analysis, counterfactuals, scorecard.

  GET  /runs/{run}/trials/{trial}/rai                    overview: inputs, data balance, fairness, uplift note, monitoring
  POST /runs/{run}/trials/{trial}/rai/explain            Shapley values of rows (or holdout sample rows)
  POST /runs/{run}/trials/{trial}/rai/pdp                partial dependence + ICE of one input (or a 2-input grid)
  GET  /runs/{run}/trials/{trial}/rai/importance         global importance (mean |Shapley|), any model
  POST /runs/{run}/trials/{trial}/rai/error-analysis     cohorts where the model fails most + heatmap
  POST /runs/{run}/trials/{trial}/rai/counterfactuals    nearest feasible changes that reach a goal
  GET  /runs/{run}/trials/{trial}/rai/scorecard.json     everything the scorecard shows
  GET  /runs/{run}/trials/{trial}/rai/scorecard.pdf      the scorecard as a PDF (en / es)

The what-if explorer gains ``/whatif/explain`` and ``/whatif/counterfactuals`` on both the model
page (``/runs/{run}/trials/{trial}/whatif``) and a deployment (``/deployments/{id}/whatif``).

Access is the one for viewing the model (or a member of the deployment's workspace). Work runs off
the event loop, bounded by ``explain_max_evals`` rows scored and ``explain_max_seconds``; heavy
calls are rate limited per user (less for demo accounts). Nothing here is written to the database
except the daily count of explained rows.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import Deployment, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.xai.shapley import ExplainError

router = APIRouter(tags=["responsible-ai"])

MAX_SCORECARD_BYTES = 2_000_000
_IMP_TTL = 600
_IMP_SIZE = 16
_imp_cache: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
_imp_lock = threading.Lock()


def clear_cache() -> None:
    with _imp_lock:
        _imp_cache.clear()


def _limit(request: Request, user: Any) -> None:
    s = get_settings()
    limit = s.rate_limit_rai_demo if demo.is_demo(user) else s.rate_limit_rai
    enforce_limit(request, "rai", str(user.id), limit, s.rate_limit_rai_window_seconds)


def _err(exc: ExplainError) -> ApiError:
    from pycaret_server.xai.service import as_api_error

    return as_api_error(exc)


def _trial(run_id: str, trial_id: str, user: Any, db: Session) -> tuple[Any, Any]:
    from pycaret_server.api.runs import _trial_access

    return _trial_access(run_id, trial_id, user, db, "viewer")


def _deployment(deployment_id: str, user: Any, db: Session, request: Request) -> Deployment:
    from pycaret_server.api.deployments import _get_internal_deployment, _key_workspace_mismatch
    from pycaret_server.api.workspaces import _require_access

    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    if _key_workspace_mismatch(request, db, d.workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "this_api_key_is_bound_to_another",
            "this API key is bound to another workspace",
        )
    return d


def _trial_md(run: Any, trial: Any, db: Session) -> Any:
    from pycaret_server.rai.service import trial_model_data

    return trial_model_data(run, trial, db)


def _int(payload: dict, key: str, default: int, lo: int, hi: int) -> int:
    v = payload.get(key, default)
    if v is None:
        return default
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "rai_bad_parameter",
            f"{key} must be a whole number from {lo} to {hi}",
            key=key,
            min=lo,
            max=hi,
        )
    return v


def _cls(payload: dict) -> str | None:
    v = payload.get("class")
    return None if v is None else str(v)


# ───────────────────────────────────────────────────────────── shared handlers


def _explain(md: Any, db: Session, workspace_id: str | None, payload: dict) -> dict[str, Any]:
    from pycaret_server.billing.account_limits import require_explained_rows
    from pycaret_server.whatif.engine import coerce_row
    from pycaret_server.xai import service as XS

    s = get_settings()
    rows = payload.get("rows")
    idx = payload.get("sample_indexes")
    if rows is None and isinstance(idx, list):
        if (
            not idx
            or len(idx) > s.explain_max_rows
            or not all(
                isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(md.X) for i in idx
            )
        ):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "explain_too_many_rows",
                f"1 to {s.explain_max_rows} rows (or holdout row numbers) per call",
                max=s.explain_max_rows,
            )
        rows = [{f: v for f, v in zip(md.features, md.values()[i], strict=True)} for i in idx]
    if not isinstance(rows, list) or not rows or len(rows) > s.explain_max_rows:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "explain_too_many_rows",
            f"1 to {s.explain_max_rows} rows (or holdout row numbers) per call",
            max=s.explain_max_rows,
        )
    coerced = [coerce_row(md.ctx, r) for r in rows]
    if workspace_id is not None:
        require_explained_rows(db, workspace_id, len(coerced))
        db.commit()
    top = payload.get("top")
    top = top if isinstance(top, int) and not isinstance(top, bool) and 1 <= top <= 200 else None
    try:
        items = XS.explain_dicts(
            md, coerced, cls=_cls(payload), method=payload.get("method") or "auto", top=top
        )
    except ExplainError as exc:
        raise _err(exc) from exc
    for it, row in zip(items, coerced, strict=True):
        it["row"] = {k: _clean(v) for k, v in row.items()}
    return {"task": md.task, "classes": md.ctx.classes, "explanations": XS.public(items)}


def _clean(v: Any) -> Any:
    from pycaret_server.whatif.engine import _clean as c

    return c(v)


def _workspace_of_run(db: Session, run: Any) -> str | None:
    from pycaret_server.agency.core import project_of_run

    try:
        p = project_of_run(db, run.id)
        return p.workspace_id if p is not None else None
    except Exception:  # noqa: BLE001 - no workspace: no daily count
        return None


def _importance(md: Any, cls: str | None, method: str) -> dict[str, Any]:
    from pycaret_server.xai.pdp import global_importance
    from pycaret_server.xai.service import budget

    key = f"{md.key}|{cls}|{method}"
    with _imp_lock:
        hit = _imp_cache.get(key)
        if hit and time.monotonic() - hit[0] < _IMP_TTL:
            return hit[1]
    try:
        res = global_importance(md, cls=cls, budget=budget(), method=method)
    except ExplainError as exc:
        raise _err(exc) from exc
    with _imp_lock:
        _imp_cache[key] = (time.monotonic(), res)
        while len(_imp_cache) > _IMP_SIZE:
            _imp_cache.popitem(last=False)
    return res


def _pdp(md: Any, payload: dict) -> dict[str, Any]:
    from pycaret_server.xai.pdp import partial_dependence, partial_dependence_2d
    from pycaret_server.xai.service import budget

    try:
        if payload.get("feature2") is not None:
            return partial_dependence_2d(
                md,
                payload.get("feature"),
                payload.get("feature2"),
                cls=_cls(payload),
                grid_points=_int(payload, "grid_points", 10, 2, 12),
                budget=budget(),
            )
        return partial_dependence(
            md,
            payload.get("feature"),
            cls=_cls(payload),
            grid_points=_int(payload, "grid_points", 20, 2, 40),
            ice_rows=_int(payload, "ice_rows", 30, 0, 50),
            centered=bool(payload.get("centered", False)),
            budget=budget(),
        )
    except ExplainError as exc:
        raise _err(exc) from exc


def _error_analysis(md: Any, payload: dict) -> dict[str, Any]:
    from pycaret_server.rai.error_analysis import analyze
    from pycaret_server.xai.service import budget

    feats = payload.get("features")
    if feats is not None and (
        not isinstance(feats, list) or not all(isinstance(f, str) for f in feats)
    ):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "rai_bad_parameter",
            "features must be a list of input names",
            key="features",
            min=1,
            max=len(md.features),
        )
    thr = payload.get("error_threshold")
    if thr is not None and (isinstance(thr, bool) or not isinstance(thr, (int, float)) or thr < 0):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "rai_bad_parameter",
            "error_threshold must be a number of 0 or more",
            key="error_threshold",
            min=0,
            max="-",
        )
    try:
        return analyze(
            md,
            budget=budget(),
            max_depth=_int(payload, "max_depth", 3, 1, 4),
            min_leaf_rows=payload.get("min_leaf_rows")
            and _int(payload, "min_leaf_rows", 20, 5, 5000),
            features=feats,
            error_threshold=float(thr) if thr is not None else None,
            heat_x=payload.get("heat_x"),
            heat_y=payload.get("heat_y"),
        )
    except ExplainError as exc:
        raise _err(exc) from exc


def _counterfactuals(md: Any, payload: dict) -> dict[str, Any]:
    from pycaret_server.rai.counterfactuals import search
    from pycaret_server.whatif.engine import coerce_row, parse_goal

    s = get_settings()
    row = coerce_row(md.ctx, payload.get("row"))
    goal = parse_goal(md.ctx, payload.get("goal"))
    try:
        return search(
            md,
            row,
            goal,
            immutable=payload.get("immutable"),
            ranges=payload.get("ranges"),
            max_changes=_int(payload, "max_changes", 3, 1, 5),
            count=_int(payload, "count", 3, 1, 5),
            max_seconds=s.whatif_search_seconds,
            max_evals=s.whatif_search_max_evals,
        )
    except ExplainError as exc:
        raise _err(exc) from exc


# ───────────────────────────────────────────────────────────── trial routes

_R = "/runs/{run_id}/trials/{trial_id}/rai"


@router.get(_R, summary="Responsible AI overview of a model")
async def rai_overview(
    run_id: str,
    trial_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Inputs (which may change in a counterfactual), holdout size, data balance, fairness summary,
    treatment-effect note (when the data has an action column) and the production monitoring snapshot."""
    from pycaret_server.rai.service import overview

    run, trial = _trial(run_id, trial_id, user, db)

    def work() -> dict[str, Any]:
        md = _trial_md(run, trial, db)
        return overview(run, trial, db, md)

    return await run_in_threadpool(work)


@router.post(_R + "/explain", summary="Explain rows of a model (Shapley values)")
async def rai_explain(
    run_id: str,
    trial_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Body ``{"rows": [...]}`` or ``{"sample_indexes": [holdout row numbers]}``, optional ``class``,
    ``method`` (auto, kernel, permutation, tree) and ``top``. ``base_value + sum(contributions) = value``."""
    run, trial = _trial(run_id, trial_id, user, db)
    _limit(request, user)

    def work() -> dict[str, Any]:
        md = _trial_md(run, trial, db)
        return _explain(md, db, _workspace_of_run(db, run), payload)

    return await run_in_threadpool(work)


@router.post(_R + "/pdp", summary="Partial dependence and ICE of an input")
async def rai_pdp(
    run_id: str,
    trial_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Body ``{"feature", "class"?, "grid_points"? (2-40), "ice_rows"? (0-50), "centered"?}``; with
    ``feature2`` a 2-input grid (up to 12 x 12)."""
    run, trial = _trial(run_id, trial_id, user, db)
    _limit(request, user)
    return await run_in_threadpool(lambda: _pdp(_trial_md(run, trial, db), payload))


@router.get(_R + "/importance", summary="Global importance of the inputs (any model)")
async def rai_importance(
    run_id: str,
    trial_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    class_: str | None = Query(None, alias="class"),
    method: str = Query("auto", pattern="^(auto|kernel|permutation|tree)$"),
) -> dict[str, Any]:
    """Mean absolute Shapley value per input over a holdout sample (cached for 10 minutes)."""
    run, trial = _trial(run_id, trial_id, user, db)
    _limit(request, user)
    return await run_in_threadpool(lambda: _importance(_trial_md(run, trial, db), class_, method))


@router.post(_R + "/error-analysis", summary="Find the cohorts where the model fails most")
async def rai_error_analysis(
    run_id: str,
    trial_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Body ``{"max_depth"? (1-4), "min_leaf_rows"?, "features"?, "error_threshold"? (regression),
    "heat_x"?, "heat_y"?}``: a shallow tree over the holdout errors, cohorts sorted by error rate,
    and an error-rate heatmap for one or two inputs."""
    run, trial = _trial(run_id, trial_id, user, db)
    _limit(request, user)
    return await run_in_threadpool(lambda: _error_analysis(_trial_md(run, trial, db), payload))


@router.post(_R + "/counterfactuals", summary="Counterfactual examples for a row")
async def rai_counterfactuals(
    run_id: str,
    trial_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Body ``{"row", "goal", "immutable"?: [inputs], "ranges"?: {input: {min, max} | {choices}},
    "max_changes"? (1-5), "count"? (1-5)}``. Protected and id-like inputs never change."""
    run, trial = _trial(run_id, trial_id, user, db)
    _limit(request, user)
    return await run_in_threadpool(lambda: _counterfactuals(_trial_md(run, trial, db), payload))


def _facts(run: Any, trial: Any, db: Session) -> dict[str, Any]:
    from pycaret_server.rai.service import scorecard_facts
    from pycaret_server.xai.service import budget

    md = _trial_md(run, trial, db)
    try:
        imp = _importance(md, None, "auto")
    except ApiError:
        imp = None
    try:
        return scorecard_facts(run, trial, db, md, budget(), importance=imp)
    except ExplainError as exc:
        raise _err(exc) from exc


@router.get(_R + "/scorecard.json", summary="Responsible AI scorecard (JSON)")
async def rai_scorecard_json(
    run_id: str,
    trial_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Performance, fairness, explanations, error analysis, data balance, monitoring, treatment-effect
    note and what was not assessed."""
    run, trial = _trial(run_id, trial_id, user, db)
    _limit(request, user)
    return await run_in_threadpool(lambda: _facts(run, trial, db))


@router.get(_R + "/scorecard.pdf", summary="Responsible AI scorecard (PDF)")
async def rai_scorecard_pdf(
    run_id: str,
    trial_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    lang: Annotated[str, Query(pattern="^(es|en)$")] = "es",
) -> Response:
    """The scorecard as a short PDF, fixed templates (no LLM)."""
    from pycaret_server.rai.scorecard import render

    run, trial = _trial(run_id, trial_id, user, db)
    _limit(request, user)
    facts = await run_in_threadpool(lambda: _facts(run, trial, db))
    pdf = render(facts, lang, get_settings().app_name)
    if len(pdf) > MAX_SCORECARD_BYTES:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE, "report_too_large", "the report is too large"
        )
    stem = (
        "".join(c if c.isalnum() or c in "-_" else "_" for c in (trial.model_id or "")) or "model"
    )
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{stem}_rai_scorecard_{lang}.pdf"'},
    )


# ───────────────────────────────────────────────────────────── what-if extension

_T = "/runs/{run_id}/trials/{trial_id}/whatif"
_D = "/deployments/{deployment_id}/whatif"


def _whatif_explain(
    md: Any, db: Session, workspace_id: str | None, payload: dict
) -> dict[str, Any]:
    body = {k: payload.get(k) for k in ("class", "method", "top")}
    body["rows"] = [payload.get("row") if isinstance(payload.get("row"), dict) else {}]
    out = _explain(md, db, workspace_id, body)
    return out["explanations"][0] | {"task": out["task"]}


@router.post(_T + "/explain", summary="What-if: why the model gives this answer")
async def trial_whatif_explain(
    run_id: str,
    trial_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Body ``{"row", "class"?}``: Shapley values of the current what-if row."""
    run, trial = _trial(run_id, trial_id, user, db)
    _limit(request, user)
    return await run_in_threadpool(
        lambda: _whatif_explain(_trial_md(run, trial, db), db, _workspace_of_run(db, run), payload)
    )


@router.post(_T + "/counterfactuals", summary="What-if: counterfactual examples")
async def trial_whatif_counterfactuals(
    run_id: str,
    trial_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Same body as ``/rai/counterfactuals``."""
    run, trial = _trial(run_id, trial_id, user, db)
    _limit(request, user)
    return await run_in_threadpool(lambda: _counterfactuals(_trial_md(run, trial, db), payload))


@router.post(_D + "/explain", summary="What-if (deployment): why the model gives this answer")
async def deployment_whatif_explain(
    deployment_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Body ``{"row", "class"?}``. Nothing is logged."""
    from pycaret_server.rai.service import deployment_model_data

    d = _deployment(deployment_id, user, db, request)
    _limit(request, user)
    return await run_in_threadpool(
        lambda: _whatif_explain(deployment_model_data(db, d), db, d.workspace_id, payload)
    )


@router.post(_D + "/counterfactuals", summary="What-if (deployment): counterfactual examples")
async def deployment_whatif_counterfactuals(
    deployment_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Same body as the model-page route."""
    from pycaret_server.rai.service import deployment_model_data

    d = _deployment(deployment_id, user, db, request)
    _limit(request, user)
    return await run_in_threadpool(lambda: _counterfactuals(deployment_model_data(db, d), payload))
