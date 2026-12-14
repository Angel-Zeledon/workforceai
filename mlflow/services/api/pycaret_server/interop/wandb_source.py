"""Weights & Biases as a source of runs (``wandb.Api``, MIT, optional extra ``wandb``).

Read-only: lists projects and yields :class:`~pycaret_server.interop.runs.ExternalRun` objects
(config as params, tags, the logged history, the summary, the artifact names). Artifact files are
not downloaded. The server URL (W&B cloud by default, or a self-managed ``base_url``) goes through
the egress guard; the client library resolves it again (not pinned).
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from pycaret_server.datasources import connect_errors as ce
from pycaret_server.datasources.object_errors import IntegrationError
from pycaret_server.interop.errors import InteropError
from pycaret_server.interop.runs import ExternalRun

CLOUD_URL = "https://api.wandb.ai"
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
#: Most history rows read from one run (steps), whatever the point cap.
MAX_HISTORY_ROWS = 100_000


def base_url(config: dict[str, Any]) -> str:
    from pycaret_server.security.egress import hub_url

    return hub_url(config.get("base_url"), default=CLOUD_URL)


def check_name(value: Any, what: str) -> str:
    text = str(value or "").strip()
    if not _NAME.fullmatch(text):
        raise InteropError(
            "wandb_name_invalid", f"The W&B {what} may only contain letters, digits, '.', '-' and '_'."
        )
    return text


def _api(config: dict[str, Any], token: str) -> Any:
    """A ``wandb.Api`` (replaced by tests)."""
    try:
        import wandb
    except ImportError as exc:
        raise InteropError(
            "wandb_not_available", "Weights & Biases support is not installed on this server.", status=501
        ) from exc
    return wandb.Api(api_key=token, overrides={"base_url": base_url(config)}, timeout=30)


def _translate(exc: Exception) -> Exception:
    text = f"{type(exc).__name__} {exc}".lower()
    if any(w in text for w in ("401", "invalid api key", "unauthorized", "authentication", "not logged in", "api key")):
        return IntegrationError(ce.AUTH_FAILED)
    if "403" in text or "permission" in text or "forbidden" in text:
        return IntegrationError(ce.PERMISSION_DENIED)
    if "404" in text or "not found" in text or "could not find" in text:
        return InteropError("wandb_not_found", "That W&B entity or project was not found.", status=404)
    return exc


def check_token(config: dict[str, Any], token: str) -> None:
    """Raise unless the token signs in (the connection test)."""
    api = _api(config, token)
    try:
        viewer = api.viewer
        getattr(viewer, "username", None)
    except Exception as exc:  # noqa: BLE001
        t = _translate(exc)
        raise t from exc


def list_projects(config: dict[str, Any], token: str, entity: str | None = None) -> list[dict[str, str]]:
    api = _api(config, token)
    try:
        ent = check_name(entity, "entity") if entity else getattr(api.viewer, "entity", None) or getattr(api.viewer, "username", None)
        return [{"entity": str(ent), "name": str(p.name)} for p in itertools.islice(api.projects(entity=ent), 500)]
    except InteropError:
        raise
    except Exception as exc:  # noqa: BLE001
        t = _translate(exc)
        raise t from exc


def _ms(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, int | float):
        return int(value * 1000)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def _numeric_summary(summary: Any) -> dict[str, Any]:
    raw = getattr(summary, "_json_dict", None)
    data = raw if isinstance(raw, dict) else dict(summary or {})
    return {k: v for k, v in data.items() if not str(k).startswith("_") and isinstance(v, int | float) and not isinstance(v, bool)}


def to_external(run: Any, *, max_points: int) -> ExternalRun:
    """One ``wandb`` run object as an :class:`ExternalRun`."""
    config = {k: v for k, v in dict(getattr(run, "config", {}) or {}).items() if not str(k).startswith("_")}
    started = _ms(getattr(run, "created_at", None))
    summary_raw = getattr(run, "summary", None)
    runtime = None
    try:
        runtime = (getattr(summary_raw, "_json_dict", None) or dict(summary_raw or {})).get("_runtime")
    except Exception:  # noqa: BLE001
        runtime = None
    ended = started + int(float(runtime) * 1000) if started is not None and isinstance(runtime, int | float) else None
    points: list[dict[str, Any]] = []
    try:
        for row in itertools.islice(run.scan_history(page_size=1000), MAX_HISTORY_ROWS):
            step = int(row.get("_step") or 0)
            ts = _ms(row.get("_timestamp"))
            for k, v in row.items():
                if str(k).startswith("_") or isinstance(v, bool) or not isinstance(v, int | float):
                    continue
                item: dict[str, Any] = {"key": str(k), "value": v, "step": step}
                if ts is not None:
                    item["timestamp"] = ts
                points.append(item)
    except Exception:  # noqa: BLE001 - a run without history still imports its config and summary
        points = []
    artifacts = []
    try:
        for a in itertools.islice(run.logged_artifacts(), 100):
            artifacts.append({"name": str(a.name), "type": getattr(a, "type", None), "size": getattr(a, "size", None)})
    except Exception:  # noqa: BLE001
        artifacts = []
    return ExternalRun(
        external_id=str(run.id),
        name=getattr(run, "name", None),
        state=str(getattr(run, "state", "finished")),
        started_ms=started,
        ended_ms=ended,
        params=config,
        tags={f"wandb.tag.{t}": "1" for t in (getattr(run, "tags", None) or [])},
        metrics=points,
        summary=_numeric_summary(summary_raw),
        artifacts=artifacts,
        url=getattr(run, "url", None),
    )


class WandbSource:
    source = "wandb"

    def __init__(self, config: dict[str, Any], token: str, entity: str, project: str, *, max_points: int) -> None:
        self._api_obj = _api(config, token)
        self.entity = check_name(entity, "entity")
        self.project = check_name(project, "project")
        self._max_points = max_points

    def iter_runs(self, *, limit: int, run_ids: list[str] | None = None) -> Iterator[ExternalRun]:
        path = f"{self.entity}/{self.project}"
        try:
            if run_ids:
                found = (self._api_obj.run(f"{path}/{check_name(i, 'run id')}") for i in run_ids[:limit])
            else:
                found = itertools.islice(self._api_obj.runs(path, per_page=50), limit)
            for r in found:
                yield to_external(r, max_points=self._max_points)
        except InteropError:
            raise
        except Exception as exc:  # noqa: BLE001
            t = _translate(exc)
            raise t from exc
