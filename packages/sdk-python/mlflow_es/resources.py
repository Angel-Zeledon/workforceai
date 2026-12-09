"""Resource namespaces (``client.datasets``, ``client.runs``, ...).

Each method maps to one REST call (or one well-defined polling loop) and
returns a typed model from :mod:`mlflow_es.models`. Paths are written relative
to the API prefix, so the ``/api/v1`` -> ``/vN`` move is a client setting.
"""

from __future__ import annotations

import io
import os
import tempfile
import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO

import httpx

from mlflow_es._pagination import paginate
from mlflow_es.errors import PipelineRunFailedError, RunFailedError, WaitTimeoutError
from mlflow_es.models import (
    ApiKey,
    BatchJob,
    Dataset,
    DataDoctorReport,
    DatasetProfile,
    Deployment,
    DriftReport,
    Experiment,
    Prediction,
    Project,
    RegisteredModel,
    Run,
    Trial,
    User,
    Workspace,
)

if TYPE_CHECKING:
    from mlflow_es._http import HTTPTransport

#: Anything ``datasets.upload`` accepts as file content.
FileInput = str | os.PathLike[str] | bytes | BinaryIO | Any

_PARQUET_SUFFIXES = frozenset({".parquet", ".pq"})
_EXCEL_SUFFIXES = frozenset({".xlsx", ".xls"})

#: Fold strategies the server accepts for classification / regression.
#: ``time_holdout`` tests on the most recent rows of ``setup_params["time_column"]``
#: (out-of-time validation); the group ones need ``setup_params["fold_groups"]``.
FOLD_STRATEGIES = (
    "kfold",
    "stratifiedkfold",
    "groupkfold",
    "stratifiedgroupkfold",
    "time_holdout",
)


class _Resource:
    def __init__(self, http: HTTPTransport) -> None:
        self._http = http


def _poll(
    fetch: Callable[[], Any],
    done: Callable[[Any], bool],
    *,
    timeout: float,
    poll_interval: float,
    max_poll_interval: float,
    backoff: float,
    sleep: Callable[[float], None],
    what: str,
    on_poll: Callable[[Any], None] | None = None,
) -> Any:
    """Poll ``fetch`` until ``done`` with capped exponential backoff."""
    deadline = time.monotonic() + timeout
    interval = poll_interval
    while True:
        current = fetch()
        if on_poll is not None:
            on_poll(current)
        if done(current):
            return current
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise WaitTimeoutError(f"{what} did not finish within {timeout:.0f}s", last=current)
        sleep(min(interval, remaining))
        interval = min(max_poll_interval, interval * backoff)


# ---------------------------------------------------------------- identity


class Auth(_Resource):
    """The caller's identity and personal API keys."""

    def me(self) -> User:
        return User.from_dict(self._http.json("GET", "/auth/me"))

    def create_api_key(
        self,
        name: str,
        *,
        scopes: Sequence[str] | None = None,
        expires_in_days: int | None = None,
    ) -> ApiKey:
        """Mint a key. ``token`` on the result is the only time the plaintext is shown.

        Needs a session (``Client(token=...)`` / :meth:`Client.login`): an API
        key cannot mint keys. Scopes: ``read``, ``predict`` (inference only),
        ``write`` (implies read + predict), ``admin`` (superusers only);
        omitted means read-only (``["read"]``); an empty list is rejected.
        """
        body = {"name": name, "scopes": list(scopes) if scopes else None}
        if expires_in_days is not None:
            body["expires_in_days"] = expires_in_days
        return ApiKey.from_dict(self._http.json("POST", "/auth/api-keys", json=body))

    def list_api_keys(self) -> list[ApiKey]:
        return list(paginate(self._http, "/auth/api-keys", ApiKey.from_dict))

    def revoke_api_key(self, key_id: str) -> None:
        self._http.json("DELETE", f"/auth/api-keys/{key_id}")


# ---------------------------------------------------------------- tenancy


class Workspaces(_Resource):
    def list(self) -> list[Workspace]:
        return list(self.iter())

    def iter(self, *, page_size: int | None = None) -> Iterator[Workspace]:
        return paginate(self._http, "/workspaces", Workspace.from_dict, page_size=page_size)

    def get(self, workspace_id: str) -> Workspace:
        return Workspace.from_dict(self._http.json("GET", f"/workspaces/{workspace_id}"))

    def create(self, name: str, *, description: str | None = None) -> Workspace:
        body = {"name": name, "description": description}
        return Workspace.from_dict(self._http.json("POST", "/workspaces", json=body))


class Projects(_Resource):
    def list(self, workspace_id: str) -> list[Project]:
        return list(self.iter(workspace_id))

    def iter(self, workspace_id: str, *, page_size: int | None = None) -> Iterator[Project]:
        return paginate(
            self._http,
            f"/workspaces/{workspace_id}/projects",
            Project.from_dict,
            page_size=page_size,
        )

    def get(self, workspace_id: str, project_id: str) -> Project:
        path = f"/workspaces/{workspace_id}/projects/{project_id}"
        return Project.from_dict(self._http.json("GET", path))

    def create(
        self,
        workspace_id: str,
        name: str,
        *,
        description: str | None = None,
        tags: Sequence[str] | None = None,
    ) -> Project:
        body = {"name": name, "description": description, "tags": list(tags or [])}
        path = f"/workspaces/{workspace_id}/projects"
        return Project.from_dict(self._http.json("POST", path, json=body))


# ---------------------------------------------------------------- data


def _content_type(filename: str) -> str:
    # Explicit, because the OS mime table is not portable (Windows maps .csv
    # to application/vnd.ms-excel).
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        return "text/csv"
    if suffix in _EXCEL_SUFFIXES:
        return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return "application/octet-stream"


def _file_factory(
    source: FileInput, filename: str | None
) -> tuple[Callable[[], dict[str, Any]], str]:
    """Return ``(files_factory, filename)`` for any supported upload input.

    Paths are re-opened per attempt so a retried upload never sends a drained
    stream; in-memory inputs are buffered once.
    """
    if isinstance(source, str | os.PathLike):
        path = Path(source)
        if not path.is_file():
            raise FileNotFoundError(f"no such file: {path}")
        name = filename or path.name

        def from_path() -> dict[str, Any]:
            return {"file": (name, path.open("rb"), _content_type(name))}

        return from_path, name

    if hasattr(source, "to_csv") and not hasattr(source, "read"):
        # A pandas (or pandas-like) DataFrame: ship it as CSV, no index column.
        payload = source.to_csv(index=False).encode("utf-8")
        name = filename or "dataframe.csv"
    elif isinstance(source, bytes | bytearray):
        payload = bytes(source)
        name = filename or "upload.csv"
    elif hasattr(source, "read"):
        payload = source.read()
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        name = filename or Path(getattr(source, "name", "") or "upload.csv").name
    else:
        raise TypeError(f"cannot upload object of type {type(source).__name__}")

    def from_bytes() -> dict[str, Any]:
        return {"file": (name, io.BytesIO(payload), _content_type(name))}

    return from_bytes, name


class Datasets(_Resource):
    """Registered data sources. Training runs currently read ``csv_upload`` sources."""

    def list(self, workspace_id: str) -> list[Dataset]:
        return list(self.iter(workspace_id))

    def iter(self, workspace_id: str, *, page_size: int | None = None) -> Iterator[Dataset]:
        return paginate(
            self._http,
            f"/workspaces/{workspace_id}/data-sources",
            Dataset.from_dict,
            page_size=page_size,
        )

    def get(self, dataset_id: str) -> Dataset:
        return Dataset.from_dict(self._http.json("GET", f"/data-sources/{dataset_id}"))

    def delete(self, dataset_id: str) -> None:
        self._http.json("DELETE", f"/data-sources/{dataset_id}")

    def upload(
        self,
        workspace_id: str,
        source: FileInput,
        *,
        name: str | None = None,
        description: str | None = None,
        filename: str | None = None,
        format: str | None = None,
        sheet_name: str | None = None,
        timeout: float | None = 300.0,
    ) -> Dataset:
        """Upload a CSV, Parquet or Excel file (or a DataFrame, sent as CSV).

        Parameters
        ----------
        source
            A path, raw bytes, a binary file object, or a pandas DataFrame.
        name
            Dataset name, unique per workspace. Defaults to the file stem.
        format
            ``"csv"``, ``"parquet"`` or ``"excel"``; inferred from the file
            extension when omitted.
        timeout
            Uploads get a longer default timeout than ordinary calls.
        """
        files, fname = _file_factory(source, filename)
        suffix = Path(fname).suffix.lower()
        fmt = (format or "").lower() or (
            "parquet"
            if suffix in _PARQUET_SUFFIXES
            else "excel"
            if suffix in _EXCEL_SUFFIXES
            else "csv"
        )
        route = {"csv": "upload", "parquet": "upload-parquet", "excel": "upload-excel"}.get(fmt)
        if route is None:
            raise ValueError("format must be one of: csv, parquet, excel")
        data: dict[str, Any] = {"name": name or Path(fname).stem or "dataset"}
        if description:
            data["description"] = description
        if sheet_name and fmt == "excel":
            data["sheet_name"] = sheet_name
        body = self._http.json(
            "POST",
            f"/workspaces/{workspace_id}/data-sources/{route}",
            data=data,
            files=files,
            timeout=timeout,
        )
        return Dataset.from_dict(body)

    def upload_from_url(
        self,
        workspace_id: str,
        url: str,
        *,
        name: str | None = None,
        description: str | None = None,
        max_bytes: int = 200 * 1024 * 1024,
        timeout: float = 120.0,
        fetch: Callable[[str, int, float], tuple[bytes | Path, str]] | None = None,
    ) -> Dataset:
        """Download a file from ``url`` on *this* machine, then upload it.

        The download is made without the platform credentials and spooled to
        a temporary file (never held in memory). ``fetch`` lets a caller
        substitute a hardened fetcher (the MCP server uses one that refuses
        private addresses); when it returns a :class:`~pathlib.Path`, that
        file is deleted after the upload.
        """
        content, fname = (fetch or fetch_url)(url, max_bytes, timeout)
        try:
            return self.upload(
                workspace_id,
                content,
                name=name,
                description=description,
                filename=fname,
            )
        finally:
            if isinstance(content, Path):
                content.unlink(missing_ok=True)

    def profile(
        self,
        dataset_id: str,
        *,
        target_column: str | None = None,
        sample_rows: int | None = None,
    ) -> DatasetProfile:
        """Column types, missingness, correlations, leakage and a suggested task."""
        body = self._http.json(
            "GET",
            f"/data-sources/{dataset_id}/profile",
            params={"target_column": target_column, "sample_rows": sample_rows},
            timeout=300.0,
        )
        return DatasetProfile.from_dict(body)

    def doctor(
        self,
        dataset_id: str,
        *,
        target_column: str | None = None,
        task: str | None = None,
    ) -> DataDoctorReport:
        """Check a dataset before training: leaks, IDs, imbalance, bad dates, with fixes.

        Findings are ``blocker``, ``warning`` or ``info``; ``fixes`` are proposals,
        nothing is changed on the server.
        """
        body = self._http.json(
            "GET",
            f"/data-sources/{dataset_id}/doctor",
            params={"target_column": target_column, "task": task},
            timeout=120.0,
        )
        return DataDoctorReport.from_dict(body)


def fetch_url(url: str, max_bytes: int, timeout: float) -> tuple[Path, str]:
    """GET ``url`` (http/https only) into a temporary file, with a size cap.

    Returns ``(path, filename)``; the caller deletes ``path``. A declared
    ``Content-Length`` above the cap fails before the body is read.
    """
    parsed = httpx.URL(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("only http:// and https:// URLs can be uploaded")
    fd, raw = tempfile.mkstemp(prefix="mlflow-es-", suffix=".download")
    path = Path(raw)
    try:
        with (
            open(fd, "wb") as out,
            httpx.stream("GET", url, timeout=timeout, follow_redirects=True) as resp,
        ):
            resp.raise_for_status()
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise ValueError(f"download exceeds {max_bytes} bytes")
            total = 0
            for chunk in resp.iter_bytes(64 * 1024):
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"download exceeds {max_bytes} bytes")
                out.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path, Path(parsed.path).name or "download.csv"


# ---------------------------------------------------------------- training


class Experiments(_Resource):
    """An experiment fixes task, target and setup options; runs execute it."""

    def list(self, project_id: str) -> list[Experiment]:
        return list(self.iter(project_id))

    def iter(self, project_id: str, *, page_size: int | None = None) -> Iterator[Experiment]:
        return paginate(
            self._http,
            f"/projects/{project_id}/experiments",
            Experiment.from_dict,
            page_size=page_size,
        )

    def get(self, project_id: str, experiment_id: str) -> Experiment:
        path = f"/projects/{project_id}/experiments/{experiment_id}"
        return Experiment.from_dict(self._http.json("GET", path))

    def create(
        self,
        project_id: str,
        name: str,
        *,
        task: str,
        target: str | None = None,
        data_source_id: str | None = None,
        setup_params: Mapping[str, Any] | None = None,
        fold_strategy: str | None = None,
        fold: int | None = None,
        session_id: int | None = None,
    ) -> Experiment:
        """Create an experiment.

        Parameters
        ----------
        task
            ``classification``, ``regression``, ``clustering``, ``anomaly`` or
            ``time_series``.
        setup_params
            Engine ``setup`` options (``train_size``, ``normalize`` ...).
        fold_strategy, fold, session_id
            Shorthands merged into ``setup_params``; explicit keys there win.
            ``fold_strategy="time_holdout"`` needs ``setup_params["time_column"]``
            (the date column): the newest rows become the test.
        """
        params: dict[str, Any] = {}
        if fold_strategy is not None:
            if fold_strategy not in FOLD_STRATEGIES:
                raise ValueError(f"fold_strategy must be one of {FOLD_STRATEGIES}")
            params["fold_strategy"] = fold_strategy
        if fold is not None:
            params["fold"] = fold
        if session_id is not None:
            params["session_id"] = session_id
        params.update(setup_params or {})
        body = {
            "name": name,
            "task": task,
            "target": target,
            "setup_params": params,
            "data_source_id": data_source_id,
        }
        path = f"/projects/{project_id}/experiments"
        return Experiment.from_dict(self._http.json("POST", path, json=body))


class Runs(_Resource):
    """Training runs, their status, trials (leaderboard) and artifacts."""

    def create(
        self,
        experiment_id: str,
        *,
        plan: str = "compare",
        data_source_id: str | None = None,
        target: str | None = None,
        model_id: str | None = None,
        plan_params: Mapping[str, Any] | None = None,
        sklearn_dataset: str | None = None,
        data_inline: Sequence[Mapping[str, Any]] | None = None,
        idempotency_key: str | None = None,
    ) -> Run:
        """Queue a run (returns immediately with ``status='queued'``).

        Parameters
        ----------
        plan
            ``compare`` (many algorithms, ranked), ``create`` (one ``model_id``),
            ``search`` or ``setup`` (preprocessing only).
        plan_params
            Plan options, e.g. ``{"include": ["lr", "rf"], "sort": "AUC"}``
            for ``compare``.
        idempotency_key
            Sent as ``Idempotency-Key`` (a fresh UUID when omitted) and reused
            on every retry, so a timeout or 5xx can never start a second run.
            Pass your own (<= 255 chars) to make a job re-run safe, e.g. a
            nightly schedule; the server remembers it for 24 h.
        """
        body: dict[str, Any] = {
            "plan": plan,
            "model_id": model_id,
            "plan_params": dict(plan_params or {}),
            "data_source_id": data_source_id,
            "target": target,
            "sklearn_dataset": sklearn_dataset,
            "data_inline": [dict(r) for r in data_inline] if data_inline else None,
        }
        path = f"/experiments/{experiment_id}/runs"
        headers = {"Idempotency-Key": idempotency_key or uuid.uuid4().hex}
        return Run.from_dict(self._http.json("POST", path, json=body, headers=headers))

    def get(self, run_id: str) -> Run:
        return Run.from_dict(self._http.json("GET", f"/runs/{run_id}"))

    def list(self, experiment_id: str) -> list[Run]:
        return list(self.iter(experiment_id))

    def iter(self, experiment_id: str, *, page_size: int | None = None) -> Iterator[Run]:
        return paginate(
            self._http, f"/experiments/{experiment_id}/runs", Run.from_dict, page_size=page_size
        )

    def cancel(self, run_id: str) -> Run:
        return Run.from_dict(self._http.json("POST", f"/runs/{run_id}/cancel"))

    def events(self, run_id: str) -> list[dict[str, Any]]:
        """Structured engine events emitted so far (progress, warnings, errors)."""
        return list(self._http.json("GET", f"/runs/{run_id}/events") or [])

    def wait(
        self,
        run_id: str,
        *,
        timeout: float = 3600.0,
        poll_interval: float = 2.0,
        max_poll_interval: float = 30.0,
        backoff: float = 1.5,
        raise_on_failure: bool = True,
        on_poll: Callable[[Run], None] | None = None,
    ) -> Run:
        """Poll until the run is ``succeeded``, ``failed`` or ``cancelled``.

        Polls with exponential backoff (``poll_interval`` growing by ``backoff``
        up to ``max_poll_interval``), so long runs cost few requests. Raises
        :class:`~mlflow_es.errors.RunFailedError` for a failed or cancelled run
        unless ``raise_on_failure=False``, and
        :class:`~mlflow_es.errors.WaitTimeoutError` after ``timeout`` seconds.
        """
        run = _poll(
            lambda: self.get(run_id),
            lambda r: r.is_terminal,
            timeout=timeout,
            poll_interval=poll_interval,
            max_poll_interval=max_poll_interval,
            backoff=backoff,
            sleep=self._http.sleep,
            what=f"run {run_id}",
            on_poll=on_poll,
        )
        if raise_on_failure and not run.succeeded:
            raise RunFailedError(run)
        return run

    def trials(self, run_id: str) -> list[Trial]:
        """Every trial in the run, ranked first (best at the top)."""
        return list(paginate(self._http, f"/runs/{run_id}/trials", Trial.from_dict))

    def leaderboard(self, run_id: str, *, include_baseline: bool = False) -> list[Trial]:
        """Succeeded trials ordered by rank, the baseline excluded by default."""
        rows = [
            t
            for t in self.trials(run_id)
            if t.status == "succeeded" and (include_baseline or not t.is_baseline)
        ]
        return sorted(rows, key=lambda t: (t.rank is None, t.rank if t.rank is not None else 0))

    def best_trial(self, run_id: str) -> Trial | None:
        board = self.leaderboard(run_id)
        flagged = [t for t in board if t.is_best]
        return flagged[0] if flagged else (board[0] if board else None)

    def get_trial(self, run_id: str, trial_id: str) -> Trial:
        return Trial.from_dict(self._http.json("GET", f"/runs/{run_id}/trials/{trial_id}"))

    def predict_trial(
        self, run_id: str, trial_id: str, rows: Mapping[str, Any] | Sequence[Mapping[str, Any]]
    ) -> Prediction:
        """Score rows with a trial's model without registering or deploying it."""
        body = {"rows": _rows(rows)}
        path = f"/runs/{run_id}/trials/{trial_id}/predict"
        return Prediction.from_dict(self._http.json("POST", path, json=body))

    def download_trial(
        self, run_id: str, trial_id: str, path: str | os.PathLike[str] | None = None
    ) -> bytes | Path:
        """Download the fitted pipeline (joblib pickle).

        Returns the bytes, or streams them to ``path`` (never fully in
        memory) and returns that path. Only unpickle artifacts from a server
        you trust.
        """
        route = f"/runs/{run_id}/trials/{trial_id}/download"
        if path is not None:
            return self._http.download_to(route, path)
        return self._http.download(route).content


def _rows(rows: Mapping[str, Any] | Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    if isinstance(rows, Mapping):
        return [dict(rows)]
    out = [dict(r) for r in rows]
    if not out:
        raise ValueError("rows must not be empty")
    return out


# ---------------------------------------------------------------- registry


class Models(_Resource):
    """Model registry: register (finalize) trials and inspect registered models."""

    def register(
        self,
        run_id: str,
        trial_id: str,
        name: str,
        *,
        description: str | None = None,
        tags: Sequence[str] | None = None,
        notes: str | None = None,
    ) -> RegisteredModel:
        """Register a succeeded trial as a new version of model ``name``.

        Creates the immutable pipeline artifact that deployments serve, and a
        registry version in ``staging``. Registering under an existing name
        bumps its version.
        """
        body = {"name": name, "description": description, "tags": list(tags or [])}
        if notes:
            body["notes"] = notes
        path = f"/runs/{run_id}/trials/{trial_id}/promote"
        return RegisteredModel.from_dict(self._http.json("POST", path, json=body))

    def list_pipelines(self, workspace_id: str) -> list[RegisteredModel]:
        """Every registered pipeline version in the workspace (deployable)."""
        return list(
            paginate(self._http, f"/workspaces/{workspace_id}/pipelines", RegisteredModel.from_dict)
        )

    def get_pipeline(self, pipeline_id: str) -> RegisteredModel:
        return RegisteredModel.from_dict(self._http.json("GET", f"/pipelines/{pipeline_id}"))

    def input_schema(self, pipeline_id: str) -> dict[str, Any]:
        """Columns (and types) a pipeline expects at prediction time."""
        return dict(self._http.json("GET", f"/pipelines/{pipeline_id}/input-schema") or {})

    def list(self, workspace_id: str) -> list[dict[str, Any]]:
        """Registry entries (one per model name) with their current version id."""
        return list(
            paginate(self._http, f"/workspaces/{workspace_id}/registered-models", lambda d: d)
        )

    def versions(self, registered_model_id: str) -> list[dict[str, Any]]:
        return list(
            paginate(self._http, f"/registered-models/{registered_model_id}/versions", lambda d: d)
        )


# ---------------------------------------------------------------- serving


class Deployments(_Resource):
    """Online endpoints, predictions, batch scoring and monitoring reads."""

    def create(
        self,
        pipeline_id: str,
        endpoint_slug: str,
        *,
        auth_mode: str = "workspace",
    ) -> Deployment:
        """Serve a registered pipeline at ``endpoint_slug``.

        ``auth_mode`` is ``workspace`` (members), ``api-key`` or ``public``
        (workspace admins only).
        """
        body = {"endpoint_slug": endpoint_slug, "auth_mode": auth_mode}
        path = f"/pipelines/{pipeline_id}/deployments"
        return Deployment.from_dict(self._http.json("POST", path, json=body))

    def create_from_version(
        self,
        registered_model_id: str,
        version_id: str,
        endpoint_slug: str,
        *,
        auth_mode: str = "workspace",
    ) -> Deployment:
        body = {"endpoint_slug": endpoint_slug, "auth_mode": auth_mode}
        path = f"/registered-models/{registered_model_id}/versions/{version_id}/deployments"
        return Deployment.from_dict(self._http.json("POST", path, json=body))

    def get(self, deployment_id: str) -> Deployment:
        return Deployment.from_dict(self._http.json("GET", f"/deployments/{deployment_id}"))

    #: Status is a field of the deployment; kept as a verb for discoverability.
    status = get

    def list(self, workspace_id: str) -> list[Deployment]:
        return list(
            paginate(self._http, f"/workspaces/{workspace_id}/deployments", Deployment.from_dict)
        )

    def predict(
        self, endpoint_slug: str, rows: Mapping[str, Any] | Sequence[Mapping[str, Any]]
    ) -> Prediction:
        """Score one row (a dict) or many (a list of dicts) online."""
        path = f"/deployments/{endpoint_slug}/predict"
        return Prediction.from_dict(self._http.json("POST", path, json={"rows": _rows(rows)}))

    def predict_by_name(
        self,
        workspace_id: str,
        model_name: str,
        rows: Mapping[str, Any] | Sequence[Mapping[str, Any]],
    ) -> Prediction:
        """Score against whatever version of ``model_name`` is in production."""
        path = f"/inference/{workspace_id}/{model_name}/predict"
        return Prediction.from_dict(self._http.json("POST", path, json={"rows": _rows(rows)}))

    def batch_predict(
        self,
        deployment: str,
        source: FileInput,
        *,
        filename: str | None = None,
        ignore_extra_columns: bool | None = None,
        idempotency_key: str | None = None,
    ) -> BatchJob:
        """Queue a batch prediction over a CSV / Excel / Parquet file.

        ``deployment`` is the deployment id or its endpoint slug. An
        ``Idempotency-Key`` (fresh UUID unless given) makes retries safe; the
        server binds it to deployment + file name + options, not contents.

        Extra columns in the file are ignored by default (not fed to the model,
        kept in the output, named in the job's ``ignored_columns``), like the
        online endpoint. Pass ``ignore_extra_columns=False`` for strict mode,
        where any extra column fails the job.
        """
        files, _ = _file_factory(source, filename)
        body = self._http.json(
            "POST",
            f"/deployments/{deployment}/batch",
            params={
                "ignore_extra_columns": (
                    None if ignore_extra_columns is None else str(ignore_extra_columns).lower()
                )
            },
            headers={"Idempotency-Key": idempotency_key or uuid.uuid4().hex},
            files=files,
            timeout=300.0,
        )
        return BatchJob.from_dict(body)

    def get_batch(self, batch_id: str) -> BatchJob:
        return BatchJob.from_dict(self._http.json("GET", f"/batch-jobs/{batch_id}"))

    def wait_batch(
        self,
        batch_id: str,
        *,
        timeout: float = 3600.0,
        poll_interval: float = 2.0,
        max_poll_interval: float = 30.0,
    ) -> BatchJob:
        return _poll(
            lambda: self.get_batch(batch_id),
            lambda b: b.is_terminal,
            timeout=timeout,
            poll_interval=poll_interval,
            max_poll_interval=max_poll_interval,
            backoff=1.5,
            sleep=self._http.sleep,
            what=f"batch job {batch_id}",
        )

    def download_batch(
        self, batch_id: str, path: str | os.PathLike[str] | None = None
    ) -> bytes | Path:
        route = f"/batch-jobs/{batch_id}/download"
        if path is not None:
            return self._http.download_to(route, path)
        return self._http.download(route).content

    def prediction_logs(self, deployment_id: str) -> list[dict[str, Any]]:
        return list(
            paginate(self._http, f"/deployments/{deployment_id}/prediction-logs", lambda d: d)
        )

    def metrics(self, deployment_id: str, **params: Any) -> dict[str, Any]:
        """Monitoring time series (latency, volume, errors) for a deployment."""
        body = self._http.json("GET", f"/deployments/{deployment_id}/metrics", params=params)
        return body if isinstance(body, dict) else {"items": body}


class Drift(_Resource):
    """Drift reports recorded for a deployment (scheduled checks or pushed)."""

    def list(self, deployment_id: str, *, limit: int = 50) -> list[DriftReport]:
        return list(
            paginate(
                self._http,
                f"/deployments/{deployment_id}/drift-reports",
                DriftReport.from_dict,
                params={"limit": limit},
            )
        )

    def get(self, report_id: str) -> DriftReport:
        return DriftReport.from_dict(self._http.json("GET", f"/drift-reports/{report_id}"))

    def latest(self, deployment_id: str) -> DriftReport | None:
        reports = self.list(deployment_id, limit=1)
        return reports[0] if reports else None


# ---------------------------------------------------------------- orchestration

#: Pipeline run states after which nothing more happens.
TERMINAL_PIPELINE_RUN_STATUSES = frozenset({"succeeded", "failed", "cancelled"})


def _items(body: Any) -> list[dict[str, Any]]:
    if isinstance(body, dict):
        body = body.get("items", [])
    return list(body or [])


class Pipelines(_Resource):
    """DAG pipelines (``/orchestration``): definitions, runs and triggers.

    Methods return the decoded JSON documents (plain dicts) of the REST API.
    ``spec`` is a pipeline definition dict (see :mod:`mlflow_es.pipelines` to
    build one in code); ``yaml`` is the same definition as YAML text.
    """

    @staticmethod
    def _definition(spec: Mapping[str, Any] | None, yaml: str | None) -> dict[str, Any]:
        if (spec is None) == (yaml is None):
            raise ValueError("pass exactly one of spec= or yaml=")
        return {"spec": dict(spec)} if spec is not None else {"yaml": yaml}

    # -- definitions
    def step_types(self, workspace_id: str) -> list[dict[str, Any]]:
        return _items(self._http.json("GET", f"/workspaces/{workspace_id}/orchestration/step-types"))

    def validate(
        self, spec: Mapping[str, Any] | None = None, *, yaml: str | None = None
    ) -> dict[str, Any]:
        """Server-side validation; ``{"valid", "errors", "layers", ...}`` (never raises on invalid)."""
        return self._http.json("POST", "/orchestration/validate", json=self._definition(spec, yaml))

    def list(self, workspace_id: str, *, q: str | None = None) -> list[dict[str, Any]]:
        params = {"q": q} if q else None
        return _items(
            self._http.json("GET", f"/workspaces/{workspace_id}/orchestration/pipelines", params=params)
        )

    def get(self, pipeline_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/orchestration/pipelines/{pipeline_id}")

    def find(self, workspace_id: str, name: str) -> dict[str, Any] | None:
        for p in self.list(workspace_id, q=name):
            if p.get("name") == name:
                return p
        return None

    def create(
        self,
        workspace_id: str,
        name: str,
        spec: Mapping[str, Any] | None = None,
        *,
        yaml: str | None = None,
        description: str | None = None,
        note: str | None = None,
        source: str = "sdk",
    ) -> dict[str, Any]:
        body = {"name": name, "source": source, **self._definition(spec, yaml)}
        if description is not None:
            body["description"] = description
        if note is not None:
            body["note"] = note
        return self._http.json("POST", f"/workspaces/{workspace_id}/orchestration/pipelines", json=body)

    def update(self, pipeline_id: str, **fields: Any) -> dict[str, Any]:
        """PATCH ``name`` / ``description`` / ``enabled``."""
        return self._http.json("PATCH", f"/orchestration/pipelines/{pipeline_id}", json=fields)

    def delete(self, pipeline_id: str) -> None:
        self._http.json("DELETE", f"/orchestration/pipelines/{pipeline_id}")

    def versions(self, pipeline_id: str) -> list[dict[str, Any]]:
        return _items(self._http.json("GET", f"/orchestration/pipelines/{pipeline_id}/versions"))

    def add_version(
        self,
        pipeline_id: str,
        spec: Mapping[str, Any] | None = None,
        *,
        yaml: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """New version; the server answers 200 with the current one when nothing changed."""
        body = self._definition(spec, yaml)
        if note is not None:
            body["note"] = note
        return self._http.json("POST", f"/orchestration/pipelines/{pipeline_id}/versions", json=body)

    def apply(
        self,
        workspace_id: str,
        spec: Mapping[str, Any] | None = None,
        *,
        yaml: str | None = None,
        name: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Create the pipeline named ``spec["name"]`` or add a version (idempotent: an
        unchanged definition does not make a version). Returns the pipeline document."""
        if name is None:
            name = (spec or {}).get("name") if spec is not None else None
        if not name:
            raise ValueError("the pipeline needs a name (spec['name'] or name=)")
        existing = self.find(workspace_id, name)
        if existing is None:
            return self.create(workspace_id, name, spec, yaml=yaml, note=note)
        self.add_version(existing["id"], spec, yaml=yaml, note=note)
        return self.get(existing["id"])

    def export(
        self,
        pipeline_id: str,
        format: str = "yaml",  # noqa: A002 - the API's parameter name
        *,
        version: int | None = None,
    ) -> dict[str, Any]:
        """``{"format", "filename", "content"}`` for yaml, airflow, prefect, kubeflow, github-actions, gitlab-ci."""
        params: dict[str, Any] = {"format": format}
        if version is not None:
            params["version"] = version
        return self._http.json("GET", f"/orchestration/pipelines/{pipeline_id}/export", params=params)

    def clear_cache(self, pipeline_id: str) -> dict[str, Any]:
        return self._http.json("POST", f"/orchestration/pipelines/{pipeline_id}/cache/clear")

    # -- runs
    def run(
        self,
        pipeline_id: str,
        params: Mapping[str, Any] | None = None,
        *,
        version: int | None = None,
        wait: bool = False,
        timeout: float = 3600.0,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"params": dict(params or {})}
        if version is not None:
            body["version"] = version
        run = self._http.json("POST", f"/orchestration/pipelines/{pipeline_id}/runs", json=body)
        return self.wait(run["id"], timeout=timeout) if wait else run

    def runs(
        self,
        workspace_id: str,
        *,
        pipeline_id: str | None = None,
        status: str | None = None,
        trigger_kind: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        params = {
            k: v
            for k, v in {
                "pipeline_id": pipeline_id,
                "status": status,
                "trigger_kind": trigger_kind,
                "limit": limit,
                "offset": offset,
            }.items()
            if v is not None
        }
        return _items(
            self._http.json("GET", f"/workspaces/{workspace_id}/orchestration/runs", params=params)
        )

    def get_run(self, run_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/orchestration/runs/{run_id}")

    def step_logs(self, run_id: str, step_key: str) -> dict[str, Any]:
        return self._http.json("GET", f"/orchestration/runs/{run_id}/steps/{step_key}/logs")

    def cancel(self, run_id: str) -> dict[str, Any]:
        return self._http.json("POST", f"/orchestration/runs/{run_id}/cancel")

    def rerun(
        self,
        run_id: str,
        *,
        from_step: str | None = None,
        params: Mapping[str, Any] | None = None,
        wait: bool = False,
        timeout: float = 3600.0,
    ) -> dict[str, Any]:
        """Rerun from a failed (or the given) step; finished upstream steps are reused."""
        body: dict[str, Any] = {}
        if from_step is not None:
            body["from_step"] = from_step
        if params is not None:
            body["params"] = dict(params)
        run = self._http.json("POST", f"/orchestration/runs/{run_id}/rerun", json=body)
        return self.wait(run["id"], timeout=timeout) if wait else run

    def wait(
        self,
        run_id: str,
        *,
        timeout: float = 3600.0,
        poll_interval: float = 2.0,
        max_poll_interval: float = 30.0,
        backoff: float = 1.5,
        raise_on_failure: bool = True,
        on_poll: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Poll until succeeded / failed / cancelled. A ``waiting`` run (for example for an
        approval) keeps being polled. Raises :class:`PipelineRunFailedError` unless
        ``raise_on_failure=False``."""
        run = _poll(
            lambda: self.get_run(run_id),
            lambda r: r.get("status") in TERMINAL_PIPELINE_RUN_STATUSES,
            timeout=timeout,
            poll_interval=poll_interval,
            max_poll_interval=max_poll_interval,
            backoff=backoff,
            sleep=self._http.sleep,
            what=f"pipeline run {run_id}",
            on_poll=on_poll,
        )
        if raise_on_failure and run.get("status") != "succeeded":
            raise PipelineRunFailedError(run)
        return run

    # -- triggers
    def triggers(self, pipeline_id: str) -> list[dict[str, Any]]:
        return _items(self._http.json("GET", f"/orchestration/pipelines/{pipeline_id}/triggers"))

    def create_trigger(
        self,
        pipeline_id: str,
        kind: str,
        config: Mapping[str, Any] | None = None,
        *,
        params: Mapping[str, Any] | None = None,
        enabled: bool = True,
        min_interval_seconds: int | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "kind": kind,
            "config": dict(config or {}),
            "params": dict(params or {}),
            "enabled": enabled,
        }
        if min_interval_seconds is not None:
            body["min_interval_seconds"] = min_interval_seconds
        return self._http.json("POST", f"/orchestration/pipelines/{pipeline_id}/triggers", json=body)

    def update_trigger(self, trigger_id: str, **fields: Any) -> dict[str, Any]:
        return self._http.json("PATCH", f"/orchestration/triggers/{trigger_id}", json=fields)

    def delete_trigger(self, trigger_id: str) -> None:
        self._http.json("DELETE", f"/orchestration/triggers/{trigger_id}")

    def rotate_trigger_secret(self, trigger_id: str) -> dict[str, Any]:
        return self._http.json("POST", f"/orchestration/triggers/{trigger_id}/rotate-secret")
