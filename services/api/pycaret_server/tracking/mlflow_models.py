"""Turn the MLflow-format model folder of a tracked run or logged model into a servable model package.

The files already sit in our object store (a client logged them through the artifact routes). They are
zipped into a temporary archive and handed to the model-package importer (``dltrain/packages.py``),
which reads the ``MLmodel`` file with our own reader (``dltrain/mlmodel.py``), stores the archive as is
and registers a version. Serving then happens on a compute agent exactly like any imported framework
model; the server never loads the model.
"""

from __future__ import annotations

import hashlib
import tempfile
from typing import Any

from fastapi import status
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import ModelPackage
from pycaret_server.dltrain import environments as envsvc
from pycaret_server.dltrain import mlmodel
from pycaret_server.dltrain import packages as pkgsvc
from pycaret_server.errors import ApiError
from pycaret_server.storage import get_object_store
from pycaret_server.tracking import service as svc


def package_from_files(
    db: Session,
    user: Any,
    workspace_id: str,
    files: list[tuple[str, str, int]],
    folder: str,
    *,
    name: str,
    environment_id: str | None = None,
    register: bool = True,
) -> ModelPackage:
    """``files`` are ``(name, uri, size)``; the ones under ``folder`` become the package (``""`` = all)."""
    prefix = svc.clean_path(folder) + "/" if folder else ""
    picked = [(n[len(prefix):], uri, size) for n, uri, size in files if n.startswith(prefix) and n != prefix]
    if not any(rel == mlmodel.MLMODEL for rel, _u, _s in picked):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "mlflow_model_not_found",
            "there is no MLmodel file in that folder",
            path=folder,
        )
    s = get_settings()
    total = sum(size for _n, _u, size in picked)
    if total > s.dltrain_max_package_bytes or len(picked) > s.dltrain_max_bundle_files:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "training_upload_too_large",
            "the model folder is larger than allowed",
            max=s.dltrain_max_package_bytes,
        )
    store = get_object_store()
    with tempfile.NamedTemporaryFile(dir=envsvc.spool_dir(), suffix=".zip") as tmp:
        opened = []
        try:
            for rel, uri, _size in picked:
                opened.append((rel, store.open(uri)))
            size = mlmodel.build_zip(opened, tmp)
        finally:
            for _rel, fh in opened:
                fh.close()
        sha = hashlib.sha256()
        tmp.seek(0)
        for block in iter(lambda: tmp.read(1024 * 1024), b""):
            sha.update(block)
        return pkgsvc.import_model(
            db,
            user,
            workspace_id,
            name=name,
            flavor="mlflow",
            filename="model.zip",
            tmp_path=tmp.name,
            size=size,
            sha=sha.hexdigest(),
            signature_raw=None,
            gpu=False,
            register=register,
            environment_id=environment_id,
        )
