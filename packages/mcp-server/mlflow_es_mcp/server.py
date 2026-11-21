"""The MCP tool surface, built on the ``mlflow_es`` SDK.

Every tool is one or two SDK calls, so the MCP server holds no privileges of
its own: it acts with exactly the caller's credential and the REST API's
authorization (roles, key scopes, plan quotas) decides what succeeds.

Two credential modes share one tool set:

* ``stdio`` -- one user, one machine. The key comes from
  ``MLFLOW_ES_API_KEY``; tools may read local files.
* ``http`` -- remote, multi-tenant. The credential is the request's
  ``Authorization: Bearer`` header, re-read on every call; the server stores
  none. Local-file access is disabled and URL downloads refuse private
  addresses, because "local" would mean the server's own filesystem.

Costly tools (training, registering, deploying) are two-step: without
``confirm=true`` they return a preview of what would happen and change
nothing, so the human approving the tool call sees the consequence first.
"""

from __future__ import annotations

import functools
import logging
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

import anyio.to_thread
import httpx
from anyio.lowlevel import RunVar
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from mlflow_es import Client, MlflowEsError, ServerError
from mlflow_es.client import (
    DEFAULT_API_KEY_HEADER,
    DEFAULT_API_PREFIX,
    DEFAULT_BASE_URL,
    ENV_API_KEY,
    ENV_API_KEY_HEADER,
    ENV_API_PREFIX,
    ENV_URL,
)
from pydantic import Field

from mlflow_es_mcp._version import __version__
from mlflow_es_mcp.safe_fetch import safe_fetch

Mode = Literal["stdio", "http"]

#: Prefix of platform API keys; any other bearer value is treated as a session JWT.
API_KEY_PREFIX = "pck_"
MAX_PREDICT_ROWS = 1000
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
_TASKS = ("classification", "regression", "clustering", "anomaly", "time_series")

#: API-key scope each tool needs (``write`` implies ``read`` and ``predict``).
#: Advertised in each tool's ``_meta`` as ``mlflow.es/scope``; enforced by the API.
TOOL_SCOPES = {
    "list_projects": "read",
    "list_datasets": "read",
    "describe_dataset": "read",
    "upload_dataset": "write",
    "start_training_run": "write",
    "get_run_status": "read",
    "get_leaderboard": "read",
    "register_model": "write",
    "deploy_model": "write",
    "predict": "predict",
    "get_drift_report": "read",
}

# Parameter types with JSON-schema descriptions, shared across tools.
WorkspaceId = Annotated[str, Field(description="Workspace id, from list_projects.")]
ProjectId = Annotated[str, Field(description="Project id, from list_projects.")]
DatasetId = Annotated[str, Field(description="Dataset id, from list_datasets or upload_dataset.")]
RunId = Annotated[str, Field(description="Run id, from start_training_run.")]
Confirm = Annotated[
    bool,
    Field(description="false returns a preview and changes nothing; true performs the action."),
]

INSTRUCTIONS = """\
Tools for the mlflow.es machine-learning platform.

Typical flow: list_projects -> list_datasets (or upload_dataset) ->
describe_dataset (check the target and suggested task) -> start_training_run
-> get_run_status until it is 'succeeded' -> get_leaderboard ->
register_model (best trial) -> deploy_model -> predict. get_drift_report reads
monitoring for a deployment.

Access follows the API key's scopes: read tools need 'read', predict needs
'predict', and uploads, training, registering and deploying need 'write'.
A 403 means the key lacks the scope; say so rather than retrying.

start_training_run, register_model and deploy_model consume plan quota or
expose an endpoint: call them first without confirm to get a preview, show it
to the user, and only repeat with confirm=true after they agree."""


@dataclass
class ServerConfig:
    """Where the platform lives and how credentials are sent to it."""

    base_url: str = DEFAULT_BASE_URL
    api_prefix: str = DEFAULT_API_PREFIX
    api_key_header: str = DEFAULT_API_KEY_HEADER
    api_key: str | None = None
    timeout: float = 60.0
    extra_client_kwargs: dict[str, Any] = field(default_factory=dict)
    #: ``ctx -> httpx transport`` for every tool call. Set when the server is
    #: embedded in the API (:func:`mlflow_es_mcp.inprocess.in_process_transport_factory`)
    #: so REST calls are dispatched in process with the caller's address.
    transport_factory: Callable[[Any], httpx.BaseTransport] | None = None

    @classmethod
    def from_env(cls) -> ServerConfig:
        env = os.environ
        return cls(
            base_url=env.get(ENV_URL) or DEFAULT_BASE_URL,
            api_prefix=env.get(ENV_API_PREFIX) or DEFAULT_API_PREFIX,
            api_key_header=env.get(ENV_API_KEY_HEADER) or DEFAULT_API_KEY_HEADER,
            api_key=env.get(ENV_API_KEY) or None,
        )


def bearer_from_headers(headers: Any) -> str | None:
    """The bearer credential of an HTTP request, or ``None``."""
    if not headers:
        return None
    value = headers.get("authorization") or headers.get("Authorization") or ""
    scheme, _, credential = value.partition(" ")
    if scheme.lower() != "bearer" or not credential.strip():
        return None
    return credential.strip()


def client_for_credential(
    config: ServerConfig, credential: str, *, http_client: httpx.Client | None = None
) -> Client:
    """SDK client for a caller-supplied credential (API key or session JWT)."""
    is_key = credential.startswith(API_KEY_PREFIX)
    kwargs = dict(config.extra_client_kwargs)
    if http_client is not None:
        kwargs["http_client"] = http_client
    return Client(
        config.base_url,
        api_key=credential if is_key else "",
        token="" if is_key else credential,
        api_prefix=config.api_prefix,
        api_key_header=config.api_key_header,
        timeout=config.timeout,
        **kwargs,
    )


#: Concurrent tool calls per event loop. Tools run in their own thread pool
#: (not anyio's default one): when embedded in the API, a tool thread waits on
#: an in-process REST call whose sync route needs a default-pool thread, so
#: sharing one pool could starve it under load.
TOOL_CONCURRENCY = 16
_tool_limiter: RunVar[anyio.CapacityLimiter] = RunVar("mlflow_es_mcp_tool_limiter")


def _limiter() -> anyio.CapacityLimiter:
    try:
        return _tool_limiter.get()
    except LookupError:
        limiter = anyio.CapacityLimiter(TOOL_CONCURRENCY)
        _tool_limiter.set(limiter)
        return limiter


def _offload(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Run a sync tool in the dedicated pool; keeps its signature for the schema."""

    @functools.wraps(fn)
    async def run(*args: Any, **kwargs: Any) -> Any:
        return await anyio.to_thread.run_sync(
            functools.partial(fn, *args, **kwargs), limiter=_limiter()
        )

    return run


def _fail(exc: MlflowEsError) -> ToolError:
    # A 4xx detail (e.g. "only a workspace admin can make a deployment
    # public") is the most useful thing to hand the model. A 5xx body is not
    # the caller's business (it may carry internals), so only its status and
    # request id are passed on.
    if isinstance(exc, ServerError):
        rid = f" (request id {exc.request_id})" if exc.request_id else ""
        return ToolError(
            f"the platform returned HTTP {exc.status_code} (server error){rid}; try again later"
        )
    return ToolError(str(exc))


def _trial_row(t: Any) -> dict[str, Any]:
    return {
        "trial_id": t.id,
        "rank": t.rank,
        "model_id": t.model_id,
        "name": t.name,
        "status": t.status,
        "is_best": t.is_best,
        "is_baseline": t.is_baseline,
        "metrics": t.metrics,
        "error": t.error,
    }


def _profile_summary(raw: dict[str, Any], max_columns: int = 200) -> dict[str, Any]:
    """Trim the EDA profile to what an LLM can use without flooding its context."""
    columns = []
    for col in list(raw.get("columns") or [])[:max_columns]:
        if not isinstance(col, dict):
            continue
        columns.append(
            {
                k: col.get(k)
                for k in ("name", "dtype", "kind", "missing_pct", "unique", "cardinality")
                if k in col
            }
        )
    return {
        "name": raw.get("name"),
        "shape": raw.get("shape"),
        "target": raw.get("target"),
        "suggested_task": raw.get("suggested_task"),
        "quality": raw.get("quality"),
        "class_balance": raw.get("class_balance"),
        "leakage": raw.get("leakage"),
        "warnings": raw.get("warnings"),
        "missing_pct": raw.get("missing_pct"),
        "duplicates": raw.get("duplicates"),
        "columns": columns,
        "columns_truncated": len(raw.get("columns") or []) > max_columns,
        "sample": list(raw.get("sample") or [])[:5],
    }


def build_server(
    config: ServerConfig | None = None,
    *,
    mode: Mode = "stdio",
    fetch: Callable[[str, int, float], tuple[bytes, str]] | None = None,
) -> MCPServer:
    """Create the MCP server with every mlflow.es tool registered.

    Parameters
    ----------
    config
        Platform URL and credential transport; defaults to the environment.
    mode
        ``"stdio"`` uses ``config.api_key`` and allows local file uploads.
        ``"http"`` authenticates each call with the request's bearer header.
    fetch
        URL downloader for ``upload_dataset(url=...)``. Defaults to the
        private-address-refusing :func:`~mlflow_es_mcp.safe_fetch.safe_fetch`.
    """
    cfg = config or ServerConfig.from_env()
    fetcher = fetch or safe_fetch
    # httpx logs every outbound URL at INFO; keep tool traffic out of the logs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    server = MCPServer(
        "mlflow-es",
        title="mlflow.es",
        instructions=INSTRUCTIONS,
        version=__version__,
        website_url="https://app.mlflow.es",
    )

    @contextmanager
    def sdk(ctx: Context) -> Iterator[Client]:
        if mode == "http":
            credential = bearer_from_headers(ctx.headers)
            if credential is None:
                raise ToolError("missing 'Authorization: Bearer <API key>' header")
        else:
            credential = cfg.api_key
            if not credential:
                raise ToolError(f"set {ENV_API_KEY} to an mlflow.es API key")
        http_client = (
            httpx.Client(transport=cfg.transport_factory(ctx), timeout=cfg.timeout)
            if cfg.transport_factory is not None
            else None
        )
        client = client_for_credential(cfg, credential, http_client=http_client)
        try:
            yield client
        except MlflowEsError as exc:
            raise _fail(exc) from exc
        finally:
            client.close()
            if http_client is not None:
                http_client.close()

    def tool(**options: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def register(fn: Callable[..., Any]) -> Callable[..., Any]:
            meta = {
                **(options.pop("meta", None) or {}),
                "mlflow.es/scope": TOOL_SCOPES[fn.__name__],
            }
            server.add_tool(_offload(fn), meta=meta, **options)
            return fn

        return register

    read_only = ToolAnnotations(read_only_hint=True, open_world_hint=False)

    # ------------------------------------------------------------ discovery

    @tool(
        title="List workspaces and projects",
        annotations=read_only,
    )
    def list_projects(
        ctx: Context,
        workspace_id: Annotated[
            str | None, Field(description="Only this workspace; omit to list all.")
        ] = None,
    ) -> dict[str, Any]:
        """List the caller's workspaces and the projects in each.

        Pass workspace_id to list a single workspace. Workspace ids are needed by
        list_datasets and upload_dataset; project ids by start_training_run.
        """
        with sdk(ctx) as c:
            workspaces = [c.workspaces.get(workspace_id)] if workspace_id else c.workspaces.list()
            return {
                "workspaces": [
                    {
                        "workspace_id": w.id,
                        "name": w.name,
                        "projects": [
                            {"project_id": p.id, "name": p.name, "role": p.my_role}
                            for p in c.projects.list(w.id)
                        ],
                    }
                    for w in workspaces
                ]
            }

    @tool(title="List datasets", annotations=read_only)
    def list_datasets(ctx: Context, workspace_id: WorkspaceId) -> dict[str, Any]:
        """List the datasets registered in a workspace (id, name, kind, rows, columns).

        Training runs currently need a dataset of kind 'csv_upload'.
        """
        with sdk(ctx) as c:
            return {
                "datasets": [
                    {
                        "dataset_id": d.id,
                        "name": d.name,
                        "kind": d.kind,
                        "rows": d.rows,
                        "columns": [
                            col.get("name") if isinstance(col, dict) else col for col in d.columns
                        ],
                        "trainable": d.kind == "csv_upload",
                    }
                    for d in c.datasets.list(workspace_id)
                ]
            }

    @tool(title="Describe dataset", annotations=read_only)
    def describe_dataset(
        ctx: Context,
        dataset_id: DatasetId,
        target_column: Annotated[
            str | None, Field(description="Column to be predicted, for target-aware checks.")
        ] = None,
    ) -> dict[str, Any]:
        """Profile a dataset: shape, column types, missing values, quality score,
        warnings (ID-like, constant, leakage) and a suggested task.

        Pass target_column to get class balance and per-feature leakage scores.
        """
        with sdk(ctx) as c:
            prof = c.datasets.profile(dataset_id, target_column=target_column)
            return _profile_summary(prof.raw)

    # ------------------------------------------------------------ data in

    @tool(
        title="Upload dataset",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=True,
        ),
    )
    def upload_dataset(
        ctx: Context,
        workspace_id: WorkspaceId,
        name: Annotated[str, Field(description="Dataset name, unique in the workspace.")],
        url: Annotated[
            str | None, Field(description="http(s) URL of a CSV, Parquet or Excel file.")
        ] = None,
        path: Annotated[
            str | None, Field(description="Local file path (local stdio server only).")
        ] = None,
        csv_text: Annotated[str | None, Field(description="Inline CSV with a header row.")] = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        """Register a new dataset in a workspace from exactly one source.

        url: an http(s) link to a CSV, Parquet or Excel file (public addresses only).
        path: a file on this computer (local stdio server only).
        csv_text: CSV content inline, for small tables.
        The name must be unique in the workspace.
        """
        sources = [s for s in (url, path, csv_text) if s]
        if len(sources) != 1:
            raise ToolError("provide exactly one of url, path or csv_text")
        if path and mode == "http":
            raise ToolError("path uploads are only available on a local (stdio) server; use url")
        with sdk(ctx) as c:
            if url:
                try:
                    ds = c.datasets.upload_from_url(
                        workspace_id,
                        url,
                        name=name,
                        description=description,
                        max_bytes=MAX_UPLOAD_BYTES,
                        fetch=fetcher,
                    )
                except (ValueError, httpx.HTTPError) as exc:
                    raise ToolError(f"could not fetch {url}: {exc}") from exc
            elif path:
                ds = c.datasets.upload(
                    workspace_id, os.path.expanduser(path), name=name, description=description
                )
            else:
                ds = c.datasets.upload(
                    workspace_id,
                    (csv_text or "").encode("utf-8"),
                    name=name,
                    description=description,
                    filename=f"{name}.csv",
                )
            return {
                "dataset_id": ds.id,
                "name": ds.name,
                "kind": ds.kind,
                "rows": ds.rows,
                "columns": [
                    col.get("name") if isinstance(col, dict) else col for col in ds.columns
                ],
            }

    # ------------------------------------------------------------ training

    @tool(
        title="Start training run (costly)",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        ),
        meta={"mlflow.es/costly": True, "mlflow.es/requires_confirm": True},
    )
    def start_training_run(
        ctx: Context,
        project_id: ProjectId,
        dataset_id: DatasetId,
        target: Annotated[
            str | None,
            Field(description="Column to predict; null for clustering / anomaly detection."),
        ],
        task: Literal["classification", "regression", "clustering", "anomaly", "time_series"] = (
            "classification"
        ),
        models: Annotated[
            list[str] | None,
            Field(description='Algorithm ids to compare, e.g. ["lr", "rf"]; omit for defaults.'),
        ] = None,
        sort_metric: Annotated[
            str | None, Field(description="Metric that ranks the leaderboard, e.g. AUC, R2.")
        ] = None,
        fold_strategy: Literal["kfold", "stratifiedkfold", "groupkfold", "timeseries"]
        | None = None,
        fold: Annotated[int | None, Field(description="Number of CV folds.", ge=2)] = None,
        setup_options: Annotated[
            dict[str, Any] | None,
            Field(description='Extra engine setup() options, e.g. {"train_size": 0.8}.'),
        ] = None,
        experiment_name: str | None = None,
        confirm: Confirm = False,
    ) -> dict[str, Any]:
        """Train and compare models on a dataset (consumes plan quota).

        Creates an experiment (task, target, setup options) and queues a compare
        run. models limits the algorithms (e.g. ["lr", "rf", "lightgbm"]);
        setup_options are engine setup() arguments (train_size, normalize, ...).
        Without confirm=true nothing is started and a preview is returned.
        Poll get_run_status with the returned run_id.
        """
        if task not in _TASKS:
            raise ToolError(f"task must be one of {_TASKS}")
        plan = {
            "project_id": project_id,
            "dataset_id": dataset_id,
            "target": target,
            "task": task,
            "models": models or "platform default set for the task",
            "sort_metric": sort_metric,
            "fold_strategy": fold_strategy,
            "fold": fold,
            "setup_options": setup_options or {},
        }
        if not confirm:
            return {
                "status": "preview",
                "would_start": plan,
                "next": "show this to the user; call again with confirm=true to start",
            }
        with sdk(ctx) as c:
            run = c.train(
                project_id,
                dataset_id,
                target,
                task=task,
                name=experiment_name,
                models=models,
                sort=sort_metric,
                fold_strategy=fold_strategy,
                fold=fold,
                setup_params=setup_options,
            )
            return {
                "status": run.status,
                "run_id": run.id,
                "experiment_id": run.experiment_id,
                "next": "poll get_run_status(run_id) until status is succeeded or failed",
            }

    @tool(title="Get run status", annotations=read_only)
    def get_run_status(ctx: Context, run_id: RunId) -> dict[str, Any]:
        """Status of a training run (queued, running, succeeded, failed, cancelled)
        with per-trial progress counts and the error text if it failed."""
        with sdk(ctx) as c:
            run = c.runs.get(run_id)
            counts: dict[str, int] = {}
            for t in c.runs.trials(run_id):
                counts[t.status] = counts.get(t.status, 0) + 1
            return {
                "run_id": run.id,
                "status": run.status,
                "is_finished": run.is_terminal,
                "trials_by_status": counts,
                "started_at": run.started_at,
                "finished_at": run.finished_at,
                "duration_ms": run.duration_ms,
                "error": run.error,
            }

    @tool(title="Get leaderboard", annotations=read_only)
    def get_leaderboard(
        ctx: Context,
        run_id: RunId,
        limit: Annotated[int, Field(description="Maximum trials to return.", ge=1, le=200)] = 20,
        include_baseline: bool = True,
    ) -> dict[str, Any]:
        """Ranked trials of a run with their cross-validated metrics.

        The baseline (a dummy model) is included by default so you can tell how
        much the models beat guessing. The best trial's id goes to register_model.
        """
        with sdk(ctx) as c:
            board = c.runs.leaderboard(run_id, include_baseline=include_baseline)
            best = next((t for t in board if t.is_best), None)
            return {
                "run_id": run_id,
                "best_trial_id": best.id if best else None,
                "trials": [_trial_row(t) for t in board[: max(1, limit)]],
            }

    # ------------------------------------------------------------ registry + serving

    @tool(
        title="Register model",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        ),
        meta={"mlflow.es/requires_confirm": True},
    )
    def register_model(
        ctx: Context,
        run_id: RunId,
        name: Annotated[str, Field(description="Registry model name; reuse it to add a version.")],
        trial_id: Annotated[
            str | None, Field(description="Trial to register; omit for the run's best trial.")
        ] = None,
        description: str | None = None,
        confirm: Confirm = False,
    ) -> dict[str, Any]:
        """Register (finalize) a trial as a new version of model `name`.

        Defaults to the run's best trial. Registering under an existing name adds
        a version. Returns the pipeline_id that deploy_model needs. Without
        confirm=true only a preview is returned.
        """
        with sdk(ctx) as c:
            trial = c.runs.get_trial(run_id, trial_id) if trial_id else c.runs.best_trial(run_id)
            if trial is None:
                raise ToolError("the run has no succeeded trial to register")
            if not confirm:
                return {
                    "status": "preview",
                    "would_register": {"name": name, **_trial_row(trial)},
                    "next": "call again with confirm=true to register",
                }
            model = c.models.register(run_id, trial.id, name, description=description)
            return {
                "status": "registered",
                "pipeline_id": model.pipeline_id,
                "name": model.name,
                "version": model.version,
                "registered_model_id": model.registered_model_id,
                "registered_model_version_id": model.registered_model_version_id,
            }

    @tool(
        title="Deploy model (costly)",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        ),
        meta={"mlflow.es/costly": True, "mlflow.es/requires_confirm": True},
    )
    def deploy_model(
        ctx: Context,
        pipeline_id: Annotated[str, Field(description="pipeline_id returned by register_model.")],
        endpoint_slug: Annotated[
            str,
            Field(
                description="URL-safe endpoint name, e.g. churn-v1.",
                pattern=r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$",
            ),
        ],
        auth_mode: Literal["workspace", "api-key", "public"] = "workspace",
        confirm: Confirm = False,
    ) -> dict[str, Any]:
        """Serve a registered pipeline as an online prediction endpoint.

        endpoint_slug: lowercase letters, digits and dashes (e.g. churn-v1), globally
        unique. auth_mode 'public' makes the endpoint callable without credentials
        (workspace admins only). Without confirm=true only a preview is returned.
        """
        with sdk(ctx) as c:
            if not confirm:
                # Reads only, so the preview is truthful: the pipeline exists
                # and the slug is not already used in its workspace.
                pipe = c.models.get_pipeline(pipeline_id)
                taken = {d.endpoint_slug for d in c.deployments.list(pipe.workspace_id)}
                return {
                    "status": "preview",
                    "would_deploy": {
                        "pipeline_id": pipeline_id,
                        "model": {"name": pipe.name, "version": pipe.version},
                        "endpoint_slug": endpoint_slug,
                        "slug_available": endpoint_slug not in taken,
                        "auth_mode": auth_mode,
                    },
                    "warning": "public endpoints accept unauthenticated requests"
                    if auth_mode == "public"
                    else None,
                    "note": "slugs are unique across the platform; one used in another "
                    "workspace is only detected on deploy",
                    "next": "call again with confirm=true to deploy",
                }
            dep = c.deployments.create(pipeline_id, endpoint_slug, auth_mode=auth_mode)
            return {
                "status": dep.status,
                "deployment_id": dep.id,
                "endpoint_slug": dep.endpoint_slug,
                "auth_mode": dep.auth_mode,
                "predict_path": f"{cfg.api_prefix}/deployments/{dep.endpoint_slug}/predict",
            }

    @tool(
        title="Predict",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    def predict(
        ctx: Context,
        endpoint_slug: Annotated[str, Field(description="Deployment endpoint slug.")],
        rows: Annotated[
            list[dict[str, Any]],
            Field(description="Feature rows as {column: value} objects.", min_length=1),
        ],
    ) -> dict[str, Any]:
        """Score rows with a deployed model. rows is a list of {column: value}
        objects using the training feature names (one row for a single prediction).
        Calls are logged for monitoring."""
        if not rows:
            raise ToolError("rows must contain at least one object")
        if len(rows) > MAX_PREDICT_ROWS:
            raise ToolError(f"at most {MAX_PREDICT_ROWS} rows per call; use batch scoring")
        with sdk(ctx) as c:
            pred = c.deployments.predict(endpoint_slug, rows)
            return {
                "predictions": pred.predictions,
                "probabilities": pred.probabilities,
                "classes": pred.classes,
                "latency_ms": pred.latency_ms,
                "request_id": pred.request_id,
            }

    @tool(title="Get drift report", annotations=read_only)
    def get_drift_report(
        ctx: Context,
        deployment_id: Annotated[str, Field(description="Deployment id, from deploy_model.")],
        history: Annotated[int, Field(description="Recent reports to summarise.", ge=1)] = 10,
    ) -> dict[str, Any]:
        """Latest data-drift report for a deployment (overall score, status bucket,
        per-feature drift) plus the recent score history."""
        with sdk(ctx) as c:
            reports = c.drift.list(deployment_id, limit=max(1, history))
            if not reports:
                return {
                    "deployment_id": deployment_id,
                    "latest": None,
                    "history": [],
                    "note": "no drift report yet; reports appear after scheduled drift "
                    "checks run on logged predictions",
                }
            latest = reports[0]
            return {
                "deployment_id": deployment_id,
                "latest": {
                    "report_id": latest.id,
                    "drift_score": latest.drift_score,
                    "drift_status": latest.drift_status,
                    "window_start": latest.window_start,
                    "window_end": latest.window_end,
                    "sample_size": latest.sample_size,
                    "feature_drift": latest.feature_drift_json,
                    "prediction_drift": latest.prediction_drift_json,
                },
                "history": [
                    {
                        "created_at": r.created_at,
                        "drift_score": r.drift_score,
                        "drift_status": r.drift_status,
                    }
                    for r in reports
                ],
            }

    return server
