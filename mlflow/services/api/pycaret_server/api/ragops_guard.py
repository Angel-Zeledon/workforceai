"""Guardrails of an LLM gateway endpoint: PII, toxicity and jailbreak checks on the request, PII, toxicity
and JSON-schema checks on the answer.

  GET    /llm-endpoints/{id}/guardrails                  the endpoint's policy (defaults when none)
  PUT    /llm-endpoints/{id}/guardrails                  set it (writers)
  DELETE /llm-endpoints/{id}/guardrails                  remove it
  POST   /workspaces/{ws}/ragops/guardrails/test         try a policy on a text (heuristics only, nothing stored)
  GET    /workspaces/{ws}/ragops/guardrails              which endpoints have a policy
  GET    /workspaces/{ws}/ragops/guardrails/events       rules that fired, per endpoint (metadata only)

Heuristics are a first line, not a classifier: every rule has an action (off, flag, mask for PII, block)
and an optional judge endpoint settles borderline texts. A refused call writes a usage row with no tokens.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api.ragops import reader, writer
from pycaret_server.auth import CurrentUser
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.llm_endpoints.models import LlmEndpoint
from pycaret_server.ragops import guardrails
from pycaret_server.ragops.models import GuardrailConfig, GuardrailEvent

router = APIRouter(tags=["guardrails"])


class GuardrailBody(BaseModel):
    enabled: bool = True
    config: dict[str, Any] = Field(
        description="{input: {pii, toxicity, jailbreak}, output: {pii, toxicity, json_schema}, llm_judge: {endpoint, rules, band}}; a rule is {action, ...}."
    )


class TryBody(BaseModel):
    config: dict[str, Any]
    text: str = Field(min_length=1, max_length=20000)
    direction: str = Field(default="input", pattern="^(input|output)$")


def _endpoint(db: Session, endpoint_id: str) -> LlmEndpoint:
    ep = db.get(LlmEndpoint, endpoint_id)
    if ep is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "llm_endpoint_not_found", "no enabled LLM endpoint with that name in this workspace", name=endpoint_id[:64])
    return ep


def _view(ep: LlmEndpoint, row: GuardrailConfig | None) -> dict[str, Any]:
    return {
        "endpoint_id": ep.id,
        "endpoint_name": ep.name,
        "configured": row is not None,
        "enabled": bool(row.enabled) if row else False,
        "config": guardrails.normalize(row.config) if row else guardrails.normalize(None),
        "updated_at": row.updated_at if row else None,
    }


@router.get("/llm-endpoints/{endpoint_id}/guardrails", summary="Guardrails of an endpoint")
def get_guardrails(endpoint_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    ep = _endpoint(db, endpoint_id)
    reader(user, db, ep.workspace_id)
    return _view(ep, db.scalar(select(GuardrailConfig).where(GuardrailConfig.endpoint_id == ep.id)))


@router.put("/llm-endpoints/{endpoint_id}/guardrails", summary="Set the guardrails of an endpoint")
def put_guardrails(endpoint_id: str, body: GuardrailBody, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Takes effect on the next call. Streams cannot have answers masked or blocked, so an endpoint with such an
    output rule refuses `stream: true` with `llm_guardrail_stream_unsupported`."""
    ep = _endpoint(db, endpoint_id)
    writer(user, db, ep.workspace_id)
    cfg = guardrails.normalize(body.config)
    judge = cfg["llm_judge"].get("endpoint")
    if judge:
        from pycaret_server.ragops import judges

        judges.check_endpoint(db, ep.workspace_id, judge)
    row = db.scalar(select(GuardrailConfig).where(GuardrailConfig.endpoint_id == ep.id))
    if row is None:
        row = GuardrailConfig(workspace_id=ep.workspace_id, endpoint_id=ep.id, enabled=body.enabled, config=cfg, updated_by=user.id)
        db.add(row)
    else:
        row.enabled, row.config, row.updated_by = body.enabled, cfg, user.id
    db.commit()
    db.refresh(row)
    return _view(ep, row)


@router.delete("/llm-endpoints/{endpoint_id}/guardrails", status_code=status.HTTP_204_NO_CONTENT, summary="Remove the guardrails of an endpoint")
def delete_guardrails(endpoint_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    ep = _endpoint(db, endpoint_id)
    writer(user, db, ep.workspace_id)
    row = db.scalar(select(GuardrailConfig).where(GuardrailConfig.endpoint_id == ep.id))
    if row is not None:
        db.delete(row)
        db.commit()


@router.post("/workspaces/{workspace_id}/ragops/guardrails/test", summary="Try a guardrail policy on a text")
def test_guardrails(workspace_id: str, body: TryBody, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Heuristic rules only (no model call, nothing stored): which rules fire, whether the call would be blocked and
    the text after masking."""
    reader(user, db, workspace_id)
    cfg = guardrails.normalize(body.config)
    return guardrails.dry_run(cfg, body.text, body.direction)


@router.get("/workspaces/{workspace_id}/ragops/guardrails", summary="Endpoints with guardrails")
def list_guardrails(workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> list[dict[str, Any]]:
    reader(user, db, workspace_id)
    eps = db.scalars(select(LlmEndpoint).where(LlmEndpoint.workspace_id == workspace_id).order_by(LlmEndpoint.name)).all()
    rows = {r.endpoint_id: r for r in db.scalars(select(GuardrailConfig).where(GuardrailConfig.workspace_id == workspace_id))}
    out = []
    for ep in eps:
        v = _view(ep, rows.get(ep.id))
        v["active"] = guardrails.is_active(v["config"]) and v["enabled"]
        del v["config"]
        out.append(v)
    return out


@router.get("/workspaces/{workspace_id}/ragops/guardrails/events", summary="Guardrail events")
def events(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)],
    endpoint_id: str | None = None, rule: str | None = None, days: int = 7, limit: int = 50, offset: int = 0,
) -> dict[str, Any]:  # fmt: skip
    """The calls where a rule fired: endpoint, request id, direction, rule, action and score. The text is never stored."""
    reader(user, db, workspace_id)
    since = datetime.now(UTC) - timedelta(days=max(1, min(days, 90)))
    q = select(GuardrailEvent).where(GuardrailEvent.workspace_id == workspace_id, GuardrailEvent.created_at >= since)
    if endpoint_id:
        q = q.where(GuardrailEvent.endpoint_id == endpoint_id)
    if rule:
        q = q.where(GuardrailEvent.rule == rule)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    by_rule = dict(
        db.execute(
            select(GuardrailEvent.rule, func.count())
            .where(GuardrailEvent.workspace_id == workspace_id, GuardrailEvent.created_at >= since)
            .group_by(GuardrailEvent.rule)
        ).all()
    )
    rows = db.scalars(q.order_by(GuardrailEvent.created_at.desc()).limit(max(1, min(limit, 200))).offset(max(0, offset))).all()
    return {
        "total": int(total),
        "by_rule": {k: int(v) for k, v in by_rule.items()},
        "items": [
            {"id": e.id, "endpoint_id": e.endpoint_id, "endpoint": e.endpoint_name, "request_id": e.request_id,
             "direction": e.direction, "rule": e.rule, "action": e.action, "score": e.score,
             "detector": e.detector, "detail": e.detail, "created_at": e.created_at}  # fmt: skip
            for e in rows
        ],
    }
