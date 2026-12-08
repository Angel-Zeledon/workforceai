"""Public prediction forms of a deployment.

Authenticated side (under ``/api/v1``): an editor makes ONE form per deployment,
renames or hides its fields, sets the title / description / logo and an optional
yes/no decision, and can turn it off, rotate its link or delete it.

Public side (no authentication, no cookies, no CORS): ``GET|POST /f/{token}`` is
the HTML page (a plain form post, no scripts), ``GET /f/{token}/logo`` its logo,
and ``GET /api/v1/public/forms/{token}`` + ``POST .../predict`` the JSON twin.
All of them are bound to the form token, not to the deployment's own access
mode. An unknown, malformed, disabled or rotated-away token, and a workspace
that turned public sharing off, answer the same 404.

The token is 32 random bytes, url-safe; only its SHA-256 is stored, so the link
is shown once (at creation and at rotation).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
from datetime import UTC, datetime
from typing import Annotated, Any
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from pycaret_server.agency import core, logos
from pycaret_server.agency.core import Brand
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.shares import (
    TOKEN_RE,
    _creator_still_in,
    hash_token,
    new_token,
    public_base_url,
    sharing_enabled,
)
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.billing import plans
from pycaret_server.config import get_settings
from pycaret_server.db import (
    Client,
    Deployment,
    Pipeline,
    Project,
    PublicForm,
    PublicFormUsage,
    Run,
    Workspace,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.pubform import explain, page, schema
from pycaret_server.ratelimit import client_ip, enforce_limit
from pycaret_server.serving import get_registry, pipeline_input_columns
from pycaret_server.texts.deployment import text_features_of

log = logging.getLogger(__name__)

router = APIRouter(tags=["Public forms"])
#: Mounted without a prefix: the HTML page lives under ``/f``.
pages_router = APIRouter(tags=["Public"], include_in_schema=False)

LOGO_FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}
LOGO_BOX = 400  # the stored logo fits in this square
PAGE_BODY_MAX = 32_000
DEFAULT_TITLE = "Prediction form"
REPORT_ADDRESS = "sales@mlflow.es"


# ----------------------------------------------------------------- helpers


def _utc(v: datetime | None) -> datetime | None:
    return v.replace(tzinfo=UTC) if v is not None and v.tzinfo is None else v


def _month() -> str:
    return datetime.now(UTC).strftime("%Y-%m")


def month_usage(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(PublicFormUsage.count).where(
                PublicFormUsage.workspace_id == workspace_id, PublicFormUsage.month == _month()
            )
        )
        or 0
    )


def month_cap(db: Session, workspace_id: str) -> int | None:
    """Predictions per month the workspace's plan allows (``None``: unlimited)."""
    _plan, limits = plans._workspace_limits(db, workspace_id)
    return None if limits is None else limits.max_form_predictions_per_month


def _reserve_usage(db: Session, workspace_id: str, cap: int | None) -> bool:
    """Take one prediction from the month's budget, atomically (one conditional UPDATE).

    ``False`` when the cap is reached. The slot is committed at once, so a
    concurrent request sees it; :func:`_release_usage` gives it back on failure.
    """
    month = _month()
    where = [PublicFormUsage.workspace_id == workspace_id, PublicFormUsage.month == month]
    if cap is not None:
        where.append(PublicFormUsage.count < cap)
    stmt = update(PublicFormUsage).where(*where).values(count=PublicFormUsage.count + 1)
    if db.execute(stmt).rowcount:
        db.commit()
        return True
    row = db.scalar(
        select(PublicFormUsage.count).where(
            PublicFormUsage.workspace_id == workspace_id, PublicFormUsage.month == month
        )
    )
    if row is not None or (cap is not None and cap < 1):
        db.rollback()
        return False
    try:  # the first prediction of the month makes the row
        with db.begin_nested():
            db.add(PublicFormUsage(workspace_id=workspace_id, month=month, count=1))
        db.commit()
        return True
    except IntegrityError:  # a concurrent request made it first
        db.rollback()
        ok = bool(db.execute(stmt).rowcount)
        db.commit()
        return ok


def _release_usage(db: Session, workspace_id: str) -> None:
    db.execute(
        update(PublicFormUsage)
        .where(
            PublicFormUsage.workspace_id == workspace_id,
            PublicFormUsage.month == _month(),
            PublicFormUsage.count > 0,
        )
        .values(count=PublicFormUsage.count - 1)
    )
    db.commit()


def _deployment(db: Session, user: Any, deployment_id: str) -> Deployment:
    """The deployment, or the same 404 whether it does not exist or is another workspace's."""
    gone = ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    d = db.get(Deployment, deployment_id)
    if d is None or d.status == "external":
        raise gone
    try:
        _require_access(user, db, d.workspace_id)
    except HTTPException:
        raise gone from None
    return d


def _form_of(db: Session, d: Deployment) -> PublicForm | None:
    return db.scalar(select(PublicForm).where(PublicForm.deployment_id == d.id))


def _admin_view(db: Session, form: PublicForm) -> dict[str, Any]:
    return {
        "id": form.id,
        "deployment_id": form.deployment_id,
        "enabled": form.enabled,
        "title": form.title,
        "description": form.description,
        "has_logo": form.logo_etag is not None,
        "fields": schema.admin_view(form.fields),
        "decision": form.decision,
        "task": (form.meta or {}).get("task"),
        "classes": (form.meta or {}).get("classes") or [],
        "predictions_total": form.predictions_total,
        "predictions_month": month_usage(db, form.workspace_id),
        "month_cap": month_cap(db, form.workspace_id),
        "last_used_at": _utc(form.last_used_at).isoformat() if form.last_used_at else None,
        "created_at": _utc(form.created_at).isoformat() if form.created_at else None,
        "token_rotated_at": _utc(form.token_rotated_at).isoformat()
        if form.token_rotated_at
        else None,
    }


def _link(token: str) -> dict[str, str]:
    return {"token": token, "path": f"/f/{token}", "url": f"{public_base_url()}/f/{token}"}


def _require_ready(ws: Workspace) -> None:
    if not sharing_enabled(ws):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "public_sharing_disabled",
            "public sharing is turned off for this workspace",
        )
    if public_base_url() is None:
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "public_sharing_unavailable",
            "public links are not available: the server has no public address configured",
        )


def _manage_limit(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(
        request,
        "form:manage",
        str(user.id),
        s.rate_limit_form_manage,
        s.rate_limit_form_manage_window_seconds,
    )


def _training_frame(db: Session, run: Run) -> tuple[Any, str | None]:
    """The run's data frame and its target column."""
    from pycaret_server.api.plots import load_run_frame

    df = load_run_frame(run, db)
    snap = run.snapshot or {}
    target = snap.get("target")
    if not target and snap.get("sklearn_dataset"):
        try:
            from pycaret_server.runs.plans import load_sklearn_dataset

            _, target = load_sklearn_dataset(snap["sklearn_dataset"])
        except Exception:  # noqa: BLE001
            target = None
    return df, (str(target) if target else None)


def _build_schema(db: Session, d: Deployment) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """``(fields, meta)`` for the deployment's model, from its training data."""
    pipe_row = db.get(Pipeline, d.pipeline_id) if d.pipeline_id else None
    run = db.get(Run, pipe_row.origin_run_id) if pipe_row and pipe_row.origin_run_id else None
    unavailable = ApiError(
        status.HTTP_409_CONFLICT,
        "form_schema_unavailable",
        "the training data of this model is not available, so the form cannot be built",
    )
    if pipe_row is None or run is None:
        raise unavailable
    text_info = text_features_of(db, d)
    if text_info is not None:  # a text classifier: one textarea, the classes come from training
        return [schema.longtext_field(str(text_info["text_column"]))], {
            "task": "classification",
            "classes": [str(c) for c in text_info.get("classes", [])][: schema.MAX_CLASSES],
        }
    try:
        df, target = _training_frame(db, run)
        pipe = get_registry().get(d.endpoint_slug, pipe_row.stored_path)
    except Exception:  # noqa: BLE001 - dataset or artifact gone
        log.warning("form schema: data or model of %s unavailable", d.id, exc_info=True)
        raise unavailable from None
    if df is None:
        raise unavailable
    columns = pipeline_input_columns(pipe) or [c for c in df.columns if str(c) != target]
    columns = [str(c) for c in columns]
    if any(c not in df.columns for c in columns):
        raise unavailable
    if len(columns) > get_settings().form_max_fields:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "form_too_many_fields",
            f"this model has more than {get_settings().form_max_fields} inputs",
            max=get_settings().form_max_fields,
        )
    s = get_settings()
    fields = schema.build_fields(
        df, columns, min_count=s.form_min_category_count, max_ratio=s.form_max_category_ratio
    )
    classes = [c for c in getattr(pipe, "classes_", [])] if hasattr(pipe, "predict_proba") else []
    meta: dict[str, Any] = {
        "task": "classification" if classes else "regression",
        "classes": [str(_py(c)) for c in classes][: schema.MAX_CLASSES],
    }
    return fields, meta


def _py(v: Any) -> Any:
    return v.item() if hasattr(v, "item") else v


# --------------------------------------------------------------- schemas


class FormCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=500)


class FieldEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(max_length=16)
    label: str | None = Field(default=None, max_length=schema.LABEL_MAX)
    help: str | None = Field(default=None, max_length=schema.HELP_MAX)
    hidden: bool | None = None
    default: Any = None


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    positive_class: str = Field(min_length=1, max_length=60)
    threshold: float = Field(gt=0, lt=1)
    yes_text: str = Field(min_length=1, max_length=40)
    no_text: str = Field(min_length=1, max_length=40)


class FormPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    enabled: bool | None = None
    fields: list[FieldEdit] | None = Field(default=None, max_length=200)
    #: ``null`` removes the decision.
    decision: DecisionBody | None = None


class Answers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: ``{field key: answer}`` as listed by ``GET /public/forms/{token}``.
    values: dict[str, Any] = Field(default_factory=dict, max_length=200)


# --------------------------------------------------------- authenticated


@router.get("/deployments/{deployment_id}/form", summary="The public form of a deployment")
def get_form(
    deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """The form's settings and usage, or ``form: null``. The link itself is never returned again."""
    d = _deployment(db, user, deployment_id)
    form = _form_of(db, d)
    ws = db.get(Workspace, d.workspace_id)
    return {
        "form": _admin_view(db, form) if form else None,
        "sharing_enabled": sharing_enabled(ws),
        "available": public_base_url() is not None,
    }


@router.post(
    "/deployments/{deployment_id}/form",
    status_code=status.HTTP_201_CREATED,
    summary="Create the public form of a deployment",
    responses={
        403: {"description": "Not an editor, or public sharing is turned off."},
        409: {"description": "The deployment already has a form, or its data is gone."},
    },
)
def create_form(
    deployment_id: str,
    body: FormCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Build the form from the model's inputs; the response holds the link once.

    Needs the editor role and a browser session (API keys are refused).
    """
    d = _deployment(db, user, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    ws = db.get(Workspace, d.workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    _require_ready(ws)
    _manage_limit(request, user)
    if d.status != "active":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "form_deployment_not_active",
            "the deployment must be active to have a public form",
        )
    if _form_of(db, d) is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT, "form_exists", "this deployment already has a public form"
        )
    cap = get_settings().form_max_per_workspace
    n = db.scalar(select(func.count()).select_from(PublicForm).where(PublicForm.workspace_id == ws.id))
    if int(n or 0) >= cap:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "form_limit_reached",
            f"this workspace has {cap} public forms; delete one to create another",
            max=cap,
        )
    fields, meta = _build_schema(db, d)
    title = schema.clean_text(body.title or "", 120)
    token = new_token()
    form = PublicForm(
        workspace_id=ws.id,
        deployment_id=d.id,
        created_by=user.id,
        token_hash=hash_token(token),
        # Not public until the editor has looked at the questions and publishes.
        enabled=False,
        title=title or DEFAULT_TITLE,
        description=schema.clean_text(body.description or "", 500),
        fields=fields,
        meta=meta,
    )
    db.add(form)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT, "form_exists", "this deployment already has a public form"
        ) from None
    return {**_admin_view(db, form), **_link(token)}


def _own_form(db: Session, user: Any, deployment_id: str) -> PublicForm:
    d = _deployment(db, user, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    form = _form_of(db, d)
    if form is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "form_not_found", "this deployment has no form")
    return form


def _field_error(key: str, code: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "form_field_invalid",
        f"the field {key!r} cannot be saved: {code}",
        field=key,
        reason=code,
    )


@router.patch("/deployments/{deployment_id}/form", summary="Edit the public form")
def patch_form(
    deployment_id: str,
    body: FormPatch,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Rename or hide fields, change the texts, the decision, or publish / turn the form off.

    Browser session only. Publishing (``enabled: true``) makes the person who does it
    the form's owner: like a share link, a form stops answering when its owner leaves.
    """
    form = _own_form(db, user, deployment_id)
    sent = body.model_fields_set
    if body.enabled:  # publishing is the sensitive step: it is rate limited like creating
        _manage_limit(request, user)
        ws = db.get(Workspace, form.workspace_id)
        if ws is not None:
            _require_ready(ws)
        form.created_by = user.id
    if body.title is not None:
        form.title = schema.clean_text(body.title, 120) or form.title
    if body.description is not None:
        form.description = schema.clean_text(body.description, 500)
    if body.enabled is not None:
        form.enabled = body.enabled
    if body.fields is not None:
        edits = [e.model_dump(exclude_unset=True) for e in body.fields]
        try:
            new_fields = schema.apply_edits(form.fields, edits)
        except schema.FieldError as exc:
            key = next(
                (e["key"] for e in edits if e["key"] not in {f["key"] for f in form.fields}),
                edits[0]["key"] if edits else "",
            )
            raise _field_error(key, exc.code) from None
        try:
            schema.check_hidden_defaults(new_fields)
        except schema.FieldError:
            bad = next(f["key"] for f in new_fields if f.get("hidden") and f.get("default") is None)
            raise _field_error(bad, "required") from None
        if all(f.get("hidden") for f in new_fields):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "form_needs_visible_field",
                "at least one field must stay visible",
            )
        form.fields = new_fields
    if "decision" in sent:
        if body.decision is None:
            form.decision = None
        else:
            classes = (form.meta or {}).get("classes") or []
            if (
                (form.meta or {}).get("task") != "classification"
                or len(classes) != 2
                or body.decision.positive_class not in classes
            ):
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "form_decision_invalid",
                    "a decision needs a model that answers with exactly two classes",
                )
            dec = body.decision
            form.decision = {
                "positive_class": dec.positive_class,
                "threshold": dec.threshold,
                "yes_text": schema.clean_text(dec.yes_text, 40),
                "no_text": schema.clean_text(dec.no_text, 40),
            }
    db.commit()
    return _admin_view(db, form)


@router.post(
    "/deployments/{deployment_id}/form/rotate",
    summary="Replace the form's link with a new one",
)
def rotate_form(
    deployment_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The old link stops working at once; the new one is returned once. Browser session only."""
    form = _own_form(db, user, deployment_id)
    ws = db.get(Workspace, form.workspace_id)
    if ws is not None:
        _require_ready(ws)
    _manage_limit(request, user)
    token = new_token()
    form.created_by = user.id  # whoever replaces the link owns the form
    form.token_hash = hash_token(token)
    form.token_rotated_at = datetime.now(UTC)
    db.commit()
    return {**_admin_view(db, form), **_link(token)}


@router.delete(
    "/deployments/{deployment_id}/form",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete the public form",
)
def delete_form(
    deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> Response:
    form = _own_form(db, user, deployment_id)
    db.delete(form)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _read_capped(request: Request, cap: int) -> bytes | None:
    """The request body, or ``None`` when it is larger than ``cap`` bytes."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > cap:
        return None
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > cap:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _clean_logo(data: bytes, ctype: str) -> bytes:
    """The logo decoded, size-checked and drawn again as a small PNG (no metadata, no surprises)."""
    from PIL import Image

    bad_type = ApiError(
        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        "form_logo_type",
        "the logo must be a PNG, JPEG or WebP image",
    )
    expected = LOGO_FORMATS.get(ctype)
    if expected is None or len(data) < 16:
        raise bad_type
    max_px = get_settings().form_logo_max_pixels
    try:
        img = Image.open(io.BytesIO(data), formats=[expected])  # only the declared format is tried
        if img.format != expected:
            raise bad_type
        width, height = img.size
        if width < 1 or height < 1 or width * height > max_px:
            raise ApiError(
                status.HTTP_413_CONTENT_TOO_LARGE,
                "form_logo_dimensions",
                f"the logo may have at most {max_px // 1000} thousand pixels",
                max_px=max_px,
            )
        img.load()
        flat = Image.new("RGBA", img.size)
        flat.paste(img.convert("RGBA"))  # a new image: nothing but pixels is kept
    except ApiError:
        raise
    except Image.DecompressionBombError:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "form_logo_dimensions",
            f"the logo may have at most {max_px // 1000} thousand pixels",
            max_px=max_px,
        ) from None
    except Exception:  # noqa: BLE001 - a broken or hostile file is just "not an image"
        raise bad_type from None
    flat.thumbnail((LOGO_BOX, LOGO_BOX))
    out = io.BytesIO()
    flat.save(out, "PNG", optimize=True)
    return out.getvalue()


def _store_logo(db: Session, form: PublicForm, data: bytes, ctype: str) -> dict[str, Any]:
    png = _clean_logo(data, ctype)
    form.logo = png
    form.logo_type = "image/png"
    form.logo_etag = hashlib.sha256(png).hexdigest()[:16]
    db.commit()
    return _admin_view(db, form)


@router.put(
    "/deployments/{deployment_id}/form/logo",
    summary="Set the form's logo (raw image body: PNG, JPEG or WebP)",
)
async def put_logo(
    deployment_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The body is the image; ``Content-Type`` names its type. SVG is refused.

    Browser session only. The picture is decoded, limited in pixels and stored
    again as a small PNG without metadata.
    """
    form = await run_in_threadpool(_own_form, db, user, deployment_id)  # who you are, first
    cap = get_settings().form_logo_max_bytes
    data = await _read_capped(request, cap)
    if data is None:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "form_logo_too_large",
            f"the logo must be at most {cap // 1000} KB",
            max_kb=cap // 1000,
        )
    ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    return await run_in_threadpool(_store_logo, db, form, data, ctype)


@router.delete(
    "/deployments/{deployment_id}/form/logo",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove the form's logo",
)
def delete_logo(
    deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> Response:
    form = _own_form(db, user, deployment_id)
    form.logo = None
    form.logo_type = None
    form.logo_etag = None
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ public


def public_headers() -> dict[str, str]:
    return {
        "X-Robots-Tag": "noindex, nofollow, noarchive",
        "Content-Security-Policy": page.CSP,
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), interest-cohort=()",
        "Cache-Control": "no-store",
    }


def _killed(form_id: str) -> bool:
    """The operator switch: ``PYCARET_FORM_DISABLED_IDS`` lists form ids that never answer."""
    raw = get_settings().form_disabled_ids
    return bool(raw) and form_id in {x.strip() for x in raw.split(",") if x.strip()}


def find_live_form(db: Session, token: str) -> PublicForm | None:
    """The form for ``token`` when it works.

    Published, not killed by the operator, sharing on in its workspace, its owner
    still in that workspace (like a share link), and a public address configured.
    """
    if public_base_url() is None or not TOKEN_RE.match(token):
        return None
    form = db.scalar(select(PublicForm).where(PublicForm.token_hash == hash_token(token)))
    if form is None or not form.enabled or _killed(form.id):
        return None
    if not sharing_enabled(db.get(Workspace, form.workspace_id)):
        return None
    if not _creator_still_in(db, form):  # type: ignore[arg-type] - same two columns as a share
        return None
    return form


def _view_guard(request: Request) -> str:
    s = get_settings()
    ip = client_ip(request, s)
    enforce_limit(
        request, "form:view", ip, s.rate_limit_form_view_ip, s.rate_limit_form_view_window_seconds
    )
    return ip


def _miss(request: Request, ip: str) -> None:
    s = get_settings()
    enforce_limit(
        request, "form:miss", ip, s.rate_limit_form_miss_ip, s.rate_limit_form_miss_window_seconds
    )


def _lookup(request: Request, db: Session, token: str) -> PublicForm | None:
    """Guard first, then the token: the form, or ``None`` (counted as a miss)."""
    ip = _view_guard(request)
    form = find_live_form(db, token)
    if form is None:
        _miss(request, ip)
    else:  # agency mode: the client's colour and logo, resolved now (Team plan)
        form.agency_brand = _brand_of(db, form)  # type: ignore[attr-defined]
    return form


def _brand_of(db: Session, form: PublicForm) -> Brand | None:
    dep = db.get(Deployment, form.deployment_id)
    pid = core.project_id_of_deployment(db, dep) if dep is not None else None
    return core.brand_for_project(db, db.get(Project, pid) if pid else None)


def _not_found_json() -> JSONResponse:
    return JSONResponse(
        status_code=404,
        content={"detail": "form not found", "code": "form_not_found", "params": {}},
        headers=public_headers(),
    )


class InputErrors(Exception):
    """The answers do not fit the schema; ``errors`` is ``{field key: code}``."""

    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("invalid input")
        self.errors = errors


def _public_form(form: PublicForm) -> dict[str, Any]:
    return {
        "id": form.id,
        "title": form.title,
        "description": form.description,
        "has_logo": form.logo_etag is not None,
        "logo_version": form.logo_etag,
        "fields": schema.public_view(form.fields),
        "meta": {"task": (form.meta or {}).get("task")},
    }


def predict_for_form(
    db: Session, request: Request, form: PublicForm, values: dict[str, Any]
) -> dict[str, Any]:
    """Validate, check the limits, predict and explain. Raises :class:`InputErrors` or ``ApiError``."""
    s = get_settings()
    ip = client_ip(request, s)
    win = s.rate_limit_form_predict_window_seconds
    # Every address is limited across all forms, per minute and per day, and on this form.
    enforce_limit(request, "form:predict:ip", ip, s.rate_limit_form_predict_ip_global, win)
    enforce_limit(request, "form:predict:ip:day", ip, s.rate_limit_form_predict_ip_day, 86400)
    enforce_limit(request, f"form:predict:{form.id}", ip, s.rate_limit_form_predict_ip, win)
    enforce_limit(request, "form:predict:all", form.id, s.rate_limit_form_predict_form, win)
    enforce_limit(request, "form:predict:day", form.id, s.form_daily_cap, 86400)
    d = db.get(Deployment, form.deployment_id)
    pipe_row = db.get(Pipeline, d.pipeline_id) if d is not None and d.pipeline_id else None
    if d is None or d.status != "active" or pipe_row is None:
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "form_unavailable",
            "this form is temporarily unavailable",
        )
    row, errors = schema.validate_input(form.fields, values)
    if errors:
        raise InputErrors(errors)
    cap = month_cap(db, form.workspace_id)
    if not _reserve_usage(db, form.workspace_id, cap):
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "form_monthly_cap_reached",
            "this form has reached its monthly limit of predictions",
            max=cap,
        )
    try:
        pipe = get_registry().get(d.endpoint_slug, pipe_row.stored_path)
        from pycaret_server.api.decision import form_rule

        # One action rule: the deployment's cut-off (when on) wins over the form's own.
        rule = form_rule(d, form.decision)
        text_info = text_features_of(db, d)
        if text_info is not None:
            from pycaret_server.texts import predict as text_predict

            feat_rows, _cut = text_predict.embed_rows([row], text_info, d.workspace_id)
            # No per-field explanation for a text: the prediction and its sureness only.
            result = explain.predict_with_reasons(pipe, [], feat_rows[0], rule)
        else:
            result = explain.predict_with_reasons(pipe, form.fields, row, rule)
    except Exception:  # noqa: BLE001 - strangers see no internals
        log.warning("form prediction failed (deployment %s)", d.id, exc_info=True)
        _release_usage(db, form.workspace_id)
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "form_prediction_failed",
            "the prediction could not be made with these answers",
        ) from None
    db.execute(
        update(PublicForm)
        .where(PublicForm.id == form.id)
        .values(predictions_total=PublicForm.predictions_total + 1, last_used_at=datetime.now(UTC))
    )
    db.commit()
    for r in result["reasons"]:
        r.pop("effect", None)
    return result


@router.get(
    "/public/forms/{token}",
    summary="A public form's fields (public, no authentication)",
    responses={404: {"description": "Unknown, disabled or replaced link."}},
)
def public_form_json(
    token: str, request: Request, db: Annotated[Session, Depends(get_db)]
) -> Response:
    form = _lookup(request, db, token)
    if form is None:
        return _not_found_json()
    public = _public_form(form)
    public.pop("id")
    brand = getattr(form, "agency_brand", None)
    if brand is not None:
        public["brand"] = brand.public()
    return JSONResponse(public, headers=public_headers())


def _json_values(raw: bytes) -> dict[str, Any]:
    """``{"values": {...}}`` from the body; anything else is a coded 400."""

    def refuse() -> ApiError:
        return ApiError(
            status.HTTP_400_BAD_REQUEST,
            "form_body_invalid",
            'the body must be {"values": {<field key>: <answer>}}',
        )

    def no_constants(_name: str) -> Any:
        raise ValueError("not json")

    try:
        body = json.loads(raw.decode("utf-8"), parse_constant=no_constants)
    except (ValueError, RecursionError):
        raise refuse() from None
    if not isinstance(body, dict) or set(body) - {"values"}:
        raise refuse()
    values = body.get("values", {})
    if not isinstance(values, dict) or len(values) > 200:
        raise refuse()
    return values


@router.post(
    "/public/forms/{token}/predict",
    summary="Predict with a public form (public, no authentication)",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "values": {
                                "type": "object",
                                "description": "Answers keyed by the field keys of GET /public/forms/{token}.",
                            }
                        },
                    }
                }
            },
        }
    },
    responses={
        400: {"description": "Not the expected JSON, or the prediction failed."},
        415: {"description": "The body is not sent as application/json."},
        413: {"description": "Body larger than the cap (32 KB)."},
        422: {"description": "An answer does not fit its field."},
        429: {"description": "Too many tries, or the workspace's monthly limit is reached."},
    },
)
async def public_form_predict(
    token: str, request: Request, db: Annotated[Session, Depends(get_db)]
) -> Response:
    """Answers keyed by the field keys of ``GET /public/forms/{token}``; no CORS headers are added.

    The limits and the token are checked before the body is read, and the body is capped.
    """
    form = await run_in_threadpool(_lookup, request, db, token)
    if form is None:
        return _not_found_json()
    ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if ctype != "application/json":
        raise ApiError(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "form_body_type",
            "the body must be sent as application/json",
        )
    cap = get_settings().form_json_body_max_bytes
    raw = await _read_capped(request, cap)
    if raw is None:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE, "form_body_too_large", "the request is too large"
        )
    values = _json_values(raw)
    try:
        result = await run_in_threadpool(predict_for_form, db, request, form, values)
    except InputErrors as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "form_invalid_input",
            "some answers do not fit the form",
            errors=exc.errors,
        ) from None
    return JSONResponse(result, headers=public_headers())


def _page_values(data: bytes) -> dict[str, str]:
    """The posted answers; more than 200 fields is a coded 413, never a 500."""
    try:
        parsed = parse_qs(data.decode("utf-8", "replace"), keep_blank_values=True, max_num_fields=200)
    except ValueError:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE, "form_body_too_large", "the request is too large"
        ) from None
    return {k[:40]: v[0][:600] for k, v in parsed.items() if v}


def _html(form: PublicForm, lang: str, token: str, **kw: Any) -> HTMLResponse:
    status_code = kw.pop("status_code", 200)
    headers = kw.pop("headers", None) or {}
    brand = getattr(form, "agency_brand", None)
    body = page.render_page(
        _public_form(form),
        lang=lang,
        token=token,
        base_url=public_base_url() or "",
        brand=brand,
        **kw,
    )
    base = {**public_headers(), "Content-Security-Policy": page.csp_of(brand)}
    return HTMLResponse(body, status_code=status_code, headers={**base, **headers})


def _gone(lang: str) -> HTMLResponse:
    return HTMLResponse(page.render_gone(lang), status_code=404, headers=public_headers())


@pages_router.get("/f/{token}", response_class=HTMLResponse)
def public_form_page(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    lang: str | None = None,
) -> Response:
    chosen = page.pick_lang(lang, request.headers.get("accept-language"))
    form = _lookup(request, db, token)
    if form is None:
        return _gone(chosen)
    return _html(form, chosen, token)


@pages_router.post("/f/{token}", response_class=HTMLResponse)
async def public_form_submit(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    lang: str | None = None,
) -> Response:
    chosen = page.pick_lang(lang, request.headers.get("accept-language"))
    form = await run_in_threadpool(_lookup, request, db, token)
    if form is None:
        return _gone(chosen)
    data = await _read_capped(request, PAGE_BODY_MAX)
    if data is None:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE, "form_body_too_large", "the request is too large"
        )
    values = _page_values(data)
    try:
        result = await run_in_threadpool(predict_for_form, db, request, form, values)
    except InputErrors as exc:
        return _html(
            form, chosen, token, values=values, errors=exc.errors, notice="n_invalid", status_code=422
        )
    except ApiError as exc:
        notice = {
            "form_monthly_cap_reached": "n_cap",
            "form_unavailable": "n_off",
            "form_prediction_failed": "n_fail",
        }.get(exc.code, "n_rate")
        return _html(
            form,
            chosen,
            token,
            values=values,
            notice=notice,
            status_code=exc.status_code,
            headers={k: v for k, v in (exc.headers or {}).items() if k == "Retry-After"},
        )
    return _html(form, chosen, token, values=values, result=result)


@pages_router.get("/f/{token}/logo")
def public_form_logo(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    v: str | None = None,
) -> Response:
    """The logo, cached by version: the page asks for ``?v=<etag>``, which never changes its bytes."""
    form = _lookup(request, db, token)
    if form is None or form.logo_etag is None:
        return Response(status_code=404, headers=public_headers())
    etag = f'"{form.logo_etag}"'
    headers = {**public_headers(), "ETag": etag}
    headers["Cache-Control"] = (
        "private, max-age=31536000, immutable" if v == form.logo_etag else "private, no-cache"
    )
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    blob = db.scalar(select(PublicForm.logo).where(PublicForm.id == form.id))
    if blob is None:
        return Response(status_code=404, headers=public_headers())
    return Response(blob, media_type=form.logo_type or "image/png", headers=headers)


@pages_router.get("/f/{token}/brand/logo")
def public_form_brand_logo(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    v: str | None = None,
) -> Response:
    """The client's logo on a branded form page (cached by version)."""
    form = _lookup(request, db, token)
    brand = getattr(form, "agency_brand", None) if form is not None else None
    if brand is None or brand.logo_version is None:
        return Response(status_code=404, headers=public_headers())
    blob = db.scalar(select(Client.logo).where(Client.id == brand.client_id))
    return logos.logo_response(request, blob, brand.logo_version, "image/png", v, public_headers())
