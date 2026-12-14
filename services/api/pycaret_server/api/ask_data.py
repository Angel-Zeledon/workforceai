"""Ask your data: plain-language questions answered by our own pandas code.

  GET    /data-sources/{id}/ask/schema          columns, kinds, operators, limits, is a model available
  POST   /data-sources/{id}/ask/run             run a plan written in the query builder (no model)
  POST   /llm/data-sources/{id}/ask             a question: the model plans, we run, the model words it
  GET    /data-sources/{id}/ask/turns           my conversation on this data source (paged)
  DELETE /data-sources/{id}/ask/turns           delete all of it
  DELETE /data-sources/{id}/ask/turns/{turn_id} delete one turn

The model returns a *plan* (see ``ask_data.dsl``), never code. Every plan is
validated against the real columns and run with row, time and memory caps, a
few at a time per process. Any workspace member may use the builder (reading is
not spending); the model route needs a role that can run consultations and is
closed to demo accounts by the ``/llm/`` prefix. Uploaded files and the latest
stored snapshot of a database or link source can be queried. Conversations are
per user and data source and bounded; the model prompts are not stored.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from pycaret_server import bi_security, demo
from pycaret_server.api.llm import _require_llm_caller
from pycaret_server.api.workspaces import _require_access
from pycaret_server.ask_data import dsl, executor
from pycaret_server.ask_data import llm as ask_llm
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.datasources.base import DatasourceDriverError
from pycaret_server.datasources.uploads import UPLOAD_KINDS, local_file, read_upload_bytes
from pycaret_server.db import DataChatTurn, DataSource, Dataset, get_db
from pycaret_server.errors import ApiError
from pycaret_server.llm.language import request_language
from pycaret_server.llm.router import get_router, setting_usable
from pycaret_server.metrics import service as metric_service
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["ask-data"])


class AskRunBody(BaseModel):
    plan: dict[str, Any]


class AskQuestionBody(BaseModel):
    question: str = Field(min_length=1, max_length=ask_llm.MAX_QUESTION_CHARS)


# ------------------------------------------------------------------ helpers


def _data_source(db: Session, user: Any, data_source_id: str) -> DataSource:
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    # A database source's data came through its connection: the same role that may preview it.
    from pycaret_server.api.data_sources import _require_profile_access

    _require_profile_access(user, db, ds, raw=False)
    return ds


def _viewer(db: Session, user: Any, ds: DataSource, view_as: str | None = None) -> bi_security.Viewer:
    """Who is asking: the signed-in member, or (admins only) the member they preview."""
    if view_as:
        return bi_security.viewer_view_as(db, user, ds.workspace_id, view_as)
    return bi_security.viewer_for(db, user, ds.workspace_id)


def _limits(user: Any) -> executor.Limits:
    s = get_settings()
    return executor.Limits(
        max_rows=s.ask_demo_max_rows if demo.is_demo(user) else s.ask_max_rows,
        max_memory_mb=s.ask_max_memory_mb,
        time_limit_s=s.ask_time_limit_seconds,
    )


def _rate_limit(request: Request, user: Any) -> None:
    s = get_settings()
    limit = s.rate_limit_ask_demo if demo.is_demo(user) else s.rate_limit_ask_user
    enforce_limit(request, "ask", user.id, limit, s.rate_limit_ask_window_seconds)


# At most ``ask_concurrency`` queries load or run a frame at once in this process.
_SLOT_LOCK = threading.Lock()
_SLOTS: dict[int, threading.BoundedSemaphore] = {}


@contextmanager
def _slot() -> Iterator[None]:
    s = get_settings()
    with _SLOT_LOCK:
        sem = _SLOTS.setdefault(s.ask_concurrency, threading.BoundedSemaphore(s.ask_concurrency))
    if not sem.acquire(timeout=s.ask_wait_seconds):
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "ask_busy",
            "the server is busy answering other questions, try again in a few seconds",
            headers={"Retry-After": "5"},
        )
    try:
        yield
    finally:
        sem.release()


def _snapshot(db: Session, ds: DataSource) -> Dataset | None:
    from pycaret_server import data_refresh

    snap = data_refresh.active_snapshot(db, ds)
    if snap is None or not snap.snapshot_uri or snap.workspace_id != ds.workspace_id:
        return None
    return snap


def _source_blob(ds: DataSource, db: Session) -> bytes:
    """Bytes of the CSV to query: the upload itself or a database / link source's latest snapshot."""
    if ds.kind in UPLOAD_KINDS:
        return read_upload_bytes(ds.config or {}, workspace_id=ds.workspace_id, db=db)
    snap = _snapshot(db, ds)
    if snap is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "ask_source_unsupported",
            f"{ds.kind} sources can be queried once they have a stored snapshot: refresh the source first",
            kind=ds.kind,
        )
    path = local_file(snap.snapshot_uri)
    if path is not None:
        return path.read_bytes()
    from pycaret_server.storage import get_object_store

    return get_object_store().get_bytes(snap.snapshot_uri)


def _too_large(max_mb: int) -> ApiError:
    return ApiError(
        status.HTTP_413_CONTENT_TOO_LARGE,
        "ask_data_too_large",
        f"the data is too large to query (limit {max_mb} MB in memory)",
        max_mb=max_mb,
    )


def _prepare(
    ds: DataSource, user: Any, db: Session, viewer: bi_security.Viewer
) -> executor.Prepared:
    """Load the frame, limited to the rows ``viewer`` may see. Call inside ``_slot()``.

    Every query path loads through here: the executor refuses a frame row security was not
    applied to (``Prepared.needs_security``), so no route can skip it.
    """
    limits = _limits(user)
    blob = _source_blob(ds, db)
    try:
        cap = executor.rows_allowed(blob, limits)
        df, truncated = executor.read_frame(blob, max_rows=cap)
        del blob
        prepared = executor.prepare(df, truncated=truncated)
        executor.check_memory(prepared.df, limits)
        prepared.needs_security = True
        prepared = executor.restrict(
            prepared, bi_security.resolve(db, viewer, "data_source", ds.id)
        )
    except executor.ExecutionError as exc:
        raise _too_large(int(exc.params.get("max_mb", limits.max_memory_mb))) from exc
    except MemoryError as exc:
        raise _too_large(limits.max_memory_mb) from exc
    except (DatasourceDriverError, ValueError, OSError, ImportError) as exc:
        raise ApiError(
            status.HTTP_410_GONE, "ask_data_unreadable", "the data could not be read"
        ) from exc
    return prepared


def _plan_api_error(exc: dsl.PlanError) -> ApiError:
    path = str(exc.params.get("path", ""))[:80]
    if exc.kind == "unknown_metric":
        metric = str(exc.params.get("metric", ""))[:48]
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "ask_plan_unknown_metric",
            f"{metric!r} is not an approved metric of this data source",
            metric=metric,
        )
    if exc.kind == "unknown_column":
        column = str(exc.params.get("column", ""))[:60]
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "ask_plan_unknown_column",
            f"the column {column!r} is not in the data",
            column=column,
        )
    if exc.kind == "type_mismatch":
        expected = str(exc.params.get("expected", ""))[:20]
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "ask_plan_type_mismatch",
            f"the value at {path} does not fit the column type ({expected})",
            path=path,
            expected=expected,
        )
    if exc.kind == "too_large":
        maximum = exc.params.get("max", 0)
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "ask_plan_too_large",
            f"{path} is over the limit of {maximum}",
            path=path,
            max=maximum,
        )
    if exc.kind == "bad_chart":
        axis = str(exc.params.get("axis", ""))[:2]
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "ask_plan_bad_chart",
            f"the chart does not fit the result (axis {axis})",
            axis=axis,
        )
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "ask_plan_malformed",
        f"the plan is not valid at {path}",
        path=path,
    )


def _metric_info(
    plan: dict, catalog: dict[str, Any], matched: list[Any], missed: list[str] | None
) -> dict[str, Any] | None:
    """Which approved definitions (and versions) an answer used, or that it was ad hoc."""
    aggs = plan.get("aggregations")
    if not aggs:
        return None
    used = [catalog[a["metric"]].info() for a in aggs if a["fn"] == "metric"]
    adhoc = any(a["fn"] != "metric" for a in aggs)
    reason = None
    if adhoc:
        reason = "matched_not_used" if missed else "no_definition"
    return {
        "used": used,
        "adhoc": adhoc,
        "reason": reason,
        "matched": [m.slug for m in matched],
        "defined": len(catalog),
    }


def _run_plan(
    ds: DataSource,
    user: Any,
    db: Session,
    raw_plan: dict,
    catalog: dict[str, Any] | None = None,
    viewer: bi_security.Viewer | None = None,
) -> tuple[dict, dict]:
    """Validate ``raw_plan`` on the real frame and run it; returns ``(plan, result)``."""
    catalog = catalog if catalog is not None else metric_service.load_catalog(db, ds.workspace_id, ds.id)
    viewer = viewer or _viewer(db, user, ds)
    with _slot():
        prepared = _prepare(ds, user, db, viewer)
        try:
            plan = dsl.validate_plan(
                raw_plan, prepared.columns, {k: v.name for k, v in catalog.items()}
            )
        except dsl.PlanError as exc:
            raise _plan_api_error(exc) from exc
        try:
            result = executor.execute(prepared, plan, _limits(user), catalog).as_dict()
        except executor.ExecutionError as exc:
            if exc.kind == "time":
                seconds = exc.params.get("seconds", 0)
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "ask_time_exceeded",
                    f"the question took longer than {seconds} seconds",
                    seconds=seconds,
                ) from exc
            if exc.kind == "too_large":
                raise _too_large(get_settings().ask_max_memory_mb) from exc
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "ask_query_failed",
                "this question cannot be computed on this data; change a filter or a column",
            ) from exc
        except MemoryError as exc:
            raise _too_large(get_settings().ask_max_memory_mb) from exc
    return plan, result


# Column summaries per data source, reused for ``ask_schema_cache_seconds``.
_SCHEMA_CACHE: dict[tuple[str, bool, str], tuple[tuple, float, dict[str, Any]]] = {}
_SCHEMA_LOCK = threading.Lock()
_SCHEMA_CACHE_MAX = 128


def _version_token(ds: DataSource, db: Session) -> tuple:
    if ds.kind in UPLOAD_KINDS:
        cfg = ds.config or {}
        return ("upload", cfg.get("sha256"), cfg.get("path") or cfg.get("uri"), str(ds.updated_at))
    snap = _snapshot(db, ds)
    return ("snapshot", snap.id if snap else None, snap.snapshot_uri if snap else None)


def _schema(
    ds: DataSource, user: Any, db: Session, viewer: bi_security.Viewer | None = None
) -> dict[str, Any]:
    """Column facts of the data source, from the cache while its version is unchanged.

    Computed on the rows the viewer may see (min / max / samples / counts never leak a hidden
    row); the cache is keyed by the viewer's filter so two viewers never share an entry.
    """
    viewer = viewer or _viewer(db, user, ds)
    rs = bi_security.resolve(db, viewer, "data_source", ds.id)  # closed: raises when refused
    ttl = get_settings().ask_schema_cache_seconds
    key = (ds.id, demo.is_demo(user), rs.fingerprint if rs else "")
    token = _version_token(ds, db)
    now = time.monotonic()
    if ttl:
        with _SCHEMA_LOCK:
            hit = _SCHEMA_CACHE.get(key)
        if hit is not None and hit[0] == token and hit[1] > now:
            return hit[2]
    with _slot():
        prepared = _prepare(ds, user, db, viewer)
        payload = {
            "rows": prepared.total_rows,
            "truncated": prepared.truncated,
            "columns": executor.column_facts(prepared),
            "max_rows_read": _limits(user).max_rows,
        }
    if ttl:
        with _SCHEMA_LOCK:
            if len(_SCHEMA_CACHE) >= _SCHEMA_CACHE_MAX:
                _SCHEMA_CACHE.pop(next(iter(_SCHEMA_CACHE)))
            _SCHEMA_CACHE[key] = (token, now + ttl, payload)
    return payload


def _serialise(t: DataChatTurn) -> dict[str, Any]:
    figure = None
    if t.plan and t.result:
        try:
            figure = executor.build_figure(t.plan, t.result)
        except Exception:  # noqa: BLE001 - the table alone is still the answer
            figure = None
    return {
        "id": t.id,
        "created_at": t.created_at,
        "source": t.source,
        "question": t.question,
        "plan": t.plan,
        "result": t.result,
        "summary": t.summary,
        "model": t.model,
        "error_code": t.error_code,
        "metric_info": t.metric_info,
        "figure": figure,
    }


def _prune(db: Session, ds_id: str, user_id: str) -> None:
    s = get_settings()
    per_source = db.scalars(
        select(DataChatTurn.id)
        .where(DataChatTurn.data_source_id == ds_id, DataChatTurn.user_id == user_id)
        .order_by(DataChatTurn.created_at.desc(), DataChatTurn.id.desc())
        .offset(s.ask_history_max)
    ).all()
    overall = db.scalars(
        select(DataChatTurn.id)
        .where(DataChatTurn.user_id == user_id)
        .order_by(DataChatTurn.created_at.desc(), DataChatTurn.id.desc())
        .offset(s.ask_history_user_max)
    ).all()
    old = set(per_source) | set(overall)
    if old:
        db.execute(delete(DataChatTurn).where(DataChatTurn.id.in_(old)))
        db.commit()


def _store(db: Session, ds: DataSource, user: Any, **values: Any) -> DataChatTurn:
    turn = DataChatTurn(
        workspace_id=ds.workspace_id, data_source_id=ds.id, user_id=user.id, **values
    )
    db.add(turn)
    db.commit()
    _prune(db, ds.id, user.id)
    db.refresh(turn)
    return turn


def _models_over(db: Session, ds: DataSource) -> list[dict[str, str]]:
    """Semantic models that read this data source: the UI offers asking through them (joins, measures)."""
    try:
        from pycaret_server.semantic import service as sem

        out = []
        for m in sem.active_models(db, ds.workspace_id):
            v = sem.version(db, m)
            if v is not None and any(e["data_source_id"] == ds.id for e in v.spec["entities"]):
                out.append({"id": m.id, "name": m.name})
        return out[:20]
    except Exception:  # noqa: BLE001 - a hint, never a reason to fail the schema call
        return []


def llm_available(db: Session, workspace_id: str) -> bool:
    """A usable model: enabled with a key, or a local / self-hosted endpoint that needs none."""
    return setting_usable(get_router().get_active_setting(db, workspace_id))


# ------------------------------------------------------------------- routes


@router.get("/data-sources/{data_source_id}/ask/schema")
def ask_schema(
    data_source_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    view_as: str | None = None,
) -> dict[str, Any]:
    """What a plan may use on this data source: columns with kinds, operators, limits.

    ``llm_available`` says whether a model can take questions; without one the
    panel offers the guided builder, which sends plans to ``/ask/run``.
    """
    ds = _data_source(db, user, data_source_id)
    _rate_limit(request, user)
    viewer = _viewer(db, user, ds, view_as)
    facts = _schema(ds, user, db, viewer)
    return {
        "rows": facts["rows"],
        "truncated": facts["truncated"],
        "columns": [
            {k: v for k, v in f.items() if k in ("name", "kind", "distinct", "min", "max", "samples")}
            for f in facts["columns"]
        ],
        "operators": {k: list(v) for k, v in dsl.OPS_BY_KIND.items()},
        "functions": list(dsl.FUNCTIONS),
        "date_parts": list(dsl.DATE_PARTS),
        "chart_types": list(dsl.CHART_TYPES),
        "limits": {
            "max_filters": dsl.MAX_FILTERS,
            "max_group_by": dsl.MAX_GROUP_BY,
            "max_aggregations": dsl.MAX_AGGREGATIONS,
            "max_rows": dsl.MAX_LIMIT,
            "default_rows": dsl.DEFAULT_LIMIT,
            "max_question_chars": ask_llm.MAX_QUESTION_CHARS,
            "max_rows_read": facts["max_rows_read"],
        },
        "llm_available": llm_available(db, ds.workspace_id) and not demo.is_demo(user),
        "semantic_models": _models_over(db, ds),
        "metrics": [
            {
                "slug": m.slug,
                "name": m.name,
                "version": m.version,
                "unit": m.spec.get("unit"),
                "currency": m.spec.get("currency"),
                "approved_by": m.approved_by,
            }
            for m in metric_service.load_catalog(db, ds.workspace_id, ds.id).values()
        ],
    }


@router.post("/data-sources/{data_source_id}/ask/run")
def ask_run(
    data_source_id: str,
    body: AskRunBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    view_as: str | None = None,
) -> dict[str, Any]:
    """Validate and run a plan from the query builder. No model is called.

    Row security applies inside the executor. An admin may pass ``view_as=<user id>`` to see
    exactly what that member sees; such a preview is not stored in the conversation.
    """
    ds = _data_source(db, user, data_source_id)
    _rate_limit(request, user)
    catalog = metric_service.load_catalog(db, ds.workspace_id, ds.id)
    viewer = _viewer(db, user, ds, view_as)
    plan, result = _run_plan(ds, user, db, body.plan, catalog, viewer)
    if view_as:
        return {
            "id": None,
            "source": "builder",
            "plan": plan,
            "result": result,
            "metric_info": _metric_info(plan, catalog, [], None),
            "figure": executor.build_figure(plan, result),
            "view_as": view_as,
        }
    turn = _store(
        db,
        ds,
        user,
        source="builder",
        plan=plan,
        result=result,
        metric_info=_metric_info(plan, catalog, [], None),
    )
    return _serialise(turn)


@router.post("/llm/data-sources/{data_source_id}/ask")
def ask_question(
    data_source_id: str,
    body: AskQuestionBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Answer a question: the model plans, our code runs it, the model words the result."""
    ds = _data_source(db, user, data_source_id)
    question = " ".join(body.question.split())
    if not question:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ask_question_empty", "ask something")
    _require_llm_caller(request, user, db, ds.workspace_id)
    _rate_limit(request, user)
    if not llm_available(db, ds.workspace_id):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "ask_llm_unavailable",
            "no AI model is set up for this workspace; use the query builder",
        )
    settings = get_settings()

    def charge_workspace() -> None:
        enforce_limit(request, "ask_ws_day", ds.workspace_id, settings.ask_llm_daily_workspace, 86400)

    def charge_call() -> None:
        # A retry or the summary is one more paid call: it counts like the first.
        enforce_limit(
            request,
            "llm",
            user.id,
            settings.rate_limit_llm_user,
            settings.rate_limit_llm_window_seconds,
        )
        charge_workspace()

    charge_workspace()
    viewer = _viewer(db, user, ds)
    facts = _schema(ds, user, db, viewer)
    columns = [dsl.Column(f["name"], f["kind"]) for f in facts["columns"]]
    language = request_language(request)
    catalog = metric_service.load_catalog(db, ds.workspace_id, ds.id)
    matched = metric_service.match_words(question, catalog)
    try:
        answer = ask_llm.ask_for_plan(
            db,
            workspace_id=ds.workspace_id,
            user_id=user.id,
            question=question,
            columns=columns,
            facts=facts["columns"],
            rows=facts["rows"],
            language=language,
            charge=charge_call,
            metric_names={k: v.name for k, v in catalog.items()},
            metric_context=metric_service.prompt_context(catalog) if catalog else None,
            required_metrics=[m.slug for m in matched],
        )
    except ask_llm.AskLLMError as exc:
        if exc.kind == "unanswerable":
            turn = _store(
                db,
                ds,
                user,
                source="llm",
                question=question,
                error_code="ask_unanswerable",
                summary=ask_llm.clean_summary(str(exc)),
            )
            return _serialise(turn)
        if exc.kind == "unavailable":
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "ask_llm_unavailable",
                "no AI model is set up for this workspace; use the query builder",
            ) from exc
        if exc.kind == "unusable":
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "ask_llm_unusable",
                "the AI model did not return a plan we can run; rephrase or use the query builder",
            ) from exc
        raise ApiError(
            status.HTTP_502_BAD_GATEWAY, "ask_llm_failed", "the AI model call failed"
        ) from exc
    plan, result = _run_plan(ds, user, db, answer.plan, catalog, viewer)
    summary = ask_llm.ask_for_summary(
        db,
        workspace_id=ds.workspace_id,
        user_id=user.id,
        question=question,
        plan=plan,
        result=result,
        language=language,
        charge=charge_call,
    )
    turn = _store(
        db,
        ds,
        user,
        source="llm",
        question=question,
        plan=plan,
        result=result,
        summary=summary,
        model=answer.model,
        metric_info=_metric_info(plan, catalog, matched, answer.missed),
    )
    return _serialise(turn)


@router.get("/data-sources/{data_source_id}/ask/turns")
def list_turns(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: int = 20,
    before: str | None = None,
) -> list[dict[str, Any]]:
    """My conversation on this data source, oldest first.

    The newest ``limit`` turns (at most ``ask_history_max``); pass ``before=<turn id>`` for the
    page of turns older than that one.
    """
    ds = _data_source(db, user, data_source_id)
    stmt = select(DataChatTurn).where(
        DataChatTurn.data_source_id == ds.id, DataChatTurn.user_id == user.id
    )
    if before:
        anchor = db.get(DataChatTurn, before)
        if anchor is not None and anchor.user_id == user.id and anchor.data_source_id == ds.id:
            stmt = stmt.where(DataChatTurn.created_at < anchor.created_at)
    cap = get_settings().ask_history_max
    rows = db.scalars(
        stmt.order_by(DataChatTurn.created_at.desc(), DataChatTurn.id.desc()).limit(
            max(1, min(limit, cap))
        )
    ).all()
    return [_serialise(t) for t in reversed(rows)]


@router.delete("/data-sources/{data_source_id}/ask/turns", status_code=status.HTTP_204_NO_CONTENT)
def clear_turns(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    ds = _data_source(db, user, data_source_id)
    db.execute(
        delete(DataChatTurn).where(
            DataChatTurn.data_source_id == ds.id, DataChatTurn.user_id == user.id
        )
    )
    db.commit()


@router.delete(
    "/data-sources/{data_source_id}/ask/turns/{turn_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_turn(
    data_source_id: str,
    turn_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    ds = _data_source(db, user, data_source_id)
    turn = db.get(DataChatTurn, turn_id)
    if turn is None or turn.user_id != user.id or turn.data_source_id != ds.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "ask_turn_not_found", "that question was not found")
    db.delete(turn)
    db.commit()

