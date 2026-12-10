"""Resource namespaces (``client.datasets``, ``client.runs``, ...).

Each method maps to one REST call (or one well-defined polling loop) and
returns a typed model from :mod:`mlflow_es.models`. Paths are written relative
to the API prefix, so the ``/api/v1`` -> ``/vN`` move is a client setting.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import math
import os
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO

import httpx

from mlflow_es._pagination import paginate
from mlflow_es.errors import RunFailedError, WaitTimeoutError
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


# ---------------------------------------------------------------- serving platform

#: Rollout actions accepted by :meth:`Serving.rollout_action`.
ROLLOUT_ACTIONS = ("pause", "resume", "advance", "rollback")
#: Async prediction states after which the answer no longer changes.
ASYNC_TERMINAL = frozenset({"succeeded", "failed", "expired"})
#: Header that carries the signature of an async prediction callback.
SIGNATURE_HEADER = "X-Mymlflow-Signature"


def verify_callback_signature(secret: str, body: bytes, header: str | None) -> bool:
    """Whether an async prediction callback really comes from the platform.

    ``header`` is the value of ``X-Mymlflow-Signature`` (``sha256=<hex>``): the
    HMAC-SHA256 of the raw request ``body`` keyed with the ``callback_secret``
    returned when the prediction was sent. Compare before parsing the JSON.
    """
    if not secret or not header:
        return False
    if isinstance(body, str):  # tolerate text bodies; the platform signs UTF-8 bytes
        body = body.encode("utf-8")
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.strip())


def _percentile(sorted_values: Sequence[float], q: float) -> float | None:
    """Nearest-rank percentile of already sorted values (``q`` in 0..100)."""
    if not sorted_values:
        return None
    rank = math.ceil(q / 100.0 * len(sorted_values))
    return float(sorted_values[min(len(sorted_values) - 1, max(0, rank - 1))])


def latency_summary(latencies_ms: Sequence[float]) -> dict[str, float | None]:
    """``{min, mean, p50, p95, p99, max}`` of latencies in milliseconds."""
    values = sorted(float(v) for v in latencies_ms)
    if not values:
        return {k: None for k in ("min", "mean", "p50", "p95", "p99", "max")}
    return {
        "min": values[0],
        "mean": sum(values) / len(values),
        "p50": _percentile(values, 50),
        "p95": _percentile(values, 95),
        "p99": _percentile(values, 99),
        "max": values[-1],
    }


class Serving(_Resource):
    """Where endpoints run (in-process or a dedicated runtime), rollouts, SLOs,
    async and streaming predictions, and load tests."""

    # ------------------------------------------------------------ deployment config

    def get_serving(self, deployment_id: str) -> dict[str, Any]:
        """Config, runtime, SLO state, rollout and last load test of a deployment."""
        return dict(self._http.json("GET", f"/deployments/{deployment_id}/serving") or {})

    def set_serving(
        self,
        deployment_id: str,
        *,
        mode: str | None = None,
        runtime_id: str | None = None,
        fallback_in_process: bool | None = None,
        batching: Mapping[str, Any] | None = None,
        slo: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Change where a deployment runs and its batching / SLO (partial update).

        ``mode`` is ``in_process`` or ``dedicated`` (then ``runtime_id``).
        ``batching`` takes ``enabled``, ``max_rows``, ``window_ms``; ``slo`` takes
        ``p95_ms``, ``error_rate`` (0..1) and ``window_seconds``.
        """
        body: dict[str, Any] = {}
        if mode is not None:
            body["mode"] = mode
        if runtime_id is not None:
            body["runtime_id"] = runtime_id
        if fallback_in_process is not None:
            body["fallback_in_process"] = fallback_in_process
        if batching is not None:
            body["batching"] = dict(batching)
        if slo is not None:
            body["slo"] = dict(slo)
        path = f"/deployments/{deployment_id}/serving"
        return dict(self._http.json("PUT", path, json=body) or {})

    # ------------------------------------------------------------ runtimes

    def list_runtimes(self, workspace_id: str) -> dict[str, Any]:
        """``{items, launcher, limits}`` of the workspace's serving runtimes."""
        body = self._http.json("GET", f"/workspaces/{workspace_id}/serving-runtimes")
        return dict(body or {"items": []})

    def create_runtime(self, workspace_id: str, name: str, **settings: Any) -> dict[str, Any]:
        """Create a runtime (workspace admins). ``settings``: ``min_replicas``,
        ``max_replicas``, ``scale_to_zero``, ``autoscale_metric``, ``autoscale_target``,
        ``gpu``, ``gpu_count``, ``cpu``, ``memory_mb``, ``max_models``."""
        body = {"name": name, **settings}
        path = f"/workspaces/{workspace_id}/serving-runtimes"
        return dict(self._http.json("POST", path, json=body) or {})

    def get_runtime(self, runtime_id: str) -> dict[str, Any]:
        return dict(self._http.json("GET", f"/serving-runtimes/{runtime_id}") or {})

    def update_runtime(self, runtime_id: str, **settings: Any) -> dict[str, Any]:
        path = f"/serving-runtimes/{runtime_id}"
        return dict(self._http.json("PATCH", path, json=dict(settings)) or {})

    def delete_runtime(self, runtime_id: str) -> None:
        """Delete a runtime; refused (409) while deployments use it."""
        self._http.json("DELETE", f"/serving-runtimes/{runtime_id}")

    def runtime_health(self, runtime_id: str) -> dict[str, Any]:
        """Ask the runtime now: ``{status, ready, models_loaded, detail, checked_at}``."""
        return dict(self._http.json("GET", f"/serving-runtimes/{runtime_id}/health") or {})

    def runtime_manifests(self, runtime_id: str, *, format: str = "kubernetes") -> str:
        """Kubernetes or Compose manifests (YAML text) for the runtime's scaling settings."""
        if format not in ("kubernetes", "compose"):
            raise ValueError("format must be 'kubernetes' or 'compose'")
        response = self._http.request(
            "GET", f"/serving-runtimes/{runtime_id}/manifests", params={"format": format}
        )
        return response.text

    # ------------------------------------------------------------ rollouts

    def start_rollout(
        self,
        deployment_id: str,
        challenger_id: str,
        *,
        strategy: str = "canary",
        steps: Sequence[int] | None = None,
        step_seconds: int | None = None,
        guard: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Start a ``canary`` (growing ``steps`` of traffic, then promote) or
        ``blue_green`` (switch at once, then verify) rollout of a challenger.

        ``guard`` (``max_error_rate``, ``max_p95_ms``, ``min_requests``) triggers
        the automatic rollback; empty uses the deployment's SLO targets.
        """
        if strategy not in ("canary", "blue_green"):
            raise ValueError("strategy must be 'canary' or 'blue_green'")
        body: dict[str, Any] = {"challenger_id": challenger_id, "strategy": strategy}
        if steps is not None:
            body["steps"] = [int(s) for s in steps]
        if step_seconds is not None:
            body["step_seconds"] = int(step_seconds)
        if guard is not None:
            body["guard"] = dict(guard)
        path = f"/deployments/{deployment_id}/rollouts"
        return dict(self._http.json("POST", path, json=body) or {})

    def list_rollouts(self, deployment_id: str) -> list[dict[str, Any]]:
        body = self._http.json("GET", f"/deployments/{deployment_id}/rollouts") or {}
        items = body.get("items", []) if isinstance(body, dict) else body
        return [dict(r) for r in items]

    def rollout_action(self, rollout_id: str, action: str) -> dict[str, Any]:
        """``pause`` | ``resume`` | ``advance`` | ``rollback`` a rollout."""
        if action not in ROLLOUT_ACTIONS:
            raise ValueError(f"action must be one of {', '.join(ROLLOUT_ACTIONS)}")
        return dict(self._http.json("POST", f"/rollouts/{rollout_id}/{action}") or {})

    # ------------------------------------------------------------ async predictions

    def predict_async(
        self,
        endpoint_slug: str,
        rows: Mapping[str, Any] | Sequence[Mapping[str, Any]],
        *,
        callback_url: str | None = None,
    ) -> dict[str, Any]:
        """Queue a prediction; returns ``{id, status, status_url, callback_secret}``.

        Keep ``callback_secret`` to check callbacks with
        :func:`verify_callback_signature`; it is shown only once.
        """
        body: dict[str, Any] = {"rows": _rows(rows)}
        if callback_url:
            body["callback_url"] = callback_url
        path = f"/deployments/{endpoint_slug}/predict-async"
        return dict(self._http.json("POST", path, json=body) or {})

    def get_async_prediction(self, prediction_id: str) -> dict[str, Any]:
        return dict(self._http.json("GET", f"/async-predictions/{prediction_id}") or {})

    def list_async_predictions(self, deployment_id: str) -> list[dict[str, Any]]:
        body = self._http.json("GET", f"/deployments/{deployment_id}/async-predictions") or {}
        items = body.get("items", []) if isinstance(body, dict) else body
        return [dict(r) for r in items]

    def wait_async_prediction(
        self,
        prediction_id: str,
        *,
        timeout: float = 600.0,
        poll_interval: float = 1.0,
        max_poll_interval: float = 15.0,
    ) -> dict[str, Any]:
        """Poll until the prediction is ``succeeded``, ``failed`` or ``expired``.

        Raises :class:`~mlflow_es.errors.WaitTimeoutError` after ``timeout``
        seconds; a ``failed`` result is returned (read its ``error``), not raised.
        """
        return _poll(
            lambda: self.get_async_prediction(prediction_id),
            lambda p: p.get("status") in ASYNC_TERMINAL,
            timeout=timeout,
            poll_interval=poll_interval,
            max_poll_interval=max_poll_interval,
            backoff=1.5,
            sleep=self._http.sleep,
            what=f"async prediction {prediction_id}",
        )

    #: Module helper exposed on the resource for discoverability.
    verify_callback_signature = staticmethod(verify_callback_signature)

    # ------------------------------------------------------------ stream consumers

    def list_stream_consumers(self, deployment_id: str) -> dict[str, Any]:
        """``{items, limits, platform_available, kafka_available}``."""
        body = self._http.json("GET", f"/deployments/{deployment_id}/stream-consumers")
        return dict(body or {"items": []})

    def create_stream_consumer(
        self,
        deployment_id: str,
        *,
        name: str,
        kind: str,
        input: str,
        output: str | None = None,
        group: str | None = None,
        start: str | None = None,
        max_batch: int | None = None,
        max_per_second: float | None = None,
        url: str | None = None,
        username: str | None = None,
        password: str | None = None,
        security_protocol: str | None = None,
    ) -> dict[str, Any]:
        """Create a consumer: ``kind`` is ``platform``, ``redis_streams`` or ``kafka``.

        ``url`` is the Redis URL or the Kafka bootstrap servers; credentials are
        stored encrypted and never returned.
        """
        if kind not in ("platform", "redis_streams", "kafka"):
            raise ValueError("kind must be 'platform', 'redis_streams' or 'kafka'")
        body: dict[str, Any] = {"name": name, "kind": kind, "input": input}
        optional = {
            "output": output,
            "group": group,
            "start": start,
            "max_batch": max_batch,
            "max_per_second": max_per_second,
            "url": url,
            "username": username,
            "password": password,
            "security_protocol": security_protocol,
        }
        body.update({k: v for k, v in optional.items() if v is not None})
        path = f"/deployments/{deployment_id}/stream-consumers"
        return dict(self._http.json("POST", path, json=body) or {})

    def get_stream_consumer(self, consumer_id: str) -> dict[str, Any]:
        return dict(self._http.json("GET", f"/stream-consumers/{consumer_id}") or {})

    def update_stream_consumer(self, consumer_id: str, **changes: Any) -> dict[str, Any]:
        """Change ``name``, ``output``, ``max_batch``, ``max_per_second`` or ``enabled``."""
        path = f"/stream-consumers/{consumer_id}"
        return dict(self._http.json("PATCH", path, json=dict(changes)) or {})

    def delete_stream_consumer(self, consumer_id: str) -> None:
        self._http.json("DELETE", f"/stream-consumers/{consumer_id}")

    def start_stream_consumer(self, consumer_id: str) -> dict[str, Any]:
        return dict(self._http.json("POST", f"/stream-consumers/{consumer_id}/start") or {})

    def stop_stream_consumer(self, consumer_id: str) -> dict[str, Any]:
        return dict(self._http.json("POST", f"/stream-consumers/{consumer_id}/stop") or {})

    # ------------------------------------------------------------ load tests

    def server_load_test(
        self,
        deployment_id: str,
        *,
        requests: int = 100,
        concurrency: int = 4,
        rows: Sequence[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Load test run by the platform against the deployment's model (not logged).

        Returns ``{requests, ok, errors, concurrency, duration_ms, rps,
        latency_ms: {min, mean, p50, p95, p99, max}, backend, error_samples, at}``.
        """
        body: dict[str, Any] = {"requests": int(requests), "concurrency": int(concurrency)}
        if rows is not None:
            body["rows"] = _rows(rows)
        path = f"/deployments/{deployment_id}/load-test"
        return dict(self._http.json("POST", path, json=body, timeout=300.0) or {})

    def load_test(
        self,
        endpoint_slug: str,
        rows: Mapping[str, Any] | Sequence[Mapping[str, Any]],
        *,
        requests: int = 100,
        concurrency: int = 4,
        timeout: float = 30.0,
        clock: Callable[[], float] = time.perf_counter,
    ) -> dict[str, Any]:
        """Send ``requests`` real predict calls from this machine and report latency.

        End to end (network included), with this client's credentials and no
        retries. These calls are real predictions: they are logged and count
        against the workspace's prediction volume. Returns ``{requests, ok,
        errors, concurrency, duration_ms, rps, latency_ms: {min, mean, p50, p95,
        p99, max}, error_samples}`` (latencies of successful calls only).
        """
        if requests < 1:
            raise ValueError("requests must be at least 1")
        if concurrency < 1:
            raise ValueError("concurrency must be at least 1")
        concurrency = min(int(concurrency), int(requests))
        body = {"rows": _rows(rows)}
        url = self._http.url(f"/deployments/{endpoint_slug}/predict")
        headers = dict(self._http.headers)
        client = self._http._client
        lock = threading.Lock()
        latencies: list[float] = []
        errors: list[str] = []

        def one() -> None:
            t0 = clock()
            try:
                response = client.request(
                    "POST",
                    url,
                    json=body,
                    headers=headers,
                    timeout=timeout,
                    follow_redirects=False,
                )
                elapsed = (clock() - t0) * 1000.0
                if response.is_success:
                    with lock:
                        latencies.append(elapsed)
                    return
                message = f"HTTP {response.status_code}"
            except httpx.HTTPError as exc:
                message = f"{type(exc).__name__}: {exc}"
            with lock:
                errors.append(message[:300])

        started = clock()
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            for future in [pool.submit(one) for _ in range(int(requests))]:
                future.result()
        duration_ms = (clock() - started) * 1000.0
        sent = len(latencies) + len(errors)
        return {
            "requests": int(requests),
            "ok": len(latencies),
            "errors": len(errors),
            "concurrency": concurrency,
            "duration_ms": duration_ms,
            "rps": sent / (duration_ms / 1000.0) if duration_ms > 0 else None,
            "latency_ms": latency_summary(latencies),
            "error_samples": sorted(set(errors))[:5],
        }
