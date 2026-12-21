"""Viewer row security and embed tokens for BI.

Admin (workspace admin roles; every route is workspace-scoped):

  GET    /workspaces/{ws}/rls/policies            list policies (optionally of one data source)
  POST   /workspaces/{ws}/rls/policies            create a policy
  PATCH  /rls/policies/{id}                       edit / enable / disable
  DELETE /rls/policies/{id}
  GET    /workspaces/{ws}/rls/attributes          members with their attributes
  PUT    /workspaces/{ws}/rls/attributes/{user}   replace a member's attributes
  POST   /workspaces/{ws}/rls/preview             "view as": what a member sees on a data source

Any member:

  GET    /workspaces/{ws}/rls/me                  my attributes and which data sources filter me

Editors (roles that can read the data anyway):

  POST   /workspaces/{ws}/embed-tokens            mint a signed, expiring token (shown once)
  GET    /workspaces/{ws}/embed-tokens            tokens of the workspace (never the token itself)
  DELETE /workspaces/{ws}/embed-tokens/{id}       revoke (creator or admin)

Public (no cookies, no ambient credentials; the signed token is the whole identity):

  GET    /public/embed/{token}/check              what the token opens, until when, for which sites
  GET    /public/embed/{token}/ask/schema         columns the embedded viewer may use (their rows only)
  POST   /public/embed/{token}/ask/run            run a plan for the embedded viewer
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import bi_security
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.bi_security import embed, service
from pycaret_server.db import (
    DataSource,
    EmbedToken,
    MemberAttribute,
    RlsPolicy,
    User,
    WorkspaceMember,
    get_db,
)
from pycaret_server.errors import ApiError

router = APIRouter(tags=["bi-security"])
public_router = APIRouter(tags=["bi-security"])


# ------------------------------------------------------------------ schemas


class PolicyBody(BaseModel):
    name: str = Field(max_length=120)
    target_kind: str = "data_source"
    target_id: str = Field(max_length=64)
    column: str = Field(max_length=120)
    op: str = "eq"
    value_source: dict[str, Any]
    subjects: list[dict[str, Any]]
    enabled: bool = True


class PolicyPatch(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    column: str | None = Field(default=None, max_length=120)
    op: str | None = None
    value_source: dict[str, Any] | None = None
    subjects: list[dict[str, Any]] | None = None
    enabled: bool | None = None


class AttributesBody(BaseModel):
    attributes: dict[str, Any]


class PreviewBody(BaseModel):
    data_source_id: str
    user_id: str


class EmbedBody(BaseModel):
    kind: str = "data_source"
    object_id: str = Field(max_length=64)
    origins: list[str]
    attrs: dict[str, Any] = Field(default_factory=dict)
    ttl_seconds: int = 3600
    label: str | None = Field(default=None, max_length=120)


def _policy_row(p: RlsPolicy) -> dict[str, Any]:
    return {
        "id": p.id,
        "workspace_id": p.workspace_id,
        "name": p.name,
        "target_kind": p.target_kind,
        "target_id": p.target_id,
        "column": p.column,
        "op": p.op,
        "value_source": p.value_source,
        "subjects": p.subjects,
        "enabled": p.enabled,
        "created_at": p.created_at,
    }


def _utc(v: datetime | None) -> datetime | None:
    return v if v is None or v.tzinfo else v.replace(tzinfo=UTC)


def _token_row(t: EmbedToken) -> dict[str, Any]:
    exp, now = _utc(t.expires_at), datetime.now(UTC)
    status_ = "revoked" if t.revoked_at else ("expired" if exp and exp <= now else "active")
    return {
        "id": t.id,
        "kind": t.kind,
        "object_id": t.object_id,
        "label": t.label,
        "origins": t.origins,
        "attribute_keys": sorted((t.attrs or {}).keys()),
        "created_at": t.created_at,
        "created_by": t.created_by,
        "expires_at": exp,
        "revoked_at": t.revoked_at,
        "status": status_,
    }


# ------------------------------------------------------------------ policies


@router.get("/workspaces/{workspace_id}/rls/policies")
def list_policies(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    target_id: str | None = None,
) -> list[dict[str, Any]]:
    """Row-security policies of the workspace (admins: they describe who sees which rows)."""
    _require_admin(user, db, workspace_id)
    q = select(RlsPolicy).where(RlsPolicy.workspace_id == workspace_id)
    if target_id:
        q = q.where(RlsPolicy.target_id == target_id)
    return [_policy_row(p) for p in db.scalars(q.order_by(RlsPolicy.created_at, RlsPolicy.id)).all()]


@router.post("/workspaces/{workspace_id}/rls/policies", status_code=status.HTTP_201_CREATED)
def create_policy(
    workspace_id: str,
    body: PolicyBody,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Add a mandatory row filter. From now on the target is protected: closed by default."""
    _require_admin(user, db, workspace_id)
    name, column, op = service.validate_fields(body.name, body.column, body.op)
    service.validate_target(db, workspace_id, body.target_kind, body.target_id)
    value_source = service.validate_value_source(body.value_source)
    subjects = service.validate_subjects(body.subjects)
    service.check_quota(db, workspace_id)
    p = RlsPolicy(
        workspace_id=workspace_id,
        name=name,
        target_kind=body.target_kind,
        target_id=body.target_id,
        column=column,
        op=op,
        value_source=value_source,
        subjects=subjects,
        enabled=body.enabled,
        created_by=user.id,
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    return _policy_row(p)


def _policy(db: Session, user: Any, policy_id: str) -> RlsPolicy:
    p = db.get(RlsPolicy, policy_id)
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "rls_policy_not_found", "policy not found")
    _require_admin(user, db, p.workspace_id)
    return p


@router.patch("/rls/policies/{policy_id}")
def update_policy(
    policy_id: str,
    body: PolicyPatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    p = _policy(db, user, policy_id)
    name, column, op = service.validate_fields(
        body.name if body.name is not None else p.name,
        body.column if body.column is not None else p.column,
        body.op if body.op is not None else p.op,
    )
    p.name, p.column, p.op = name, column, op
    if body.value_source is not None:
        p.value_source = service.validate_value_source(body.value_source)
    if body.subjects is not None:
        p.subjects = service.validate_subjects(body.subjects)
    if body.enabled is not None:
        p.enabled = body.enabled
    db.commit()
    db.refresh(p)
    return _policy_row(p)


@router.delete("/rls/policies/{policy_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_policy(
    policy_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    p = _policy(db, user, policy_id)
    db.delete(p)
    db.commit()


# ---------------------------------------------------------------- attributes


@router.get("/workspaces/{workspace_id}/rls/attributes")
def list_attributes(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict[str, Any]]:
    """Every member with the attributes policies read (admins)."""
    _require_admin(user, db, workspace_id)
    members = db.execute(
        select(WorkspaceMember, User)
        .join(User, User.id == WorkspaceMember.user_id)
        .where(WorkspaceMember.workspace_id == workspace_id)
        .order_by(User.email)
    ).all()
    attrs: dict[str, dict[str, list[str]]] = {}
    for a in db.scalars(select(MemberAttribute).where(MemberAttribute.workspace_id == workspace_id)).all():
        attrs.setdefault(a.user_id, {})[a.key] = list(a.values or [])
    return [
        {"user_id": u.id, "email": u.email, "role": m.role, "attributes": attrs.get(u.id, {})}
        for m, u in members
    ]


@router.put("/workspaces/{workspace_id}/rls/attributes/{user_id}")
def put_attributes(
    workspace_id: str,
    user_id: str,
    body: AttributesBody,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Replace a member's attributes. The reserved key ``group`` lists the groups they belong to."""
    _require_admin(user, db, workspace_id)
    member = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user_id
        )
    )
    if member is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "rls_user_not_member", "that user is not a member")
    return {
        "user_id": user_id,
        "attributes": service.set_member_attributes(db, workspace_id, user_id, body.attributes),
    }


@router.get("/workspaces/{workspace_id}/rls/me")
def my_row_security(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Whether my view is filtered, my attributes, and the data sources that filter me."""
    _require_access(user, db, workspace_id)
    viewer = bi_security.viewer_for(db, user, workspace_id)
    protected = sorted(
        {
            p.target_id
            for p in db.scalars(
                select(RlsPolicy).where(
                    RlsPolicy.workspace_id == workspace_id, RlsPolicy.enabled.is_(True)
                )
            ).all()
        }
    )
    return {
        "enforced": viewer.enforced,
        "role": viewer.role,
        "attributes": viewer.attrs,
        "protected_targets": protected if viewer.enforced else [],
    }


# ------------------------------------------------------------------- preview


@router.post("/workspaces/{workspace_id}/rls/preview")
def preview_view_as(
    workspace_id: str,
    body: PreviewBody,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """View as: which policies match a member, and how many rows they would see.

    A refusal (no policy, no attribute value, missing column) is the answer, not an error:
    ``allowed`` is false and ``code`` says why, exactly as that member would be refused.
    ``enforced`` is false for roles that are never filtered: they see every row.
    """
    from pycaret_server.api import ask_data

    _require_admin(user, db, workspace_id)
    ds = db.get(DataSource, body.data_source_id)
    if ds is None or ds.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    viewer = bi_security.viewer_view_as(db, user, workspace_id, body.user_id)
    policies = bi_security.rowsec.policies_for(db, workspace_id, "data_source", ds.id)
    out: dict[str, Any] = {
        "protected": bool(policies),
        "enforced": viewer.enforced,
        "role": viewer.role,
        "attributes": viewer.attrs,
        "allowed": True,
        "code": None,
        "clauses": [],
        "visible_rows": None,
        "total_rows": None,
    }
    try:
        rs = bi_security.resolve(db, viewer, "data_source", ds.id)
        out["clauses"] = rs.describe() if rs else []
        with ask_data._slot():  # noqa: SLF001
            prepared = ask_data._prepare(ds, user, db, viewer)  # noqa: SLF001
            out["visible_rows"] = prepared.total_rows
            out["truncated"] = prepared.truncated
    except ApiError as exc:
        if not str(exc.code).startswith("rls_"):
            raise
        out["allowed"] = False
        out["code"] = exc.code
    return out


# ------------------------------------------------------------------ embed


def _require_editor(user: Any, db: Session, workspace_id: str) -> None:
    _require_access(user, db, workspace_id)
    if bi_security.viewer_for(db, user, workspace_id).enforced:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "workspace_editor_required",
            "your role cannot create embed tokens",
        )


@router.post("/workspaces/{workspace_id}/embed-tokens", status_code=status.HTTP_201_CREATED)
def create_embed_token(
    workspace_id: str,
    body: EmbedBody,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> JSONResponse:
    """Mint a signed token. It is returned once and cannot be read again; revoke to cancel."""
    _require_editor(user, db, workspace_id)
    if body.kind == "data_source":
        ds = db.get(DataSource, body.object_id)
        if ds is None or ds.workspace_id != workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    if body.kind in ("data_source", "dashboard"):
        # Embedding publishes the object outside the app: the caller must be able to edit it, and it
        # must be one of this workspace's (a restricted dashboard is a 404 for people it is hidden from).
        from pycaret_server.perms import service as perms

        target = perms.load(db, body.kind, body.object_id)
        if target is not None:
            if target.workspace_id != workspace_id:
                raise perms.not_found(body.kind)
            perms.require_level(db, user, body.kind, target, perms.EDITOR)
            perms.require_sources_readable(db, user, body.kind, target)
    token, row = embed.mint(
        db,
        workspace_id=workspace_id,
        kind=body.kind,
        object_id=body.object_id,
        origins=body.origins,
        attrs=body.attrs,
        ttl_seconds=body.ttl_seconds,
        created_by=user.id,
        label=body.label,
    )
    return JSONResponse(
        jsonable_encoder(
            {**_token_row(row), "token": token, "frame_ancestors": embed.frame_ancestors(row.origins)}
        ),
        status_code=201,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/workspaces/{workspace_id}/embed-tokens")
def list_embed_tokens(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict[str, Any]]:
    _require_editor(user, db, workspace_id)
    rows = db.scalars(
        select(EmbedToken)
        .where(EmbedToken.workspace_id == workspace_id)
        .order_by(EmbedToken.created_at.desc(), EmbedToken.id)
        .limit(200)
    ).all()
    return [_token_row(t) for t in rows]


@router.delete("/workspaces/{workspace_id}/embed-tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_embed_token(
    workspace_id: str,
    token_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Revoke: the token stops working at once. The creator or a workspace admin may."""
    _require_editor(user, db, workspace_id)
    t = db.get(EmbedToken, token_id)
    if t is None or t.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "embed_not_found", "embed token not found")
    if t.created_by != user.id:
        _require_admin(user, db, workspace_id)
    if t.revoked_at is None:
        t.revoked_at = datetime.now(UTC)
        t.revoked_by = user.id
        db.commit()


# ------------------------------------------------------------ public embed API


def _own_origin(request: Request) -> str | None:
    return embed.origin_of(str(request.base_url))


def _open(request: Request, db: Session, token: str, kind: str | None = None) -> embed.EmbedClaims:
    """Verify an embed token for a public request (rate limited; misses count tighter)."""
    from pycaret_server.api import shares

    ip = shares._view_guard(request)  # noqa: SLF001
    origin = embed.request_origin(request.headers)
    if origin is not None and origin == _own_origin(request):
        origin = None  # the embed page's own scripts calling back to this server
    try:
        claims = embed.verify(db, token, origin=origin, kind=kind)
    except ApiError:
        shares._miss(request, ip)  # noqa: SLF001
        raise
    creator = db.get(EmbedToken, claims.jti)
    if creator is None or not _creator_active(db, creator):
        raise ApiError(status.HTTP_401_UNAUTHORIZED, "embed_token_invalid", "this embed token was revoked")
    return claims


def _creator_active(db: Session, row: EmbedToken) -> bool:
    """A token lives only while the person who made it is active in the workspace."""
    u = db.get(User, row.created_by) if row.created_by else None
    if u is None or not u.is_active:
        return False
    if u.is_superuser:
        return True
    return (
        db.scalar(
            select(WorkspaceMember.user_id).where(
                WorkspaceMember.workspace_id == row.workspace_id, WorkspaceMember.user_id == u.id
            )
        )
        is not None
    )


def _json(body: Any, claims: embed.EmbedClaims) -> JSONResponse:
    return JSONResponse(jsonable_encoder(body), headers=embed.embed_headers(claims.origins))


@public_router.get("/public/embed/{token}/check")
def embed_check(
    token: str, request: Request, db: Annotated[Session, Depends(get_db)]
) -> JSONResponse:
    """What a token opens. Other BI pages (dashboards) call ``bi_security.verify`` the same way."""
    claims = _open(request, db, token)
    return _json(
        {
            "kind": claims.kind,
            "object_id": claims.object_id,
            "origins": list(claims.origins),
            "expires_at": datetime.fromtimestamp(claims.expires_at, UTC).isoformat(),
            "frame_ancestors": embed.frame_ancestors(claims.origins),
        },
        claims,
    )


def _embed_context(db: Session, claims: embed.EmbedClaims) -> tuple[DataSource, Any, bi_security.Viewer]:
    ds = db.get(DataSource, claims.object_id)
    if ds is None or ds.workspace_id != claims.workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    actor = SimpleNamespace(id=f"embed:{claims.jti}", is_demo=False, is_superuser=False)
    return ds, actor, bi_security.viewer_from_embed(claims)


@public_router.get("/public/embed/{token}/ask/schema")
def embed_ask_schema(
    token: str, request: Request, db: Annotated[Session, Depends(get_db)]
) -> JSONResponse:
    """Columns the embedded viewer may use, computed on their rows only."""
    from pycaret_server.api import ask_data
    from pycaret_server.ask_data import dsl

    claims = _open(request, db, token, "data_source")
    ds, actor, viewer = _embed_context(db, claims)
    ask_data._rate_limit(request, actor)  # noqa: SLF001
    facts = ask_data._schema(ds, actor, db, viewer)  # noqa: SLF001
    return _json(
        {
            "rows": facts["rows"],
            "truncated": facts["truncated"],
            "columns": [
                {k: v for k, v in f.items() if k in ("name", "kind", "distinct", "min", "max", "samples")}
                for f in facts["columns"]
            ],
            "operators": {k: list(v) for k, v in dsl.OPS_BY_KIND.items()},
            "functions": list(dsl.FUNCTIONS),
            "date_parts": list(dsl.DATE_PARTS),
        },
        claims,
    )


class EmbedRunBody(BaseModel):
    plan: dict[str, Any]


@public_router.post("/public/embed/{token}/ask/run")
def embed_ask_run(
    token: str,
    body: EmbedRunBody,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> JSONResponse:
    """Run a plan for the embedded viewer. Row security applies inside the executor; nothing is stored."""
    from pycaret_server.api import ask_data
    from pycaret_server.ask_data import executor
    from pycaret_server.metrics import service as metric_service

    claims = _open(request, db, token, "data_source")
    ds, actor, viewer = _embed_context(db, claims)
    ask_data._rate_limit(request, actor)  # noqa: SLF001
    catalog = metric_service.load_catalog(db, ds.workspace_id, ds.id)
    plan, result = ask_data._run_plan(ds, actor, db, body.plan, catalog, viewer)  # noqa: SLF001
    return _json(
        {"result": result, "figure": executor.build_figure(plan, result), "plan": plan}, claims
    )


__all__ = ["public_router", "router"]
