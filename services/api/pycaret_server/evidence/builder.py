"""Build an evidence pack: run the providers, write the ZIP, hash and sign the manifest."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.evidence import providers as registry
from pycaret_server.evidence import signing
from pycaret_server.evidence.providers import EvidenceContext, EvidenceFile, json_file

_log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
RESERVED = {"manifest.json", "manifest.sig.json", "README.txt", "providers.json"}
_PATH_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\- ]*(/[A-Za-z0-9_][A-Za-z0-9_.\- ]*)*$")


def pack_path(workspace_id: str, pack_id: str) -> Path:
    from pycaret_server.config import get_settings

    return Path(get_settings().artifact_dir) / "evidence" / workspace_id / f"{pack_id}.zip"


def resolve_context(db: Session, pack: Any) -> EvidenceContext:
    """Deployment, model version, trial and run behind ``pack`` (the version served now by default)."""
    from pycaret_server.compliance.card import _find_trial
    from pycaret_server.db import Deployment, Pipeline, RegisteredModelVersion, Run, Trial

    d = db.get(Deployment, pack.deployment_id)
    pipe = db.get(Pipeline, pack.pipeline_id or d.pipeline_id) if (pack.pipeline_id or d.pipeline_id) else None
    current = pipe is not None and pipe.id == d.pipeline_id
    trial = _find_trial(db, d, pipe) if current else None
    if trial is None and pipe is not None:
        trial = db.scalars(select(Trial).where(Trial.fitted_pipeline_id == pipe.id).limit(1)).first()
    version = None
    if current and d.registered_model_version_id:
        version = db.get(RegisteredModelVersion, d.registered_model_version_id)
    elif trial is not None:
        version = db.scalars(
            select(RegisteredModelVersion).where(RegisteredModelVersion.trial_id == trial.id).limit(1)
        ).first()
    run = db.get(Run, trial.run_id) if trial is not None and trial.run_id else None
    if run is None and pipe is not None and pipe.origin_run_id:
        run = db.get(Run, pipe.origin_run_id)
    def aware(value: datetime) -> datetime:
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)

    return EvidenceContext(
        db=db,
        workspace_id=d.workspace_id,
        deployment=d,
        pipeline=pipe,
        trial=trial,
        run=run,
        version=version,
        period_start=aware(pack.period_start),
        period_end=aware(pack.period_end),
        lang=pack.lang,
        user_id=pack.requested_by,
    )


def _check_path(path: str, seen: set[str]) -> str | None:
    if not isinstance(path, str) or not _PATH_RE.match(path) or ".." in path.split("/"):
        return "bad_path"
    if path in RESERVED or path in seen:
        return "duplicate_path"
    return None


def _readme(ctx: EvidenceContext, pack: Any, files: list[dict[str, Any]]) -> str:
    lines = [
        ctx.t("EVIDENCE PACK", "PAQUETE DE EVIDENCIA"),
        "",
        ctx.t(
            "This pack helps you produce the evidence your regulator or auditor asks for. It is a "
            "record of what the platform stores about one model; it is not a certification and it "
            "does not state compliance with any regulation.",
            "Este paquete le ayuda a producir la evidencia que le pide su regulador o auditor. Es un "
            "registro de lo que la plataforma guarda sobre un modelo; no es una certificacion ni "
            "afirma el cumplimiento de ninguna norma.",
        ),
        "",
        f"pack_id: {pack.id}",
        f"deployment: {ctx.deployment.endpoint_slug} ({ctx.deployment.id})",
        f"period: {ctx.period_start.isoformat()} .. {ctx.period_end.isoformat()}",
        "",
        ctx.t("How to check that nothing was changed", "Como comprobar que nada se modifico"),
        ctx.t(
            "1. manifest.json lists every file with its SHA-256. manifest.sig.json signs manifest.json "
            "(Ed25519). Compare key_id with the one your mymlflow server publishes at /api/v1/evidence/public-key.",
            "1. manifest.json lista cada archivo con su SHA-256. manifest.sig.json firma manifest.json "
            "(Ed25519). Compare key_id con el que publica su servidor mymlflow en /api/v1/evidence/public-key.",
        ),
        ctx.t(
            "2. Upload the ZIP on the Verify evidence page, or run: "
            "python -m pycaret_server.evidence.verify <pack.zip> --key-id <key_id>",
            "2. Suba el ZIP en la pagina Verificar evidencia, o ejecute: "
            "python -m pycaret_server.evidence.verify <pack.zip> --key-id <key_id>",
        ),
        "",
        ctx.t("Files", "Archivos"),
    ]
    lines += [f"- {f['path']}: {f['description']}" for f in files]
    return "\n".join(lines) + "\n"


def build(db: Session, pack: Any) -> dict[str, Any]:
    """Write ``pack``'s ZIP; returns the facts to store on the row."""
    from pycaret_server import __version__
    from pycaret_server.config import get_settings

    s = get_settings()
    ctx = resolve_context(db, pack)
    per_file = s.evidence_file_max_mb * 1_000_000
    total_cap = s.evidence_pack_max_mb * 1_000_000

    contents: dict[str, bytes] = {}
    entries: list[dict[str, Any]] = []
    status: list[dict[str, Any]] = []
    for prov in registry.registered():
        info: dict[str, Any] = {"provider": prov.key, "title": prov.title.get(ctx.lang) or prov.key}
        try:
            out = prov.fn(ctx)
            files: list[EvidenceFile] = []
            for f in out.files:
                bad = _check_path(f.path, set(contents))
                if bad is None and len(f.content) > per_file:
                    bad = "file_too_large"
                if bad is not None:
                    info.setdefault("skipped", []).append({"path": str(f.path)[:120], "reason": bad})
                    continue
                files.append(f)
                contents[f.path] = f.content
                entries.append(
                    {
                        "path": f.path,
                        "provider": prov.key,
                        "description": f.description,
                        "sha256": hashlib.sha256(f.content).hexdigest(),
                        "size": len(f.content),
                    }
                )
            info.update(status=out.status if files or out.status == "empty" else "empty", note=out.note, files=len(files))
        except Exception as exc:  # noqa: BLE001 - one provider never stops the pack
            _log.warning("evidence provider %s failed: %s", prov.key, type(exc).__name__, exc_info=True)
            db.rollback()
            info.update(status="failed", note=type(exc).__name__, files=0)
        status.append(info)

    for path, data in (
        ("providers.json", json_file("providers.json", {"providers": status}, "")),
    ):
        contents[path] = data.content
        entries.append({"path": path, "provider": "pack", "description": ctx.t("What each provider contributed", "Que aporto cada proveedor"),
                        "sha256": hashlib.sha256(data.content).hexdigest(), "size": len(data.content)})
    readme = _readme(ctx, pack, entries).encode("utf-8")
    contents["README.txt"] = readme
    entries.append({"path": "README.txt", "provider": "pack", "description": ctx.t("Read me first", "Leer primero"),
                    "sha256": hashlib.sha256(readme).hexdigest(), "size": len(readme)})
    entries.sort(key=lambda e: e["path"])

    chain = ctx.cache.get("chain")
    manifest = {
        "kind": "mlflow-es-evidence-pack",
        "schema_version": SCHEMA_VERSION,
        "pack_id": pack.id,
        "generated_at": datetime.now(UTC).isoformat(),
        "server_version": __version__,
        "workspace_id": ctx.workspace_id,
        "deployment_id": ctx.deployment.id,
        "pipeline_id": ctx.pipeline.id if ctx.pipeline is not None else None,
        "lang": ctx.lang,
        "period": {"start": ctx.period_start.isoformat(), "end": ctx.period_end.isoformat()},
        "audit_chain_head": None
        if not chain
        else {"scope": chain["scope"], "status": chain["status"], **(chain.get("head") or {})},
        "files": entries,
    }
    manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")
    sig = signing.sign(manifest_bytes)
    sig_bytes = json.dumps(sig, indent=2, sort_keys=True).encode("utf-8")

    path = pack_path(ctx.workspace_id, pack.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    written = 0
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, data in [("manifest.json", manifest_bytes), ("manifest.sig.json", sig_bytes)] + sorted(contents.items()):
                zf.writestr(name, data)
                written += len(data)
                if written > total_cap:
                    raise ApiError(
                        413,
                        "evidence_pack_too_large",
                        "the evidence pack is larger than allowed",
                    )
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    blob = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            blob.update(chunk)
    return {
        "stored_path": str(path),
        "size_bytes": path.stat().st_size,
        "sha256": blob.hexdigest(),
        "manifest_sha256": sig["manifest_sha256"],
        "key_id": sig["key_id"],
        "file_count": len(entries) + 2,
        "chain_head": manifest["audit_chain_head"],
        "providers": status,
    }
