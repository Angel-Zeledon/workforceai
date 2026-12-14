"""Neutral run-import interface and the writer that stores imported runs as tracking runs.

Any importer (Weights & Biases here; an importer for MLflow-protocol servers on the TRACKSRV
branch) only has to yield :class:`ExternalRun` objects. :func:`import_runs` writes them with the
tracking service, so every cap of the tracking API (params, tags, metric points, runs per workspace)
applies to imported data exactly as it does to logged data.

Imports are idempotent: each run gets the tag ``imported.external_id = <source>:<id>`` and a run
already carrying it in the same experiment is skipped.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import Run, TrackingKV
from pycaret_server.errors import ApiError
from pycaret_server.tracking import service as svc

EXTERNAL_ID_TAG = "imported.external_id"
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


@dataclass
class ExternalRun:
    """One run of an outside tracker, in the shape every importer produces."""

    external_id: str
    name: str | None = None
    #: ``finished`` | ``failed`` | ``crashed`` | ``killed`` | ``running`` (anything else counts as killed).
    state: str = "finished"
    started_ms: int | None = None
    ended_ms: int | None = None
    params: dict[str, Any] = field(default_factory=dict)
    tags: dict[str, Any] = field(default_factory=dict)
    #: ``[{"key": str, "value": float, "step": int, "timestamp": ms}]``.
    metrics: list[dict[str, Any]] = field(default_factory=list)
    #: Final values (``{"accuracy": 0.9}``); logged as a point when the history lacks the key.
    summary: dict[str, Any] = field(default_factory=dict)
    #: ``[{"name": str, "type": str | None, "size": int | None}]``; recorded as a tag, not downloaded.
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    url: str | None = None


class RunSource(Protocol):
    """What an importer provides."""

    source: str
    """Short label stored in the dedupe tag (``wandb``, ``mlflow``)."""

    def iter_runs(self, *, limit: int, run_ids: list[str] | None = None) -> Iterator[ExternalRun]:
        """Up to ``limit`` runs (only ``run_ids`` when given)."""


@dataclass
class ImportReport:
    source: str
    imported: int = 0
    skipped: int = 0
    failed: int = 0
    truncated: bool = False
    runs: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "imported": self.imported,
            "skipped": self.skipped,
            "failed": self.failed,
            "truncated": self.truncated,
            "runs": self.runs,
        }


_STATE = {
    "finished": "succeeded",
    "success": "succeeded",
    "succeeded": "succeeded",
    "failed": "failed",
    "crashed": "failed",
}


def flatten(obj: Any, prefix: str = "", out: dict[str, Any] | None = None, depth: int = 0) -> dict[str, Any]:
    """Nested dicts as dotted keys (``{"a": {"b": 1}}`` -> ``{"a.b": 1}``); lists become text."""
    out = {} if out is None else out
    if isinstance(obj, dict) and depth < 6:
        for k, v in obj.items():
            key = f"{prefix}.{k}" if prefix else str(k)
            flatten(v, key, out, depth + 1)
    else:
        out[prefix] = obj
    return out


def _clean_key(key: str) -> str | None:
    s = get_settings()
    key = _CONTROL.sub("", str(key)).strip()
    return key[: s.tracking_max_key_length] if key else None


def _text(value: Any, limit: int) -> str:
    text = "" if value is None else str(value)
    return _CONTROL.sub("", text)[:limit]


def thin(points: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """At most ``limit`` points per metric, keeping the first and last and spreading the rest."""
    by_key: dict[str, list[dict[str, Any]]] = {}
    for p in points:
        by_key.setdefault(p["key"], []).append(p)
    out: list[dict[str, Any]] = []
    per_key = max(2, limit // max(1, len(by_key)))
    for pts in by_key.values():
        if len(pts) <= per_key:
            out.extend(pts)
            continue
        step = (len(pts) - 1) / (per_key - 1)
        out.extend(pts[round(i * step)] for i in range(per_key))
    return out[:limit]


def clean_metrics(run: ExternalRun, max_points: int) -> list[dict[str, Any]]:
    pts: list[dict[str, Any]] = []
    for m in run.metrics:
        key = _clean_key(m.get("key", ""))
        try:
            val = float(m.get("value"))
        except (TypeError, ValueError):
            continue
        if key is None or isinstance(m.get("value"), bool) or not math.isfinite(val):
            continue
        item: dict[str, Any] = {"key": key, "value": val, "step": int(m.get("step") or 0)}
        if m.get("timestamp") is not None:
            item["timestamp"] = int(m["timestamp"])
        pts.append(item)
    have = {p["key"] for p in pts}
    end = run.ended_ms or run.started_ms
    for k, v in run.summary.items():
        key = _clean_key(k)
        if key is None or key in have or isinstance(v, bool):
            continue
        try:
            val = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(val):
            item = {"key": key, "value": val, "step": 0}
            if end is not None:
                item["timestamp"] = int(end)
            pts.append(item)
    return thin(pts, max_points)


def _already_imported(db: Session, experiment_id: str, ids: Iterable[str]) -> set[str]:
    wanted = list(ids)
    if not wanted:
        return set()
    return set(
        db.scalars(
            select(TrackingKV.value)
            .join(Run, Run.id == TrackingKV.run_id)
            .where(
                Run.experiment_id == experiment_id,
                TrackingKV.kind == "tag",
                TrackingKV.key == EXTERNAL_ID_TAG,
                TrackingKV.value.in_(wanted),
            )
        )
    )


def import_runs(
    db: Session,
    user: Any,
    project_id: str,
    experiment_name: str,
    runs: Iterable[ExternalRun],
    *,
    source: str,
    max_points: int | None = None,
) -> ImportReport:
    """Store ``runs`` as tracking runs of the project's experiment ``experiment_name``."""
    s = get_settings()
    max_points = max_points or s.wandb_import_max_points
    exp, _created = svc.get_or_create_experiment(db, user, project_id, experiment_name)
    batch = list(runs)
    report = ImportReport(source=source)
    seen = _already_imported(db, exp.id, [f"{source}:{r.external_id}" for r in batch])
    for ext in batch:
        tag_value = f"{source}:{ext.external_id}"
        entry: dict[str, Any] = {"external_id": ext.external_id, "name": ext.name}
        if tag_value in seen:
            report.skipped += 1
            entry["status"] = "skipped"
            report.runs.append(entry)
            continue
        run = None
        try:
            run, _tr = svc.create_run(db, user, exp, name=ext.name or ext.external_id, start_ms=ext.started_ms)
            params = {}
            for k, v in flatten(ext.params).items():
                key = _clean_key(k)
                if key:
                    params[key] = _text(v, s.tracking_max_param_value_length)
            tags = {k: _text(v, s.tracking_max_tag_value_length) for k, v in flatten(ext.tags).items() if _clean_key(k)}
            tags[EXTERNAL_ID_TAG] = tag_value
            tags["imported.source"] = source
            tags["imported.state"] = ext.state
            if ext.url:
                tags["imported.url"] = _text(ext.url, s.tracking_max_tag_value_length)
            if ext.artifacts:
                names = ", ".join(str(a.get("name")) for a in ext.artifacts[:50])
                tags["imported.artifacts"] = _text(names, s.tracking_max_tag_value_length)
            metrics = clean_metrics(ext, max_points)
            chunk = s.tracking_max_batch_metrics
            svc.log_batch(
                db,
                run.id,
                params=list(params.items())[: s.tracking_max_params_per_run],
                tags=list(tags.items())[: s.tracking_max_batch_tags],
                metrics=metrics[:chunk],
            )
            for i in range(chunk, len(metrics), chunk):
                svc.log_batch(db, run.id, metrics=metrics[i : i + chunk])
            svc.finish_run(db, run, _STATE.get(ext.state, "cancelled"), ext.ended_ms)
            report.imported += 1
            entry.update(status="imported", run_id=run.id, metrics=len(metrics), params=len(params))
        except ApiError as exc:
            db.rollback()
            if run is not None:
                try:  # do not leave a half-imported run looking alive
                    svc.finish_run(db, run, "failed")
                except Exception:  # noqa: BLE001
                    db.rollback()
            report.failed += 1
            entry.update(status="failed", code=exc.code)
        report.runs.append(entry)
    return report
