"""Custom model metrics, bring-your-own estimators and the neural-network status.

Custom metrics (defined once; usable in AutoML leaderboards, tuning objectives and monitoring):
  GET    /workspaces/{ws}/model-metrics                 list (viewer)
  POST   /workspaces/{ws}/model-metrics                 create (writer)
  POST   /workspaces/{ws}/model-metrics/preview         evaluate an expression on typed-in rows
  GET    /model-metrics/{id}                            PATCH, DELETE (archive) same path (writer)
  POST   /model-metrics/{id}/check                      run a Python metric's check job on an agent
Bring-your-own estimators (scikit-learn compatible classes from a dltrain environment, agent only):
  GET    /workspaces/{ws}/custom-estimators             POST same path
  GET    /custom-estimators/{id}                        PATCH, DELETE same path
  POST   /custom-estimators/{id}/check                  fit a tiny table on an agent
Neural networks in AutoML:
  GET    /workspaces/{ws}/neural-networks               availability (false: the feature is hidden)

An expression metric never runs user code. A Python metric or an estimator is imported only on a
compute agent, never by the API server.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import agentcheck
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.byoest import service as byo
from pycaret_server.db import ComputeAgent, get_db
from pycaret_server.errors import ApiError
from pycaret_server.modelmetrics import expr as X
from pycaret_server.modelmetrics import service as mm
from pycaret_server.modelmetrics.models import ByoEstimator, ModelMetric
from pycaret_server.neural import status as neural

metrics_router = APIRouter(tags=["custom-metrics"])
estimators_router = APIRouter(tags=["custom-estimators"])
neural_router = APIRouter(tags=["neural-networks"])

Db = Annotated[Session, Depends(get_db)]


class MetricWrite(BaseModel):
    name: str | None = Field(default=None, max_length=40, description="Letters, digits and _; how runs and monitors refer to it.")
    description: str | None = Field(default=None, max_length=400)
    kind: str | None = Field(default=None, description="`expression` (safe, runs anywhere) or `python` (runs only on a compute agent).")
    task: str | None = Field(default=None, description="`classification`, `regression` or `any`.")
    expression: str | None = Field(
        default=None, max_length=320, description="Over `y_true`, `y_pred`, `y_score`, e.g. `mean(abs(y_true - y_pred))`."
    )
    entrypoint: str | None = Field(default=None, max_length=200, description="`package.module:function` of a dltrain environment.")
    environment_id: str | None = None
    greater_is_better: bool | None = None
    target: str | None = Field(default=None, description="Python metrics: `pred` or `proba` (the second argument).")


class PreviewBody(BaseModel):
    expression: str = Field(max_length=320)
    y_true: list[float] = Field(max_length=1000)
    y_pred: list[float] = Field(max_length=1000)
    y_score: list[float] | None = Field(default=None, max_length=1000)


class CheckBody(BaseModel):
    agent_id: str | None = Field(default=None, description="Compute agent to run the check on (default: any that fits).")
    project_id: str | None = None


class EstimatorWrite(BaseModel):
    name: str | None = Field(default=None, max_length=32, description="Lowercase letters, digits and _; the model id is `byo_<name>`.")
    display_name: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=400)
    task: str | None = Field(default=None, description="`classification` or `regression`.")
    entrypoint: str | None = Field(default=None, max_length=200, description="`package.module:ClassName`.")
    environment_id: str | None = None
    package_id: str | None = None
    default_params: dict[str, Any] | None = None
    tune_grid: dict[str, Any] | None = Field(default=None, description="`{parameter: [values]}` the tuner may try.")


def _dump(body: BaseModel) -> dict[str, Any]:
    return body.model_dump(exclude_unset=True)


# ----------------------------------------------------------------- metrics


@metrics_router.get("/workspaces/{workspace_id}/model-metrics", summary="List custom model metrics")
def list_metrics(workspace_id: str, user: CurrentUser, db: Db, include_archived: bool = False) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    q = select(ModelMetric).where(ModelMetric.workspace_id == workspace_id).order_by(ModelMetric.name)
    if not include_archived:
        q = q.where(ModelMetric.archived_at.is_(None))
    return {
        "items": [mm.serialise(m) for m in db.scalars(q)],
        "functions": sorted(X.FUNCTIONS),
        "names": list(X.NAMES),
        "max": mm.MAX_PER_WORKSPACE,
        "max_per_run": mm.MAX_PER_RUN,
    }


@metrics_router.post("/workspaces/{workspace_id}/model-metrics", status_code=status.HTTP_201_CREATED, summary="Create a custom model metric")
def create_metric(workspace_id: str, body: MetricWrite, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Validates the expression (never executed with `eval`) or the Python entry point (never imported here)."""
    require_workspace_writer(user, db, workspace_id)
    data = _dump(body)
    _check_environment(db, workspace_id, data.get("environment_id"))
    return mm.serialise(mm.create(db, user, workspace_id, data))


@metrics_router.post("/workspaces/{workspace_id}/model-metrics/preview", summary="Evaluate an expression on a few rows")
def preview_metric(workspace_id: str, body: PreviewBody, user: CurrentUser, db: Db) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    return {"value": mm.preview(body.expression, body.y_true, body.y_pred, body.y_score)}


def _metric(db: Session, user: Any, metric_id: str, *, write: bool) -> ModelMetric:
    row = db.get(ModelMetric, metric_id)
    if row is None:
        raise mm.not_found()
    (require_workspace_writer if write else _require_access)(user, db, row.workspace_id)
    return row


@metrics_router.get("/model-metrics/{metric_id}", summary="One custom model metric")
def get_metric(metric_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    return mm.serialise(_metric(db, user, metric_id, write=False))


@metrics_router.patch("/model-metrics/{metric_id}", summary="Edit a custom model metric")
def patch_metric(metric_id: str, body: MetricWrite, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Past runs keep the definition they were trained with; a new version applies to new runs."""
    row = _metric(db, user, metric_id, write=True)
    data = _dump(body)
    _check_environment(db, row.workspace_id, data.get("environment_id"))
    return mm.serialise(mm.update(db, row, data))


@metrics_router.delete("/model-metrics/{metric_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Archive a custom model metric")
def delete_metric(metric_id: str, user: CurrentUser, db: Db) -> None:
    mm.archive(db, _metric(db, user, metric_id, write=True))


def _check_environment(db: Session, ws_id: str, env_id: Any) -> None:
    if not env_id:
        return
    from pycaret_server.db import TrainingEnvironment

    env = db.get(TrainingEnvironment, str(env_id))
    if env is None or env.workspace_id != ws_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "training_environment_not_found", "environment version not found")


def _check_agent(db: Session, ws_id: str, agent_id: str | None) -> None:
    if agent_id:
        a = db.get(ComputeAgent, agent_id)
        if a is None or a.workspace_id != ws_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "compute_agent_not_found", "compute agent not found")


@metrics_router.post("/model-metrics/{metric_id}/check", status_code=status.HTTP_202_ACCEPTED, summary="Check a Python metric on a compute agent")
def check_metric(metric_id: str, body: CheckBody, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Queues a short training job that imports the function in its environment and calls it on sample answers."""
    row = _metric(db, user, metric_id, write=True)
    if row.kind != "python":
        raise ApiError(status.HTTP_409_CONFLICT, "model_metric_not_python", "only a Python metric needs a check on an agent")
    _check_agent(db, row.workspace_id, body.agent_id)
    job_id = agentcheck.submit_check(
        db, user, row.workspace_id, kind="model_metric", ref_id=row.id,
        spec={"entrypoint": row.entrypoint, "target": row.target, "task": "regression" if row.task == "regression" else "classification"},
        environment_id=row.environment_id, agent_id=body.agent_id, project_id=body.project_id,
    )
    return {"training_job_id": job_id}


# -------------------------------------------------------------- estimators


@estimators_router.get("/workspaces/{workspace_id}/custom-estimators", summary="List bring-your-own estimators")
def list_estimators(workspace_id: str, user: CurrentUser, db: Db, include_archived: bool = False) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    q = select(ByoEstimator).where(ByoEstimator.workspace_id == workspace_id).order_by(ByoEstimator.name)
    if not include_archived:
        q = q.where(ByoEstimator.archived_at.is_(None))
    return {"items": [byo.serialise(e) for e in db.scalars(q)], "max": byo.MAX_PER_WORKSPACE, "max_per_run": byo.MAX_PER_RUN}


@estimators_router.post("/workspaces/{workspace_id}/custom-estimators", status_code=status.HTTP_201_CREATED, summary="Register a bring-your-own estimator")
def create_estimator(workspace_id: str, body: EstimatorWrite, user: CurrentUser, db: Db) -> dict[str, Any]:
    """The class is never imported by the API server; it is imported on the compute agent that trains it."""
    require_workspace_writer(user, db, workspace_id)
    return byo.serialise(byo.create(db, user, workspace_id, _dump(body)))


def _estimator(db: Session, user: Any, est_id: str, *, write: bool) -> ByoEstimator:
    row = db.get(ByoEstimator, est_id)
    if row is None:
        raise byo.not_found()
    (require_workspace_writer if write else _require_access)(user, db, row.workspace_id)
    return row


@estimators_router.get("/custom-estimators/{estimator_id}", summary="One bring-your-own estimator")
def get_estimator(estimator_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    return byo.serialise(_estimator(db, user, estimator_id, write=False))


@estimators_router.patch("/custom-estimators/{estimator_id}", summary="Edit a bring-your-own estimator")
def patch_estimator(estimator_id: str, body: EstimatorWrite, user: CurrentUser, db: Db) -> dict[str, Any]:
    return byo.serialise(byo.update(db, _estimator(db, user, estimator_id, write=True), _dump(body)))


@estimators_router.delete("/custom-estimators/{estimator_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Archive a bring-your-own estimator")
def delete_estimator(estimator_id: str, user: CurrentUser, db: Db) -> None:
    byo.archive(db, _estimator(db, user, estimator_id, write=True))


@estimators_router.post("/custom-estimators/{estimator_id}/check", status_code=status.HTTP_202_ACCEPTED, summary="Check an estimator on a compute agent")
def check_estimator(estimator_id: str, body: CheckBody, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Queues a short training job: import the class, fit a tiny table, call predict."""
    row = _estimator(db, user, estimator_id, write=True)
    _check_agent(db, row.workspace_id, body.agent_id)
    job_id = agentcheck.submit_check(
        db, user, row.workspace_id, kind="byo_estimator", ref_id=row.id,
        spec={"entrypoint": row.entrypoint, "task": row.task, "params": dict(row.default_params or {})},
        environment_id=row.environment_id, agent_id=body.agent_id, project_id=body.project_id,
    )
    return {"training_job_id": job_id}


# ------------------------------------------------------------------ neural


@neural_router.get("/workspaces/{workspace_id}/neural-networks", summary="Neural networks available for AutoML")
def neural_status(workspace_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    """`available: false` when the server image has no deep-learning extras; the UI then hides the option."""
    _require_access(user, db, workspace_id)
    return neural.status()


router = APIRouter()
router.include_router(metrics_router)
router.include_router(estimators_router)
router.include_router(neural_router)
