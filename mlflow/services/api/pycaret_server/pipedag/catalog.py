"""The step types a pipeline can use: parameters, cache and side-effect rules.

Pure data (no imports of the database layer) so the validator, the code
generators, the UI palette (``GET .../step-types``) and the executor agree on
one table. A parameter is ``{name, type, required, description, enum?, default?}``;
``type`` is ``string|number|boolean|list|object|any``.
"""

from __future__ import annotations

from typing import Any


def _p(
    name: str,
    type_: str = "string",
    *,
    required: bool = False,
    description: str = "",
    enum: list[str] | None = None,
    default: Any = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "name": name,
        "type": type_,
        "required": required,
        "description": description,
    }
    if enum:
        out["enum"] = enum
    if default is not None:
        out["default"] = default
    return out


_FROM = _p("from", description="id of the training step whose result this step uses")

STEP_TYPES: dict[str, dict[str, Any]] = {
    "data_load": {
        "label": "Load / refresh data",
        "category": "data",
        "description": "Refresh a data source (when it can be refreshed) and expose its active version.",
        "cacheable": False,
        "side_effects": True,
        "params": [
            _p("data_source_id", required=True, description="data source to load"),
            _p("refresh", "boolean", default=True, description="re-read the source before using it"),
        ],
    },
    "validate": {
        "label": "Validate data",
        "category": "data",
        "description": "Check the data before training: inline schema checks and, when installed, a validation suite.",
        "cacheable": True,
        "side_effects": False,
        "params": [
            _p("data_source_id", required=True),
            _p("suite_id", description="validation suite of the data-validation module"),
            _p("required_columns", "list"),
            _p("min_rows", "number"),
            _p("max_null_fraction", "number", description="0-1, per column"),
            _p("ranges", "object", description="{column: {min, max}}"),
            _p("on_fail", enum=["fail", "continue"], default="fail"),
        ],
    },
    "prepare": {
        "label": "Prepare data",
        "category": "data",
        "description": "Run a data-prep recipe and expose the derived dataset.",
        "cacheable": True,
        "side_effects": False,
        "params": [
            _p("data_source_id", required=True),
            _p("recipe_id", description="data-prep recipe; omit to pass the data through"),
        ],
    },
    "train": {
        "label": "Train",
        "category": "model",
        "description": "Train with an AutoML pipeline recipe, or run custom training code on a compute agent.",
        "cacheable": True,
        "side_effects": False,
        "waits": True,
        "params": [
            _p("mode", enum=["automl", "custom"], default="automl"),
            _p("pipeline_spec_id", description="Pipeline Studio recipe (automl)"),
            _p("data_source_id", description="train on this data source instead of the recipe's"),
            _p("plan", enum=["compare", "create", "search"], description="override the recipe's plan"),
            _p("model_id", description="model to create (plan create)"),
            _p("agent_id", description="compute agent (custom)"),
            _p("repo_id", description="git repository with the code (custom)"),
            _p("ref", description="branch, tag or commit (custom)"),
            _p("entrypoint", description="script or module:function (custom)"),
            _p("args", "object", description="arguments handed to the code (custom)"),
            _p("project_id", description="project the training job is filed in (custom); default the oldest"),
            _p("environment_id", description="training environment version (custom); default the agent's Python"),
            _p("register_name", description="register the job's model package under this name (custom)"),
        ],
    },
    "evaluate": {
        "label": "Evaluate (gate)",
        "category": "model",
        "description": "Gate on a metric threshold and/or against the current champion deployment.",
        "cacheable": True,
        "side_effects": False,
        "params": [
            _p("run_from", description="id of the training step to evaluate"),
            _p("run_id", description="a training run id (instead of run_from)"),
            _p("metric", description="metric name; default is the run's ranking metric"),
            _p("min", "number", description="the metric must be at least this"),
            _p("max", "number", description="the metric must be at most this"),
            _p("champion_deployment_id", description="deployment whose current model is the champion"),
            _p("margin", "number", default=0.0, description="required improvement over the champion"),
            _p("margin_type", enum=["absolute", "relative"], default="absolute"),
            _p("same_holdout", "boolean", default=True, description="score both models on the same rows"),
            _p("on_fail", enum=["fail", "continue"], default="fail"),
        ],
    },
    "register": {
        "label": "Register model",
        "category": "model",
        "description": "Add the best trial to the model registry as a new version (staging).",
        "cacheable": False,
        "side_effects": True,
        "params": [
            _FROM,
            _p("trial_id", description="register this trial instead of the best one"),
            _p("model_name", required=True, description="registered model name (created when new)"),
            _p("notes"),
        ],
    },
    "approval": {
        "label": "Request approval",
        "category": "release",
        "description": "Put the candidate on a deployment as a paused challenger and wait for an approver.",
        "cacheable": False,
        "side_effects": True,
        "waits": True,
        "params": [
            _p("deployment_id", required=True),
            _FROM,
            _p("register_from", description="id of the register step (reuses its registry version)"),
            _p("note"),
            _p("on_reject", enum=["fail", "continue"], default="fail"),
        ],
    },
    "deploy": {
        "label": "Deploy",
        "category": "release",
        "description": "Make the candidate the model a deployment serves (after approval when the workspace requires it).",
        "cacheable": False,
        "side_effects": True,
        "params": [
            _p("deployment_id", required=True),
            _FROM,
            _p("approval_from", description="id of the approval step"),
            _p("register_from", description="id of the register step"),
        ],
    },
    "python": {
        "label": "Python function (agent)",
        "category": "code",
        "description": "Run a function or script of a git repository on a compute agent (tests, feature code, any task).",
        "cacheable": True,
        "side_effects": False,
        "waits": True,
        "params": [
            _p("repo_id", required=True, description="git repository registered in the workspace"),
            _p("ref", description="branch, tag or commit; default the repository's branch"),
            _p("entrypoint", required=True, description="script path or module:function"),
            _p("args", "object"),
            _p("agent_id", description="compute agent; default any usable agent"),
            _p("project_id", description="project the training job is filed in; default the oldest"),
            _p("environment_id", description="training environment version; default the agent's Python"),
            _p(
                "output_dataset",
                "object",
                description="keep a file the job logged as a dataset version: {file, name, data_source_id}",
            ),
        ],
    },
    "notebook": {
        "label": "Notebook (agent)",
        "category": "code",
        "description": (
            "Run a saved notebook of the workspace on a compute agent with parameters "
            "(papermill-style parameters cell); the executed notebook is kept with the run."
        ),
        "cacheable": True,
        "side_effects": False,
        "waits": True,
        "params": [
            _p("notebook_id", required=True, description="notebook of the workspace (GET /notebooks/{id}/pipeline-step)"),
            _p("version", "number", description="saved version to run; default the latest"),
            _p("parameters", "object", description="values for the notebook's parameters cell"),
            _p("agent_id", description="compute agent; default any usable agent"),
        ],
    },
    "batch_predict": {
        "label": "Batch predict",
        "category": "release",
        "description": "Score a data source with a deployment.",
        "cacheable": False,
        "side_effects": True,
        "params": [
            _p("deployment_id", required=True),
            _p("input_data_source_id", required=True),
        ],
    },
    "notify": {
        "label": "Notify",
        "category": "flow",
        "description": "Send a webhook event (pipeline.notify) with a message and optional payload.",
        "cacheable": False,
        "side_effects": True,
        "params": [
            _p("message", required=True),
            _p("event", default="pipeline.notify"),
            _p("payload", "object"),
        ],
    },
    "condition": {
        "label": "Condition",
        "category": "flow",
        "description": "Evaluate an expression; steps that depend on it can use its result in `when`.",
        "cacheable": False,
        "side_effects": False,
        "params": [_p("expression", "any", required=True, description="e.g. {{ steps.gate.output.passed }}")],
    },
}

#: Type names a parameter / run parameter may declare.
PARAM_TYPES = ("string", "number", "boolean", "list", "object", "any")


def step_type_catalog() -> list[dict[str, Any]]:
    """The catalogue as the API returns it (stable order)."""
    return [
        {"type": name, "waits": bool(info.get("waits")), **{k: v for k, v in info.items() if k != "waits"}}
        for name, info in STEP_TYPES.items()
    ]
