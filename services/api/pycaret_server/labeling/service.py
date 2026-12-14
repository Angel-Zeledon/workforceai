"""Database side of data labeling: access, project creation, the queue, answers, review,
pre-labels, active learning, progress and export. Pure rules live in :mod:`labeling.core`."""

from __future__ import annotations

import hashlib
import io
import logging
import re
import tempfile
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import status
from sqlalchemy import and_, exists, func, select
from sqlalchemy.orm import Session

from pycaret_server import authz
from pycaret_server.api.workspaces import ADMIN_ROLES
from pycaret_server.config import get_settings
from pycaret_server.db import (
    DataSource,
    Dataset,
    LabelingAnnotation,
    LabelingAssignment,
    LabelingItem,
    LabelingMember,
    LabelingProject,
    Lineage,
    User,
    WorkspaceMember,
)
from pycaret_server.errors import ApiError
from pycaret_server.labeling import activelearn, core

_log = logging.getLogger(__name__)

ROLES = ("annotator", "reviewer")
FINAL_STATES = ("agreed", "adjudicated")
READ_ONLY = ("viewer", "service_account")


def now() -> datetime:
    return datetime.now(UTC)


def to_api(exc: core.LabelingError, status_code: int = status.HTTP_422_UNPROCESSABLE_CONTENT) -> ApiError:
    code = exc.code
    return ApiError(status_code, code, str(exc), **exc.params)


# ------------------------------------------------------------------- access


def project_or_404(db: Session, project_id: str) -> LabelingProject:
    p = db.get(LabelingProject, project_id)
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "labeling_project_not_found", "labeling project not found")
    return p


def membership(db: Session, project_id: str, user_id: str) -> LabelingMember | None:
    return db.scalar(
        select(LabelingMember).where(
            LabelingMember.project_id == project_id, LabelingMember.user_id == user_id
        )
    )


def access(db: Session, user: Any, project: LabelingProject) -> str:
    """``manager`` | ``reviewer`` | ``annotator`` | ``viewer`` for ``user``; a stranger gets a 404."""
    not_found = ApiError(status.HTTP_404_NOT_FOUND, "labeling_project_not_found", "labeling project not found")
    if user.is_superuser:
        return "manager"
    ws = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == project.workspace_id, WorkspaceMember.user_id == user.id
        )
    )
    if ws is None:
        raise not_found
    # Central RBAC (INT22): the route's permission, custom roles and the MFA policy.
    authz.enforce_membership(db, ws)
    mem = membership(db, project.id, user.id)
    if ws.role in ADMIN_ROLES:
        return "manager"
    if ws.role == "annotator":
        if mem is None:
            raise not_found
        return mem.role
    if ws.role in READ_ONLY:
        return mem.role if mem is not None else "viewer"
    return "manager"


def require_manager(db: Session, user: Any, project: LabelingProject) -> None:
    if access(db, user, project) != "manager":
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "labeling_manager_only",
            "only people who manage labeling can do this",
        )


def require_reviewer(db: Session, user: Any, project: LabelingProject) -> str:
    role = access(db, user, project)
    if role not in ("manager", "reviewer"):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "labeling_reviewer_only",
            "only reviewers and managers can do this",
        )
    return role


def visible_projects(db: Session, user: Any, workspace_id: str) -> list[tuple[LabelingProject, str]]:
    rows = db.scalars(
        select(LabelingProject)
        .where(LabelingProject.workspace_id == workspace_id)
        .order_by(LabelingProject.created_at.desc(), LabelingProject.id)
    ).all()
    out = []
    for p in rows:
        try:
            out.append((p, access(db, user, p)))
        except ApiError:
            continue
    return out


# ------------------------------------------------------------------- limits


def item_cap(db: Session, workspace_id: str) -> tuple[int, bool]:
    """``(cap, from_plan)``: the most items one project may hold here."""
    from pycaret_server.billing import plans

    cap = get_settings().labeling_max_items
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    plan_cap = getattr(limits, "max_labeling_items", None) if limits else None
    if plan_cap is not None and plan_cap <= cap:
        return int(plan_cap), True
    return cap, False


def limits_info(db: Session, workspace_id: str) -> dict[str, Any]:
    s = get_settings()
    cap, from_plan = item_cap(db, workspace_id)
    return {
        "max_items": cap,
        "max_items_from_license": from_plan,
        "max_projects": s.labeling_max_projects_per_workspace,
        "max_members": s.labeling_max_members_per_project,
        "max_annotators_per_item": core.MAX_ANNOTATORS_PER_ITEM,
        "min_labels": core.MIN_LABELS,
        "max_labels": core.MAX_LABELS,
        "max_text_chars": core.MAX_TEXT_CHARS,
        "max_spans": core.MAX_SPANS,
        "max_boxes": core.MAX_BOXES,
        "min_labeled_for_active_learning": activelearn.MIN_LABELED,
    }


# ------------------------------------------------------------- source data


def _dataset_blob(db: Session, ds: DataSource, dataset: Dataset | None) -> bytes:
    from pycaret_server.api.ask_data import _source_blob
    from pycaret_server.datasources.uploads import local_file

    if dataset is not None and dataset.snapshot_uri:
        path = local_file(dataset.snapshot_uri)
        if path is not None:
            blob = path.read_bytes()
        else:
            from pycaret_server.storage import get_object_store

            blob = get_object_store().get_bytes(dataset.snapshot_uri)
    else:
        blob = _source_blob(ds, db)
    if len(blob) > get_settings().labeling_max_source_bytes:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "labeling_source_too_large",
            "the data is too large to label",
            max_mb=get_settings().labeling_max_source_bytes // 1_000_000,
        )
    return blob


def _read_csv(blob: bytes, *, typed: bool = False, nrows: int | None = None) -> Any:
    import pandas as pd

    try:
        if typed:
            return pd.read_csv(io.BytesIO(blob), nrows=nrows, low_memory=False)
        return pd.read_csv(
            io.BytesIO(blob), dtype=str, keep_default_na=False, nrows=nrows, low_memory=False
        )
    except (ValueError, OSError, pd.errors.ParserError) as exc:
        raise ApiError(
            status.HTTP_410_GONE, "labeling_source_unreadable", "the data could not be read"
        ) from exc


def resolve_dataset(db: Session, ds: DataSource, dataset_id: str | None) -> Dataset | None:
    from pycaret_server import data_refresh as dr

    if dataset_id:
        d = db.get(Dataset, dataset_id)
        if d is None or d.data_source_id != ds.id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "dataset_not_found", "dataset version not found")
        return d
    d = dr.active_snapshot(db, ds)
    if d is None and ds.kind in dr._UPLOAD_KINDS:  # noqa: SLF001
        d = dr._register_stored_upload(db, ds, None, 1, ds.created_by, "create").dataset  # noqa: SLF001
    return d


def _cell(v: Any) -> str:
    s = "" if v is None else str(v)
    return s if len(s) <= core.MAX_CELL_CHARS else s[: core.MAX_CELL_CHARS - 1] + "…"


# ------------------------------------------------------------ create project


def _count_items(rows: int, max_items: int | None, cap: int, from_plan: bool) -> int:
    n = min(rows, max_items) if max_items else rows
    if n > cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED if from_plan else status.HTTP_409_CONFLICT,
            "labeling_item_limit",
            f"a labeling project can hold at most {cap} items; use max_items to label the first {cap}",
            max=cap,
            rows=rows,
        )
    if n < 1:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "labeling_no_items", "the data has nothing to label")
    return n


def create_project(db: Session, user: Any, ds: DataSource, body: dict[str, Any]) -> LabelingProject:
    """Copy what annotators see from the dataset version into a new project."""
    s = get_settings()
    modality = body["modality"]
    task = body["task"]
    if modality not in core.MODALITIES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "labeling_modality_invalid",
            "unknown kind of data",
            modality=modality,
        )
    if task not in core.TASKS_BY_MODALITY[modality]:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "labeling_task_not_for_data",
            f"{task} does not apply to {modality} data",
            task=task,
            modality=modality,
        )
    if modality == "image" and ds.kind != "images":
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "labeling_needs_image_source", "pick an image set")
    if modality != "image" and ds.kind == "images":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "labeling_image_source_modality",
            "an image set is labeled as images",
        )
    try:
        schema = core.normalize_schema(body.get("schema"), task)
    except core.LabelingError as exc:
        raise to_api(exc) from exc
    k = int(body.get("annotators_per_item") or 1)
    if not 1 <= k <= core.MAX_ANNOTATORS_PER_ITEM:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "labeling_annotators_per_item",
            f"each item can have between 1 and {core.MAX_ANNOTATORS_PER_ITEM} annotators",
            max=core.MAX_ANNOTATORS_PER_ITEM,
        )
    rule = body.get("consensus") or "unanimous"
    if rule not in core.CONSENSUS_RULES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "labeling_consensus_invalid",
            "unknown agreement rule",
            rule=rule,
        )
    n_projects = db.scalar(
        select(func.count())
        .select_from(LabelingProject)
        .where(LabelingProject.workspace_id == ds.workspace_id)
    )
    if (n_projects or 0) >= s.labeling_max_projects_per_workspace:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "labeling_project_limit",
            f"a workspace can have at most {s.labeling_max_projects_per_workspace} labeling projects",
            max=s.labeling_max_projects_per_workspace,
        )
    name = str(body["name"]).strip()
    if db.scalar(
        select(LabelingProject.id).where(
            LabelingProject.workspace_id == ds.workspace_id, LabelingProject.name == name
        )
    ):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "labeling_name_taken",
            "a labeling project with this name exists",
            name=name,
        )
    cap, from_plan = item_cap(db, ds.workspace_id)
    max_items = body.get("max_items")
    items: list[dict[str, Any]]
    dataset: Dataset | None = None
    text_column: str | None = None
    display: list[str] | None = None
    if modality == "image":
        from pycaret_server.images import store
        from pycaret_server.images.errors import ImageError

        try:
            manifest = store.read_manifest(ds.config or {}, ds.workspace_id, ds.id)
        except ImageError as exc:
            from pycaret_server.api.image_sources import api_error

            raise api_error(exc) from exc
        imgs = manifest["images"]
        n = _count_items(len(imgs), max_items, cap, from_plan)
        items = [
            {
                "sha256": i["sha256"],
                "name": str(i.get("name") or "")[:200],
                "w": i.get("w"),
                "h": i.get("h"),
            }
            for i in imgs[:n]
        ]
        source_hash = hashlib.sha256("|".join(i["sha256"] for i in imgs).encode()).hexdigest()
    else:
        dataset = resolve_dataset(db, ds, body.get("dataset_id"))
        blob = _dataset_blob(db, ds, dataset)
        source_hash = hashlib.sha256(blob).hexdigest()
        df = _read_csv(blob)
        n = _count_items(len(df), max_items, cap, from_plan)
        cols = [str(c) for c in df.columns]
        if modality == "text":
            text_column = body.get("text_column")
            if text_column not in cols:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "labeling_text_column_needed",
                    "pick the column that holds the text",
                )
            items = []
            for v in df[text_column].iloc[:n]:
                t = str(v)
                items.append(
                    {"text": t[: core.MAX_TEXT_CHARS], "truncated": len(t) > core.MAX_TEXT_CHARS}
                )
        else:
            display = [c for c in (body.get("display_columns") or cols) if c in cols][
                : core.MAX_DISPLAY_COLUMNS
            ]
            if not display:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "labeling_columns_needed",
                    "pick the columns annotators should see",
                )
            items = [
                {"fields": {c: _cell(row[c]) for c in display}}
                for _, row in df[display].iloc[:n].iterrows()
            ]
    project = LabelingProject(
        workspace_id=ds.workspace_id,
        name=name,
        description=(body.get("description") or None),
        data_source_id=ds.id,
        dataset_id=dataset.id if dataset else None,
        source_hash=source_hash,
        modality=modality,
        task=task,
        schema=schema,
        text_column=text_column,
        display_columns=display,
        annotators_per_item=k,
        consensus=rule,
        show_suggestions=bool(body.get("show_suggestions", True)),
        status="active",
        item_count=len(items),
        settings={"exports": [], "prelabel": None, "active_learning": None},
        created_by=user.id,
    )
    db.add(project)
    db.flush()
    stamp = now()
    db.bulk_save_objects(
        [
            LabelingItem(
                id=str(uuid.uuid4()),
                project_id=project.id,
                ordinal=i,
                payload=payload,
                status="open",
                n_annotations=0,
                priority=0.0,
                created_at=stamp,
                updated_at=stamp,
            )
            for i, payload in enumerate(items)
        ]
    )
    db.commit()
    db.refresh(project)
    return project


# ------------------------------------------------------------------ members


def add_member(db: Session, project: LabelingProject, user_id: str, role: str) -> LabelingMember:
    if role not in ROLES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "labeling_role_invalid",
            "role must be annotator or reviewer",
            role=role,
        )
    ws = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == project.workspace_id, WorkspaceMember.user_id == user_id
        )
    )
    if ws is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "labeling_member_not_in_workspace",
            "add the person to the workspace first (the annotator role gives access to labeling only)",
        )
    existing = membership(db, project.id, user_id)
    if existing is None:
        n = db.scalar(
            select(func.count())
            .select_from(LabelingMember)
            .where(LabelingMember.project_id == project.id)
        )
        if (n or 0) >= get_settings().labeling_max_members_per_project:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "labeling_member_limit",
                "this project has the most people it can have",
                max=get_settings().labeling_max_members_per_project,
            )
        existing = LabelingMember(project_id=project.id, user_id=user_id, role=role)
        db.add(existing)
    else:
        existing.role = role
    db.commit()
    db.refresh(existing)
    return existing


def remove_member(db: Session, project: LabelingProject, user_id: str) -> None:
    m = membership(db, project.id, user_id)
    if m is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "labeling_member_not_found", "that person is not in this project"
        )
    # Their open assignments go back to the pool; answers already given stay.
    for a in db.scalars(
        select(LabelingAssignment).where(
            LabelingAssignment.project_id == project.id,
            LabelingAssignment.user_id == user_id,
            LabelingAssignment.status == "assigned",
        )
    ).all():
        db.delete(a)
    db.delete(m)
    db.commit()


def members_view(db: Session, project: LabelingProject, *, with_email: bool) -> list[dict[str, Any]]:
    rows = db.execute(
        select(LabelingMember, User)
        .join(User, User.id == LabelingMember.user_id)
        .where(LabelingMember.project_id == project.id)
        .order_by(LabelingMember.created_at)
    ).all()
    done = dict(
        db.execute(
            select(LabelingAnnotation.user_id, func.count())
            .where(LabelingAnnotation.project_id == project.id)
            .group_by(LabelingAnnotation.user_id)
        ).all()
    )
    return [
        {
            "user_id": m.user_id,
            "role": m.role,
            "email": u.email if with_email else None,
            "name": u.display_name,
            "answered": int(done.get(m.user_id, 0)),
        }
        for m, u in rows
    ]


# -------------------------------------------------------------------- items


def item_view(
    project: LabelingProject,
    item: LabelingItem,
    *,
    suggestion: bool,
    final: bool = False,
    mine: LabelingAnnotation | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": item.id,
        "ordinal": item.ordinal,
        "payload": item.payload,
        "status": item.status,
        "n_annotations": item.n_annotations,
        "suggestion": item.suggestion if suggestion and project.show_suggestions else None,
        "my_label": mine.label["label"] if mine is not None else None,
    }
    if final:
        out.update(
            {
                "priority": item.priority,
                "suggestion": item.suggestion,
                "final_label": item.final_label.get("label") if item.final_label else None,
                "final_source": item.final_source,
                "final_by": item.final_by,
                "final_at": item.final_at,
                "final_note": item.final_note,
            }
        )
    return out


def _pool_query(project: LabelingProject, user_id: str):
    counted = (
        select(LabelingAssignment.item_id.label("item_id"), func.count().label("n"))
        .where(
            LabelingAssignment.project_id == project.id,
            LabelingAssignment.status.in_(("assigned", "done")),
        )
        .group_by(LabelingAssignment.item_id)
        .subquery()
    )
    mine = exists().where(
        and_(LabelingAssignment.item_id == LabelingItem.id, LabelingAssignment.user_id == user_id)
    )
    return (
        select(LabelingItem)
        .outerjoin(counted, counted.c.item_id == LabelingItem.id)
        .where(
            LabelingItem.project_id == project.id,
            LabelingItem.status == "open",
            func.coalesce(counted.c.n, 0) < project.annotators_per_item,
            ~mine,
        )
        .order_by(LabelingItem.priority.desc(), LabelingItem.ordinal)
    )


def _require_annotator(db: Session, project: LabelingProject, user: Any) -> None:
    if membership(db, project.id, user.id) is None:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "labeling_not_an_annotator",
            "you are not an annotator of this project",
        )


def _require_active(project: LabelingProject) -> None:
    if project.status != "active":
        raise ApiError(
            status.HTTP_409_CONFLICT, "labeling_project_not_active", "this project is paused or closed"
        )


def next_for(db: Session, project: LabelingProject, user: Any) -> dict[str, Any]:
    """The item to label now: one already handed over, else the next from the queue."""
    _require_annotator(db, project, user)
    _require_active(project)
    item = db.scalars(
        select(LabelingItem)
        .join(LabelingAssignment, LabelingAssignment.item_id == LabelingItem.id)
        .where(
            LabelingAssignment.project_id == project.id,
            LabelingAssignment.user_id == user.id,
            LabelingAssignment.status == "assigned",
            LabelingItem.status == "open",
        )
        .order_by(LabelingItem.priority.desc(), LabelingItem.ordinal)
        .limit(1)
    ).first()
    if item is None:
        item = db.scalars(_pool_query(project, user.id).limit(1)).first()
        if item is not None:
            db.add(
                LabelingAssignment(
                    project_id=project.id, item_id=item.id, user_id=user.id, status="assigned"
                )
            )
            db.commit()
    left = db.scalar(
        select(func.count())
        .select_from(LabelingAssignment)
        .where(
            LabelingAssignment.project_id == project.id,
            LabelingAssignment.user_id == user.id,
            LabelingAssignment.status == "assigned",
        )
    )
    done = db.scalar(
        select(func.count())
        .select_from(LabelingAnnotation)
        .where(LabelingAnnotation.project_id == project.id, LabelingAnnotation.user_id == user.id)
    )
    return {
        "item": item_view(project, item, suggestion=True) if item is not None else None,
        "assigned_left": int(left or 0),
        "done_by_me": int(done or 0),
    }


def _my_assignment(
    db: Session, project: LabelingProject, item_id: str, user_id: str
) -> LabelingAssignment:
    a = db.scalar(
        select(LabelingAssignment).where(
            LabelingAssignment.project_id == project.id,
            LabelingAssignment.item_id == item_id,
            LabelingAssignment.user_id == user_id,
        )
    )
    if a is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "labeling_item_not_found", "item not found")
    return a


def item_for_user(
    db: Session, project: LabelingProject, user: Any, item_id: str
) -> tuple[LabelingItem, str]:
    """An item the person may see: reviewers and managers any, annotators only theirs."""
    item = db.get(LabelingItem, item_id)
    if item is None or item.project_id != project.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "labeling_item_not_found", "item not found")
    role = access(db, user, project)
    if role in ("manager", "reviewer"):
        return item, role
    _my_assignment(db, project, item_id, user.id)
    return item, role


def _text_len(item: LabelingItem) -> int | None:
    t = item.payload.get("text")
    return len(t) if isinstance(t, str) else None


def _recompute(db: Session, project: LabelingProject, item: LabelingItem) -> None:
    anns = db.scalars(
        select(LabelingAnnotation)
        .where(LabelingAnnotation.item_id == item.id)
        .order_by(LabelingAnnotation.created_at, LabelingAnnotation.id)
    ).all()
    item.n_annotations = len(anns)
    if item.status == "adjudicated":
        return
    state, label = core.resolve(
        project.task, [a.label["label"] for a in anns], project.annotators_per_item, project.consensus
    )
    item.status = state
    if state == "agreed":
        single = project.annotators_per_item == 1
        item.final_label = {"label": label}
        item.final_source = "annotator" if single else "consensus"
        item.final_by = anns[0].user_id if single else None
        item.final_at = now()
        item.final_note = None
        item.priority = 0.0
    else:
        item.final_label = None
        item.final_source = None
        item.final_by = None
        item.final_at = None
        if state == "conflict":
            item.priority = 0.0


def submit(
    db: Session,
    project: LabelingProject,
    user: Any,
    item_id: str,
    *,
    label: Any = None,
    skip: bool = False,
    seconds: float | None = None,
) -> dict[str, Any]:
    _require_active(project)
    _require_annotator(db, project, user)
    item = db.get(LabelingItem, item_id)
    if item is None or item.project_id != project.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "labeling_item_not_found", "item not found")
    asg = _my_assignment(db, project, item_id, user.id)
    if item.status == "adjudicated":
        raise ApiError(
            status.HTTP_409_CONFLICT, "labeling_item_decided", "a reviewer already decided this item"
        )
    if skip:
        if asg.status == "done":
            raise ApiError(
                status.HTTP_409_CONFLICT, "labeling_item_answered", "you already answered this item"
            )
        asg.status = "skipped"
        db.commit()
        return {"status": item.status, "item_id": item.id, "retrained": False}
    try:
        clean = core.clean_label(
            project.task, label, core.label_names(project.schema), text_len=_text_len(item)
        )
    except core.LabelingError as exc:
        raise to_api(exc) from exc
    sug = (item.suggestion or {}).get("label")
    used = (
        sug is not None
        and project.task in ("classification", "multilabel")
        and core.agree(project.task, sug, clean)
    )
    ann = db.scalar(
        select(LabelingAnnotation).where(
            LabelingAnnotation.item_id == item.id, LabelingAnnotation.user_id == user.id
        )
    )
    if ann is None:
        ann = LabelingAnnotation(
            project_id=project.id, item_id=item.id, user_id=user.id, label={"label": clean}
        )
        db.add(ann)
    ann.label = {"label": clean}
    ann.used_suggestion = bool(used)
    ann.seconds = round(min(max(float(seconds), 0.0), 3600.0), 2) if seconds is not None else None
    asg.status = "done"
    db.flush()
    _recompute(db, project, item)
    db.commit()
    retrained = maybe_retrain(db, project)
    return {"status": item.status, "item_id": item.id, "retrained": retrained}


def adjudicate(
    db: Session, project: LabelingProject, user: Any, item_id: str, label: Any, note: str | None
) -> LabelingItem:
    require_reviewer(db, user, project)
    item = db.get(LabelingItem, item_id)
    if item is None or item.project_id != project.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "labeling_item_not_found", "item not found")
    try:
        clean = core.clean_label(
            project.task, label, core.label_names(project.schema), text_len=_text_len(item)
        )
    except core.LabelingError as exc:
        raise to_api(exc) from exc
    item.final_label = {"label": clean}
    item.final_source = "adjudicated"
    item.final_by = user.id
    item.final_at = now()
    item.final_note = (note or "").strip()[:500] or None
    item.status = "adjudicated"
    item.priority = 0.0
    db.commit()
    maybe_retrain(db, project)
    return item


def review_items(
    db: Session, project: LabelingProject, *, status_filter: str, offset: int, limit: int
) -> dict[str, Any]:
    stmt = select(LabelingItem).where(LabelingItem.project_id == project.id)
    if status_filter != "all":
        stmt = stmt.where(LabelingItem.status == status_filter)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = db.scalars(stmt.order_by(LabelingItem.ordinal).offset(offset).limit(limit)).all()
    ids = [i.id for i in items]
    anns: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if ids:
        for a in db.scalars(
            select(LabelingAnnotation)
            .where(LabelingAnnotation.item_id.in_(ids))
            .order_by(LabelingAnnotation.created_at)
        ).all():
            anns[a.item_id].append(
                {
                    "user_id": a.user_id,
                    "label": a.label["label"],
                    "used_suggestion": a.used_suggestion,
                    "seconds": a.seconds,
                }
            )
    return {
        "total": int(total),
        "offset": offset,
        "items": [
            {**item_view(project, i, suggestion=True, final=True), "annotations": anns[i.id]}
            for i in items
        ],
    }


def accept_suggestions(
    db: Session, project: LabelingProject, user: Any, min_confidence: float
) -> int:
    """A manager accepts the pre-labels at or above a confidence for items nobody decided yet."""
    n = 0
    for item in db.scalars(
        select(LabelingItem).where(LabelingItem.project_id == project.id, LabelingItem.status == "open")
    ).all():
        sug = item.suggestion or {}
        conf = sug.get("confidence")
        if sug.get("label") is None or conf is None or float(conf) < min_confidence:
            continue
        item.final_label = {"label": sug["label"]}
        item.final_source = "prelabel"
        item.final_by = user.id
        item.final_at = now()
        item.status = "agreed"
        item.priority = 0.0
        n += 1
    db.commit()
    return n


# ---------------------------------------------------------------- pre-labels


def _set_prelabel(
    db: Session, project: LabelingProject, sugg: dict[int, dict[str, Any]], meta: dict[str, Any]
) -> dict[str, Any]:
    names = core.label_names(project.schema)
    applied = skipped = 0
    for item in db.scalars(select(LabelingItem).where(LabelingItem.project_id == project.id)).all():
        s = sugg.get(item.ordinal)
        if s is None:
            continue
        try:
            label = core.clean_label(project.task, s["label"], names, text_len=_text_len(item))
        except core.LabelingError:
            skipped += 1
            continue
        conf = s.get("confidence")
        try:
            conf = round(float(conf), 4) if conf is not None else None
        except (TypeError, ValueError):
            conf = None
        item.suggestion = {
            "label": label,
            "confidence": conf,
            "source": meta["kind"],
            "ref": meta.get("ref"),
        }
        applied += 1
    cfg = dict(project.settings or {})
    cfg["prelabel"] = {**meta, "applied": applied, "skipped": skipped, "at": now().isoformat()}
    project.settings = cfg
    db.commit()
    return cfg["prelabel"]


def clear_prelabels(db: Session, project: LabelingProject) -> None:
    for item in db.scalars(
        select(LabelingItem).where(
            LabelingItem.project_id == project.id, LabelingItem.suggestion.is_not(None)
        )
    ).all():
        item.suggestion = None
    cfg = dict(project.settings or {})
    cfg["prelabel"] = None
    project.settings = cfg
    db.commit()


def prelabel_import(db: Session, project: LabelingProject, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Suggestions from anywhere (an outside model, a script): by item number or image name."""
    by_name: dict[str, int] = {}
    if project.modality == "image":
        for it in db.scalars(select(LabelingItem).where(LabelingItem.project_id == project.id)).all():
            by_name.setdefault(str(it.payload.get("name")), it.ordinal)
    sugg: dict[int, dict[str, Any]] = {}
    for r in rows:
        ordinal = r.get("ordinal")
        if ordinal is None and r.get("name") is not None:
            ordinal = by_name.get(str(r["name"]))
        if isinstance(ordinal, int) and 0 <= ordinal < project.item_count:
            sugg[ordinal] = r
    return _set_prelabel(db, project, sugg, {"kind": "import", "ref": None, "name": "imported"})


def prelabel_from_model(
    db: Session, project: LabelingProject, user: Any, deployment_id: str
) -> dict[str, Any]:
    """Suggestions from a deployed model; only for classification of rows or texts."""
    from pycaret_server.db import Deployment, Pipeline

    if project.modality == "image" or project.task != "classification":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "labeling_prelabel_unsupported",
            "a model can pre-label single-choice classification of rows or texts",
        )
    d = db.get(Deployment, deployment_id)
    if d is None or d.workspace_id != project.workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    pipe_row = db.get(Pipeline, d.pipeline_id) if d.pipeline_id else None
    if pipe_row is None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "labeling_prelabel_model_unavailable",
            "that model cannot be loaded",
        )
    ds = db.get(DataSource, project.data_source_id)
    dataset = db.get(Dataset, project.dataset_id) if project.dataset_id else None
    df = _read_csv(_dataset_blob(db, ds, dataset), typed=True, nrows=project.item_count)
    from pycaret_server.serving import conform_input, get_registry, predict_typed

    try:
        pipe = get_registry().get(d.endpoint_slug, pipe_row.stored_path)
        frame = conform_input(pipe, df)
        preds = [str(p) for p in list(predict_typed(pipe, frame))]
    except Exception as exc:  # noqa: BLE001
        _log.info("labeling prelabel failed: %s", type(exc).__name__)
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "labeling_prelabel_model_failed",
            "that model could not score this data; check that the columns match",
        ) from exc
    conf: list[float | None] = [None] * len(preds)
    try:
        import numpy as np

        proba = np.asarray(pipe.predict_proba(frame), dtype=float)
        if proba.ndim == 2 and proba.shape[0] == len(preds):
            conf = [float(x) for x in proba.max(axis=1)]
    except Exception:  # noqa: BLE001 - the label alone still helps
        pass
    sugg = {i: {"label": p, "confidence": c} for i, (p, c) in enumerate(zip(preds, conf, strict=True))}
    return _set_prelabel(db, project, sugg, {"kind": "model", "ref": d.id, "name": d.endpoint_slug})


def prelabel_from_llm(db: Session, project: LabelingProject, job_id: str) -> dict[str, Any]:
    """Suggestions from a finished AI labeling job on the same data (``llm_extract``)."""
    from pycaret_server.db import LLMExtractJob

    if project.modality == "image" or project.task != "classification":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "labeling_prelabel_unsupported",
            "an AI job can pre-label single-choice classification of rows or texts",
        )
    job = db.get(LLMExtractJob, job_id)
    if (
        job is None
        or job.workspace_id != project.workspace_id
        or job.data_source_id != project.data_source_id
    ):
        raise ApiError(status.HTTP_404_NOT_FOUND, "extract_job_not_found", "job not found")
    if (
        job.status != "succeeded"
        or job.mode != "classify"
        or not job.output_dataset_id
        or not job.output_columns
    ):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "labeling_prelabel_job_not_ready",
            "the AI labeling job must be a finished classification",
        )
    out = db.get(Dataset, job.output_dataset_id)
    ds = db.get(DataSource, project.data_source_id)
    df = _read_csv(_dataset_blob(db, ds, out))
    cols = list(job.output_columns)
    label_col, conf_col, undet_col = cols[0], cols[-2], cols[-1]
    if label_col not in df.columns or len(df) < project.item_count:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "labeling_prelabel_rows_mismatch",
            "the AI job ran on different rows than this project",
        )
    sugg: dict[int, dict[str, Any]] = {}
    for i in range(project.item_count):
        if str(df[undet_col].iloc[i]).lower() == "true" or not str(df[label_col].iloc[i]):
            continue
        try:
            c = float(df[conf_col].iloc[i])
        except (TypeError, ValueError):
            c = None
        sugg[i] = {"label": str(df[label_col].iloc[i]), "confidence": c}
    return _set_prelabel(db, project, sugg, {"kind": "llm", "ref": job.id, "name": job.provider or "ai"})


# ----------------------------------------------------------- active learning


def _labeled_count(db: Session, project: LabelingProject) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(LabelingItem)
            .where(LabelingItem.project_id == project.id, LabelingItem.status.in_(FINAL_STATES))
        )
        or 0
    )


def al_state(db: Session, project: LabelingProject) -> dict[str, Any]:
    st = dict((project.settings or {}).get("active_learning") or {})
    labeled = _labeled_count(db, project)
    enabled = bool(st.get("enabled"))
    since = labeled - int(st.get("labeled_at_last_run") or 0)
    return {
        "enabled": enabled,
        "every": st.get("every"),
        "measure": st.get("measure"),
        "strategy": st.get("strategy"),
        "last_run_at": st.get("last_run_at"),
        "info": st.get("info"),
        "labeled": labeled,
        "labeled_since_last_run": max(0, since),
        "retrain_due": bool(enabled and st.get("every") and since >= int(st["every"])),
    }


def default_strategy(project: LabelingProject) -> str:
    if project.modality in ("text", "tabular") and project.task in ("classification", "multilabel"):
        return "model"
    return "prelabel_confidence"


def run_active_learning(
    db: Session,
    project: LabelingProject,
    *,
    measure: str = "least_confidence",
    strategy: str | None = None,
) -> dict[str, Any]:
    strategy = strategy or default_strategy(project)
    if measure not in activelearn.MEASURES or strategy not in activelearn.STRATEGIES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "labeling_al_option_invalid",
            "unknown active learning option",
        )
    open_items = db.scalars(
        select(LabelingItem).where(LabelingItem.project_id == project.id, LabelingItem.status == "open")
    ).all()
    info: dict[str, Any]
    if strategy == "model":
        if default_strategy(project) != "model":
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "labeling_al_unsupported",
                "this kind of project can only rank by the confidence of the pre-labels",
            )
        done = db.scalars(
            select(LabelingItem).where(
                LabelingItem.project_id == project.id, LabelingItem.status.in_(FINAL_STATES)
            )
        ).all()
        labeled = [
            (activelearn.item_text(i.payload), i.final_label["label"]) for i in done if i.final_label
        ]
        try:
            scores, info = activelearn.score_with_model(
                labeled,
                [activelearn.item_text(i.payload) for i in open_items],
                multilabel=project.task == "multilabel",
                measure=measure,
            )
        except activelearn.NotEnoughLabels as exc:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "labeling_al_not_enough_labels",
                f"label at least {exc.need} items (with two or more answers of each kind) first",
                have=exc.have,
                need=exc.need,
            ) from exc
    else:
        if not any((i.suggestion or {}).get("confidence") is not None for i in open_items):
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "labeling_al_needs_prelabels",
                "add pre-labels with a confidence first; they decide what is uncertain",
            )
        scores = []
        for i in open_items:
            u = activelearn.confidence_uncertainty((i.suggestion or {}).get("confidence"))
            scores.append(u if u is not None else 0.5)
        info = {"trained_on": 0}
    for item, sc in zip(open_items, scores, strict=True):
        item.priority = round(float(sc), 5)
    cfg = dict(project.settings or {})
    prev = dict(cfg.get("active_learning") or {})
    cfg["active_learning"] = {
        **prev,
        "measure": measure,
        "strategy": strategy,
        "last_run_at": now().isoformat(),
        "labeled_at_last_run": _labeled_count(db, project),
        "info": {**info, "ranked": len(open_items)},
    }
    project.settings = cfg
    db.commit()
    return al_state(db, project)


def configure_active_learning(
    db: Session,
    project: LabelingProject,
    *,
    enabled: bool,
    every: int,
    measure: str,
    strategy: str | None,
) -> dict[str, Any]:
    cfg = dict(project.settings or {})
    prev = dict(cfg.get("active_learning") or {})
    cfg["active_learning"] = {
        **prev,
        "enabled": enabled,
        "every": every,
        "measure": measure,
        "strategy": strategy or default_strategy(project),
    }
    project.settings = cfg
    db.commit()
    return al_state(db, project)


def maybe_retrain(db: Session, project: LabelingProject) -> bool:
    """The retraining hook: re-rank the queue once enough new labels arrived (if switched on)."""
    try:
        st = al_state(db, project)
        if not st["retrain_due"]:
            return False
        run_active_learning(
            db, project, measure=st["measure"] or "least_confidence", strategy=st["strategy"]
        )
        return True
    except ApiError:
        db.rollback()
        return False
    except Exception:  # noqa: BLE001 - ranking never blocks a person's answer
        _log.warning("labeling retrain failed", exc_info=True)
        db.rollback()
        return False


# ------------------------------------------------------------------ progress


def progress(db: Session, project: LabelingProject) -> dict[str, Any]:
    counts = dict(
        db.execute(
            select(LabelingItem.status, func.count())
            .where(LabelingItem.project_id == project.id)
            .group_by(LabelingItem.status)
        ).all()
    )
    total = project.item_count
    decided = sum(int(counts.get(s, 0)) for s in FINAL_STATES)
    anns = db.scalars(
        select(LabelingAnnotation).where(LabelingAnnotation.project_id == project.id)
    ).all()
    items = {
        i.id: i
        for i in db.scalars(
            select(LabelingItem).where(
                LabelingItem.project_id == project.id, LabelingItem.n_annotations > 0
            )
        ).all()
    }
    per_item: dict[str, list[tuple[str, Any]]] = defaultdict(list)
    per_user: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"answered": 0, "seconds": [], "match": 0, "judged": 0, "from_suggestion": 0}
    )
    for a in sorted(anns, key=lambda x: (x.created_at, x.id)):
        per_item[a.item_id].append((a.user_id, a.label["label"]))
        u = per_user[a.user_id]
        u["answered"] += 1
        u["from_suggestion"] += 1 if a.used_suggestion else 0
        if a.seconds is not None:
            u["seconds"].append(a.seconds)
        it = items.get(a.item_id)
        if it is not None and it.final_label is not None and it.status in FINAL_STATES:
            u["judged"] += 1
            u["match"] += (
                1 if core.agree(project.task, a.label["label"], it.final_label["label"]) else 0
            )
    report = core.agreement_report(
        project.task,
        list(per_item.values()),
        core.label_names(project.schema),
        project.annotators_per_item,
    )
    day0 = (now() - timedelta(days=13)).date()
    by_day: Counter[str] = Counter()
    for a in anns:
        d = a.created_at.date() if a.created_at else None
        if d is not None and d >= day0:
            by_day[d.isoformat()] += 1
    days = [(day0 + timedelta(days=i)).isoformat() for i in range(14)]
    dist: Counter[str] = Counter()
    for it in db.scalars(
        select(LabelingItem).where(
            LabelingItem.project_id == project.id, LabelingItem.status.in_(FINAL_STATES)
        )
    ).all():
        lab = it.final_label["label"] if it.final_label else None
        if project.task == "classification":
            dist[str(lab)] += 1
        elif project.task == "multilabel":
            for x in lab or []:
                dist[x] += 1
        else:
            for x in lab or []:
                dist[x["label"]] += 1
    sugg_total = sum(u["from_suggestion"] for u in per_user.values())
    users = (
        {u.id: u for u in db.scalars(select(User).where(User.id.in_(list(per_user)))).all()}
        if per_user
        else {}
    )
    return {
        "total": total,
        "counts": {s: int(counts.get(s, 0)) for s in ("open", "agreed", "conflict", "adjudicated")},
        "labeled": decided,
        "percent_done": round(100 * decided / total, 1) if total else 0.0,
        "agreement": report,
        "annotators": [
            {
                "user_id": uid,
                "name": (users[uid].display_name or users[uid].email.split("@")[0])
                if uid in users
                else None,
                "answered": u["answered"],
                "avg_seconds": round(sum(u["seconds"]) / len(u["seconds"]), 1) if u["seconds"] else None,
                "agreement_with_final": round(u["match"] / u["judged"], 3) if u["judged"] else None,
                "used_suggestion": u["from_suggestion"],
            }
            for uid, u in sorted(per_user.items())
        ],
        "suggestion_accept_rate": round(sugg_total / len(anns), 3)
        if anns and project.task in ("classification", "multilabel")
        else None,
        "label_distribution": dict(sorted(dist.items(), key=lambda kv: -kv[1])),
        "daily": [{"day": d, "answers": by_day.get(d, 0)} for d in days],
        "active_learning": al_state(db, project),
        "prelabel": (project.settings or {}).get("prelabel"),
    }


# -------------------------------------------------------------------- export


def _clean_prefix(raw: str | None, existing: list[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9_]+", "_", (raw or "label").strip()).strip("_")[:40] or "label"
    if base[0].isdigit():
        base = "l_" + base
    taken = set(existing)
    suffixes = ("", "_source", "_by", "_at", "_prelabel", "_annotators")
    name, n = base, 2
    while any(f"{name}{s}" in taken for s in suffixes):
        name = f"{base}_{n}"
        n += 1
    return name


def export(
    db: Session,
    project: LabelingProject,
    user: Any,
    *,
    prefix: str | None,
    only_labeled: bool,
    name: str | None,
) -> dict[str, Any]:
    """Write the labels (with who / when / which pre-label) as a new immutable dataset version."""
    import pandas as pd

    items = db.scalars(
        select(LabelingItem)
        .where(LabelingItem.project_id == project.id)
        .order_by(LabelingItem.ordinal)
    ).all()
    labeled = [i for i in items if i.status in FINAL_STATES and i.final_label]
    if not labeled:
        raise ApiError(status.HTTP_409_CONFLICT, "labeling_nothing_to_export", "nothing is labeled yet")
    ds = db.get(DataSource, project.data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    ann_by_item: dict[str, list[str]] = defaultdict(list)
    for a in db.scalars(
        select(LabelingAnnotation)
        .where(LabelingAnnotation.project_id == project.id)
        .order_by(LabelingAnnotation.created_at)
    ).all():
        ann_by_item[a.item_id].append(a.user_id)

    def cells(item: LabelingItem | None, p: str) -> dict[str, str]:
        if item is None or not item.final_label or item.status not in FINAL_STATES:
            return {
                p: "",
                f"{p}_source": "",
                f"{p}_by": "",
                f"{p}_at": "",
                f"{p}_prelabel": "",
                f"{p}_annotators": "",
            }
        by = item.final_by or ""
        if item.final_source == "consensus":
            by = "|".join(ann_by_item.get(item.id, []))
        sug = item.suggestion or {}
        pre = ""
        if sug.get("label") is not None:
            pre = f"{sug.get('source')}:{core.label_text(project.task, sug['label'])}"
        return {
            p: core.label_text(project.task, item.final_label["label"]),
            f"{p}_source": item.final_source or "",
            f"{p}_by": by,
            f"{p}_at": item.final_at.isoformat() if item.final_at else "",
            f"{p}_prelabel": pre,
            f"{p}_annotators": str(item.n_annotations),
        }

    by_ord = {i.ordinal: i for i in items}
    if project.modality == "image":
        base = pd.DataFrame(
            [
                {"image_name": i.payload.get("name", ""), "image_sha256": i.payload.get("sha256", "")}
                for i in items
            ]
        )
    else:
        dataset = db.get(Dataset, project.dataset_id) if project.dataset_id else None
        blob = _dataset_blob(db, ds, dataset)
        if hashlib.sha256(blob).hexdigest() != project.source_hash:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "labeling_source_changed",
                "the data changed since this project was created; start a new project on the new version",
            )
        base = _read_csv(blob, nrows=project.item_count)
    p = _clean_prefix(prefix, [str(c) for c in base.columns])
    extra = pd.DataFrame([cells(by_ord.get(i), p) for i in range(len(base))])
    from pycaret_server.images.features import csv_safe

    # Only the cells we write are defused; the person's own columns stay as they were.
    for c in extra.columns:
        extra[c] = [csv_safe(v) if v else v for v in extra[c]]
    if project.modality == "image":
        base["image_name"] = [csv_safe(v) if v else v for v in base["image_name"]]
    frame = pd.concat([base.reset_index(drop=True), extra], axis=1)
    if only_labeled:
        frame = frame[frame[p] != ""].reset_index(drop=True)
    record: dict[str, Any] = {
        "at": now().isoformat(),
        "by": user.id,
        "prefix": p,
        "rows": int(len(frame)),
        "labeled": len(labeled),
        "only_labeled": only_labeled,
        "task": project.task,
    }
    if project.modality == "image":
        out_ds = _write_new_source(db, project, ds, user, frame, name)
        record.update({"data_source_id": out_ds.id, "dataset_id": None, "version": 1})
        db.add(
            Lineage(
                workspace_id=project.workspace_id,
                source_kind="data_source",
                source_id=ds.id,
                target_kind="data_source",
                target_id=out_ds.id,
                relation="labeled_into",
                metadata_json={"project_id": project.id, "labeled": len(labeled)},
            )
        )
    else:
        from pycaret_server.llm_extract import runner

        try:
            snap = runner._write_version(db, ds, user.id, frame, trigger="labeling")  # noqa: SLF001
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            _log.warning("labeling export failed (%s)", type(exc).__name__)
            raise ApiError(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "labeling_export_failed",
                "the new dataset version could not be saved",
            ) from exc
        record.update({"data_source_id": ds.id, "dataset_id": snap.id, "version": snap.version})
    cfg = dict(project.settings or {})
    cfg["exports"] = [*(cfg.get("exports") or []), record][-20:]
    project.settings = cfg
    db.commit()
    return {
        **record,
        "columns": [p, f"{p}_source", f"{p}_by", f"{p}_at", f"{p}_prelabel", f"{p}_annotators"],
    }


def _write_new_source(
    db: Session, project: LabelingProject, ds: DataSource, user: Any, frame: Any, name: str | None
) -> DataSource:
    from pycaret_server.billing.plans import check_dataset_count, check_dataset_upload
    from pycaret_server.datasources.csv_text import csv_summary
    from pycaret_server.datasources.uploads import upload_key
    from pycaret_server.images.features import _free_name
    from pycaret_server.storage import get_object_store

    check_dataset_count(db, project.workspace_id)
    with tempfile.TemporaryDirectory(prefix="labeling-") as tmp:
        target = Path(tmp) / "labels.csv"
        frame.to_csv(target, index=False, encoding="utf-8")
        blob = target.read_bytes()
        check_dataset_upload(db, project.workspace_id, len(blob))
        _names, rows = csv_summary(target)
        with target.open("rb") as fh:
            uri = get_object_store().put_file(
                upload_key(project.workspace_id, str(uuid.uuid4()), ".csv"), fh
            )
    out = DataSource(
        workspace_id=project.workspace_id,
        name=_free_name(db, project.workspace_id, (name or f"{project.name} (labels)")[:120]),
        kind="csv_upload",
        description=f"Labels of {project.name}, made from {ds.name}",
        config={
            "path": uri,
            "sha256": hashlib.sha256(blob).hexdigest(),
            "size_bytes": len(blob),
            "rows": rows,
            "columns": [str(c) for c in frame.columns],
            "source_format": "labeling",
            "uploaded_at": now().isoformat(),
            "labeling": {"project_id": project.id, "source_id": ds.id},
        },
        created_by=user.id,
    )
    db.add(out)
    db.flush()
    return out
