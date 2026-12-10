"""Seam to the reproducibility service (repro branch).

Runs logged from code through the tracking API record their provenance (git commit,
packages, data hash, seeds) by calling the repro service's ``record_client`` -- the same
service behind ``POST /runs/{run_id}/repro``. This module is the one place the tracking
code touches it, and it does nothing when the repro service is not installed, so this
branch works on its own.

Integrator wiring (after both branches are merged):

* Server side: nothing to add for clients that call ``POST /runs/{id}/repro`` themselves.
  To record from a tracking-API run that sends a ``repro`` payload (for example in
  ``tracking.service.create_run`` callers or ``api/tracking_compat.py::runs/create``),
  call ``record_run_repro(db, run, user_id, workspace_id, payload)`` once, right after
  the run row is created. The repro service writes once per run; a second call is a
  no-op here.
* Client side: ``mlflow_es.tracking.start_run`` should send the payload to
  ``POST /runs/{id}/repro`` right after the run is created (best effort; a failure must
  never fail the run).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from pycaret_server.db import Run
from pycaret_server.errors import ApiError

_FIELDS = (
    "git_commit",
    "git_dirty",
    "git_repo",
    "data_hash",
    "data_ref",
    "packages",
    "python_version",
    "image_digest",
    "seeds",
    "hardware",
)


def record_run_repro(
    db: Session,
    run: Run,
    user_id: str | None,
    workspace_id: str,
    payload: dict[str, Any] | None,
) -> bool:
    """Record provenance for a run logged from code; ``True`` when a record was written."""
    if not payload:
        return False
    try:
        from pycaret_server.repro import service as repro_service
    except ImportError:
        return False
    fields = {k: payload.get(k) for k in _FIELDS}
    try:
        repro_service.record_client(
            db,
            run,
            workspace_id=workspace_id,
            user_id=user_id,
            platform_name=payload.get("platform"),
            snapshot_for_warnings=run.snapshot,
            **fields,
        )
    except ApiError as exc:
        if exc.status_code == 409:  # already recorded: write-once
            return False
        raise
    return True
