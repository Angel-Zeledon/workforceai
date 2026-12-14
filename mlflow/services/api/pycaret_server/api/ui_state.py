"""The caller's own shell state (nav-personas): persona preset, recents, pins, nav groups.

  GET     /auth/me/ui-state              every stored key
  GET     /auth/me/ui-state/{key}        one key (``value`` null when unset)
  PUT     /auth/me/ui-state/{key}        {value}  replace
  DELETE  /auth/me/ui-state/{key}

Account routes (``/auth/`` prefix): no workspace permission is involved, a
person only ever reads and writes their own rows. Keys are an allow-list and
each value is validated by its own schema, so the table cannot become a
general-purpose store.
"""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Response, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.auth import CurrentUser
from pycaret_server.db import User, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ui_state.models import UserUiState

router = APIRouter(tags=["ui-state"])

#: Largest value stored under one key.
MAX_UI_STATE_BYTES = 16 * 1024
#: Persona ids of the web app (data engineer, data scientist, data analyst, ML engineer, agentic engineer).
PERSONAS = ("de", "ds", "da", "mle", "ae")
#: Sidebar group ids of the web app.
NAV_GROUPS = ("home", "data", "analyze", "build", "ai", "ship", "automate")

_STRICT = ConfigDict(extra="forbid")


class PersonaState(BaseModel):
    """``ui.persona``: the presets the person picked (first = primary) or that they skipped the question."""

    model_config = _STRICT
    personas: list[Literal["de", "ds", "da", "mle", "ae"]] = Field(
        default_factory=list, max_length=5
    )
    dismissed: bool = False


class ShellItem(BaseModel):
    """An entity the person opened or pinned."""

    model_config = _STRICT
    path: str = Field(min_length=1, max_length=300, pattern=r"^/[^\s]*$")
    label: str = Field(min_length=1, max_length=160)
    kind: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    ws_id: str | None = Field(default=None, max_length=64)
    at: str | None = Field(default=None, max_length=40)


class RecentsState(BaseModel):
    """``ui.recents``: newest first, capped."""

    model_config = _STRICT
    items: list[ShellItem] = Field(default_factory=list, max_length=20)


class PinsState(BaseModel):
    """``ui.pins``: in the person's own order, capped."""

    model_config = _STRICT
    items: list[ShellItem] = Field(default_factory=list, max_length=30)


class NavGroupsState(BaseModel):
    """``ui.navGroups``: which sidebar groups the person opened or closed by hand."""

    model_config = _STRICT
    open: dict[Literal["home", "data", "analyze", "build", "ai", "ship", "automate"], bool] = Field(
        default_factory=dict
    )


SOUND_CUES = ("success", "failure", "alert", "approval", "mention", "message", "click")


class QuietHours(BaseModel):
    model_config = _STRICT
    enabled: bool = False
    start: str = Field(default="22:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(default="08:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class SoundsState(BaseModel):
    """``ui.sounds``: notification sounds (master switch, volume, per-cue toggles, quiet hours)."""

    model_config = _STRICT
    enabled: bool = True
    volume: float = Field(default=0.6, ge=0, le=1)
    cues: dict[Literal["success", "failure", "alert", "approval", "mention", "message", "click"], bool] = Field(
        default_factory=dict
    )
    quiet: QuietHours | None = None


#: key -> schema. The only keys this API stores.
SCHEMAS: dict[str, type[BaseModel]] = {
    "ui.persona": PersonaState,
    "ui.recents": RecentsState,
    "ui.pins": PinsState,
    "ui.navGroups": NavGroupsState,
    "ui.sounds": SoundsState,
}

UiKey = Annotated[str, Path(pattern=r"^ui\.(persona|recents|pins|navGroups|sounds)$")]


class UiStateWrite(BaseModel):
    """Request body for ``PUT /auth/me/ui-state/{key}``."""

    value: dict[str, Any]


class UiStateItem(BaseModel):
    """One of the caller's values; ``value`` is null when unset."""

    key: str
    value: dict[str, Any] | None = None
    updated_at: Any = None


class UiStateList(BaseModel):
    items: list[UiStateItem] = Field(default_factory=list)


def _row(db: Session, user: User, key: str) -> UserUiState | None:
    return db.scalar(
        select(UserUiState).where(UserUiState.user_id == user.id, UserUiState.key == key)
    )


def _item(row: UserUiState) -> UiStateItem:
    return UiStateItem(key=row.key, value=row.value, updated_at=row.updated_at)


def validate_value(key: str, value: dict[str, Any]) -> dict[str, Any]:
    """The value normalised by its key's schema; coded 422 / 413 otherwise."""
    schema = SCHEMAS.get(key)
    if schema is None:  # the path pattern already refuses unknown keys
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "ui_state_unknown_key", "unknown UI state key", key=key
        )
    try:
        text = json.dumps(value, separators=(",", ":"), allow_nan=False)
    except ValueError as exc:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_request", str(exc)) from exc
    if len(text.encode("utf8")) > MAX_UI_STATE_BYTES:
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "ui_state_too_large",
            f"UI state is larger than {MAX_UI_STATE_BYTES // 1024} KB",
            limit_kb=MAX_UI_STATE_BYTES // 1024,
        )
    try:
        parsed = schema.model_validate(value)
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(p) for p in first.get("loc", ())) or "value"
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "ui_state_invalid",
            f"invalid value for {key}: {field}",
            key=key,
            field=field,
        ) from exc
    out = parsed.model_dump(exclude_none=True)
    if key == "ui.persona":
        # Keep the person's order, drop repeats.
        out["personas"] = list(dict.fromkeys(out.get("personas", [])))
    return out


@router.get("/auth/me/ui-state", response_model=UiStateList)
def list_ui_state(user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> UiStateList:
    """Every value the caller stored."""
    rows = db.scalars(
        select(UserUiState).where(UserUiState.user_id == user.id).order_by(UserUiState.key)
    ).all()
    return UiStateList(items=[_item(r) for r in rows])


@router.get("/auth/me/ui-state/{key}", response_model=UiStateItem)
def get_ui_state(
    key: UiKey, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> UiStateItem:
    """One value; ``value`` is ``null`` when nothing is stored."""
    row = _row(db, user, key)
    return _item(row) if row is not None else UiStateItem(key=key)


@router.put("/auth/me/ui-state/{key}", response_model=UiStateItem)
def put_ui_state(
    key: UiKey,
    payload: UiStateWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> UiStateItem:
    """Store (replace) one value."""
    value = validate_value(key, payload.value)
    row = _row(db, user, key)
    if row is None:
        row = UserUiState(user_id=user.id, key=key, value=value)
        db.add(row)
    else:
        row.value = value
    try:
        db.commit()
    except IntegrityError:
        # Another tab stored the same key first: overwrite its value.
        db.rollback()
        row = _row(db, user, key)
        if row is None:
            raise
        row.value = value
        db.commit()
    db.refresh(row)
    return _item(row)


@router.delete("/auth/me/ui-state/{key}", status_code=status.HTTP_204_NO_CONTENT)
def delete_ui_state(
    key: UiKey, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> Response:
    """Forget one value (idempotent)."""
    db.execute(
        delete(UserUiState)
        .where(UserUiState.user_id == user.id, UserUiState.key == key)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
