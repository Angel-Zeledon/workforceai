"""Model breadth: custom metrics, bring-your-own estimators, neural networks, vision fine-tuning, bias mitigation.

Custom metrics are defined once and used by name in a run, a tuning objective or a monitor::

    client.model_metrics.create(ws, name="cost", expression="fp() * 5 + fn() * 1", greater_is_better=False)
    client.runs.create(experiment_id, plan="compare", plan_params={"custom_metrics": [metric["id"]], "sort": "cost"})

A run may also add neural networks (``plan_params={"neural": True}``, when
``client.neural_networks.status(ws)["available"]``) and your own estimators
(``plan_params={"custom_estimators": [...]}`` with ``compute_agent_id``).
"""

from __future__ import annotations

from typing import Any

from mlflow_es.resources import _Resource


class ModelMetrics(_Resource):
    """Custom model metrics of a workspace (an expression, or a Python function that runs on an agent)."""

    def list(self, workspace_id: str, *, include_archived: bool = False) -> list[dict[str, Any]]:
        body = self._http.json("GET", f"/workspaces/{workspace_id}/model-metrics", params={"include_archived": include_archived})
        return list(body.get("items") or [])

    def get(self, metric_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/model-metrics/{metric_id}")

    def create(self, workspace_id: str, **fields: Any) -> dict[str, Any]:
        """``name``, ``kind`` (``expression`` | ``python``), ``expression`` or ``entrypoint``, ``greater_is_better``, ``task``."""
        fields.setdefault("kind", "python" if fields.get("entrypoint") else "expression")
        return self._http.json("POST", f"/workspaces/{workspace_id}/model-metrics", json=fields)

    def update(self, metric_id: str, **fields: Any) -> dict[str, Any]:
        return self._http.json("PATCH", f"/model-metrics/{metric_id}", json=fields)

    def archive(self, metric_id: str) -> None:
        self._http.json("DELETE", f"/model-metrics/{metric_id}")

    def preview(self, workspace_id: str, expression: str, y_true: list[float], y_pred: list[float],
                y_score: list[float] | None = None) -> float | None:
        body: dict[str, Any] = {"expression": expression, "y_true": y_true, "y_pred": y_pred}
        if y_score is not None:
            body["y_score"] = y_score
        return self._http.json("POST", f"/workspaces/{workspace_id}/model-metrics/preview", json=body).get("value")

    def check(self, metric_id: str, *, agent_id: str | None = None) -> dict[str, Any]:
        """Run a Python metric's check job on a compute agent; returns ``{"training_job_id": ...}``."""
        return self._http.json("POST", f"/model-metrics/{metric_id}/check", json={"agent_id": agent_id})


class CustomEstimators(_Resource):
    """Your own scikit-learn compatible estimators (trained on a compute agent)."""

    def list(self, workspace_id: str) -> list[dict[str, Any]]:
        return list(self._http.json("GET", f"/workspaces/{workspace_id}/custom-estimators").get("items") or [])

    def get(self, estimator_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/custom-estimators/{estimator_id}")

    def create(self, workspace_id: str, **fields: Any) -> dict[str, Any]:
        """``name``, ``task``, ``entrypoint`` (``package.module:Class``), ``environment_id``, ``default_params``, ``tune_grid``."""
        return self._http.json("POST", f"/workspaces/{workspace_id}/custom-estimators", json=fields)

    def update(self, estimator_id: str, **fields: Any) -> dict[str, Any]:
        return self._http.json("PATCH", f"/custom-estimators/{estimator_id}", json=fields)

    def archive(self, estimator_id: str) -> None:
        self._http.json("DELETE", f"/custom-estimators/{estimator_id}")

    def check(self, estimator_id: str, *, agent_id: str | None = None) -> dict[str, Any]:
        return self._http.json("POST", f"/custom-estimators/{estimator_id}/check", json={"agent_id": agent_id})


class NeuralNetworks(_Resource):
    def status(self, workspace_id: str) -> dict[str, Any]:
        """``{"available": bool, "torch": bool, "keras": bool, "gpu_image": bool, "models": {...}}``."""
        return self._http.json("GET", f"/workspaces/{workspace_id}/neural-networks")


class VisionFinetuning(_Resource):
    """Fine-tune an image classifier or object detector on a compute agent."""

    def models(self, workspace_id: str, *, task: str | None = None) -> list[dict[str, Any]]:
        params = {"task": task} if task else None
        return list(self._http.json("GET", f"/workspaces/{workspace_id}/vision-finetune/models", params=params).get("items") or [])

    def list(self, workspace_id: str) -> list[dict[str, Any]]:
        return list(self._http.json("GET", f"/workspaces/{workspace_id}/vision-finetunes").get("items") or [])

    def create(self, workspace_id: str, **fields: Any) -> dict[str, Any]:
        """``project_id``, ``name``, ``task``, ``base_model``, ``dataset_bundle_id``, ``config``, ``agent_id``, ``register_name``."""
        return self._http.json("POST", f"/workspaces/{workspace_id}/vision-finetunes", json=fields)

    def get(self, finetune_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/vision-finetunes/{finetune_id}")

    def cancel(self, finetune_id: str) -> dict[str, Any]:
        return self._http.json("POST", f"/vision-finetunes/{finetune_id}/cancel")


class BiasMitigation(_Resource):
    """Reweighing and a per-group threshold optimizer, next to the fairness reports."""

    def options(self, run_id: str, trial_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/runs/{run_id}/trials/{trial_id}/fairness/mitigation")

    def apply(self, run_id: str, trial_id: str, *, method: str, column: str, **fields: Any) -> dict[str, Any]:
        """``method`` is ``reweighing`` or ``threshold_optimizer``; extras: ``bins``, ``criterion``, ``positive_class``, ``threshold``."""
        body = {"method": method, "column": column, **fields}
        return self._http.json("POST", f"/runs/{run_id}/trials/{trial_id}/fairness/mitigation", json=body)

    def get(self, mitigation_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/fairness-mitigations/{mitigation_id}")
