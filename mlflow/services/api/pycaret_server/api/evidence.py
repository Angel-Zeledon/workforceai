"""Evidence packs for auditors: a signed ZIP per deployment and period, and its verification.

  POST /deployments/{id}/evidence-packs      start a pack (background job, 202)
  GET  /deployments/{id}/evidence-packs      the packs of a deployment
  GET  /evidence-packs/{id}                  one pack (status, file count, key id, providers)
  GET  /evidence-packs/{id}/download         the ZIP (audited)
  POST /evidence/verify                      upload a ZIP: intact / altered (which files)
  GET  /evidence/public-key                  the key that signs manifests (pin its key id)
  GET  /workspaces/{id}/audit-chain/verify   walk the tamper-evident chain of the audit log

Workspace owners and admins (and a `validator` role, when present) only. Every start, download and
verification is written to the audit log. Documentation support: a pack is evidence of what the
platform stores, not a certification.
"""

from __future__ import annotations

import hashlib
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import audit, demo
from pycaret_server.api.compliance import _deployment
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import EvidencePack, Pipeline, User, get_db
from pycaret_server.db import audit_chain
from pycaret_server.errors import ApiError
from pycaret_server.evidence import runner, signing
from pycaret_server.evidence.verify import verify_zip
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["evidence"])

EVIDENCE_ROLES = ADMIN_ROLES | {"validator"}
DEFAULT_DAYS = 90
MAX_DAYS = 3660


class EvidencePackCreate(BaseModel):
    pipeline_id: str | None = Field(
        None,
        description="A model version (pipeline) of this deployment's family; default: the one serving now.",
    )
    period_start: datetime | None = Field(None, description="Start of the period (default: 90 days before the end).")
    period_end: datetime | None = Field(None, description="End of the period (default: now).")
    lang: str = Field("en", pattern="^(en|es)$", description="Language of the documents: `en` or `es`.")


class EvidencePackRead(BaseModel):
    id: str
    workspace_id: str
    deployment_id: str
    pipeline_id: str | None
    period_start: datetime
    period_end: datetime
    lang: str
    status: str = Field(description="`queued`, `running`, `succeeded` or `failed`.")
    size_bytes: int | None
    sha256: str | None = Field(description="SHA-256 of the ZIP.")
    manifest_sha256: str | None
    key_id: str | None = Field(description="Id of the key that signed the manifest.")
    file_count: int | None
    chain_head: dict[str, Any] | None = Field(description="Audit-chain head recorded in the signed manifest.")
    providers: list[dict[str, Any]] | None = Field(description="What each provider contributed (ok, empty, failed).")
    error_code: str | None
    requested_by: str | None = Field(description="Display name of who requested it.")
    created_at: datetime
    finished_at: datetime | None


def _require_role(user: Any, db: Session, workspace_id: str) -> None:
    if user.is_superuser:
        return
    m = _require_access(user, db, workspace_id)
    if m is None or m.role not in EVIDENCE_ROLES:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "evidence_role_required",
            "evidence packs are for workspace owners, admins and validators",
        )


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _read(db: Session, p: EvidencePack) -> EvidencePackRead:
    u = db.get(User, p.requested_by) if p.requested_by else None
    return EvidencePackRead(
        id=p.id,
        workspace_id=p.workspace_id,
        deployment_id=p.deployment_id,
        pipeline_id=p.pipeline_id,
        period_start=_utc(p.period_start),
        period_end=_utc(p.period_end),
        lang=p.lang,
        status=p.status,
        size_bytes=p.size_bytes,
        sha256=p.sha256,
        manifest_sha256=p.manifest_sha256,
        key_id=p.key_id,
        file_count=p.file_count,
        chain_head=p.chain_head,
        providers=p.providers,
        error_code=p.error_code,
        requested_by=((u.display_name or "").strip() or "user") if u is not None else None,
        created_at=_utc(p.created_at),
        finished_at=_utc(p.finished_at) if p.finished_at else None,
    )


def _pack(db: Session, pack_id: str) -> EvidencePack:
    p = db.get(EvidencePack, pack_id)
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "evidence_pack_not_found", "evidence pack not found")
    return p


@router.post(
    "/deployments/{deployment_id}/evidence-packs",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=EvidencePackRead,
    summary="Start an evidence pack",
)
def create_pack(
    deployment_id: str,
    payload: EvidencePackCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> EvidencePackRead:
    """Bundle the identity, documents, approvals, deployment history and audit entries of this
    deployment over a period into a signed ZIP. It is built in the background: poll the pack
    until `status` is `succeeded`, then download it.

    Workspace owners, admins and validators. Rate limited per user; one pack at a time per
    deployment. Errors: 403 `evidence_role_required`, 404 `pipeline_not_found`, 409
    `evidence_pack_in_progress`, 422 `evidence_period_invalid`.
    """
    d = _deployment(db, deployment_id)
    if demo.is_demo(user):
        raise demo.restricted(
            demo.Limit("evidence", "Evidence packs are not available in the demo.")
        )
    _require_role(user, db, d.workspace_id)
    s = get_settings()
    enforce_limit(request, "evidence_generate", user.id, s.rate_limit_evidence_generate,
                  s.rate_limit_evidence_window_seconds)
    end = _utc(payload.period_end) if payload.period_end else datetime.now(UTC)
    start = _utc(payload.period_start) if payload.period_start else end - timedelta(days=DEFAULT_DAYS)
    if start >= end or end - start > timedelta(days=MAX_DAYS):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "evidence_period_invalid",
            "the period must start before it ends and cover at most 10 years",
        )
    if payload.pipeline_id and payload.pipeline_id != d.pipeline_id:
        cur = db.get(Pipeline, d.pipeline_id) if d.pipeline_id else None
        other = db.get(Pipeline, payload.pipeline_id)
        same_family = (
            cur is not None and other is not None and other.workspace_id == d.workspace_id
            and (other.family_id or other.id) == (cur.family_id or cur.id)
        )
        if not same_family:
            raise ApiError(status.HTTP_404_NOT_FOUND, "pipeline_not_found", "pipeline not found")
    busy = db.scalar(
        select(func.count())
        .select_from(EvidencePack)
        .where(EvidencePack.deployment_id == d.id, EvidencePack.status.in_(runner.ACTIVE))
    )
    if busy:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "evidence_pack_in_progress",
            "an evidence pack for this deployment is still being built",
        )
    pack = EvidencePack(
        workspace_id=d.workspace_id,
        deployment_id=d.id,
        pipeline_id=payload.pipeline_id,
        period_start=start,
        period_end=end,
        lang=payload.lang,
        status="queued",
        requested_by=user.id,
    )
    db.add(pack)
    db.flush()
    audit.record_event(
        db,
        "evidence.generate",
        request=request,
        user_id=user.id,
        workspace_id=d.workspace_id,
        target_type="evidence_pack",
        target_id=pack.id,
        payload={"deployment_id": d.id, "pipeline_id": payload.pipeline_id,
                 "period_start": start.isoformat(), "period_end": end.isoformat(), "lang": payload.lang},
    )
    runner.enqueue(db, pack)
    db.refresh(pack)
    return _read(db, pack)


@router.get(
    "/deployments/{deployment_id}/evidence-packs",
    response_model=list[EvidencePackRead],
    summary="Evidence packs of a deployment",
)
def list_packs(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[EvidencePackRead]:
    """Newest first. Same roles as creating one (403 `evidence_role_required`)."""
    d = _deployment(db, deployment_id)
    _require_role(user, db, d.workspace_id)
    rows = db.scalars(
        select(EvidencePack)
        .where(EvidencePack.deployment_id == d.id)
        .order_by(EvidencePack.created_at.desc())
        .limit(limit)
    ).all()
    return [_read(db, p) for p in rows]


@router.get("/evidence-packs/{pack_id}", response_model=EvidencePackRead, summary="One evidence pack")
def get_pack(
    pack_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> EvidencePackRead:
    """Status and facts of a pack. Errors: 403 `evidence_role_required`, 404 `evidence_pack_not_found`."""
    p = _pack(db, pack_id)
    _require_role(user, db, p.workspace_id)
    return _read(db, p)


@router.get(
    "/evidence-packs/{pack_id}/download",
    summary="Download an evidence pack (ZIP)",
    responses={200: {"content": {"application/zip": {}}}},
)
def download_pack(
    pack_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> FileResponse:
    """The signed ZIP. Every download is written to the audit log. Errors: 409
    `evidence_pack_not_ready` / `evidence_pack_failed`, 410 `evidence_pack_file_missing`."""
    p = _pack(db, pack_id)
    _require_role(user, db, p.workspace_id)
    if p.status == "failed":
        raise ApiError(status.HTTP_409_CONFLICT, "evidence_pack_failed", "this evidence pack could not be built",
                       error_code=p.error_code)
    path = Path(p.stored_path) if p.stored_path else None
    if p.status != "succeeded" or path is None:
        raise ApiError(status.HTTP_409_CONFLICT, "evidence_pack_not_ready", "the evidence pack is not ready yet")
    if not path.is_file():
        raise ApiError(status.HTTP_410_GONE, "evidence_pack_file_missing", "the evidence pack file is no longer stored")
    audit.record_event(
        db, "evidence.download", request=request, user_id=user.id, workspace_id=p.workspace_id,
        target_type="evidence_pack", target_id=p.id,
        payload={"deployment_id": p.deployment_id, "sha256": p.sha256},
    )
    db.commit()
    return FileResponse(
        path,
        media_type="application/zip",
        filename=f"evidence-pack-{p.id[:8]}.zip",
    )


@router.post("/evidence/verify", summary="Verify an evidence pack")
def verify_pack(
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File(description="The evidence pack ZIP.")],
) -> dict[str, Any]:
    """Check a ZIP against its signed manifest. `status` is `intact`, `altered` (see
    `files.modified`, `missing`, `extra` and `reasons`) or `invalid` (not an evidence pack).
    `signature.key_matches_server` says whether the signing key is this server's current key.

    Any signed-in user. Rate limited. Errors: 400 `evidence_upload_empty`, 413 `evidence_upload_too_large`.
    """
    s = get_settings()
    enforce_limit(request, "evidence_verify", user.id, s.rate_limit_evidence_verify,
                  s.rate_limit_evidence_window_seconds)
    cap = s.evidence_pack_max_mb * 1_000_000
    size = 0
    h = hashlib.sha256()
    with tempfile.SpooledTemporaryFile(max_size=16_000_000) as tmp:
        while chunk := file.file.read(1 << 20):
            size += len(chunk)
            if size > cap:
                raise ApiError(413, "evidence_upload_too_large",
                               "the file is larger than an evidence pack can be", limit_mb=s.evidence_pack_max_mb)
            h.update(chunk)
            tmp.write(chunk)
        if size == 0:
            raise ApiError(status.HTTP_400_BAD_REQUEST, "evidence_upload_empty", "the upload is empty")
        tmp.seek(0)
        result = verify_zip(tmp, signing.server_key_id())
    result["zip_sha256"] = h.hexdigest()
    audit.record_event(
        db, "evidence.verify", request=request, user_id=user.id,
        payload={"status": result["status"], "zip_sha256": result["zip_sha256"],
                 "pack_id": (result.get("manifest") or {}).get("pack_id"),
                 "modified": result["files"]["modified"][:20], "missing": result["files"]["missing"][:20]},
    )
    db.commit()
    return result


@router.get("/evidence/public-key", summary="Evidence signing key")
def public_key(user: CurrentUser) -> dict[str, str]:  # noqa: ARG001
    """The public key (Ed25519) that signs manifests and its `key_id`. Auditors pin the `key_id`
    and compare it with `manifest.sig.json` of a pack."""
    return signing.public_info()


@router.get("/workspaces/{workspace_id}/audit-chain/verify", summary="Verify the audit-log chain")
def verify_chain(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Walk the hash chain of the workspace's audit log. `status` is `ok`, `broken` (with
    `first_bad`: sequence number and reason) or `empty`. Rows written before the chain existed are
    counted in `unchained_rows`; the chain starts at the first row written after the upgrade.
    Owners, admins and validators."""
    _require_role(user, db, workspace_id)
    return audit_chain.verify_scope(db, workspace_id)
