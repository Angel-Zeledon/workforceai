"""Python SDK for the mymlflow.com platform.

Drive the hosted (or self-hosted) platform from code: upload datasets, train
and compare models, register and deploy the winner, predict, and read drift.

Not to be confused with the open-source ``mlflow`` package: this distribution
is ``mlflow-es`` and imports as ``mlflow_es``, so both can be installed side by
side.

Quickstart::

    from mlflow_es import Client

    client = Client(api_key="pck_...")          # or set MLFLOW_ES_API_KEY
    ws = client.workspaces.list()[0]
    project = client.projects.create(ws.id, "Churn")
    ds = client.datasets.upload(ws.id, "churn.csv")
    run = client.train(project.id, ds.id, target="churned", wait=True)
    best = client.runs.best_trial(run.id)
    model = client.models.register(run.id, best.id, name="churn")
    dep = client.deployments.create(model.pipeline_id, "churn-v1")
    print(client.deployments.predict(dep.endpoint_slug, {"tenure": 3}).predictions)
"""

from __future__ import annotations

from mlflow_es._version import __version__
from mlflow_es.client import Client
from mlflow_es.errors import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    ConfigurationError,
    ConflictError,
    MlflowEsError,
    NotFoundError,
    PayloadTooLargeError,
    PermissionDeniedError,
    PipelineRunFailedError,
    RateLimitError,
    RunFailedError,
    ServerError,
    TrainingJobFailedError,
    WaitTimeoutError,
)
from mlflow_es.genai import PromptVersion, Span, Tracer
from mlflow_es.science import ScienceError, ScienceInputError, ScienceResult, SweepHandle
from mlflow_es.queries import Queries
from mlflow_es.ragops import AgentEval, Guardrails, RagOps
from mlflow_es.requests import Requests
from mlflow_es.resources import DeployTargets, Serving, TrialPruned, verify_callback_signature
from mlflow_es.models import (
    ApiKey,
    BatchJob,
    Dataset,
    DataDoctorReport,
    DatasetProfile,
    Deployment,
    DriftReport,
    OptimizationStudy,
    OptimizationTrial,
    Experiment,
    LabelingProgress,
    LabelingProject,
    ModelPackage,
    NotebookRun,
    NotebookServer,
    NotebookVersion,
    Prediction,
    Project,
    RegisteredModel,
    Run,
    TrainingEnvironment,
    TrainingJob,
    Trial,
    User,
    Workspace,
    FeatureView,
    OnlineFeatures,
    TrainingSet,
)
__all__ = [
    "APIConnectionError",
    "APIError",
    "APITimeoutError",
    "ApiKey",
    "AgentEval",
    "AuthenticationError",
    "BadRequestError",
    "BatchJob",
    "Client",
    "ConfigurationError",
    "ConflictError",
    "Dataset",
    "DataDoctorReport",
    "DatasetProfile",
    "Deployment",
    "DriftReport",
    "OptimizationStudy",
    "OptimizationTrial",
    "TrialPruned",
    "Experiment",
    "LabelingProgress",
    "LabelingProject",
    "MlflowEsError",
    "ModelPackage",
    "NotFoundError",
    "NotebookRun",
    "NotebookServer",
    "NotebookVersion",
    "PayloadTooLargeError",
    "PermissionDeniedError",
    "PipelineRunFailedError",
    "Prediction",
    "Project",
    "PromptVersion",
    "Queries",
    "RagOps",
    "RateLimitError",
    "RegisteredModel",
    "Requests",
    "Run",
    "RunFailedError",
    "ScienceError",
    "ScienceInputError",
    "ScienceResult",
    "SweepHandle",
    "ServerError",
    "Span",
    "Tracer",
    "TrainingEnvironment",
    "TrainingJob",
    "TrainingJobFailedError",
    "Trial",
    "User",
    "WaitTimeoutError",
    "Workspace",
    "__version__",
    "FeatureView",
    "Guardrails",
    "OnlineFeatures",
    "TrainingSet",
    "Serving",
    "DeployTargets",
    "verify_callback_signature",
]
