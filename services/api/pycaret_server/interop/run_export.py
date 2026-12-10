"""Export one of our tracked runs to Weights & Biases or Comet.

``wandb`` (MIT) and ``comet_ml`` (MIT) are optional extras imported inside the functions.
The exported run carries the params, the tags, the metric history and the summary; no files.
Both cloud URLs go through the egress guard.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pycaret_server.interop.errors import InteropError
from pycaret_server.interop.wandb_source import CLOUD_URL, base_url, check_name


@dataclass
class ExportableRun:
    name: str
    params: dict[str, str] = field(default_factory=dict)
    tags: dict[str, str] = field(default_factory=dict)
    #: ``{"loss": [{"step": 0, "value": 1.2, "timestamp": ms}, ...]}``.
    history: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    summary: dict[str, float] = field(default_factory=dict)


def exportable_from_tracking(db: Any, user: Any, run_id: str, *, max_points: int) -> ExportableRun:
    """Load a code-logged run (viewer role is enough: nothing in the run changes)."""
    from pycaret_server.db import Experiment
    from pycaret_server.tracking import service as svc

    run, tr, _ws = svc.code_run(db, user, run_id, "viewer")
    exp = db.get(Experiment, run.experiment_id)
    return ExportableRun(
        name=tr.name or (exp.name if exp else None) or run_id,
        params=svc.kv_of(db, run_id, "param"),
        tags={k: v for k, v in svc.kv_of(db, run_id, "tag").items() if not k.startswith("imported.")},
        history=svc.metric_history(db, run_id, max_points=max_points),
        summary={k: v["value"] for k, v in svc.final_metrics(db, run_id).items()},
    )


def _wandb_module() -> Any:
    try:
        import wandb
    except ImportError as exc:
        raise InteropError(
            "wandb_not_available", "Weights & Biases support is not installed on this server.", status=501
        ) from exc
    return wandb


def export_to_wandb(
    run: ExportableRun, *, config: dict[str, Any], token: str, entity: str, project: str
) -> dict[str, Any]:
    """Create a W&B run with this run's data; returns its URL."""
    wandb = _wandb_module()
    ent, proj = check_name(entity, "entity"), check_name(project, "project")
    url = base_url(config)
    settings = wandb.Settings(api_key=token, base_url=url, silent=True, mode="online")
    w = wandb.init(
        entity=ent,
        project=proj,
        name=run.name[:128],
        config=dict(run.params),
        tags=[f"{k}={v}"[:64] for k, v in sorted(run.tags.items())][:20],
        settings=settings,
        reinit=True,
    )
    try:
        steps: dict[int, dict[str, float]] = {}
        for key, pts in run.history.items():
            for p in pts:
                steps.setdefault(int(p["step"]), {})[key] = float(p["value"])
        for step in sorted(steps):
            w.log(steps[step], step=step)
        for k, v in run.summary.items():
            w.summary[k] = v
        out_url = getattr(w, "url", None)
    finally:
        w.finish()
    return {"target": "wandb", "url": out_url, "points": sum(len(v) for v in run.history.values())}


def check_comet(config: dict[str, Any], token: str) -> None:
    """Raise unless the Comet key signs in (the connection test)."""
    try:
        import comet_ml
    except ImportError as exc:
        raise InteropError(
            "comet_not_available", "Comet support is not installed on this server.", status=501
        ) from exc
    from pycaret_server.datasources import connect_errors as ce
    from pycaret_server.datasources.object_errors import IntegrationError

    _guard_comet(config)
    try:
        api = comet_ml.API(api_key=token)
        api.get_default_workspace()
    except Exception as exc:  # noqa: BLE001
        text = f"{type(exc).__name__} {exc}".lower()
        if any(w in text for w in ("401", "invalid", "unauthor", "api key", "forbidden", "403")):
            raise IntegrationError(ce.AUTH_FAILED) from exc
        raise


def _guard_comet(config: dict[str, Any]) -> None:
    from pycaret_server.security.egress import hub_url

    hub_url(config.get("base_url"), default="https://www.comet.com")


def export_to_comet(
    run: ExportableRun, *, config: dict[str, Any], token: str, workspace: str | None, project: str
) -> dict[str, Any]:
    try:
        import comet_ml
    except ImportError as exc:
        raise InteropError(
            "comet_not_available", "Comet support is not installed on this server.", status=501
        ) from exc
    _guard_comet(config)
    exp = comet_ml.Experiment(
        api_key=token,
        project_name=check_name(project, "project"),
        workspace=check_name(workspace, "workspace") if workspace else None,
        auto_metric_logging=False,
        auto_param_logging=False,
        auto_output_logging=False,
        log_code=False,
        log_graph=False,
        disabled=False,
    )
    try:
        exp.set_name(run.name[:128])
        exp.log_parameters(dict(run.params))
        exp.add_tags([f"{k}={v}"[:64] for k, v in sorted(run.tags.items())][:20])
        for key, pts in run.history.items():
            for p in pts:
                exp.log_metric(key, float(p["value"]), step=int(p["step"]))
        url = getattr(exp, "url", None)
    finally:
        exp.end()
    return {"target": "comet", "url": url, "points": sum(len(v) for v in run.history.values())}


__all__ = [
    "CLOUD_URL",
    "ExportableRun",
    "check_comet",
    "export_to_comet",
    "export_to_wandb",
    "exportable_from_tracking",
]
