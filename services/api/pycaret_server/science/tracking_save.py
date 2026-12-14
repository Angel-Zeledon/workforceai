"""Save a science run (or sweep table) as a tracking run: params, metrics, tags and result files."""

from __future__ import annotations

import hashlib
import io
import json
import mimetypes
import uuid
from typing import Any

from sqlalchemy.orm import Session

from pycaret_server.billing.plans import check_storage_left
from pycaret_server.db import Project, TrackingFile
from pycaret_server.science import reports
from pycaret_server.science.models import ScienceRun, ScienceSweep
from pycaret_server.storage import get_object_store
from pycaret_server.tracking import service as svc

EXPERIMENT = "science"


def _flat_params(params: dict[str, Any]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for k, v in params.items():
        if isinstance(v, dict) and ("columns" in v or "content_b64" in v):
            v = "<data>"
        s = json.dumps(v, ensure_ascii=False, sort_keys=True) if not isinstance(v, str) else v
        out.append((str(k)[:250], s[:500]))
    return out[:90]


def _put_file(db: Session, workspace_id: str, run_id: str, name: str, data: bytes) -> None:
    check_storage_left(db, workspace_id, adding=len(data))
    uri = get_object_store().put_file(f"tracking/{workspace_id}/{run_id}/{uuid.uuid4().hex}", io.BytesIO(data))
    tr = svc.lock_tracking_run(db, run_id)
    db.add(TrackingFile(run_id=run_id, name=name, uri=uri, size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                        content_type=mimetypes.guess_type(name)[0] or "application/octet-stream"))
    tr.file_count += 1
    tr.file_bytes += len(data)
    db.commit()


def save_run(db: Session, user: Any, run: ScienceRun, project_id: str, name: str | None) -> dict[str, str]:
    exp, _created = svc.get_or_create_experiment(db, user, project_id, EXPERIMENT)
    project = db.get(Project, project_id)
    assert project is not None
    r, tr = svc.create_run(db, user, exp, name=name or run.name or run.tool)
    metrics = [{"key": k, "value": v, "step": 0} for k, v in list((run.metrics or {}).items())[:200]]
    svc.log_batch(db, r.id, params=_flat_params(run.params), tags=[("science.tool", run.tool), ("science.area", run.area), ("science.run_id", run.id)], metrics=metrics)
    payload = json.dumps({"tool": run.tool, "params": run.params, "result": run.result}, ensure_ascii=False).encode()
    _put_file(db, project.workspace_id, r.id, "result.json", payload)
    tex = reports.export(run.name or run.tool, [{"type": "run", "run_id": run.id}], {run.id: run}, "tex", "en")
    _put_file(db, project.workspace_id, r.id, "result.tex", tex.encode())
    svc.finish_run(db, r, "succeeded")
    run.tracking_run_id = r.id
    db.commit()
    return {"tracking_run_id": r.id, "experiment_id": exp.id, "project_id": project_id}


def save_sweep(db: Session, user: Any, sw: ScienceSweep, rows: list[dict[str, Any]], project_id: str) -> dict[str, str]:
    exp, _created = svc.get_or_create_experiment(db, user, project_id, EXPERIMENT)
    project = db.get(Project, project_id)
    assert project is not None
    r, tr = svc.create_run(db, user, exp, name=sw.name or f"sweep {sw.tool}")
    svc.log_batch(db, r.id, params=_flat_params({**sw.base_params, "method": sw.method, "total": sw.total}),
                  tags=[("science.tool", sw.tool), ("science.sweep_id", sw.id)])
    if sw.output_metric:
        pts = [{"key": sw.output_metric, "value": row["metrics"][sw.output_metric], "step": row["index"]}
               for row in rows if sw.output_metric in (row.get("metrics") or {})][:2000]
        if pts:
            svc.log_batch(db, r.id, metrics=pts)
    _put_file(db, project.workspace_id, r.id, "sweep.json", json.dumps({"axes": sw.axes, "points": rows}, ensure_ascii=False).encode())
    svc.finish_run(db, r, "succeeded")
    sw.tracking_run_id = r.id
    db.commit()
    return {"tracking_run_id": r.id, "experiment_id": exp.id, "project_id": project_id}
