"""Ask your data: plain-language questions answered by our own pandas code.

  GET    /data-sources/{id}/ask/schema          columns, kinds, operators, limits, is a model available
  POST   /data-sources/{id}/ask/run             run a plan written in the query builder (no model)
  POST   /llm/data-sources/{id}/ask             a question: the model plans, we run, the model words it
  GET    /data-sources/{id}/ask/turns           my conversation on this data source
  DELETE /data-sources/{id}/ask/turns           delete all of it
  DELETE /data-sources/{id}/ask/turns/{turn_id} delete one turn

The model returns a *plan* (see ``ask_data.dsl``), never code. Every plan is
validated against the real columns and run with row, time and memory caps. Any
workspace member may use the builder (reading is not spending); the model route
needs a role that can run consultations and is closed to demo accounts by the
``/llm/`` prefix. Conversations are per user and data source and bounded.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.api.llm import _require_llm_caller
from pycaret_server.api.workspaces import _require_access
from pycaret_server.ask_data import dsl, executor
from pycaret_server.ask_data import llm as ask_llm
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.datasources.base import DatasourceDriverError
from pycaret_server.datasources.uploads import UPLOAD_KINDS, read_upload_bytes, upload_uri
from pycaret_server.db import DataChatTurn, DataSource, get_db
from pycaret_server.errors import ApiError
from pycaret_server.llm.language import request_language
from pycaret_server.llm.router import get_router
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
    _require_access(user, db, ds.workspace_id)
    return ds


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


def _prepare(ds: DataSource, user: Any, db: Session) -> executor.Prepared:
    if ds.kind not in UPLOAD_KINDS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "ask_source_unsupported",
            f"questions work on uploaded files, not on {ds.kind} sources",
            kind=ds.kind,
        )
    limits = _limits(user)
    cfg = ds.config or {}
    uri = upload_uri(cfg) or ""
    try:
        blob = read_upload_bytes(cfg, workspace_id=ds.workspace_id, db=db)
        df, truncated = executor.read_frame(blob, parquet=uri.endswith(".parquet"), max_rows=limits.max_rows)
        prepared = executor.prepare(df, truncated=truncated)
    except (DatasourceDriverError, ValueError, OSError, ImportError) as exc:
        raise ApiError(
            status.HTTP_410_GONE, "ask_data_unreadable", "the data could not be read"
        ) from exc
    try:
        executor.check_memory(prepared.df, limits)
    except executor.ExecutionError as exc:
        max_mb = int(exc.params.get("max_mb", limits.max_memory_mb))
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "ask_data_too_large",
            f"the data is too large to query (limit {max_mb} MB in memory)",
            max_mb=max_mb,
        ) from exc
    return prepared


def _plan_api_error(exc: dsl.PlanError) -> ApiError:
    path = str(exc.params.get("path", ""))[:80]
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


def _run(prepared: executor.Prepared, plan: dict, user: Any) -> dict[str, Any]:
    try:
        return executor.execute(prepared, plan, _limits(user)).as_dict()
    except executor.ExecutionError as exc:
        if exc.kind == "time":
            seconds = exc.params.get("seconds", 0)
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "ask_time_exceeded",
                f"the question took longer than {seconds} seconds",
                seconds=seconds,
            ) from exc
        max_mb = get_settings().ask_max_memory_mb
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "ask_data_too_large",
            f"the data is too large to query (limit {max_mb} MB in memory)",
            max_mb=max_mb,
        ) from exc


def _serialise(t: DataChatTurn) -> dict[str, Any]:
    figure = None
    if t.plan and t.result:
        try:
            figure = executor.build_figure(t.plan, t.result)
        except Exception:  # noqa: BLE001 — the table alone is still the answer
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
        "figure": figure,
    }


def _store(
    db: Session, ds: DataSource, user: Any, *, commit_values: dict[str, Any]
) -> DataChatTurn:
    turn = DataChatTurn(
        workspace_id=ds.workspace_id, data_source_id=ds.id, user_id=user.id, **commit_values
    )
    db.add(turn)
    db.commit()
    keep = get_settings().ask_history_max
    old = db.scalars(
        select(DataChatTurn.id)
        .where(DataChatTurn.data_source_id == ds.id, DataChatTurn.user_id == user.id)
        .order_by(DataChatTurn.created_at.desc(), DataChatTurn.id.desc())
        .offset(keep)
    ).all()
    if old:
        db.execute(delete(DataChatTurn).where(DataChatTurn.id.in_(old)))
        db.commit()
    db.refresh(turn)
    return turn


def llm_available(db: Session, workspace_id: str) -> bool:
    row = get_router().get_active_setting(db, workspace_id)
    return bool(row is not None and row.api_key_encrypted)


# ------------------------------------------------------------------- routes


@router.get("/data-sources/{data_source_id}/ask/schema")
def ask_schema(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """What a plan may use on this data source: columns with kinds, operators, limits.

    ``llm_available`` says whether a model can take questions; without one the
    panel offers the guided builder, which sends plans to ``/ask/run``.
    """
    ds = _data_source(db, user, data_source_id)
    prepared = _prepare(ds, user, db)
    limits = _limits(user)
    facts = executor.column_facts(prepared)
    return {
        "rows": prepared.total_rows,
        "truncated": prepared.truncated,
        "columns": [
            {k: v for k, v in f.items() if k in ("name", "kind", "distinct", "min", "max", "samples")}
            for f in facts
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
            "max_rows_read": limits.max_rows,
        },
        "llm_available": llm_available(db, ds.workspace_id) and not demo.is_demo(user),
    }


@router.post("/data-sources/{data_source_id}/ask/run")
def ask_run(
    data_source_id: str,
    body: AskRunBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Validate and run a plan from the query builder. No model is called."""
    ds = _data_source(db, user, data_source_id)
    _rate_limit(request, user)
    prepared = _prepare(ds, user, db)
    try:
        plan = dsl.validate_plan(body.plan, prepared.columns)
    except dsl.PlanError as exc:
        raise _plan_api_error(exc) from exc
    result = _run(prepared, plan, user)
    turn = _store(db, ds, user, commit_values={"source": "builder", "plan": plan, "result": result})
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
    prepared = _prepare(ds, user, db)
    language = request_language(request)
    try:
        answer = ask_llm.ask_for_plan(
            db,
            workspace_id=ds.workspace_id,
            user_id=user.id,
            question=question,
            prepared=prepared,
            language=language,
        )
    except ask_llm.AskLLMError as exc:
        if exc.kind == "unanswerable":
            turn = _store(
                db,
                ds,
                user,
                commit_values={
                    "source": "llm",
                    "question": question,
                    "error_code": "ask_unanswerable",
                    "summary": ask_llm.clean_summary(str(exc)),
                },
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
    result = _run(prepared, answer.plan, user)
    summary = ask_llm.ask_for_summary(
        db,
        workspace_id=ds.workspace_id,
        user_id=user.id,
        question=question,
        plan=answer.plan,
        result=result,
        language=language,
    )
    turn = _store(
        db,
        ds,
        user,
        commit_values={
            "source": "llm",
            "question": question,
            "plan": answer.plan,
            "result": result,
            "summary": summary,
            "model": answer.model,
        },
    )
    return _serialise(turn)


@router.get("/data-sources/{data_source_id}/ask/turns")
def list_turns(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict[str, Any]]:
    """My conversation on this data source, oldest first."""
    ds = _data_source(db, user, data_source_id)
    rows = db.scalars(
        select(DataChatTurn)
        .where(DataChatTurn.data_source_id == ds.id, DataChatTurn.user_id == user.id)
        .order_by(DataChatTurn.created_at.desc(), DataChatTurn.id.desc())
        .limit(get_settings().ask_history_max)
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

