"""The :class:`Client` entry point."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from typing import Any

import httpx

from mlflow_es._http import HTTPTransport
from mlflow_es._version import __version__
from mlflow_es.connectors import Connectors
from mlflow_es.credentials import read_credentials
from mlflow_es.errors import ConfigurationError
from mlflow_es.breadth import BiasMitigation, CustomEstimators, ModelMetrics, NeuralNetworks, VisionFinetuning
from mlflow_es.genai import Prompts, Tracer, Traces
from mlflow_es.models import Run
from mlflow_es.agents import Agents
from mlflow_es.queries import Queries
from mlflow_es.semantic import Semantic
from mlflow_es.ragops import AgentEval, Guardrails, RagOps
from mlflow_es.requests import Requests
from mlflow_es.science import Science
from mlflow_es.reproducibility import Costs, Repro
from mlflow_es.resources import (
    Auth,
    Compute,
    DataQuality,
    Automl,
    Governance,
    Datasets,
    Deployments,
    Drift,
    Optimization,
    Experiments,
    FineTuning,
    FoundationModels,
    Labeling,
    FeatureStore,
    ModelPackages,
    Integrations,
    Models,
    Pipelines,
    Notebooks,
    Projects,
    Runs,
    TrainingEnvironments,
    TrainingRegistry,
    TrainingJobs,
    Serving,
    DeployTargets,
    Scale,
    Workspaces,
)
from mlflow_es.tracking._client import TrackingClient

DEFAULT_BASE_URL = "https://labs.mymlflow.com"
DEFAULT_API_PREFIX = "/api/v1"
#: Header the API reads programmatic keys from. ``X-PyCaret-Key`` is the
#: legacy name, still accepted by the API and selectable via ``api_key_header``.
DEFAULT_API_KEY_HEADER = "X-API-Key"

ENV_URL = "MLFLOW_ES_URL"
ENV_API_KEY = "MLFLOW_ES_API_KEY"
ENV_TOKEN = "MLFLOW_ES_TOKEN"
ENV_API_PREFIX = "MLFLOW_ES_API_PREFIX"
ENV_API_KEY_HEADER = "MLFLOW_ES_API_KEY_HEADER"


def auth_headers(*, api_key: str | None, token: str | None, api_key_header: str) -> dict[str, str]:
    """Headers that carry the credential.

    A bearer ``token`` (session JWT) goes in ``Authorization``. An ``api_key``
    goes in ``api_key_header``; when that header is ``Authorization`` the key is
    sent as ``Bearer <key>``, which is how a future API that accepts keys as
    bearer tokens would be addressed without an SDK release.
    """
    headers: dict[str, str] = {}
    if api_key:
        if api_key_header.lower() == "authorization":
            headers["Authorization"] = f"Bearer {api_key}"
        else:
            headers[api_key_header] = api_key
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


class Client:
    """Synchronous client for the mymlflow.com REST API.

    Parameters
    ----------
    base_url
        Server origin. Defaults to ``$MLFLOW_ES_URL`` or ``https://labs.mymlflow.com``.
    api_key
        Personal API key (``pck_...``), created under *Settings -> API keys*.
        Defaults to ``$MLFLOW_ES_API_KEY``.
    token
        Session access token (JWT) instead of a key; see :meth:`login`.
        Defaults to ``$MLFLOW_ES_TOKEN``.
    api_prefix
        REST prefix, ``/api/v1`` by default (``$MLFLOW_ES_API_PREFIX``).
    api_key_header
        Header that carries ``api_key`` (``$MLFLOW_ES_API_KEY_HEADER``,
        default ``X-API-Key``; ``X-PyCaret-Key`` for older servers). Set to
        ``Authorization`` to send the key
        as a bearer token.
    timeout
        Per-request timeout in seconds (uploads and profiles use 300 s).
    max_retries
        Retries on 429 / transient 5xx / connection errors; see
        :mod:`mlflow_es._http` for exactly which requests are retried.
    http_client
        An :class:`httpx.Client` to send requests through (proxies, custom CA,
        or a Starlette ``TestClient`` to talk to an in-process app).

    Examples
    --------
    >>> from mlflow_es import Client
    >>> client = Client(api_key="pck_...")            # doctest: +SKIP
    >>> ws = client.workspaces.list()[0]               # doctest: +SKIP
    """

    def __init__(
        self,
        base_url: str | None = None,
        *,
        api_key: str | None = None,
        token: str | None = None,
        api_prefix: str | None = None,
        api_key_header: str | None = None,
        timeout: float | httpx.Timeout = 30.0,
        max_retries: int = 3,
        backoff_factor: float = 0.5,
        max_backoff: float = 30.0,
        max_retry_wait: float = 60.0,
        http_client: httpx.Client | None = None,
        user_agent: str | None = None,
        require_auth: bool = True,
    ) -> None:
        env = os.environ
        api_key = api_key if api_key is not None else env.get(ENV_API_KEY)
        token = token if token is not None else env.get(ENV_TOKEN)
        stored: dict[str, str] = {}
        if not (api_key or token):
            # Last resort: the credentials file (``mymlflow login``, or a notebook server's own key).
            stored = read_credentials()
            api_key = stored.get("api_key")
        self.base_url = (base_url or env.get(ENV_URL) or stored.get("url") or DEFAULT_BASE_URL).rstrip("/")
        self.workspace_id: str | None = env.get("MLFLOW_ES_WORKSPACE_ID") or stored.get("workspace_id")
        if require_auth and not (api_key or token):
            raise ConfigurationError(
                f"no credentials: pass api_key= or token=, or set {ENV_API_KEY}"
            )
        self.api_key_header = (
            api_key_header or env.get(ENV_API_KEY_HEADER) or DEFAULT_API_KEY_HEADER
        )
        headers = {
            "User-Agent": user_agent or f"mlflow-es-python/{__version__}",
            "Accept": "application/json",
            **auth_headers(api_key=api_key, token=token, api_key_header=self.api_key_header),
        }
        self._http = HTTPTransport(
            self.base_url,
            api_prefix=api_prefix or env.get(ENV_API_PREFIX) or DEFAULT_API_PREFIX,
            headers=headers,
            timeout=timeout,
            max_retries=max_retries,
            backoff_factor=backoff_factor,
            max_backoff=max_backoff,
            max_retry_wait=max_retry_wait,
            http_client=http_client,
        )
        self.auth = Auth(self._http)
        self.workspaces = Workspaces(self._http)
        self.projects = Projects(self._http)
        self.datasets = Datasets(self._http)
        self.experiments = Experiments(self._http)
        self.runs = Runs(self._http)
        self.models = Models(self._http)
        self.deployments = Deployments(self._http)
        self.drift = Drift(self._http)
        self.foundation_models = FoundationModels(self._http)
        self.finetuning = FineTuning(self._http)
        self.labeling = Labeling(self._http)
        self.data_quality = DataQuality(self._http)
        self.governance = Governance(self._http)
        self.feature_store = FeatureStore(self._http)
        self.prompts = Prompts(self._http)
        self.traces = Traces(self._http)
        self.ragops = RagOps(self._http)
        self.guardrails = Guardrails(self._http)
        self.agent_eval = AgentEval(self._http, self.ragops)
        #: AI agents (agents-ship): build, run, publish, trigger, memory, evaluation.
        self.agents = Agents(self._http)
        self.training_environments = TrainingEnvironments(self._http)
        self.training_registry = TrainingRegistry(self._http)
        self.training_jobs = TrainingJobs(self._http)
        #: Managed compute: Kubernetes clusters, pools, project quotas.
        self.compute = Compute(self._http)
        self.model_packages = ModelPackages(self._http)

        #: Experiment tracking (runs, metrics, artifacts, logged models, search).
        self.tracking = TrackingClient(self._http)
        self.optimization = Optimization(self._http)
        self.model_metrics = ModelMetrics(self._http)
        self.custom_estimators = CustomEstimators(self._http)
        self.neural_networks = NeuralNetworks(self._http)
        self.vision_finetuning = VisionFinetuning(self._http)
        self.bias_mitigation = BiasMitigation(self._http)
        self.serving = Serving(self._http)
        self.deploy_targets = DeployTargets(self._http)
        self.pipelines = Pipelines(self._http)
        self.orchestration = self.pipelines
        self.notebooks = Notebooks(self._http)
        self.scale = Scale(self._http)
        self.integrations = Integrations(self._http)
        #: Connect to databases, NoSQL stores, cloud services, spreadsheets and APIs.
        self.connectors = Connectors(self._http)
        self.automl = Automl(self._http)
        self.repro = Repro(self._http)
        self.costs = Costs(self._http)
        #: Saved queries: run them, get a DataFrame, keep a result as a versioned dataset.
        self.queries = Queries(self._http)
        #: Semantic models: query measures by dimensions, ask a question in words.
        self.semantic = Semantic(self._http)
        #: Requests to the data-science team (ask, triage, deliver).
        self.requests = Requests(self._http)
        #: Science tools: statistics, CAS, numerics, units, DOE, chemistry, signals, fitting, sweeps, reports.
        self.science = Science(self._http, lambda: self.workspace_id)

    # ------------------------------------------------------------ construction

    @classmethod
    def from_env(cls, **overrides: Any) -> Client:
        """Build from ``MLFLOW_ES_*`` environment variables (overrides win)."""
        return cls(**overrides)

    @classmethod
    def from_environment(cls, **overrides: Any) -> Client:
        """Environment variables first, then ``~/.config/mymlflow/credentials.json``.

        Inside a notebook server this is the already signed-in client of your workspace.
        """
        return cls(**overrides)

    @classmethod
    def login(
        cls,
        email: str,
        password: str,
        *,
        base_url: str | None = None,
        **kwargs: Any,
    ) -> Client:
        """Exchange email + password for a session token.

        Interactive convenience only: session tokens expire within the hour.
        Use an API key for anything unattended.
        """
        anon = cls(base_url, require_auth=False, api_key="", token="", **kwargs)
        try:
            pair = anon._http.json(
                "POST", "/auth/login", json={"email": email, "password": password}
            )
        finally:
            anon.close()
        return cls(base_url, token=pair["access_token"], api_key="", **kwargs)

    # ------------------------------------------------------------ lifecycle

    def close(self) -> None:
        """Release pooled connections (not a caller-supplied ``http_client``)."""
        self._http.close()

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def rate_limit(self) -> dict[str, float | int] | None:
        """Per-key quota from the last response's ``X-RateLimit-*`` headers.

        ``{"limit", "remaining", "reset"}`` (``reset`` in seconds), or ``None``
        before the first response that carried them (session tokens are not
        rate limited per key).
        """
        return self._http.rate_limit

    def __repr__(self) -> str:
        return f"Client(base_url={self.base_url!r})"

    # ------------------------------------------------------------ escape hatch

    def tracer(
        self, workspace_id: str | None = None, *, service: str = "app", enabled: bool = True
    ) -> Tracer:
        """A :class:`~mlflow_es.genai.Tracer` sending finished traces to this server.

        ``workspace_id`` is needed unless the API key is limited to one workspace; the
        key needs the ``track`` scope.
        """
        return Tracer(self._http, workspace_id, service=service, enabled=enabled)

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Call any endpoint (path relative to the API prefix) with the same
        auth, retries and error classification; returns decoded JSON."""
        return self._http.json(method, path, **kwargs)

    # ------------------------------------------------------------ workflows

    def train(
        self,
        project_id: str,
        dataset_id: str,
        target: str | None,
        *,
        task: str = "classification",
        name: str | None = None,
        plan: str = "compare",
        model_id: str | None = None,
        models: Sequence[str] | None = None,
        sort: str | None = None,
        fold_strategy: str | None = None,
        fold: int | None = None,
        session_id: int | None = None,
        setup_params: Mapping[str, Any] | None = None,
        plan_params: Mapping[str, Any] | None = None,
        wait: bool = False,
        timeout: float = 3600.0,
    ) -> Run:
        """Create an experiment over ``dataset_id`` and start a training run.

        One call for the common path; use ``experiments.create`` +
        ``runs.create`` for full control. ``models`` restricts ``compare`` to
        those algorithm ids (``["lr", "rf", "lightgbm"]``).
        """
        exp = self.experiments.create(
            project_id,
            name or f"{task} on {dataset_id[:8]}",
            task=task,
            target=target,
            data_source_id=dataset_id,
            setup_params=setup_params,
            fold_strategy=fold_strategy,
            fold=fold,
            session_id=session_id,
        )
        params: dict[str, Any] = {}
        if models:
            params["include"] = list(models)
        if sort:
            params["sort"] = sort
        params.update(plan_params or {})
        run = self.runs.create(
            exp.id,
            plan=plan,
            data_source_id=dataset_id,
            target=target,
            model_id=model_id,
            plan_params=params,
        )
        if wait:
            run = self.runs.wait(run.id, timeout=timeout)
        return run
