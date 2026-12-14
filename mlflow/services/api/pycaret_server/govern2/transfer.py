"""Move a model version between workspaces and between installations.

A *bundle* is a ZIP with three files::

    manifest.json   the model, the version, the file hash and the evidence (the signed bytes)
    signature.json  Ed25519 signature of manifest.json by the exporting installation's key
    model.bin       the stored model bytes

The manifest is signed as written, so the hash of the model and the evidence that travels with it
(metrics, validation decisions, approvals, the commit it was built from) cannot be changed in
transit. Importing checks the signature, that the key is the installation's own or one the
workspace trusts, and the hash; then the version is created ``staging`` (never current, never
production) and the validator gate runs: while the workspace requires independent validation a
request is opened for the new version, exactly like any other registration path.

A copy between two workspaces of the same installation takes the same road (build, verify,
import), so both gates apply identically.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import uuid
import zipfile
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import validation
from pycaret_server.db import (
    ApprovalWorkflow,
    ModelValidation,
    RegisteredModel,
    RegisteredModelVersion,
    Workspace,
)
from pycaret_server.errors import ApiError
from pycaret_server.evidence import signing
from pycaret_server.govern2 import limits
from pycaret_server.govern2.models import ModelTransfer, TransferTrustedKey
from pycaret_server.model_names import clean_model_name

_log = logging.getLogger(__name__)

FORMAT = "mymlflow-model-bundle/1"
MANIFEST = "manifest.json"
SIGNATURE = "signature.json"
MODEL = "model.bin"
#: Workspace config key: refuse bundles whose source never validated the version.
REQUIRE_SOURCE_KEY = "transfer_require_validated_source"
_MAX_JSON = 2 * 1024 * 1024


def canonical(doc: Any) -> bytes:
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


# ------------------------------------------------------------------ export


def _evidence(db: Session, version: RegisteredModelVersion) -> dict[str, Any]:
    validations = db.scalars(
        select(ModelValidation)
        .where(ModelValidation.registered_model_version_id == version.id)
        .order_by(ModelValidation.created_at.desc())
    ).all()
    approvals = db.scalars(
        select(ApprovalWorkflow).where(
            ApprovalWorkflow.target_kind == "registered_model_version",
            ApprovalWorkflow.target_id == version.id,
        )
    ).all()
    from pycaret_server.govern2.ci import commit_of

    return {
        "validations": [
            {
                "state": v.state,
                "decided_at": v.decided_at.isoformat() if v.decided_at else None,
                "rationale": (v.rationale or "")[:2000] or None,
                "conditions": list(v.conditions or []),
            }
            for v in validations
        ],
        "validated": any(v.state in validation.APPROVED_STATES for v in validations),
        "approvals": [
            {"action": a.action, "status": a.status, "required": a.required_approvals,
             "signatures": len(a.approvals or [])}
            for a in approvals
        ],
        "git_commit": commit_of(db, version),
        "run_id": version.run_id,
        "trial_id": version.trial_id,
    }


def _read_bytes(version: RegisteredModelVersion) -> bytes:
    from pycaret_server.storage.factory import get_object_store

    try:
        return get_object_store().get_bytes(version.stored_path)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "model_bytes_unavailable",
            "the stored model of this version cannot be read",
        ) from exc


def build_bundle(db: Session, version: RegisteredModelVersion, *, actor_id: str | None) -> tuple[bytes, dict[str, Any]]:
    """The signed bundle of ``version`` and its manifest."""
    from pycaret_server.config import get_settings

    model = db.get(RegisteredModel, version.registered_model_id)
    if model is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "registered_model_not_found", "registered model not found")
    blob = _read_bytes(version)
    if len(blob) > get_settings().transfer_max_bytes:
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "bundle_too_large",
            "the model is larger than this installation moves in one bundle",
            max_bytes=get_settings().transfer_max_bytes,
        )
    sha = hashlib.sha256(blob).hexdigest()
    manifest: dict[str, Any] = {
        "format": FORMAT,
        "exported_at": datetime.now(UTC).isoformat(),
        "origin": {
            "key_id": signing.server_key_id(),
            "workspace_id": model.workspace_id,
            "model_id": model.id,
            "version_id": version.id,
            "exported_by": actor_id,
        },
        "model": {
            "name": model.name,
            "description": model.description,
            "tags": list(model.tags or []),
        },
        "version": {
            "number": version.version,
            "status": version.status,
            "params": dict(version.params or {}),
            "metrics": dict(version.metrics or {}),
            "notes": version.notes,
            "deployable": bool(version.deployable) if version.deployable is not None else True,
            "kv_tags": dict(version.kv_tags or {}),
            "source": version.source,
        },
        "file": {"name": MODEL, "sha256": sha, "size_bytes": len(blob)},
        "evidence": _evidence(db, version),
    }
    body = canonical(manifest)
    sig = signing.sign(body)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(MANIFEST, body)
        z.writestr(SIGNATURE, json.dumps(sig, indent=2))
        z.writestr(MODEL, blob)
    return out.getvalue(), manifest


def record_export(
    db: Session, version: RegisteredModelVersion, model: RegisteredModel, *, bundle_sha: str, size: int,
    user_id: str | None, direction: str = "export", peer_workspace_id: str | None = None,
    peer_version_id: str | None = None, peer_model_id: str | None = None, note: str | None = None,
) -> ModelTransfer:
    row = ModelTransfer(
        workspace_id=model.workspace_id,
        direction=direction,
        peer_kind="workspace" if peer_workspace_id else "installation",
        peer_key_id=signing.server_key_id(),
        peer_workspace_id=peer_workspace_id,
        peer_model_id=peer_model_id,
        peer_version_id=peer_version_id,
        local_model_id=model.id,
        local_version_id=version.id,
        peer_model_name=model.name,
        peer_version=version.version,
        bundle_sha256=bundle_sha,
        size_bytes=size,
        signature_ok=True,
        validation="none",
        note=note,
        created_by=user_id,
    )
    db.add(row)
    return row


# ------------------------------------------------------------------ inspect / import


class Bundle:
    """A parsed and checked bundle (nothing is stored yet)."""

    def __init__(self, manifest: dict[str, Any], signature: dict[str, Any], blob: bytes, sha: str, size: int):
        self.manifest = manifest
        self.signature = signature
        self.blob = blob
        self.bundle_sha256 = sha
        self.bundle_size = size

    @property
    def key_id(self) -> str:
        return str(self.signature.get("key_id") or "")


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, code, message, **params)


def parse_bundle(data: bytes) -> tuple[Bundle, bool, str | None]:
    """Open a bundle: ``(bundle, signature_valid, reason)``. Structure problems raise coded 422s."""
    from pycaret_server.config import get_settings

    cap = get_settings().transfer_max_bytes
    if len(data) > cap + _MAX_JSON * 2:
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "bundle_too_large",
            "the bundle is larger than this installation accepts",
            max_bytes=cap,
        )
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise _bad("bundle_not_a_bundle", "the file is not a model bundle") from exc
    names = {i.filename: i for i in z.infolist()}
    if set(names) != {MANIFEST, SIGNATURE, MODEL}:
        raise _bad("bundle_not_a_bundle", "the file is not a model bundle")
    if names[MANIFEST].file_size > _MAX_JSON or names[SIGNATURE].file_size > _MAX_JSON or names[MODEL].file_size > cap:
        raise _bad("bundle_too_large", "the bundle is larger than this installation accepts", max_bytes=cap)
    body = z.read(MANIFEST)
    try:
        manifest = json.loads(body)
        signature = json.loads(z.read(SIGNATURE))
    except ValueError as exc:
        raise _bad("bundle_not_a_bundle", "the file is not a model bundle") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise _bad("bundle_not_a_bundle", "the file is not a model bundle")
    blob = z.read(MODEL)
    ok, reason = signing.check(signature, body)
    file_meta = manifest.get("file") or {}
    if hashlib.sha256(blob).hexdigest() != file_meta.get("sha256"):
        ok, reason = False, "model_hash_mismatch"
    sha = hashlib.sha256(data).hexdigest()
    return Bundle(manifest, signature if isinstance(signature, dict) else {}, blob, sha, len(data)), ok, reason


def trust_state(db: Session, workspace_id: str, key_id: str) -> str:
    """``own`` (this installation's key), ``trusted`` (registered for the workspace) or ``unknown``."""
    if key_id and key_id == signing.server_key_id():
        return "own"
    row = db.scalar(
        select(TransferTrustedKey.id).where(
            TransferTrustedKey.workspace_id == workspace_id, TransferTrustedKey.key_id == key_id
        )
    )
    return "trusted" if row else "unknown"


def inspect_bundle(db: Session, workspace_id: str, data: bytes) -> dict[str, Any]:
    """What a bundle holds and whether this workspace would accept it (stores nothing)."""
    bundle, ok, reason = parse_bundle(data)
    m = bundle.manifest
    trust = trust_state(db, workspace_id, bundle.key_id)
    evidence = m.get("evidence") or {}
    ws = db.get(Workspace, workspace_id)
    require_source = bool((ws.config or {}).get(REQUIRE_SOURCE_KEY)) if ws is not None else False
    return {
        "format": m.get("format"),
        "model": m.get("model"),
        "version": {k: (m.get("version") or {}).get(k) for k in ("number", "status", "metrics", "deployable")},
        "file": m.get("file"),
        "origin": m.get("origin"),
        "evidence": {
            "validated": bool(evidence.get("validated")),
            "validations": evidence.get("validations", []),
            "approvals": evidence.get("approvals", []),
            "git_commit": evidence.get("git_commit"),
        },
        "key_id": bundle.key_id,
        "signature_valid": ok,
        "signature_error": reason,
        "trust": trust,
        "requires_validated_source": require_source,
        "would_import": bool(ok and trust != "unknown" and (not require_source or evidence.get("validated"))),
        "bundle_sha256": bundle.bundle_sha256,
    }


def import_bundle(
    db: Session,
    workspace_id: str,
    user_id: str | None,
    data: bytes,
    *,
    name: str | None = None,
    local_origin: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify ``data`` and create the version. The caller has checked the user may write here."""
    from pycaret_server.storage.factory import get_object_store

    bundle, ok, reason = parse_bundle(data)
    if not ok:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "bundle_signature_invalid",
            "the bundle signature or model hash does not check out",
            reason=reason or "signature_invalid",
        )
    trust = trust_state(db, workspace_id, bundle.key_id)
    if trust == "unknown":
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "bundle_key_untrusted",
            "this workspace does not trust the installation that signed the bundle",
            key_id=bundle.key_id,
        )
    ws = db.get(Workspace, workspace_id)
    evidence = bundle.manifest.get("evidence") or {}
    if ws is not None and (ws.config or {}).get(REQUIRE_SOURCE_KEY) and not evidence.get("validated"):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "bundle_not_validated",
            "this workspace only accepts versions that were independently validated where they were made",
        )
    limits.check_transfers(db, workspace_id)

    meta_model = bundle.manifest.get("model") or {}
    meta_ver = bundle.manifest.get("version") or {}
    origin = bundle.manifest.get("origin") or {}
    model_name = clean_model_name(name or meta_model.get("name"))
    rm = db.scalar(
        select(RegisteredModel).where(RegisteredModel.workspace_id == workspace_id, RegisteredModel.name == model_name)
    )
    if rm is None:
        rm = RegisteredModel(
            workspace_id=workspace_id,
            name=model_name,
            description=meta_model.get("description"),
            tags=[str(t)[:64] for t in (meta_model.get("tags") or [])][:50],
            created_by=user_id,
            owner_user_id=user_id,
        )
        db.add(rm)
        db.flush()
    last = db.scalar(
        select(func.max(RegisteredModelVersion.version)).where(RegisteredModelVersion.registered_model_id == rm.id)
    )
    key = f"workspaces/{workspace_id}/imports/{uuid.uuid4().hex}/{MODEL}"
    uri = get_object_store().put_bytes(key, bundle.blob)
    kv = dict(meta_ver.get("kv_tags") or {})
    kv["transfer.origin_key_id"] = bundle.key_id
    kv["transfer.origin_version_id"] = str(origin.get("version_id") or "")
    if evidence.get("git_commit"):
        kv.setdefault("git_commit", evidence["git_commit"])
    v = RegisteredModelVersion(
        registered_model_id=rm.id,
        version=int(last or 0) + 1,
        stored_path=uri[:1024],
        sha256=(bundle.manifest.get("file") or {}).get("sha256"),
        size_bytes=len(bundle.blob),
        params=dict(meta_ver.get("params") or {}),
        metrics=dict(meta_ver.get("metrics") or {}),
        status="staging",
        promoted_by=user_id,
        promoted_at=datetime.now(UTC),
        notes=meta_ver.get("notes"),
        deployable=bool(meta_ver.get("deployable", True)),
        source=f"transfer:{str(origin.get('version_id') or bundle.bundle_sha256[:12])}"[:1024],
        kv_tags=kv,
    )
    db.add(v)
    db.flush()
    # The validator gate: never current while independent validation is required; a request is opened.
    note = f"Imported from {origin.get('workspace_id') or 'another installation'} ({meta_model.get('name')} v{meta_ver.get('number')})."
    validation.may_become_current(
        db, workspace_id=workspace_id, version=v, actor_id=user_id, action="import", label=model_name,
        open_request_note=note,
    )
    gate = "none"
    pending = db.scalar(
        select(ModelValidation.state).where(ModelValidation.registered_model_version_id == v.id)
    )
    if pending is not None:
        gate = "approved" if pending in validation.APPROVED_STATES else "requested"
    # An import never takes over the model: staging only, current stays as it was.
    row = ModelTransfer(
        workspace_id=workspace_id,
        direction="import",
        peer_kind="workspace" if local_origin else "installation",
        peer_key_id=bundle.key_id,
        peer_workspace_id=origin.get("workspace_id"),
        peer_model_id=origin.get("model_id"),
        peer_version_id=origin.get("version_id"),
        peer_model_name=meta_model.get("name"),
        peer_version=meta_ver.get("number"),
        local_model_id=rm.id,
        local_version_id=v.id,
        bundle_sha256=bundle.bundle_sha256,
        size_bytes=bundle.bundle_size,
        signature_ok=True,
        validation=gate,
        note=(local_origin or {}).get("note"),
        created_by=user_id,
    )
    db.add(row)
    db.commit()
    db.refresh(v)
    db.refresh(row)
    return {"model_id": rm.id, "version_id": v.id, "version": v.version, "status": v.status, "validation": gate,
            "transfer_id": row.id, "model_name": rm.name}


def copy_to_workspace(
    db: Session, version: RegisteredModelVersion, target_workspace_id: str, *, user_id: str | None,
    name: str | None = None,
) -> dict[str, Any]:
    """Copy ``version`` into another workspace of this installation (bundle, verify, import)."""
    model = db.get(RegisteredModel, version.registered_model_id)
    assert model is not None
    if model.workspace_id == target_workspace_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "copy_same_workspace",
            "choose a different workspace to copy the version to",
        )
    data, _manifest = build_bundle(db, version, actor_id=user_id)
    result = import_bundle(db, target_workspace_id, user_id, data, name=name, local_origin={"note": "copy"})
    record_export(
        db, version, model, bundle_sha=hashlib.sha256(data).hexdigest(), size=len(data), user_id=user_id,
        direction="copy", peer_workspace_id=target_workspace_id, peer_version_id=result["version_id"],
        peer_model_id=result["model_id"],
    )
    db.commit()
    return result


# ------------------------------------------------------------------ trusted keys


def add_trusted_key(db: Session, workspace_id: str, user_id: str | None, public_key_b64: str, label: str) -> TransferTrustedKey:
    try:
        raw = base64.b64decode(public_key_b64.strip(), validate=True)
    except ValueError as exc:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "trusted_key_invalid", "the public key is not valid") from exc
    if len(raw) != 32:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "trusted_key_invalid", "the public key is not valid")
    key_id = signing.key_id_of(raw)
    if db.scalar(
        select(TransferTrustedKey.id).where(
            TransferTrustedKey.workspace_id == workspace_id, TransferTrustedKey.key_id == key_id
        )
    ):
        raise ApiError(
            status.HTTP_409_CONFLICT, "trusted_key_exists", "this key is already trusted", key_id=key_id
        )
    row = TransferTrustedKey(
        workspace_id=workspace_id, key_id=key_id, public_key=base64.b64encode(raw).decode("ascii"),
        label=label.strip()[:120] or key_id, created_by=user_id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row
