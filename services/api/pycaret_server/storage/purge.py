"""Collect and erase the stored objects of whole workspaces.

Deleting a workspace removes its DB rows (cascade) but the uploads,
snapshots, run artifacts and pipeline pickles live in the object store or
on disk. Callers collect the URIs *before* the delete, commit, then call
:func:`purge_objects` so a storage hiccup can never undo or fail a delete
that already happened.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.datasources.uploads import (
    UPLOAD_KINDS,
    authorize_upload,
    local_file,
    owned_by_this_deployment,
    upload_object_name,
    upload_uri,
)
from pycaret_server.db import (
    Artifact,
    BatchPrediction,
    Dataset,
    DataSource,
    Experiment,
    Notebook,
    Pipeline,
    Project,
    RegisteredModel,
    RegisteredModelVersion,
    Run,
    TrackingFile,
    TrackingRun,
    Trial,
)
from pycaret_server.storage.plot_cache import (
    PLOT_CACHE_URI_PREFIX,
    purge_trial_plot_caches,
    trial_ids_for,
)

log = logging.getLogger("pycaret_server.storage.purge")


def collect_workspace_objects(db: Session, workspace_ids: Iterable[str]) -> list[str]:
    """Return every stored-object URI owned by the given workspaces.

    Bundled sample data (``DataSource.config["source"] == "sample"`` and
    the snapshots derived from it) is never returned, and neither is any
    DataSource location that is not this workspace's own upload. The trials'
    plot caches are returned as ``plot-cache:<trial_id>`` pseudo-URIs, which
    :func:`purge_objects` deletes as directories.
    """
    ids = list(workspace_ids)
    if not ids:
        return []
    uris: set[str] = set()

    sample_ds: set[str] = set()
    for ds in db.scalars(select(DataSource).where(DataSource.workspace_id.in_(ids))):
        if (ds.config or {}).get("source") == "sample":
            sample_ds.add(ds.id)
            continue
        # Only upload kinds own a stored file, and only a server-minted
        # ``data-sources/[<ws>/]<uuid>.<ext>`` object of the row's own
        # workspace: a forged config could otherwise make a workspace delete
        # take another tenant's upload or any bucket key (DC-5, sdc2).
        if ds.kind == "images":
            from pycaret_server.api.image_sources import source_objects

            uris.update(source_objects(ds))
            continue
        if ds.kind not in UPLOAD_KINDS:
            continue
        u = upload_uri(ds.config)
        if upload_object_name(u) is None or not authorize_upload(u, ds.workspace_id, db=db):
            continue
        uris.add(u)  # type: ignore[arg-type]

    for d in db.scalars(select(Dataset).where(Dataset.workspace_id.in_(ids))):
        if d.data_source_id in sample_ds:
            continue
        uris.update(u for u in (d.snapshot_uri, d.sample_uri) if u)

    uris.update(
        db.scalars(select(Pipeline.stored_path).where(Pipeline.workspace_id.in_(ids))).all()
    )
    uris.update(
        db.scalars(
            select(RegisteredModelVersion.stored_path)
            .join(RegisteredModel, RegisteredModel.id == RegisteredModelVersion.registered_model_id)
            .where(RegisteredModel.workspace_id.in_(ids))
        ).all()
    )
    uris.update(
        u for u in db.scalars(select(Trial.stored_path).where(Trial.workspace_id.in_(ids))) if u
    )
    from pycaret_server.db import AgentArtifact

    uris.update(
        db.scalars(
            select(AgentArtifact.stored_path).where(AgentArtifact.workspace_id.in_(ids))
        ).all()
    )
    for u in db.scalars(select(Notebook.object_uri).where(Notebook.workspace_id.in_(ids))):
        if u:
            uris.add(u)
    for b in db.execute(
        select(BatchPrediction.input_uri, BatchPrediction.output_uri).where(
            BatchPrediction.workspace_id.in_(ids)
        )
    ):
        uris.update(u for u in b if u)
    uris.update(
        db.scalars(
            select(Artifact.path)
            .join(Run, Run.id == Artifact.run_id)
            .join(Experiment, Experiment.id == Run.experiment_id)
            .join(Project, Project.id == Experiment.project_id)
            .where(Project.workspace_id.in_(ids))
        ).all()
    )
    # Files logged from the user's own code (tracking API).
    uris.update(
        db.scalars(
            select(TrackingFile.uri)
            .join(TrackingRun, TrackingRun.run_id == TrackingFile.run_id)
            .where(TrackingRun.workspace_id.in_(ids))
        ).all()
    )
    # Files of models logged from code.
    from pycaret_server.db import TrackingLoggedModel, TrackingModelFile

    uris.update(
        db.scalars(
            select(TrackingModelFile.uri)
            .join(TrackingLoggedModel, TrackingLoggedModel.id == TrackingModelFile.model_id)
            .where(TrackingLoggedModel.workspace_id.in_(ids))
        ).all()
    )
    # Derived plot caches (row-level anomaly scores) go with their trials.
    project_ids = db.scalars(select(Project.id).where(Project.workspace_id.in_(ids))).all()
    uris.update(
        PLOT_CACHE_URI_PREFIX + tid
        for tid in trial_ids_for(db, project_ids=project_ids, workspace_ids=ids)
    )
    return sorted(u for u in uris if u)


def purge_objects(uris: Iterable[str]) -> int:
    """Best-effort delete; logs failures, never raises. Returns the delete count."""
    from pycaret_server.storage import get_object_store

    removed = 0
    for uri in uris:
        try:
            if uri.startswith(PLOT_CACHE_URI_PREFIX):
                removed += purge_trial_plot_caches([uri[len(PLOT_CACHE_URI_PREFIX) :]])
                continue
            if uri.startswith(("s3://", "gs://")):
                get_object_store().delete(uri)
                removed += 1
                continue
            p: Path | None = local_file(uri)
            # Only files under this deployment's artifact root are ours to
            # destroy; anything else (bundled samples, foreign paths) is kept.
            if p is not None and owned_by_this_deployment(p):
                p.unlink(missing_ok=True)
                removed += 1
        except Exception:  # noqa: BLE001 - erasure is best-effort after commit
            log.warning("could not delete stored object %s", uri, exc_info=True)
    return removed
