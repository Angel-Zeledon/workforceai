"""Our own emitter of OpenLineage run events (JSON), built from the workspace's lineage.

Every training run that produced a registered model version becomes one ``COMPLETE`` event:
the job is the training of the model, the input is the dataset version the recipe read (with
its schema), the output is the model version with a ``columnLineage`` facet that says which
source columns reach the model and through which steps. The documents follow the public
OpenLineage object model (run, job, inputs, outputs, facets); no library is used.

``export`` returns the events; ``emit`` posts them to an OpenLineage-compatible collector.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import (
    DataSource,
    Dataset,
    Experiment,
    PipelineSpec,
    RegisteredModel,
    RegisteredModelVersion,
    Run,
    Workspace,
)
from pycaret_server.govern2 import columns, net

PRODUCER = "https://mymlflow.es/lineage/emitter"
SCHEMA_URL = "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent"
_FACET_SCHEMA = "https://openlineage.io/spec/facets/1-1-1/SchemaDatasetFacet.json#/$defs/SchemaDatasetFacet"
_FACET_COLUMN = "https://openlineage.io/spec/facets/1-2-0/ColumnLineageDatasetFacet.json#/$defs/ColumnLineageDatasetFacet"
_FACET_VERSION = "https://openlineage.io/spec/facets/1-0-1/DatasetVersionDatasetFacet.json#/$defs/DatasetVersionDatasetFacet"
MAX_EVENTS = 500


def _facet(schema_url: str, **body: Any) -> dict[str, Any]:
    return {"_producer": PRODUCER, "_schemaURL": schema_url, **body}


def _iso(dt: datetime | None) -> str:
    return (dt or datetime.now(UTC)).astimezone(UTC).isoformat()


def namespace(ws: Workspace) -> str:
    return f"mymlflow://{ws.id}"


def _dataset(ws: Workspace, ds: Dataset, source: DataSource | None, cols: list[dict[str, Any]]) -> dict[str, Any]:
    name = f"datasource/{source.name if source else ds.data_source_id}"
    return {
        "namespace": namespace(ws),
        "name": name,
        "facets": {
            "schema": _facet(_FACET_SCHEMA, fields=[{"name": c["name"], "type": c["dtype"] or "unknown"} for c in cols]),
            "version": _facet(_FACET_VERSION, datasetVersion=f"v{ds.version}"),
        },
    }


def _transformations(lineage: dict[str, Any], column: str) -> list[dict[str, Any]]:
    """Transformations along the path from a source column to the prediction."""
    by_id = {n["id"]: n for n in lineage["nodes"]}
    step_types = [
        by_id[e["target"]].get("step_type") or e["relation"]
        for e in lineage["edges"]
        if by_id.get(e["source"], {}).get("name") == column and e["relation"] not in ("model_input", "target")
    ]
    if not step_types:
        return [{"type": "DIRECT", "subtype": "IDENTITY", "masking": False}]
    return [
        {"type": "DIRECT", "subtype": "TRANSFORMATION", "description": str(t), "masking": False}
        for t in dict.fromkeys(step_types)
    ]


def version_event(db: Session, ws: Workspace, version: RegisteredModelVersion) -> dict[str, Any] | None:
    """The OpenLineage event of the run that made ``version``, or ``None`` without a run."""
    run = db.get(Run, version.run_id) if version.run_id else None
    model = db.get(RegisteredModel, version.registered_model_id)
    if run is None or model is None:
        return None
    spec = db.get(PipelineSpec, run.pipeline_spec_id) if run.pipeline_spec_id else None
    exp = db.get(Experiment, run.experiment_id)
    ds = columns.dataset_for(db, exp, spec, run)
    lineage = columns.for_version(db, version)
    source = db.get(DataSource, ds.data_source_id) if ds is not None else None
    cols = columns._columns_of(ds)
    inputs = [_dataset(ws, ds, source, cols)] if ds is not None else []
    src_name = inputs[0]["name"] if inputs else None
    fields: dict[str, Any] = {}
    if inputs:
        fields["prediction"] = {
            "inputFields": [
                {"namespace": namespace(ws), "name": src_name, "field": c, "transformations": _transformations(lineage, c)}
                for c in lineage["inputs"]
            ],
            "transformationDescription": "model prediction",
            "transformationType": "AGGREGATION",
        }
    output = {
        "namespace": namespace(ws),
        "name": f"models/{model.name}",
        "facets": {
            "version": _facet(_FACET_VERSION, datasetVersion=f"v{version.version}"),
            **({"columnLineage": _facet(_FACET_COLUMN, fields=fields)} if fields else {}),
        },
        "outputFacets": {},
    }
    return {
        "eventType": "COMPLETE",
        "eventTime": _iso(run.finished_at or version.created_at),
        "producer": PRODUCER,
        "schemaURL": SCHEMA_URL,
        "run": {"runId": run.id, "facets": {}},
        "job": {"namespace": namespace(ws), "name": f"train/{exp.name if exp else run.experiment_id}", "facets": {}},
        "inputs": inputs,
        "outputs": [output],
    }


def export(
    db: Session, workspace_id: str, *, since: datetime | None = None, limit: int = 100, version_id: str | None = None
) -> list[dict[str, Any]]:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        return []
    q = (
        select(RegisteredModelVersion)
        .join(RegisteredModel, RegisteredModel.id == RegisteredModelVersion.registered_model_id)
        .where(RegisteredModel.workspace_id == workspace_id, RegisteredModelVersion.run_id.is_not(None))
        .order_by(RegisteredModelVersion.created_at.desc())
        .limit(max(1, min(limit, MAX_EVENTS)))
    )
    if version_id:
        q = q.where(RegisteredModelVersion.id == version_id)
    if since is not None:
        q = q.where(RegisteredModelVersion.created_at >= since)
    out: list[dict[str, Any]] = []
    for v in db.scalars(q).all():
        ev = version_event(db, ws, v)
        if ev is not None:
            out.append(ev)
    return out


def emit(url: str, events: list[dict[str, Any]], *, api_key: str | None = None) -> dict[str, Any]:
    """POST each event to ``<url>/api/v1/lineage``; ``{sent, failed, error}``."""
    target = url.rstrip("/")
    if not target.endswith("/api/v1/lineage"):
        target += "/api/v1/lineage"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    sent = failed = 0
    error: str | None = None
    with net.client() as client:
        for ev in events:
            try:
                r = client.post(target, json=ev, headers=headers)
                if r.is_success:
                    sent += 1
                else:
                    failed += 1
                    error = f"HTTP {r.status_code}"
            except Exception as exc:  # noqa: BLE001
                failed += 1
                error = f"{type(exc).__name__}: {str(exc)[:200]}"
    return {"sent": sent, "failed": failed, "error": error}
