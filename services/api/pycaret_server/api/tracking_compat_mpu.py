"""Multipart upload sessions of the artifact service: ``/api/2.0/mlflow-artifacts/mpu``.

A client that sends a big file in parts asks this API for one URL per part, PUTs each part, then
asks for the file to be put together:

  POST /mpu/create/<path>    {"path", "num_parts"}            -> {"upload_id", "credentials": [{"url", "part_number", "headers"}]}
  PUT  /mpu/part/<id>/<n>    the raw part (signed URL)        -> ETag header
  POST /mpu/complete/<path>  {"path", "upload_id", "parts"}   -> {}
  POST /mpu/abort/<path>     {"path", "upload_id"}            -> {}

Parts wait in a staging folder under the artifact directory; completing joins them and records the file
through the same upload path as a single PUT (``stream_upload``), so the per-file cap, the run's quotas
and the Files tab apply alike. The part URLs carry an HMAC signature (upload id + part number) and are
only valid for the session: no other credential is needed to PUT them. Staging folders older than a day
are removed whenever a session is created.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy.orm import Session

from pycaret_server.api.tracking import _finalise_upload, _prepare_upload, _writes
from pycaret_server.api.tracking_compat import _ProtocolRoute
from pycaret_server.api.tracking_compat_artifacts import _model_of, _run_of, parse_path
from pycaret_server.api.tracking_v2 import (
    _finalise_model_upload,
    _prepare_model_upload,
    stream_upload,
)
from pycaret_server.auth.deps import BearerKeyUser
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.tracking import service as svc

router = APIRouter(
    prefix="/api/2.0/mlflow-artifacts/mpu", tags=["tracking-compat"], route_class=_ProtocolRoute
)
Db = Annotated[Session, Depends(get_db)]

MAX_PARTS = 10_000
_STALE_SECONDS = 24 * 3600


def _root() -> Path:
    return Path(get_settings().artifact_dir) / ".mpu"


def _session_dir(upload_id: str) -> Path:
    if not (upload_id.isalnum() and len(upload_id) == 32):
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_upload_not_found", "upload session not found")
    return _root() / upload_id


def _sign(upload_id: str, part: int) -> str:
    key = (get_settings().jwt_secret or "").encode()
    return hmac.new(key, f"mpu:{upload_id}:{part}".encode(), hashlib.sha256).hexdigest()[:40]


def _sweep() -> None:
    root = _root()
    if not root.is_dir():
        return
    now = time.time()
    for d in root.iterdir():
        try:
            if now - d.stat().st_mtime > _STALE_SECONDS:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            continue


def _base(request: Request) -> str:
    configured = get_settings().public_url
    return (configured or str(request.base_url)).rstrip("/")


def _check_path(db: Session, user: Any, path: str, role: str) -> tuple[str, str, str, str]:
    kind, exp_id, target, rel = parse_path(path)
    if not rel:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "tracking_path_invalid", "the artifact path names no file")
    if kind == "run":
        _run_of(db, user, exp_id, target, role)
    else:
        _model_of(db, user, exp_id, target, role)
    return kind, exp_id, target, svc.clean_path(rel)


def _body(payload: Any) -> dict[str, Any]:
    return payload if isinstance(payload, dict) else {}


@router.post("/create/{path:path}", summary="Start a multipart upload")
async def create_upload(path: str, request: Request, user: BearerKeyUser, db: Db) -> dict[str, Any]:
    """One signed URL per part. The path is checked now (access, live run) and again on completion."""
    _writes(request, user)
    try:
        body = _body(await request.json())
    except ValueError:
        body = {}
    n = body.get("num_parts")
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MAX_PARTS:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "tracking_upload_parts_invalid", "num_parts must be between 1 and 10000",
            max=MAX_PARTS,
        )
    kind, exp_id, target, rel = await run_in_threadpool(_check_path, db, user, path, "editor")
    upload_id = uuid.uuid4().hex
    folder = _session_dir(upload_id)

    def make() -> None:
        _sweep()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "meta.json").write_text(
            json.dumps({"path": path, "num_parts": n, "user": str(user.id), "kind": kind})
        )

    await run_in_threadpool(make)
    base = _base(request)
    creds = [
        {
            "url": f"{base}/api/2.0/mlflow-artifacts/mpu/part/{upload_id}/{i}?sig={_sign(upload_id, i)}",
            "part_number": i,
            "headers": {},
        }
        for i in range(1, n + 1)
    ]
    return {"upload_id": upload_id, "credentials": creds}


@router.put("/part/{upload_id}/{part}", summary="Upload one part (signed URL)")
async def put_part(
    upload_id: str, part: int, request: Request, sig: Annotated[str, Query(max_length=64)] = ""
) -> Response:
    """The raw part is the body; the answer's ETag is what the client sends back on completion."""
    folder = _session_dir(upload_id)
    if not hmac.compare_digest(sig, _sign(upload_id, part)):
        raise ApiError(status.HTTP_403_FORBIDDEN, "tracking_upload_signature", "the part URL is not valid")
    if not (folder / "meta.json").is_file():
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_upload_not_found", "upload session not found")
    meta = json.loads((folder / "meta.json").read_text())
    if not 1 <= part <= int(meta["num_parts"]):
        raise ApiError(status.HTTP_400_BAD_REQUEST, "tracking_upload_parts_invalid", "part number out of range")
    cap = get_settings().tracking_max_file_bytes
    md5 = hashlib.md5(usedforsecurity=False)  # noqa: S324 - an ETag, not a security hash
    size = 0
    tmp = folder / f"{part}.tmp"
    with tmp.open("wb") as fh:
        async for chunk in request.stream():
            size += len(chunk)
            if size > cap:
                tmp.unlink(missing_ok=True)
                raise ApiError(
                    status.HTTP_413_CONTENT_TOO_LARGE, "tracking_file_too_large", "the file is larger than allowed",
                    max=cap,
                )
            md5.update(chunk)
            await run_in_threadpool(fh.write, chunk)
    tmp.replace(folder / f"{part}.part")
    return Response(status_code=200, headers={"ETag": f'"{md5.hexdigest()}"'})


async def _joined(folder: Path, numbers: list[int]) -> AsyncIterator[bytes]:
    for n in numbers:
        with (folder / f"{n}.part").open("rb") as fh:
            while True:
                block = await run_in_threadpool(fh.read, 1024 * 1024)
                if not block:
                    break
                yield block


@router.post("/complete/{path:path}", summary="Put the parts together into the artifact")
async def complete_upload(path: str, request: Request, user: BearerKeyUser, db: Db) -> dict[str, Any]:
    """Every part must be present; the same path replaces the earlier file."""
    _writes(request, user)
    try:
        body = _body(await request.json())
    except ValueError:
        body = {}
    upload_id = str(body.get("upload_id") or "")
    folder = _session_dir(upload_id)
    meta_file = folder / "meta.json"
    if not meta_file.is_file():
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_upload_not_found", "upload session not found")
    meta = json.loads(meta_file.read_text())
    if meta["path"] != path or meta["user"] != str(user.id):
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_upload_not_found", "upload session not found")
    parts = body.get("parts")
    numbers = sorted(
        int(p["part_number"]) for p in parts if isinstance(p, dict) and isinstance(p.get("part_number"), int)
    ) if isinstance(parts, list) else []
    if not numbers or numbers != list(range(1, len(numbers) + 1)) or len(numbers) > int(meta["num_parts"]):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "tracking_upload_parts_invalid", "the parts are not 1..n without gaps"
        )
    if any(not (folder / f"{n}.part").is_file() for n in numbers):
        raise ApiError(status.HTTP_400_BAD_REQUEST, "tracking_upload_parts_missing", "a part was never uploaded")
    total = sum((folder / f"{n}.part").stat().st_size for n in numbers)
    kind, exp_id, target, rel = await run_in_threadpool(_check_path, db, user, path, "editor")

    def prepare(req: Request, session: Session, who: Any, target_id: str, declared: int | None) -> dict[str, Any]:
        if kind == "run":
            return _prepare_upload(req, session, who, target_id, declared)
        return _prepare_model_upload(req, session, who, target_id, declared)

    finalise = _finalise_upload if kind == "run" else _finalise_model_upload
    try:
        await stream_upload(
            request, prepare, finalise, db, user, target, rel, chunks=_joined(folder, numbers), declared_size=total
        )
    finally:
        await run_in_threadpool(shutil.rmtree, folder, True)
    return {}


@router.post("/abort/{path:path}", summary="Drop a multipart upload and its parts")
async def abort_upload(path: str, request: Request, user: BearerKeyUser) -> dict[str, Any]:
    _writes(request, user)
    try:
        body = _body(await request.json())
    except ValueError:
        body = {}
    folder = _session_dir(str(body.get("upload_id") or ""))
    meta_file = folder / "meta.json"
    if meta_file.is_file() and json.loads(meta_file.read_text()).get("user") == str(user.id):
        await run_in_threadpool(shutil.rmtree, folder, True)
    return {}
