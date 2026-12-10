"""Run a short check of user code (a Python metric, a bring-your-own estimator) as a dltrain job.

User code never runs on the API server: the check is a training job on a compute agent of the
workspace, in the chosen dltrain environment. The job prints one ``@@CHK {json}`` line; the log
listener below stores it on the definition (``last_check``). Placement, caps, tracking and audit stay
in :mod:`pycaret_server.dltrain.jobs`.
"""

from __future__ import annotations

import json
import logging
import shlex
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

_log = logging.getLogger(__name__)
PREFIX = "@@CHK "
KINDS = ("model_metric", "byo_estimator")


def submit_check(
    db: Session,
    user: Any,
    workspace_id: str,
    *,
    kind: str,
    ref_id: str,
    spec: dict[str, Any],
    environment_id: str | None,
    agent_id: str | None,
    project_id: str | None,
) -> str:
    """Queue the check; returns the training job id."""
    from pycaret_server import seams
    from pycaret_server.dltrain import jobs

    command = ["python", "-m", f"pycaret_server.{'modelmetrics' if kind == 'model_metric' else 'byoest'}.runner",
               "--spec", json.dumps(spec, separators=(",", ":"))]
    body: dict[str, Any] = {
        "project_id": project_id or seams._default_project(db, workspace_id),  # noqa: SLF001
        "name": seams._job_name(f"check-{kind}", ref_id[:8]),  # noqa: SLF001
        "source": {"kind": "upload", "bundle_id": seams._runner_bundle(db, workspace_id, user.id)},  # noqa: SLF001
        "command": shlex.join(command),
        "max_retries": 0,
        "timeout_minutes": 10,
    }
    if environment_id:
        body["environment_id"] = environment_id
    if agent_id:
        body["agent_ids"] = [agent_id]
    job = jobs.submit(db, user, workspace_id, body)
    s = dict(job.spec or {})
    s["origin"] = {"kind": kind, "id": ref_id}
    job.spec = s
    db.commit()
    return job.id


def log_listener(db: Session, job: Any, texts: list[str]) -> None:
    """Store the ``@@CHK`` result of a check job on the definition it was started for."""
    origin = (getattr(job, "spec", None) or {}).get("origin") or {}
    kind, ref = origin.get("kind"), origin.get("id")
    if kind not in KINDS or not ref:
        return
    for text in texts:
        if not text.startswith(PREFIX):
            continue
        try:
            result = json.loads(text[len(PREFIX):])
        except ValueError:
            continue
        if not isinstance(result, dict):
            continue
        _store(db, kind, str(ref), result, str(getattr(job, "id", "")))


def _store(db: Session, kind: str, ref: str, result: dict[str, Any], job_id: str) -> None:
    from pycaret_server.modelmetrics.models import ByoEstimator, ModelMetric

    row = db.get(ModelMetric if kind == "model_metric" else ByoEstimator, ref)
    if row is None:
        return
    row.last_check = {
        "ok": bool(result.get("ok")),
        "value": result.get("value"),
        "error": str(result.get("error") or "")[:500] or None,
        "details": result.get("details") if isinstance(result.get("details"), dict) else None,
        "job_id": job_id,
        "checked_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    db.flush()
