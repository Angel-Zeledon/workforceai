"""The progress document of one persona in one workspace, and the person's own state."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import visible_project_ids
from pycaret_server.db import Experiment, PipelineSpec, Project, Run, User
from pycaret_server.errors import ApiError
from pycaret_server.onboarding import steps
from pycaret_server.onboarding.models import OnboardingState

TOUR_STATUSES = ("done", "dismissed")


def check_persona(persona: str) -> str:
    if persona not in steps.PERSONAS:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "onboarding_persona_unknown",
            f"unknown persona {persona[:20]!r}",
            persona=persona[:20],
        )
    return persona


def state_row(db: Session, user_id: str, workspace_id: str, persona: str) -> OnboardingState | None:
    return db.scalar(
        select(OnboardingState).where(
            OnboardingState.user_id == user_id,
            OnboardingState.workspace_id == workspace_id,
            OnboardingState.persona == persona,
        )
    )


def ensure_row(db: Session, user_id: str, workspace_id: str, persona: str) -> OnboardingState:
    row = state_row(db, user_id, workspace_id, persona)
    if row is not None:
        return row
    row = OnboardingState(user_id=user_id, workspace_id=workspace_id, persona=persona, skipped=[], tours={})
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        # Another tab created it first.
        db.rollback()
        row = state_row(db, user_id, workspace_id, persona)
        if row is None:
            raise
    return row


def _refs(db: Session, workspace_id: str, project_filter: list[Any]) -> dict[str, str | None]:
    """Ids the web app links to (first project, first pipeline, first succeeded run)."""
    first_spec = db.execute(
        select(PipelineSpec.id, Project.id.label("project_id"))
        .join(Experiment, PipelineSpec.experiment_id == Experiment.id)
        .join(Project, Experiment.project_id == Project.id)
        .where(*project_filter)
        .order_by(PipelineSpec.created_at)
        .limit(1)
    ).first()
    first_project = db.scalar(select(Project.id).where(*project_filter).order_by(Project.created_at).limit(1))
    succeeded = db.scalar(
        select(Run.id)
        .join(Experiment, Run.experiment_id == Experiment.id)
        .join(Project, Experiment.project_id == Project.id)
        .where(*project_filter, Run.status == "succeeded")
        .order_by(Run.created_at)
        .limit(1)
    )
    return {
        "first_project_id": first_spec.project_id if first_spec else first_project,
        "first_pipeline_spec_id": first_spec.id if first_spec else None,
        "succeeded_run_id": succeeded,
    }


def progress(db: Session, user: User, workspace_id: str, persona: str) -> dict[str, Any]:
    check_persona(persona)
    visible = visible_project_ids(db, user, workspace_id)
    project_filter: list[Any] = [Project.workspace_id == workspace_id]
    if visible is not None:
        project_filter.append(Project.id.in_(visible))
    counts = steps.detect(steps.Ctx(db, workspace_id, project_filter), persona)
    row = state_row(db, user.id, workspace_id, persona)
    skipped = set((row.skipped if row else None) or [])
    items = [
        {"key": k, "count": counts[k], "done": counts[k] > 0, "skipped": k in skipped and counts[k] == 0}
        for k in steps.step_keys(persona)
    ]
    done = sum(1 for i in items if i["done"])
    open_steps = [i["key"] for i in items if not i["done"] and not i["skipped"]]
    return {
        "persona": persona,
        "steps": items,
        "done": done,
        "total": len(items),
        "complete": not open_steps,
        "next_step": open_steps[0] if open_steps else None,
        "dismissed": bool(row.dismissed) if row else False,
        "tours": dict((row.tours if row else None) or {}),
        "sample_pack": (row.sample_pack if row else None),
        "refs": _refs(db, workspace_id, project_filter),
    }


def update_state(
    db: Session,
    user_id: str,
    workspace_id: str,
    persona: str,
    *,
    dismissed: bool | None,
    skip: list[str],
    unskip: list[str],
    tours: dict[str, str],
) -> None:
    check_persona(persona)
    keys = set(steps.step_keys(persona))
    for k in [*skip, *unskip]:
        if k not in keys:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "onboarding_step_unknown",
                f"{persona!r} has no step {k[:30]!r}",
                persona=persona,
                step=k[:30],
            )
    for tour, st in tours.items():
        if tour not in steps.TOUR_IDS or st not in TOUR_STATUSES:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "onboarding_tour_unknown",
                f"unknown tour {tour[:30]!r}",
                tour=tour[:30],
            )
    row = ensure_row(db, user_id, workspace_id, persona)
    if dismissed is not None:
        row.dismissed = dismissed
    now = [k for k in (row.skipped or []) if k not in unskip]
    row.skipped = now + [k for k in skip if k not in now]
    merged = dict(row.tours or {})
    merged.update(tours)
    row.tours = merged
    db.commit()


def remember_pack(db: Session, user_id: str, workspace_id: str, persona: str, items: list[dict[str, Any]]) -> None:
    row = ensure_row(db, user_id, workspace_id, persona)
    row.sample_pack = {"at": datetime.now(UTC).isoformat(), "items": items}
    db.commit()
