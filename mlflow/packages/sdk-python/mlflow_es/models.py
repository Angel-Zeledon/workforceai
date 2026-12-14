"""Typed response models.

Plain frozen dataclasses (no pydantic) to keep the SDK at a single runtime
dependency. Each model names the fields callers rely on and keeps the full
server payload in ``raw``, so a field the server adds later is reachable
before the SDK learns about it, and an unknown field never breaks parsing.

Timestamps stay ISO-8601 strings: converting them would force a timezone
policy on callers and break round-tripping into JSON (the MCP server does
exactly that).
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import Any, Self

TERMINAL_RUN_STATUSES = frozenset({"succeeded", "failed", "cancelled"})
TERMINAL_BATCH_STATUSES = frozenset({"succeeded", "failed", "cancelled"})


@dataclass(frozen=True)
class _Model:
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Self:
        data = dict(data or {})
        names = {f.name for f in fields(cls)} - {"raw"}
        kwargs = {k: _jsonish(v) for k, v in data.items() if k in names}
        return cls(raw=data, **kwargs)

    def to_dict(self) -> dict[str, Any]:
        """The full server payload (including fields this model doesn't name)."""
        return dict(self.raw)


def _jsonish(value: Any) -> Any:
    # Datetimes arrive as strings over the wire already; this only matters for
    # in-process transports that hand back Python objects.
    if hasattr(value, "isoformat") and not isinstance(value, str):
        return value.isoformat()
    return value


@dataclass(frozen=True)
class User(_Model):
    id: str = ""
    email: str = ""
    display_name: str | None = None
    is_superuser: bool = False


@dataclass(frozen=True)
class ApiKey(_Model):
    id: str = ""
    name: str = ""
    prefix: str | None = None
    scopes: list[str] | None = None
    expires_at: str | None = None
    #: Plaintext key; only present in the response that created it.
    token: str | None = None


@dataclass(frozen=True)
class Workspace(_Model):
    id: str = ""
    name: str = ""
    description: str | None = None
    created_at: str | None = None


@dataclass(frozen=True)
class Project(_Model):
    id: str = ""
    workspace_id: str = ""
    name: str = ""
    description: str | None = None
    tags: list[str] = field(default_factory=list)
    my_role: str | None = None
    created_at: str | None = None


@dataclass(frozen=True)
class Dataset(_Model):
    """A registered data source (``csv_upload``, ``parquet_upload``, connector...)."""

    id: str = ""
    workspace_id: str = ""
    name: str = ""
    kind: str = ""
    description: str | None = None
    config: dict[str, Any] = field(default_factory=dict)
    created_at: str | None = None

    @property
    def columns(self) -> list[Any]:
        """Column metadata recorded at upload time (empty for connectors)."""
        return list(self.config.get("columns") or [])

    @property
    def rows(self) -> int | None:
        return self.config.get("rows")


@dataclass(frozen=True)
class DatasetProfile(_Model):
    """One-shot EDA profile. The payload is rich and evolving; ``raw`` has it all."""

    shape: Any = None
    columns: Any = None
    warnings: Any = None
    suggested_task: Any = None
    quality: Any = None


@dataclass(frozen=True)
class DataDoctorReport(_Model):
    """What is wrong with a dataset before training; ``findings`` carry severity and fixes."""

    target: str | None = None
    task: str | None = None
    rows: int = 0
    counts: dict[str, int] = field(default_factory=dict)
    findings: list[dict[str, Any]] = field(default_factory=list)
    truncated: bool = False


@dataclass(frozen=True)
class Experiment(_Model):
    id: str = ""
    project_id: str = ""
    name: str = ""
    task: str = ""
    target: str | None = None
    setup_params: dict[str, Any] = field(default_factory=dict)
    data_source_id: str | None = None
    run_stats: dict[str, Any] = field(default_factory=dict)
    created_at: str | None = None


@dataclass(frozen=True)
class Run(_Model):
    id: str = ""
    experiment_id: str = ""
    project_id: str | None = None
    workspace_id: str | None = None
    status: str = ""
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: float | None = None
    error: str | None = None
    leaderboard: Any = None
    metrics_summary: dict[str, Any] | None = None
    snapshot: dict[str, Any] | None = None
    created_at: str | None = None

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_RUN_STATUSES

    @property
    def succeeded(self) -> bool:
        return self.status == "succeeded"


@dataclass(frozen=True)
class Trial(_Model):
    """One candidate model inside a run; the leaderboard is a list of these."""

    id: str = ""
    run_id: str = ""
    model_id: str = ""
    name: str | None = None
    rank: int | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    is_best: bool = False
    is_baseline: bool = False
    status: str = ""
    error: str | None = None
    duration_ms: float | None = None
    fitted_pipeline_id: str | None = None
    has_artifact: bool = False
    kind: str | None = None


@dataclass(frozen=True)
class RegisteredModel(_Model):
    """Result of registering (promoting) a trial: a pipeline + a registry version.

    ``id`` is the pipeline id, which is what deployments are created from.
    """

    id: str = ""
    workspace_id: str = ""
    name: str = ""
    model_id: str | None = None
    version: int | None = None
    origin_run_id: str | None = None
    sha256: str | None = None
    registered_model_id: str | None = None
    registered_model_version_id: str | None = None
    created_at: str | None = None

    @property
    def pipeline_id(self) -> str:
        return self.id


@dataclass(frozen=True)
class Deployment(_Model):
    id: str = ""
    workspace_id: str = ""
    pipeline_id: str | None = None
    endpoint_slug: str = ""
    status: str = ""
    auth_mode: str | None = None
    inference_count: int | None = None
    last_inference_at: str | None = None
    p50_latency_ms: float | None = None
    p95_latency_ms: float | None = None
    error_count: int | None = None
    created_at: str | None = None


@dataclass(frozen=True)
class Prediction(_Model):
    """Online prediction result for one or more rows."""

    predictions: list[Any] = field(default_factory=list)
    deployment_id: str | None = None
    endpoint_slug: str | None = None
    latency_ms: float | None = None
    request_id: str | None = None
    probabilities: list[list[float]] | None = None
    classes: list[Any] | None = None

    @property
    def values(self) -> list[Any]:
        """One predicted value per row.

        Deployments return ``[{"index", "prediction", "probabilities"?}, ...]``
        while trial scoring returns bare values; this reads either.
        """
        return [
            p.get("prediction") if isinstance(p, dict) and "prediction" in p else p
            for p in self.predictions
        ]


@dataclass(frozen=True)
class BatchJob(_Model):
    id: str = ""
    deployment_id: str | None = None
    status: str = ""
    error: str | None = None
    n_rows: int | None = None
    output_filename: str | None = None
    #: Extra input columns kept in the output but not used by the model.
    ignored_columns: list[str] = field(default_factory=list)
    created_at: str | None = None
    finished_at: str | None = None

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_BATCH_STATUSES


@dataclass(frozen=True)
class DriftReport(_Model):
    id: str = ""
    deployment_id: str = ""
    window_start: str | None = None
    window_end: str | None = None
    drift_score: float | None = None
    drift_status: str | None = None
    feature_drift_json: dict[str, Any] = field(default_factory=dict)
    prediction_drift_json: dict[str, Any] | None = None
    sample_size: int | None = None
    created_at: str | None = None


TERMINAL_NOTEBOOK_RUN_STATUSES = frozenset({"succeeded", "failed", "cancelled"})


@dataclass(frozen=True)
class NotebookServer(_Model):
    """A per-user Jupyter server running on one of the workspace's compute agents."""

    id: str = ""
    workspace_id: str = ""
    name: str = ""
    status: str = ""
    runtime: str = ""
    flavor: str = "jupyterlab"
    size: str = ""
    cpu: float = 0.0
    memory_mb: int = 0
    gpu: int = 0
    access: str = "full"
    ssh_enabled: bool = False
    agent_id: str | None = None
    idle_timeout_seconds: int = 0
    idle_stop_in_seconds: int | None = None
    connected: bool = False
    started_at: str | None = None
    stopped_at: str | None = None
    stop_reason: str | None = None
    error: str | None = None

    @property
    def is_running(self) -> bool:
        return self.status == "running"

    @property
    def is_terminal(self) -> bool:
        return self.status in ("stopped", "failed")


@dataclass(frozen=True)
class NotebookVersion(_Model):
    notebook_id: str = ""
    version: int = 0
    sha256: str = ""
    size_bytes: int = 0
    source: str = "save"
    message: str | None = None
    created_by: str | None = None
    created_at: str | None = None


@dataclass(frozen=True)
class NotebookRun(_Model):
    """One parameterised execution of a notebook (a notebook job)."""

    id: str = ""
    workspace_id: str = ""
    notebook_id: str = ""
    version: int | None = None
    status: str = ""
    trigger: str = "manual"
    parameters: dict[str, Any] = field(default_factory=dict)
    has_output: bool = False
    error_cells: int = 0
    error: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: float | None = None

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_NOTEBOOK_RUN_STATUSES

    @property
    def succeeded(self) -> bool:
        return self.status == "succeeded"


@dataclass(frozen=True)
class OptimizationTrial(_Model):
    """One candidate of an optimization study."""

    id: str = ""
    study_id: str = ""
    number: int = 0
    state: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    values: list[float] | None = None
    metrics: dict[str, float] = field(default_factory=dict)
    intermediate: dict[str, float] = field(default_factory=dict)
    feasible: bool = True
    error: str | None = None


@dataclass(frozen=True)
class OptimizationStudy(_Model):
    """A hyperparameter optimization study: its budget, progress and best trial."""

    id: str = ""
    project_id: str = ""
    name: str = ""
    kind: str = ""
    status: str = ""
    stop_reason: str | None = None
    error_code: str | None = None
    objectives: list[dict[str, Any]] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    best: dict[str, Any] | None = None
    spec: dict[str, Any] = field(default_factory=dict)

    @property
    def finished(self) -> bool:
        return self.status in ("completed", "failed", "cancelled")


# ---------------------------------------------------------------- training from code

TERMINAL_TRAINING_JOB_STATUSES = frozenset({"succeeded", "failed", "cancelled"})


@dataclass(frozen=True)
class TrainingEnvironment(_Model):
    """One immutable version of a named environment (pip, conda or a container image)."""

    id: str = ""
    workspace_id: str = ""
    name: str = ""
    version: int = 0
    kind: str = ""
    python_version: str | None = None
    spec: str = ""
    gpu: bool = False
    description: str | None = None
    spec_hash: str = ""
    archived_at: str | None = None
    jobs_using: int = 0
    #: The newest container image an agent built or pulled for this version (``None`` until one did).
    latest_build: dict[str, Any] | None = None
    created_at: str | None = None
    created_by: str | None = None


@dataclass(frozen=True)
class TrainingJob(_Model):
    """A command run on the workspace's own compute agents (one or several nodes)."""

    id: str = ""
    workspace_id: str = ""
    project_id: str = ""
    name: str = ""
    status: str = ""
    source: dict[str, Any] = field(default_factory=dict)
    command: str = ""
    environment: dict[str, Any] | None = None
    inputs: list[dict[str, Any]] = field(default_factory=list)
    hyperparameters: dict[str, Any] = field(default_factory=dict)
    resources: dict[str, Any] = field(default_factory=dict)
    distribution: dict[str, Any] = field(default_factory=dict)
    agent_ids: list[str] = field(default_factory=list)
    max_retries: int = 0
    attempt: int = 0
    timeout_seconds: int = 0
    tracking_run_id: str | None = None
    #: Container image the job ran in: ``{digest, ref, source}``; ``None`` when it ran in a virtualenv.
    image: dict[str, Any] | None = None
    register: dict[str, Any] | None = None
    package_id: str | None = None
    registered_model_id: str | None = None
    registered_model_version: int | None = None
    gpu_hours: float = 0.0
    error_code: str | None = None
    error: str | None = None
    retry_of: str | None = None
    nodes: list[dict[str, Any]] = field(default_factory=list)
    created_at: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    created_by: str | None = None

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_TRAINING_JOB_STATUSES

    @property
    def succeeded(self) -> bool:
        return self.status == "succeeded"


@dataclass(frozen=True)
class ModelPackage(_Model):
    """A model in our package format, trained by a job or imported; served on agents."""

    id: str = ""
    workspace_id: str = ""
    name: str = ""
    flavor: str = ""
    framework: str | None = None
    framework_version: str | None = None
    signature: dict[str, Any] | None = None
    files: list[dict[str, Any]] = field(default_factory=list)
    size_bytes: int | None = None
    sha256: str | None = None
    gpu: bool = False
    environment_id: str | None = None
    origin: str | None = None
    training_job_id: str | None = None
    registered_model_id: str | None = None
    registered_model_version: int | None = None
    server_model_id: str | None = None
    serving: dict[str, Any] | None = None
    created_at: str | None = None
    created_by: str | None = None

    @property
    def serving_status(self) -> str:
        """``off``, ``starting``, ``ready`` or ``failed``."""
        return str((self.serving or {}).get("status") or "off")


@dataclass(frozen=True)
class FeatureView(_Model):
    """One version of a feature view (features defined over a dataset)."""

    id: str = ""
    workspace_id: str = ""
    project_id: str | None = None
    name: str = ""
    version: int = 1
    is_latest: bool = True
    description: str | None = None
    tags: list[str] = field(default_factory=list)
    data_source_id: str | None = None
    entity_keys: list[str] = field(default_factory=list)
    timestamp_column: str | None = None
    features: list[dict[str, Any]] = field(default_factory=list)
    ttl_seconds: int | None = None
    online_enabled: bool = True
    status: str = "active"
    online_row_count: int = 0
    freshness: dict[str, Any] = field(default_factory=dict)
    schedule: dict[str, Any] | None = None
    drifted_features: list[str] = field(default_factory=list)
    stats: dict[str, Any] | None = None
    created_at: str | None = None

    @property
    def feature_names(self) -> list[str]:
        return [f.get("name", "") for f in self.features]


@dataclass(frozen=True)
class TrainingSet(_Model):
    """A point-in-time correct training table saved as a dataset (``data_source_id``)."""

    id: str = ""
    workspace_id: str = ""
    project_id: str | None = None
    name: str = ""
    label_data_source_id: str | None = None
    data_source_id: str | None = None
    key_map: dict[str, str] = field(default_factory=dict)
    timestamp_column: str | None = None
    features: list[dict[str, Any]] = field(default_factory=list)
    row_count: int = 0
    summary: dict[str, Any] | None = None
    created_at: str | None = None


@dataclass(frozen=True)
class OnlineFeatures(_Model):
    """Online values per entity: ``results[i]["status"]`` is found / missing / expired / no_key."""

    feature_view_id: str = ""
    name: str = ""
    version: int = 1
    results: list[dict[str, Any]] = field(default_factory=list)
    freshness: dict[str, Any] = field(default_factory=dict)

    def to_rows(self) -> list[dict[str, Any] | None]:
        """One ``{feature: value}`` per entity, ``None`` when it has no fresh values."""
        return [r.get("values") for r in self.results]


@dataclass(frozen=True)
class LabelingProject(_Model):
    """A data labeling project over one dataset version (rows, texts or images)."""

    id: str = ""
    workspace_id: str = ""
    name: str = ""
    modality: str = ""
    task: str = ""
    status: str = ""
    item_count: int = 0
    labeled: int | None = None
    annotators_per_item: int = 1
    my_role: str | None = None
    schema: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LabelingProgress(_Model):
    """Progress, agreement (Cohen / Fleiss kappa, percent) and per-person numbers."""

    total: int = 0
    labeled: int = 0
    percent_done: float = 0.0
    counts: dict[str, int] = field(default_factory=dict)
    agreement: dict[str, Any] = field(default_factory=dict)
    annotators: list[dict[str, Any]] = field(default_factory=list)
    label_distribution: dict[str, int] = field(default_factory=dict)
    active_learning: dict[str, Any] = field(default_factory=dict)
