"""GenAI ops settings: trace retention, app visibility, masking rules, online evaluation.

  GET/PUT  /workspaces/{ws}/genai/settings              retention days (within the limits)
  PUT      /workspaces/{ws}/genai/app-projects          limit one app's traces to a project
  GET      /workspaces/{ws}/genai/services              app names seen in traces
  GET/POST /workspaces/{ws}/genai/masking-rules         PATCH/DELETE /genai/masking-rules/{id}
  POST     /workspaces/{ws}/genai/masking-rules/test    try rules on a text, stores nothing
  GET/POST /workspaces/{ws}/genai/online-rules          PATCH/DELETE /genai/online-rules/{id}
  GET      /genai/online-rules/{id}/series              verdicts per hour or day
  GET      /workspaces/{ws}/genai/online-alerts         POST /genai/online-alerts/{id}/resolve

Every member reads; only workspace admins change anything (masking and online rules decide
what is stored and what is sent to a model), and demo accounts are read-only.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import Project, get_db
from pycaret_server.errors import ApiError
from pycaret_server.genai import masking, online, service
from pycaret_server.genai.models import (
    GenaiAppProject,
    GenaiMaskRule,
    GenaiOnlineAlert,
    GenaiOnlineRule,
    GenaiTrace,
    GenaiWorkspaceSettings,
)
from pycaret_server.llm_endpoints.prices import micro_to_usd, usd_to_micro

router = APIRouter(tags=["genai"])

SOURCES = ("otlp", "sdk", "platform", "gateway")


def _admin(user: Any, db: Session, workspace_id: str) -> None:
    from pycaret_server.api.project_access import is_workspace_admin
    from pycaret_server.api.workspaces import _require_access

    service.require_enabled()
    _require_access(user, db, workspace_id)
    if not is_workspace_admin(db, user, workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "genai_admin_required",
            "only workspace admins can change trace settings, masking and online evaluation",
        )
    service.block_demo(user)


def _can_manage(user: Any, db: Session, workspace_id: str) -> bool:
    from pycaret_server.api.project_access import is_workspace_admin

    return is_workspace_admin(db, user, workspace_id) and not _is_demo(user)


def _is_demo(user: Any) -> bool:
    from pycaret_server import demo

    return demo.is_demo(user)


# ------------------------------------------------------------------ settings


class SettingsIn(BaseModel):
    #: ``None`` = back to the server default.
    retention_days: int | None = None


class AppProjectIn(BaseModel):
    service: str = Field(min_length=1, max_length=120)
    #: ``None`` removes the mapping (the app's traces are visible to the whole workspace).
    project_id: str | None = None


def _app_projects(db: Session, workspace_id: str) -> list[dict[str, Any]]:
    rows = db.execute(
        select(GenaiAppProject.service, GenaiAppProject.project_id, Project.name)
        .join(Project, Project.id == GenaiAppProject.project_id)
        .where(GenaiAppProject.workspace_id == workspace_id)
        .order_by(GenaiAppProject.service)
    ).all()
    return [{"service": s, "project_id": p, "project_name": n} for s, p, n in rows]


def _settings_read(db: Session, user: Any, workspace_id: str) -> dict[str, Any]:
    row = service.ws_settings(db, workspace_id)
    return {
        "retention_days": row.retention_days if row is not None else None,
        "effective_retention_days": service.retention_days(db, workspace_id),
        "max_retention_days": service.max_retention_days(db, workspace_id),
        "app_projects": _app_projects(db, workspace_id),
        "can_manage": _can_manage(user, db, workspace_id),
    }


@router.get("/workspaces/{workspace_id}/genai/settings", summary="Trace settings of a workspace")
def get_settings_route(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Retention (your own value or the server default, within the limit), the apps whose
    traces are limited to a project, and whether you may change them."""
    service.reader(user, db, workspace_id)
    return _settings_read(db, user, workspace_id)


@router.put("/workspaces/{workspace_id}/genai/settings", summary="Change trace retention")
def put_settings(
    workspace_id: str,
    payload: SettingsIn,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Days a trace is kept. Lowering it deletes older traces at the next maintenance run;
    ``null`` goes back to the server default. Never above the limit shown in the settings."""
    _admin(user, db, workspace_id)
    cap = service.max_retention_days(db, workspace_id)
    days = payload.retention_days
    if days is not None and not 1 <= days <= cap:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "genai_retention_invalid",
            f"retention must be between 1 and {cap} days",
            max=cap,
        )
    row = service.ws_settings(db, workspace_id)
    if row is None:
        row = GenaiWorkspaceSettings(workspace_id=workspace_id)
        db.add(row)
    row.retention_days, row.updated_by = days, user.id
    db.commit()
    return _settings_read(db, user, workspace_id)


@router.put("/workspaces/{workspace_id}/genai/app-projects", summary="Limit an app's traces to a project")
def put_app_project(
    workspace_id: str,
    payload: AppProjectIn,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Traces of this app are then visible to workspace admins and to the members of the
    project only (others get 404). Existing traces of the app follow the change."""
    _admin(user, db, workspace_id)
    name = payload.service.strip()
    current = db.scalar(
        select(GenaiAppProject).where(
            GenaiAppProject.workspace_id == workspace_id, GenaiAppProject.service == name
        )
    )
    if payload.project_id is None:
        if current is not None:
            db.delete(current)
    else:
        project = db.get(Project, payload.project_id)
        if project is None or project.workspace_id != workspace_id:
            raise ApiError(
                status.HTTP_404_NOT_FOUND, "genai_project_not_found", "project not found"
            )
        if current is None:
            db.add(
                GenaiAppProject(
                    workspace_id=workspace_id,
                    service=name,
                    project_id=project.id,
                    created_by=user.id,
                    created_at=datetime.now(UTC),
                )
            )
        else:
            current.project_id = project.id
    db.execute(
        update(GenaiTrace)
        .where(GenaiTrace.workspace_id == workspace_id, GenaiTrace.service == name)
        .values(project_id=payload.project_id)
    )
    db.commit()
    return {"app_projects": _app_projects(db, workspace_id)}


@router.get("/workspaces/{workspace_id}/genai/services", summary="Apps that sent traces")
def list_services(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """App names (``service.name``) seen in the traces you may see, plus mapped ones."""
    service.reader(user, db, workspace_id)
    stmt = select(GenaiTrace.service).where(
        GenaiTrace.workspace_id == workspace_id, GenaiTrace.service.is_not(None)
    )
    names = set(db.scalars(service.scoped(stmt, db, user, workspace_id).distinct().limit(500)))
    names |= set(
        db.scalars(select(GenaiAppProject.service).where(GenaiAppProject.workspace_id == workspace_id))
    )
    return {"services": sorted(n for n in names if n)}


# ------------------------------------------------------------------ masking


class MaskRuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    detector: str = Field(max_length=12)
    pattern: str | None = Field(default=None, max_length=1000)
    replacement: str | None = Field(default=None, max_length=40)
    service: str | None = Field(default=None, max_length=120)
    enabled: bool = True


class MaskRulePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    detector: str | None = Field(default=None, max_length=12)
    pattern: str | None = Field(default=None, max_length=1000)
    replacement: str | None = Field(default=None, max_length=40)
    service: str | None = Field(default=None, max_length=120)
    enabled: bool | None = None


class MaskTestIn(BaseModel):
    text: str = Field(max_length=masking.MAX_TEST_TEXT)
    service: str | None = Field(default=None, max_length=120)
    #: Rules to try instead of the stored ones (a draft in the form).
    rules: list[MaskRuleIn] | None = Field(default=None, max_length=20)


def _mask_read(r: GenaiMaskRule) -> dict[str, Any]:
    return {
        "id": r.id,
        "name": r.name,
        "detector": r.detector,
        "pattern": r.pattern,
        "replacement": r.replacement,
        "service": r.service,
        "enabled": r.enabled,
        "created_at": r.created_at,
        "updated_at": r.updated_at,
    }


def _mask_checked(
    name: str, detector: str, pattern: str | None, replacement: str | None, svc: str | None
) -> dict[str, Any]:
    """Validated column values of a rule (422 ``genai_mask_rule_invalid``)."""
    masking.Rule(
        name=name,
        detector=detector,
        replacement="x",
        pattern=pattern if detector == "regex" else None,
    )  # raises for an unknown detector or a pattern that is not allowed
    return {
        "name": name.strip(),
        "detector": detector,
        "pattern": pattern.strip() if detector == "regex" and pattern else None,
        "replacement": (replacement or "").strip() or masking.DEFAULT_REPLACEMENT[detector],
        "service": (svc or "").strip() or None,
    }


@router.get("/workspaces/{workspace_id}/genai/masking-rules", summary="List masking rules")
def list_mask_rules(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict[str, Any]]:
    service.reader(user, db, workspace_id)
    rows = db.scalars(
        select(GenaiMaskRule)
        .where(GenaiMaskRule.workspace_id == workspace_id)
        .order_by(GenaiMaskRule.created_at)
    )
    return [_mask_read(r) for r in rows]


@router.post(
    "/workspaces/{workspace_id}/genai/masking-rules",
    status_code=status.HTTP_201_CREATED,
    summary="Add a masking rule",
)
def create_mask_rule(
    workspace_id: str,
    payload: MaskRuleIn,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Personal data matching the rule is replaced before spans are stored (new traces only).
    A detector (email, phone, card, IBAN, id number, IP address) or your own expression."""
    _admin(user, db, workspace_id)
    limit = get_settings().genai_max_mask_rules
    n = db.scalar(
        select(func.count()).select_from(GenaiMaskRule).where(GenaiMaskRule.workspace_id == workspace_id)
    )
    if int(n or 0) >= limit:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "genai_too_many_mask_rules",
            f"a workspace can have at most {limit} masking rules",
            max=limit,
        )
    cols = _mask_checked(
        payload.name, payload.detector, payload.pattern, payload.replacement, payload.service
    )
    row = GenaiMaskRule(workspace_id=workspace_id, enabled=payload.enabled, created_by=user.id, **cols)
    db.add(row)
    db.commit()
    db.refresh(row)
    return _mask_read(row)


def _mask_rule(db: Session, rule_id: str) -> GenaiMaskRule:
    row = db.get(GenaiMaskRule, rule_id)
    if row is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "genai_mask_rule_not_found", "masking rule not found"
        )
    return row


@router.patch("/genai/masking-rules/{rule_id}", summary="Change a masking rule")
def patch_mask_rule(
    rule_id: str,
    payload: MaskRulePatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    row = _mask_rule(db, rule_id)
    _admin(user, db, row.workspace_id)
    sent = payload.model_fields_set
    cols = _mask_checked(
        payload.name if payload.name is not None else row.name,
        payload.detector if payload.detector is not None else row.detector,
        payload.pattern if "pattern" in sent else row.pattern,
        payload.replacement if "replacement" in sent else row.replacement,
        payload.service if "service" in sent else row.service,
    )
    for k, v in cols.items():
        setattr(row, k, v)
    if payload.enabled is not None:
        row.enabled = payload.enabled
    db.commit()
    db.refresh(row)
    return _mask_read(row)


@router.delete(
    "/genai/masking-rules/{rule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a masking rule",
)
def delete_mask_rule(
    rule_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    row = _mask_rule(db, rule_id)
    _admin(user, db, row.workspace_id)
    db.delete(row)
    db.commit()


@router.post(
    "/workspaces/{workspace_id}/genai/masking-rules/test", summary="Try masking rules on a text"
)
def test_masking(
    workspace_id: str,
    payload: MaskTestIn,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Shows what would be stored for ``text``. Uses the enabled rules of the workspace (for
    the given app) or the draft ``rules``; nothing is saved. Any member can try it."""
    service.reader(user, db, workspace_id)
    if payload.rules is not None:
        rules = masking.sort_rules(
            masking.Rule(
                name=r.name,
                detector=r.detector,
                replacement=(r.replacement or "").strip() or masking.DEFAULT_REPLACEMENT.get(r.detector, "[MASKED]"),
                pattern=r.pattern if r.detector == "regex" else None,
                service=(r.service or "").strip() or None,
            )
            for r in payload.rules
            if r.enabled
        )
    else:
        rules = masking.Masker.for_workspace(db, workspace_id).rules
    rules = [r for r in rules if r.applies_to(payload.service or None)] if payload.service else [
        r for r in rules if r.service is None
    ]
    masked, counts = masking.mask_text(payload.text, rules)
    by_name = {r.name: r.detector for r in rules}
    return {
        "masked": masked,
        "matches": [
            {"name": k, "detector": by_name.get(k, ""), "count": v} for k, v in counts.items()
        ],
        "total": sum(counts.values()),
    }


# ------------------------------------------------------------------ online evaluation


class OnlineRuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    #: ``llm`` (an LLM endpoint grades the answer) or ``heuristic`` (a rule-based check).
    kind: Literal["llm", "heuristic"] = "llm"
    endpoint: str | None = Field(default=None, max_length=64)
    rubric: str | None = Field(default=None, max_length=2000)
    heuristic: str | None = Field(default=None, max_length=24)
    heuristic_param: str | None = Field(default=None, max_length=300)
    sample_rate: float = Field(gt=0, le=1)
    service: str | None = Field(default=None, max_length=120)
    source: Literal["otlp", "sdk", "platform", "gateway"] | None = None
    pass_score: float = Field(default=0.7, ge=0, le=1)
    daily_budget_usd: float = Field(default=1.0, ge=0)
    alert_below: float | None = Field(default=None, ge=0, le=1)
    alert_min_samples: int = Field(default=10, ge=1, le=1000)
    enabled: bool = True


class OnlineRulePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    endpoint: str | None = Field(default=None, max_length=64)
    rubric: str | None = Field(default=None, max_length=2000)
    heuristic: str | None = Field(default=None, max_length=24)
    heuristic_param: str | None = Field(default=None, max_length=300)
    sample_rate: float | None = Field(default=None, gt=0, le=1)
    service: str | None = Field(default=None, max_length=120)
    source: Literal["otlp", "sdk", "platform", "gateway"] | None = None
    pass_score: float | None = Field(default=None, ge=0, le=1)
    daily_budget_usd: float | None = Field(default=None, ge=0)
    alert_below: float | None = Field(default=None, ge=0, le=1)
    alert_min_samples: int | None = Field(default=None, ge=1, le=1000)
    enabled: bool | None = None


def _invalid_rule(reason: str, **extra: Any) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "genai_online_rule_invalid",
        "the online evaluation rule is not valid",
        reason=reason,
        **extra,
    )


def _rule_read(db: Session, r: GenaiOnlineRule) -> dict[str, Any]:
    today = online._today(datetime.now(UTC))  # noqa: SLF001
    alert = db.scalar(
        select(GenaiOnlineAlert).where(
            GenaiOnlineAlert.rule_id == r.id, GenaiOnlineAlert.status == "open"
        )
    )
    return {
        "id": r.id,
        "name": r.name,
        "enabled": r.enabled,
        "kind": r.kind,
        "heuristic": r.heuristic,
        "heuristic_param": r.heuristic_param,
        "service": r.service,
        "source": r.source,
        "sample_rate": r.sample_rate,
        "endpoint": r.endpoint or None,
        "rubric": r.rubric or None,
        "pass_score": r.pass_score,
        "daily_budget_usd": micro_to_usd(r.daily_budget_micro),
        "spent_today_usd": micro_to_usd(r.spent_micro if r.spent_day == today else 0),
        "alert_below": r.alert_below,
        "alert_min_samples": r.alert_min_samples,
        "last_run_at": r.last_run_at,
        "last_error": r.last_error,
        "created_at": r.created_at,
        "stats_24h": online.stats_24h(db, r),
        "open_alert": (
            {"id": alert.id, "opened_at": alert.opened_at, "mean_score": alert.mean_score}
            if alert is not None
            else None
        ),
    }


def _check_rule(
    db: Session,
    workspace_id: str,
    *,
    kind: str,
    endpoint: str | None,
    rubric: str | None,
    heuristic: str | None,
    param: str | None,
    budget_usd: float,
) -> None:
    if kind == "heuristic":
        bad = online.validate_heuristic(heuristic, param)
        if bad:
            raise _invalid_rule(bad)
        return
    from pycaret_server.llm_eval.service import enabled_endpoint

    if not get_settings().llm_endpoints_enabled:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "genai_judge_unavailable",
            "judges need LLM endpoints, which are not enabled on this server",
        )
    if not (rubric or "").strip():
        raise _invalid_rule("rubric_required")
    if not (endpoint or "").strip():
        raise _invalid_rule("endpoint_required")
    enabled_endpoint(db, workspace_id, endpoint)  # type: ignore[arg-type]
    mx = get_settings().genai_judge_max_budget_usd
    if not 0 < budget_usd <= mx:
        raise _invalid_rule("budget", max_usd=mx)


@router.get("/workspaces/{workspace_id}/genai/online-rules", summary="List online evaluation rules")
def list_online_rules(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict[str, Any]]:
    """With the verdict totals of the last 24 hours and any open alert."""
    service.reader(user, db, workspace_id)
    rows = db.scalars(
        select(GenaiOnlineRule)
        .where(GenaiOnlineRule.workspace_id == workspace_id)
        .order_by(GenaiOnlineRule.created_at)
    )
    return [_rule_read(db, r) for r in rows]


@router.post(
    "/workspaces/{workspace_id}/genai/online-rules",
    status_code=status.HTTP_201_CREATED,
    summary="Add an online evaluation rule",
)
def create_online_rule(
    workspace_id: str,
    payload: OnlineRuleIn,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Scores a sample of new traces in the background, with an LLM judge (your rubric, an
    endpoint, a daily budget) or a rule-based check. Verdicts are advisory feedback; nothing
    is changed or blocked. Only traces that arrive after the rule is created are scored."""
    _admin(user, db, workspace_id)
    limit = online.max_rules(db, workspace_id)
    n = db.scalar(
        select(func.count()).select_from(GenaiOnlineRule).where(GenaiOnlineRule.workspace_id == workspace_id)
    )
    if int(n or 0) >= limit:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "genai_too_many_online_rules",
            f"a workspace can have at most {limit} online evaluation rules",
            max=limit,
        )
    _check_rule(
        db,
        workspace_id,
        kind=payload.kind,
        endpoint=payload.endpoint,
        rubric=payload.rubric,
        heuristic=payload.heuristic,
        param=payload.heuristic_param,
        budget_usd=payload.daily_budget_usd,
    )
    heur = payload.kind == "heuristic"
    row = GenaiOnlineRule(
        workspace_id=workspace_id,
        name=payload.name.strip(),
        enabled=payload.enabled,
        kind=payload.kind,
        heuristic=payload.heuristic if heur else None,
        heuristic_param=(payload.heuristic_param or "").strip() or None if heur else None,
        service=(payload.service or "").strip() or None,
        source=payload.source,
        sample_rate=payload.sample_rate,
        endpoint="" if heur else (payload.endpoint or "").strip(),
        rubric="" if heur else (payload.rubric or "").strip(),
        pass_score=payload.pass_score,
        daily_budget_micro=0 if heur else usd_to_micro(payload.daily_budget_usd),
        cursor_at=datetime.now(UTC),
        alert_below=payload.alert_below,
        alert_min_samples=payload.alert_min_samples,
        created_by=user.id,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "genai_online_rule_name_taken",
            "an online evaluation rule with that name already exists",
        ) from exc
    db.refresh(row)
    return _rule_read(db, row)


def _online_rule(db: Session, rule_id: str) -> GenaiOnlineRule:
    row = db.get(GenaiOnlineRule, rule_id)
    if row is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "genai_online_rule_not_found", "online rule not found"
        )
    return row


@router.patch("/genai/online-rules/{rule_id}", summary="Change an online evaluation rule")
def patch_online_rule(
    rule_id: str,
    payload: OnlineRulePatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The kind of a rule cannot change; create another one. Re-enabling a rule that was
    paused does not score what arrived meanwhile."""
    row = _online_rule(db, rule_id)
    _admin(user, db, row.workspace_id)
    sent = payload.model_fields_set
    new = {
        "endpoint": payload.endpoint if "endpoint" in sent else row.endpoint,
        "rubric": payload.rubric if "rubric" in sent else row.rubric,
        "heuristic": payload.heuristic if "heuristic" in sent else row.heuristic,
        "param": payload.heuristic_param if "heuristic_param" in sent else row.heuristic_param,
    }
    budget = (
        payload.daily_budget_usd
        if payload.daily_budget_usd is not None
        else micro_to_usd(row.daily_budget_micro)
    )
    _check_rule(
        db,
        row.workspace_id,
        kind=row.kind,
        endpoint=new["endpoint"],
        rubric=new["rubric"],
        heuristic=new["heuristic"],
        param=new["param"],
        budget_usd=budget,
    )
    heur = row.kind == "heuristic"
    if payload.name is not None:
        row.name = payload.name.strip()
    if heur:
        row.heuristic, row.heuristic_param = new["heuristic"], (new["param"] or "").strip() or None
    else:
        row.endpoint, row.rubric = (new["endpoint"] or "").strip(), (new["rubric"] or "").strip()
        row.daily_budget_micro = usd_to_micro(budget)
    for field in ("sample_rate", "pass_score", "alert_min_samples"):
        v = getattr(payload, field)
        if v is not None:
            setattr(row, field, v)
    if "alert_below" in sent:
        row.alert_below = payload.alert_below
    if "service" in sent:
        row.service = (payload.service or "").strip() or None
    if "source" in sent:
        row.source = payload.source
    if payload.enabled is not None:
        if payload.enabled and not row.enabled:
            row.cursor_at, row.last_error = datetime.now(UTC), None
        row.enabled = payload.enabled
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "genai_online_rule_name_taken",
            "an online evaluation rule with that name already exists",
        ) from exc
    db.refresh(row)
    return _rule_read(db, row)


@router.delete(
    "/genai/online-rules/{rule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an online evaluation rule",
)
def delete_online_rule(
    rule_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    """Its verdicts stay on the traces; its alerts are deleted."""
    row = _online_rule(db, rule_id)
    _admin(user, db, row.workspace_id)
    db.execute(delete(GenaiOnlineAlert).where(GenaiOnlineAlert.rule_id == row.id))
    db.delete(row)
    db.commit()


@router.get("/genai/online-rules/{rule_id}/series", summary="Verdicts of a rule over time")
def online_series(
    rule_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    bucket: Annotated[Literal["hour", "day"], Query()] = "day",
    days: Annotated[int, Query(ge=1, le=90)] = 7,
) -> dict[str, Any]:
    """Per bucket: verdicts, mean score and pass rate (score at or above the rule's pass score)."""
    row = _online_rule(db, rule_id)
    service.reader(user, db, row.workspace_id)
    return {
        "bucket": bucket,
        "pass_score": row.pass_score,
        "points": online.series(db, row, bucket, days),
    }


# ------------------------------------------------------------------ alerts


def _alert_read(a: GenaiOnlineAlert) -> dict[str, Any]:
    return {
        "id": a.id,
        "rule_id": a.rule_id,
        "rule_name": a.rule_name,
        "status": a.status,
        "mean_score": a.mean_score,
        "threshold": a.threshold,
        "samples": a.samples,
        "opened_at": a.opened_at,
        "resolved_at": a.resolved_at,
    }


@router.get("/workspaces/{workspace_id}/genai/online-alerts", summary="Online evaluation alerts")
def list_online_alerts(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    status_: Annotated[Literal["open", "resolved", "all"], Query(alias="status")] = "open",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict[str, Any]]:
    service.reader(user, db, workspace_id)
    stmt = select(GenaiOnlineAlert).where(GenaiOnlineAlert.workspace_id == workspace_id)
    if status_ != "all":
        stmt = stmt.where(GenaiOnlineAlert.status == status_)
    rows = db.scalars(stmt.order_by(GenaiOnlineAlert.opened_at.desc()).limit(limit))
    return [_alert_read(a) for a in rows]


@router.post("/genai/online-alerts/{alert_id}/resolve", summary="Resolve an online evaluation alert")
def resolve_online_alert(
    alert_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Closes the alert by hand. A new one opens if the mean is still under the threshold
    at the next check after more verdicts."""
    a = db.get(GenaiOnlineAlert, alert_id)
    if a is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "genai_online_alert_not_found", "alert not found"
        )
    service.writer(user, db, a.workspace_id)
    if a.status == "open":
        a.status, a.resolved_at, a.resolved_by = "resolved", datetime.now(UTC), user.id
        db.commit()
    return _alert_read(a)
