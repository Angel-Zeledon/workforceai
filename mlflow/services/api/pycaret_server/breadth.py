"""Model breadth glue for a run: neural networks, custom metrics and bring-your-own estimators.

``plan_params`` of a run may carry three options (all optional, all consumed here; none reaches
an estimator): ``neural`` (add the engine's neural networks to the comparison), ``custom_metrics``
(ids of the workspace's custom metrics) and ``custom_estimators`` (ids of bring-your-own estimators,
agent only). :func:`prepare` freezes what a run uses into its snapshot; :func:`prepare_experiment` is
called after every engine fit, on the server or on an agent, and makes the experiment honour it.
"""

from __future__ import annotations

from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

KEYS = ("neural", "custom_metrics", "custom_estimators")


def split_params(plan_params: dict[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(plan_params without the breadth options, the breadth options)``."""
    params = dict(plan_params or {})
    return {k: v for k, v in params.items() if k not in KEYS}, {k: params[k] for k in KEYS if k in params}


def prepare(
    db: Any, ws_id: str | None, task: str, plan: str, plan_params: dict[str, Any], *, on_agent: bool
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    """``(plan_params to dispatch, extra model ids for the comparison, snapshot additions)``."""
    from pycaret_server.byoest import service as byo
    from pycaret_server.modelmetrics import service as mm
    from pycaret_server.neural import status as neural

    clean, opts = split_params(plan_params)
    if not opts:
        return clean, [], {}
    if not ws_id:
        return clean, [], {}
    extra: list[str] = []
    snap: dict[str, Any] = {}
    if opts.get("neural"):
        if task not in neural.TASKS:
            raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "neural_task_unsupported", "neural networks are for classification and regression runs", task=task)
        ids = neural.model_ids(task)
        if not ids:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "neural_unavailable",
                "neural networks are not installed on this server",
            )
        extra += ids
        snap["neural"] = {"models": ids, "gpu_image": neural.gpu_image()}
    if opts.get("custom_metrics"):
        snap["custom_metrics"] = mm.freeze_for_run(db, ws_id, opts["custom_metrics"], task, on_agent=on_agent)
    if opts.get("custom_estimators"):
        defs = byo.freeze_for_run(db, ws_id, opts["custom_estimators"], task, on_agent=on_agent)
        snap["byo_estimators"] = defs
        extra += [d["model_id"] for d in defs]
    return clean, extra, snap


def prepare_experiment(exp: Any, snapshot: dict[str, Any] | None, *, on_agent: bool, server_actions: bool = False) -> None:
    """Register the run's custom metrics and bring-your-own estimators on a fitted experiment.

    ``server_actions``: a follow-on action (tune, ensemble) on the server keeps the metrics but skips
    the estimators, which exist only on the agent.
    """
    snap = snapshot or {}
    if snap.get("custom_metrics"):
        from pycaret_server.modelmetrics import service as mm

        defs = snap["custom_metrics"]
        if server_actions and not on_agent:
            defs = [d for d in defs if d.get("kind") != "python"]  # Python metrics run only on an agent
        mm.apply_to_experiment(exp, defs, on_agent=on_agent)
    if snap.get("byo_estimators") and not (server_actions and not on_agent):
        from pycaret_server.byoest import service as byo

        byo.register_on_experiment(exp, snap["byo_estimators"], on_agent=on_agent)
