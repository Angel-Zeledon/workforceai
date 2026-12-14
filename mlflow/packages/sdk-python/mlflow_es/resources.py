"""Resource namespaces (``client.datasets``, ``client.runs``, ...).

Each method maps to one REST call (or one well-defined polling loop) and
returns a typed model from :mod:`mlflow_es.models`. Paths are written relative
to the API prefix, so the ``/api/v1`` -> ``/vN`` move is a client setting.
"""

from __future__ import annotations

import hashlib
import hmac

import io
import json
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
from mlflow_es.errors import (
    MlflowEsError,
    PipelineRunFailedError,
    RunFailedError,
    TrainingJobFailedError,
    WaitTimeoutError,
)
from mlflow_es.models import (
    ApiKey,
    BatchJob,
    Dataset,
    DataDoctorReport,
    DatasetProfile,
    Deployment,
    DriftReport,
    Experiment,
    LabelingProgress,
    LabelingProject,
    ModelPackage,
    NotebookRun,
    NotebookServer,
    NotebookVersion,
    OptimizationStudy,
    OptimizationTrial,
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


#: Most real answers the server accepts in one call.
GROUND_TRUTH_CHUNK = 5000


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

    def mfa_status(self) -> dict[str, Any]:
        """Your second factors, recovery codes left, and workspaces that require two-factor.

        Enrolment itself is interactive (QR code, security key) and happens in the web app.
        """
        return dict(self._http.json("GET", "/auth/mfa"))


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

    # -- permissions (read-only; roles are managed in the web app or the REST API)

    def my_permissions(self, workspace_id: str) -> dict[str, Any]:
        """Your role, custom role and effective permission keys in ``workspace_id``."""
        return dict(self._http.json("GET", f"/workspaces/{workspace_id}/my-permissions"))

    def permissions(self, workspace_id: str) -> dict[str, Any]:
        """The permission catalogue, each built-in role's permissions and the custom roles."""
        return dict(self._http.json("GET", f"/workspaces/{workspace_id}/permissions"))

    def roles(self, workspace_id: str) -> list[dict[str, Any]]:
        """Custom roles of the workspace (name, base role, effective permissions, members)."""
        return list(self._http.json("GET", f"/workspaces/{workspace_id}/roles"))

    def security_policy(self, workspace_id: str) -> dict[str, Any]:
        """The workspace sign-in policy (required two-factor, SSO trust, group role sync)."""
        return dict(self._http.json("GET", f"/workspaces/{workspace_id}/security-policy"))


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

    # ---- Responsible AI of a trial's model

    def _rai(self, run_id: str, trial_id: str, suffix: str = "") -> str:
        return f"/runs/{run_id}/trials/{trial_id}/rai{suffix}"

    def rai_overview(self, run_id: str, trial_id: str) -> dict[str, Any]:
        """What can be assessed for the model and a summary of each part."""
        return self._http.json("GET", self._rai(run_id, trial_id))

    def rai_explain(
        self,
        run_id: str,
        trial_id: str,
        *,
        rows: Sequence[Mapping[str, Any]] | None = None,
        sample_indexes: Sequence[int] | None = None,
        cls: str | None = None,
        method: str = "auto",
        top: int | None = None,
    ) -> dict[str, Any]:
        """Shapley-style contributions of rows you send or of holdout rows by index."""
        if (rows is None) == (sample_indexes is None):
            raise ValueError("pass exactly one of rows or sample_indexes")
        body: dict[str, Any] = {"method": method}
        if rows is not None:
            body["rows"] = _rows(rows)
        else:
            body["sample_indexes"] = list(sample_indexes or [])
        if cls is not None:
            body["class"] = cls
        if top is not None:
            body["top"] = top
        return self._http.json("POST", self._rai(run_id, trial_id, "/explain"), json=body)

    def rai_pdp(
        self,
        run_id: str,
        trial_id: str,
        feature: str,
        *,
        feature2: str | None = None,
        cls: str | None = None,
        grid_points: int | None = None,
        ice_rows: int | None = None,
        centered: bool | None = None,
    ) -> dict[str, Any]:
        """Partial dependence and ICE curves of one input (a 2-input grid with ``feature2``)."""
        body: dict[str, Any] = {"feature": feature}
        for key, value in (
            ("feature2", feature2),
            ("class", cls),
            ("grid_points", grid_points),
            ("ice_rows", ice_rows),
            ("centered", centered),
        ):
            if value is not None:
                body[key] = value
        return self._http.json("POST", self._rai(run_id, trial_id, "/pdp"), json=body)

    def rai_importance(
        self, run_id: str, trial_id: str, *, cls: str | None = None, method: str = "auto"
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"method": method}
        if cls is not None:
            params["class"] = cls
        return self._http.json(
            "GET", self._rai(run_id, trial_id, "/importance"), params=params
        )

    def rai_error_analysis(
        self, run_id: str, trial_id: str, **options: Any
    ) -> dict[str, Any]:
        """Cohorts where the model fails most. Options: ``max_depth``, ``min_leaf_rows``,
        ``features``, ``error_threshold``, ``heat_x``, ``heat_y``."""
        return self._http.json(
            "POST", self._rai(run_id, trial_id, "/error-analysis"), json=options
        )

    def rai_counterfactuals(
        self,
        run_id: str,
        trial_id: str,
        row: Mapping[str, Any],
        goal: Mapping[str, Any],
        *,
        immutable: Sequence[str] | None = None,
        ranges: Mapping[str, Mapping[str, Any]] | None = None,
        max_changes: int | None = None,
        count: int | None = None,
    ) -> dict[str, Any]:
        """Nearest feasible changes to ``row`` that reach ``goal``. Protected and id-like
        inputs never change.

        ``goal`` is ``{"class": "no"}`` for classification, or
        ``{"op": "at_least" | "at_most" | "about", "value": 100, "tolerance"?: 5}`` for regression.
        """
        body: dict[str, Any] = {"row": dict(row), "goal": dict(goal)}
        if immutable is not None:
            body["immutable"] = list(immutable)
        if ranges is not None:
            body["ranges"] = {k: dict(v) for k, v in ranges.items()}
        if max_changes is not None:
            body["max_changes"] = max_changes
        if count is not None:
            body["count"] = count
        return self._http.json("POST", self._rai(run_id, trial_id, "/counterfactuals"), json=body)

    def rai_scorecard(self, run_id: str, trial_id: str) -> dict[str, Any]:
        """The Responsible AI scorecard as JSON."""
        return self._http.json("GET", self._rai(run_id, trial_id, "/scorecard.json"))

    def rai_scorecard_pdf(self, run_id: str, trial_id: str, lang: str = "en") -> bytes:
        """The Responsible AI scorecard as a PDF (``lang``: ``en`` or ``es``)."""
        route = self._rai(run_id, trial_id, "/scorecard.pdf")
        return self._http.download(route, params={"lang": lang}).content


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

    def upload(
        self,
        workspace_id: str,
        path: FileInput,
        *,
        name: str | None = None,
        sample: FileInput | None = None,
        task: str | None = None,
        columns: Sequence[str] | None = None,
        classes: Sequence[Any] | None = None,
        description: str | None = None,
        register: bool = True,
        filename: str | None = None,
        timeout: float = 600.0,
    ) -> dict[str, Any]:
        """Import a model trained elsewhere (``.onnx``, ``.pkl`` / ``.joblib``, XGBoost
        ``.json`` / ``.ubj``, LightGBM ``.txt``, CatBoost ``.cbm``).

        The server checks the file in an isolated sandbox (pickle files run code: they need
        a workspace admin) and returns its report. With ``register`` (default) and a
        ``name`` the checked upload becomes a new registry version, deployable like any
        other; the answer then holds ``registered_model_id`` / ``registered_model_version_id``
        next to ``upload``. ``sample`` (CSV path, DataFrame or bytes) is run through the model
        and kept as the test-panel example and first drift reference.
        """
        file_factory, fname = _file_factory(path, filename)
        sample_factory = None
        if sample is not None:
            sample_factory, _sample_name = _file_factory(sample, None)
        data: dict[str, Any] = {}
        if task:
            data["task"] = task
        if columns:
            data["columns"] = json.dumps(list(columns))
        if classes:
            data["classes"] = json.dumps(list(classes))

        def files() -> dict[str, Any]:
            out = dict(file_factory())
            if sample_factory is not None:
                out["sample"] = sample_factory()["file"]
            return out

        upload = self._http.json(
            "POST", f"/workspaces/{workspace_id}/model-uploads", data=data, files=files, timeout=timeout
        )
        if not register or not name:
            return {"upload": upload}
        body: dict[str, Any] = {"name": name}
        if description:
            body["description"] = description
        return dict(self._http.json("POST", f"/model-uploads/{upload['id']}/register", json=body, timeout=timeout))

    def uploads(self, workspace_id: str, *, registered: bool | None = None) -> list[dict[str, Any]]:
        """Recent model uploads of the workspace and their check reports."""
        params = {"registered": "true"} if registered else None
        return list(self._http.json("GET", f"/workspaces/{workspace_id}/model-uploads", params=params) or [])


# ---------------------------------------------------- foundation models


class FoundationModels(_Resource):
    """Catalog of open models (license, size, hardware) and import into the registry."""

    def list(
        self,
        workspace_id: str,
        *,
        kind: str | None = None,
        task: str | None = None,
        q: str | None = None,
        commercial_only: bool = False,
        finetunable: bool = False,
        max_vram_gb: float | None = None,
    ) -> list[dict[str, Any]]:
        """Models of the catalog. Each has ``license``, ``commercial_use`` (yes / conditions / no),
        ``gated``, ``vram_infer_gb`` and ``vram_finetune_gb``."""
        params: dict[str, Any] = {"commercial_only": commercial_only, "finetunable": finetunable}
        for k, v in (("kind", kind), ("task", task), ("q", q), ("max_vram_gb", max_vram_gb)):
            if v is not None:
                params[k] = v
        body = self._http.json("GET", f"/workspaces/{workspace_id}/foundation-models", params=params)
        return list((body or {}).get("items", []))

    def get(self, workspace_id: str, slug: str) -> dict[str, Any]:
        return dict(self._http.json("GET", f"/workspaces/{workspace_id}/foundation-models/{slug}") or {})

    def lookup(self, workspace_id: str, hub_id: str) -> dict[str, Any]:
        """License facts of any ``owner/name`` model on the hub."""
        return dict(
            self._http.json(
                "GET", f"/workspaces/{workspace_id}/foundation-models/lookup", params={"hub_id": hub_id}
            )
            or {}
        )

    def import_model(
        self,
        workspace_id: str,
        model: str,
        *,
        name: str | None = None,
        acknowledge_license: bool = False,
    ) -> dict[str, Any]:
        """Record a model in the registry (no weights are stored). A non-commercial license needs
        ``acknowledge_license=True``."""
        body = {"model": model, "name": name, "acknowledge_license": acknowledge_license}
        return dict(
            self._http.json("POST", f"/workspaces/{workspace_id}/foundation-models/import", json=body) or {}
        )


class FineTuning(_Resource):
    """Fine-tuning jobs (compute agent or provider-hosted) and the base-vs-tuned comparison."""

    def config(self, workspace_id: str) -> dict[str, Any]:
        return dict(self._http.json("GET", f"/workspaces/{workspace_id}/finetune/config") or {})

    def list(self, workspace_id: str, *, status: str | None = None) -> list[dict[str, Any]]:
        params = {"status": status} if status else None
        body = self._http.json("GET", f"/workspaces/{workspace_id}/finetune/jobs", params=params)
        return list((body or {}).get("items", []))

    def get(self, job_id: str) -> dict[str, Any]:
        return dict(self._http.json("GET", f"/finetune/jobs/{job_id}") or {})

    def create(
        self,
        workspace_id: str,
        *,
        mode: str,
        base_model: str,
        data_source_id: str,
        config: Mapping[str, Any] | None = None,
        agent_id: str | None = None,
        provider_id: str | None = None,
        name: str | None = None,
        register_as: str | None = None,
        acknowledge_license: bool = False,
    ) -> dict[str, Any]:
        """Start a job. ``mode``: classification, ner, llm_lora, llm_qlora (need ``agent_id``) or
        hosted (needs ``provider_id``). ``config`` holds the column names and hyperparameters."""
        body = {
            "mode": mode,
            "base_model": base_model,
            "data_source_id": data_source_id,
            "config": dict(config or {}),
            "agent_id": agent_id,
            "provider_id": provider_id,
            "name": name,
            "register_as": register_as,
            "acknowledge_license": acknowledge_license,
        }
        return dict(self._http.json("POST", f"/workspaces/{workspace_id}/finetune/jobs", json=body) or {})

    def cancel(self, job_id: str) -> dict[str, Any]:
        return dict(self._http.json("POST", f"/finetune/jobs/{job_id}/cancel") or {})

    def refresh(self, job_id: str) -> dict[str, Any]:
        """Ask the provider how a hosted job is doing."""
        return dict(self._http.json("POST", f"/finetune/jobs/{job_id}/refresh") or {})

    def compare(self, job_id: str) -> dict[str, Any]:
        """Base and fine-tuned metrics side by side, with a verdict and sample answers."""
        return dict(self._http.json("GET", f"/finetune/jobs/{job_id}/compare") or {})

    def register(self, job_id: str, name: str) -> dict[str, Any]:
        return dict(self._http.json("POST", f"/finetune/jobs/{job_id}/register", json={"name": name}) or {})

    def wait(self, job_id: str, *, timeout: float = 3600.0, poll: float = 15.0) -> dict[str, Any]:
        """Poll until the job leaves queued / running."""
        deadline = time.monotonic() + timeout
        while True:
            job = self.refresh(job_id)
            if job.get("status") not in ("queued", "running"):
                return job
            if time.monotonic() >= deadline:
                raise WaitTimeoutError(f"fine-tuning job {job_id} still {job.get('status')}")
            time.sleep(poll)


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
        self,
        endpoint_slug: str,
        rows: Mapping[str, Any] | Sequence[Mapping[str, Any]],
        *,
        explain: bool = False,
        explain_class: str | None = None,
        prediction_ids: Sequence[str | int | float | None] | None = None,
    ) -> Prediction:
        """Score one row (a dict) or many (a list of dicts) online.

        ``explain=True`` adds a per-row ``explanation`` (base value plus one
        contribution per input; see ``Prediction.raw``), for the first rows of
        the call only. ``prediction_ids`` (one per row) are your own ids, used
        later to match real answers with :meth:`send_ground_truth`.
        """
        path = f"/deployments/{endpoint_slug}/predict"
        body: dict[str, Any] = {"rows": _rows(rows)}
        if explain:
            body["explain"] = True
            if explain_class is not None:
                body["explain_class"] = explain_class
        if prediction_ids is not None:
            body["prediction_ids"] = list(prediction_ids)
        return Prediction.from_dict(self._http.json("POST", path, json=body))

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

    # ---- model monitoring (windows, alerts, real answers) and explanations

    def model_monitor(self, deployment_id: str) -> dict[str, Any]:
        """Monitoring settings, metric catalogue, limits, baseline and schedule."""
        return self._http.json("GET", f"/deployments/{deployment_id}/model-monitor")

    def update_model_monitor(self, deployment_id: str, config: Mapping[str, Any]) -> dict[str, Any]:
        """Save the monitoring settings (the whole settings object, not a patch)."""
        return self._http.json(
            "PUT", f"/deployments/{deployment_id}/model-monitor", json=dict(config)
        )

    def run_model_monitor(
        self, deployment_id: str, *, rebuild_baseline: bool = False
    ) -> dict[str, Any]:
        """Compute new / open / provisional windows now and evaluate the alert rules."""
        params = {"rebuild_baseline": "true"} if rebuild_baseline else None
        return self._http.json(
            "POST", f"/deployments/{deployment_id}/model-monitor/run", params=params, timeout=300.0
        )

    def monitor_windows(
        self,
        deployment_id: str,
        *,
        granularity: str | None = None,
        limit: int = 60,
        details: bool = True,
    ) -> dict[str, Any]:
        """Monitoring windows, oldest first (``hour``, ``day`` or ``week``)."""
        params: dict[str, Any] = {"limit": limit, "details": str(details).lower()}
        if granularity is not None:
            params["granularity"] = granularity
        return self._http.json(
            "GET", f"/deployments/{deployment_id}/model-monitor/windows", params=params
        )

    def monitor_alerts(
        self, deployment_id: str, *, status: str | None = None, limit: int = 100
    ) -> dict[str, Any]:
        """Alerts opened by the monitoring rules (``status``: open, acknowledged, resolved)."""
        params: dict[str, Any] = {"limit": limit}
        if status is not None:
            params["status"] = status
        return self._http.json(
            "GET", f"/deployments/{deployment_id}/model-monitor/alerts", params=params
        )

    def acknowledge_monitor_alert(self, alert_id: str) -> dict[str, Any]:
        return self._http.json("POST", f"/monitor-alerts/{alert_id}/acknowledge")

    def validate_monitor_formula(self, deployment_id: str, formula: str) -> dict[str, Any]:
        """Check a custom-metric formula; raises a 422 ``APIError`` when it cannot be used."""
        return self._http.json(
            "POST",
            f"/deployments/{deployment_id}/model-monitor/validate-formula",
            json={"formula": formula},
        )

    def send_ground_truth(
        self,
        deployment_id: str,
        items: Sequence[Mapping[str, Any]],
        *,
        chunk_size: int = GROUND_TRUTH_CHUNK,
    ) -> dict[str, Any]:
        """Send real answers (``prediction_id``, ``value``, optional ``observed_at``).

        Calls are split into chunks of ``chunk_size`` (at most 5,000, the server's
        cap). Returns the summed ``accepted`` / ``created`` / ``updated`` / ``rejected`` counts and the
        per-chunk responses under ``responses``.
        """
        size = max(1, min(int(chunk_size), GROUND_TRUTH_CHUNK))
        rows = [dict(i) for i in items]
        if not rows:
            raise ValueError("items must not be empty")
        responses: list[dict[str, Any]] = []
        for start in range(0, len(rows), size):
            body = self._http.json(
                "POST",
                f"/deployments/{deployment_id}/ground-truth",
                json={"items": rows[start : start + size]},
            )
            responses.append(body if isinstance(body, dict) else {})
        total: dict[str, Any] = {"responses": responses}
        for key in ("accepted", "created", "updated", "rejected"):
            vals = [r.get(key) for r in responses]
            if any(isinstance(v, (int, float)) for v in vals):
                total[key] = sum(v for v in vals if isinstance(v, (int, float)))
        return total

    def ground_truth_summary(self, deployment_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/deployments/{deployment_id}/ground-truth/summary")

    def explanations(self, deployment_id: str, *, limit: int = 50) -> dict[str, Any]:
        """Sampled explanations of production rows and the mean absolute contribution per input."""
        return self._http.json(
            "GET", f"/deployments/{deployment_id}/explanations", params={"limit": limit}
        )

    def explain(
        self,
        deployment_id: str,
        rows: Mapping[str, Any] | Sequence[Mapping[str, Any]],
        *,
        cls: str | None = None,
        method: str = "auto",
        top: int | None = None,
    ) -> dict[str, Any]:
        """Explain rows (at most 10 per call) with a deployed model; nothing is logged."""
        body: dict[str, Any] = {"rows": _rows(rows), "method": method}
        if cls is not None:
            body["class"] = cls
        if top is not None:
            body["top"] = top
        return self._http.json("POST", f"/deployments/{deployment_id}/explain", json=body)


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


class FeatureStore(_Resource):
    """Feature views, point-in-time training sets and online feature values.

    A feature view names features (columns) of a dataset, the entity keys
    that identify a row (``customer_id``) and, optionally, the event time
    column. Training sets join a label table with feature views as of each
    label's time (no future values). The online store holds the newest values
    per entity for prediction time.
    """

    def create_feature_view(
        self,
        workspace_id: str,
        name: str,
        data_source_id: str,
        entity_keys: Sequence[str],
        *,
        timestamp_column: str | None = None,
        features: Sequence[str | Mapping[str, Any]] | None = None,
        description: str | None = None,
        tags: Sequence[str] | None = None,
        ttl_seconds: int | None = None,
        project_id: str | None = None,
        online: bool = True,
        every_minutes: int | None = None,
        materialize: bool = False,
    ) -> FeatureView:
        body: dict[str, Any] = {
            "name": name,
            "data_source_id": data_source_id,
            "entity_keys": list(entity_keys),
            "timestamp_column": timestamp_column,
            "description": description,
            "tags": list(tags or []),
            "ttl_seconds": ttl_seconds,
            "project_id": project_id,
            "online_enabled": online,
            "materialize": materialize,
        }
        if features is not None:
            body["features"] = [{"name": f} if isinstance(f, str) else dict(f) for f in features]
        if every_minutes:
            body["schedule"] = {"every_minutes": every_minutes}
        return FeatureView.from_dict(
            self._http.json("POST", f"/workspaces/{workspace_id}/feature-views", json=body)
        )

    def list_feature_views(
        self, workspace_id: str, *, q: str | None = None, tag: str | None = None
    ) -> list[FeatureView]:
        params = {k: v for k, v in {"q": q, "tag": tag}.items() if v}
        body = self._http.json("GET", f"/workspaces/{workspace_id}/feature-views", params=params)
        return [FeatureView.from_dict(x) for x in (body or {}).get("items", [])]

    def get_feature_view(self, view_id: str) -> FeatureView:
        return FeatureView.from_dict(self._http.json("GET", f"/feature-views/{view_id}"))

    def find_feature_view(self, workspace_id: str, name: str) -> FeatureView | None:
        """The newest version of the view called ``name``, or ``None``."""
        for v in self.list_feature_views(workspace_id, q=name):
            if v.name == name:
                return v
        return None

    def update_feature_view(self, view_id: str, **changes: Any) -> FeatureView:
        """PATCH; a change of source, keys, time column, features or lookback makes a new version."""
        return FeatureView.from_dict(self._http.json("PATCH", f"/feature-views/{view_id}", json=changes))

    def materialize(self, view_id: str) -> dict[str, Any]:
        """Refresh the online store now; returns the refresh record (rows, drift)."""
        body = self._http.json("POST", f"/feature-views/{view_id}/materialize")
        return (body or {}).get("materialization", {})

    def stats(self, view_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/feature-views/{view_id}/stats") or {}

    def lineage(self, view_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/feature-views/{view_id}/lineage") or {}

    def get_online_features(
        self,
        view_id: str,
        entities: Sequence[Mapping[str, Any]],
        *,
        features: Sequence[str] | None = None,
    ) -> OnlineFeatures:
        body: dict[str, Any] = {"entities": [dict(e) for e in entities]}
        if features:
            body["features"] = list(features)
        return OnlineFeatures.from_dict(
            self._http.json("POST", f"/feature-views/{view_id}/online", json=body)
        )

    def build_training_set(
        self,
        workspace_id: str,
        label_data_source_id: str,
        features: Sequence[str | Mapping[str, Any]],
        *,
        name: str = "training set",
        timestamp_column: str | None = None,
        key_map: Mapping[str, str] | None = None,
        project_id: str | None = None,
        preview: bool = False,
        engine: str = "auto",
    ) -> TrainingSet | dict[str, Any]:
        """Join ``label_data_source_id`` with feature views as of each label's time.

        ``features``: feature view ids, or ``{"feature_view_id", "features": [...]}``.
        Returns the saved :class:`TrainingSet` (its ``data_source_id`` is a
        normal dataset), or with ``preview=True`` the first rows, unsaved.
        """
        body: dict[str, Any] = {
            "name": name,
            "label_data_source_id": label_data_source_id,
            "timestamp_column": timestamp_column,
            "key_map": dict(key_map or {}),
            "project_id": project_id,
            "engine": engine,
            "features": [
                {"feature_view_id": f} if isinstance(f, str) else dict(f) for f in features
            ],
        }
        if preview:
            return self._http.json(
                "POST", f"/workspaces/{workspace_id}/training-sets/preview", json=body
            ) or {}
        return TrainingSet.from_dict(
            self._http.json("POST", f"/workspaces/{workspace_id}/training-sets", json=body)
        )

    def set_feature_lookups(
        self, deployment_id: str, lookups: Sequence[Mapping[str, Any]]
    ) -> list[dict[str, Any]]:
        """Features a deployment reads at prediction time: ``[{"feature_view_id", "features"?, "key_map"?}]``."""
        body = self._http.json(
            "PUT", f"/deployments/{deployment_id}/feature-lookups", json={"lookups": [dict(x) for x in lookups]}
        )
        return list((body or {}).get("items", []))

    def get_feature_lookups(self, deployment_id: str) -> list[dict[str, Any]]:
        body = self._http.json("GET", f"/deployments/{deployment_id}/feature-lookups")
        return list((body or {}).get("items", []))


    # --- backends, streams, transforms, warehouse joins
    def backends(self) -> dict[str, Any]:
        """Online stores this server offers (database, Redis) and the read cache settings."""
        return self._http.json("GET", "/feature-store/backends") or {}

    def benchmark(self, view_id: str, *, samples: int = 200) -> dict[str, Any]:
        """Read latency (p50, p95, p99 in ms) of the view's online store."""
        return self._http.json(
            "GET", f"/feature-views/{view_id}/online-benchmark", params={"samples": samples}
        ) or {}

    def list_streams(self, view_id: str) -> dict[str, Any]:
        """Streaming ingestions of a view (``items``) with the limits and what the server supports."""
        return self._http.json("GET", f"/feature-views/{view_id}/streams") or {}

    def create_stream(self, view_id: str, name: str, kind: str, input: str, **options: Any) -> dict[str, Any]:
        """Add a stream (created stopped). ``kind``: ``platform``, ``redis_streams`` or ``kafka``.

        Options: ``group``, ``start``, ``max_batch``, ``max_per_second``, ``url`` (Redis),
        ``hosts`` / ``username`` / ``password`` / ``security_protocol`` (Kafka), ``suite_id``.
        """
        body = {"name": name, "kind": kind, "input": input, **options}
        return self._http.json("POST", f"/feature-views/{view_id}/streams", json=body)

    def get_stream(self, stream_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/feature-streams/{stream_id}")

    def update_stream(self, stream_id: str, **changes: Any) -> dict[str, Any]:
        """PATCH: ``name``, ``max_batch``, ``max_per_second``, ``suite_id``, ``enabled`` (start / stop)."""
        return self._http.json("PATCH", f"/feature-streams/{stream_id}", json=changes)

    def start_stream(self, stream_id: str) -> dict[str, Any]:
        return self.update_stream(stream_id, enabled=True)

    def stop_stream(self, stream_id: str) -> dict[str, Any]:
        return self.update_stream(stream_id, enabled=False)

    def delete_stream(self, stream_id: str) -> None:
        self._http.json("DELETE", f"/feature-streams/{stream_id}")

    def list_transforms(self, workspace_id: str) -> list[dict[str, Any]]:
        body = self._http.json("GET", f"/workspaces/{workspace_id}/feature-transforms")
        return list((body or {}).get("items", []))

    def create_transform(
        self,
        workspace_id: str,
        name: str,
        outputs: Sequence[Mapping[str, Any]],
        *,
        inputs: Sequence[Mapping[str, Any]] | None = None,
        description: str | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """A set of request-time formulas: ``outputs=[{"name", "expr", "dtype"}]``, ``inputs=[{"name", "dtype"}]``."""
        body = {
            "name": name,
            "description": description,
            "project_id": project_id,
            "inputs": [dict(i) for i in inputs or []],
            "outputs": [dict(o) for o in outputs],
        }
        return self._http.json("POST", f"/workspaces/{workspace_id}/feature-transforms", json=body)

    def preview_transform(
        self,
        workspace_id: str,
        outputs: Sequence[Mapping[str, Any]],
        rows: Sequence[Mapping[str, Any]],
        *,
        inputs: Sequence[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Run formulas over sample rows without saving; returns ``{"rows", "errors"}``."""
        body = {
            "inputs": [dict(i) for i in inputs or []],
            "outputs": [dict(o) for o in outputs],
            "rows": [dict(r) for r in rows],
        }
        return self._http.json(
            "POST", f"/workspaces/{workspace_id}/feature-transforms/preview", json=body
        ) or {}

    def get_transform(self, transform_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/feature-transforms/{transform_id}")

    def update_transform(self, transform_id: str, **changes: Any) -> dict[str, Any]:
        return self._http.json("PATCH", f"/feature-transforms/{transform_id}", json=changes)

    def delete_transform(self, transform_id: str) -> None:
        self._http.json("DELETE", f"/feature-transforms/{transform_id}")

    def set_deployment_transforms(self, deployment_id: str, transform_ids: Sequence[str]) -> list[dict[str, Any]]:
        """The transform sets a deployment applies after its feature lookups, in order."""
        body = self._http.json(
            "PUT",
            f"/deployments/{deployment_id}/feature-transforms",
            json={"transforms": [{"transform_id": t} for t in transform_ids]},
        )
        return list((body or {}).get("items", []))

    def get_deployment_transforms(self, deployment_id: str) -> list[dict[str, Any]]:
        body = self._http.json("GET", f"/deployments/{deployment_id}/feature-transforms")
        return list((body or {}).get("items", []))

    def training_set_sql(
        self,
        workspace_id: str,
        label_data_source_id: str,
        features: Sequence[str | Mapping[str, Any]],
        *,
        timestamp_column: str | None = None,
        key_map: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        """The warehouse SQL of a training set (``pushable``, ``sql``, ``dialect``) or why it cannot run there."""
        body = {
            "label_data_source_id": label_data_source_id,
            "timestamp_column": timestamp_column,
            "key_map": dict(key_map or {}),
            "features": [{"feature_view_id": f} if isinstance(f, str) else dict(f) for f in features],
        }
        return self._http.json("POST", f"/workspaces/{workspace_id}/training-sets/sql", json=body) or {}


class DataQuality(_Resource):
    """Validation suites, dataset versions and lineage of the data behind your models."""

    # --- validation suites
    def suites(self, data_source_id: str) -> list[dict[str, Any]]:
        """Validation suites of a data source with their latest result."""
        body = self._http.json("GET", f"/data-sources/{data_source_id}/validation/suites")
        return list((body or {}).get("suites", []))

    def create_suite(
        self,
        data_source_id: str,
        name: str,
        rules: Sequence[Mapping[str, Any]],
        *,
        policy: Mapping[str, str] | None = None,
        description: str | None = None,
        reference_dataset_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a suite. ``policy`` maps a stage (ingest, refresh, train, batch_score,
        schedule) to ``off``, ``warn`` or ``block``."""
        body: dict[str, Any] = {"name": name, "rules": [dict(r) for r in rules]}
        if policy is not None:
            body["policy"] = dict(policy)
        if description is not None:
            body["description"] = description
        if reference_dataset_id is not None:
            body["reference_dataset_id"] = reference_dataset_id
        return self._http.json("POST", f"/data-sources/{data_source_id}/validation/suites", json=body)

    def suggest(self, data_source_id: str) -> dict[str, Any]:
        """Rules proposed from the current data (not saved)."""
        return self._http.json("POST", f"/data-sources/{data_source_id}/validation/suggest")

    def run(self, suite_id: str, *, dataset_id: str | None = None) -> dict[str, Any]:
        """Run a suite now; the result lists every rule as pass, warn or fail."""
        return self._http.json(
            "POST", f"/validation/suites/{suite_id}/run", json={"dataset_id": dataset_id}
        )

    def runs(self, suite_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        body = self._http.json("GET", f"/validation/suites/{suite_id}/runs", params={"limit": limit})
        return list((body or {}).get("runs", []))

    def get_run(self, run_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/validation/runs/{run_id}")

    def delete_suite(self, suite_id: str) -> None:
        self._http.json("DELETE", f"/validation/suites/{suite_id}")

    # --- quarantine and imports
    def quarantine(self, suite_id: str, *, status: str = "open", limit: int = 50, offset: int = 0) -> dict[str, Any]:
        """Rows a suite set aside (``items``, ``total``, ``counts``); ``status``: open, released, discarded, all."""
        return self._http.json(
            "GET",
            f"/validation/suites/{suite_id}/quarantine",
            params={"status": status, "limit": limit, "offset": offset},
        ) or {}

    def resolve_quarantine(self, suite_id: str, status: str, ids: Sequence[str] | None = None) -> dict[str, Any]:
        """Mark open rows ``released`` or ``discarded`` (all open rows when ``ids`` is omitted)."""
        body: dict[str, Any] = {"status": status}
        if ids:
            body["ids"] = list(ids)
        return self._http.json("POST", f"/validation/suites/{suite_id}/quarantine/resolve", json=body)

    def clean_copy(self, suite_id: str, *, dataset_id: str | None = None, name: str | None = None) -> dict[str, Any]:
        """Save the data without the rows that break the suite's failing row-level rules as a new data source."""
        return self._http.json(
            "POST", f"/validation/suites/{suite_id}/clean-copy", json={"dataset_id": dataset_id, "name": name}
        )

    def import_suite(
        self,
        data_source_id: str,
        content: str,
        *,
        format: str = "auto",
        create: bool = False,
        name: str | None = None,
        quarantine_enabled: bool = False,
    ) -> dict[str, Any]:
        """Convert a Great Expectations suite or a pandera schema (JSON / YAML text) into rules.

        Without ``create`` it is a preview (``rules``, ``skipped``); no package is needed.
        """
        body = {
            "content": content,
            "format": format,
            "create": create,
            "name": name,
            "quarantine_enabled": quarantine_enabled,
        }
        return self._http.json("POST", f"/data-sources/{data_source_id}/validation/import", json=body)

    # --- dataset versions
    def versions(self, data_source_id: str) -> list[dict[str, Any]]:
        """Immutable versions of a data source (hash, rows, columns, parent), newest first."""
        body = self._http.json("GET", f"/data-sources/{data_source_id}/versions")
        return list((body or {}).get("versions", []))

    def diff_versions(
        self, data_source_id: str, from_id: str, to_id: str, *, key: Sequence[str] | None = None
    ) -> dict[str, Any]:
        """Compare two versions; with ``key`` columns also rows added, removed and changed."""
        params: dict[str, Any] = {"from": from_id, "to": to_id}
        if key:
            params["key"] = ",".join(key)
        return self._http.json("GET", f"/data-sources/{data_source_id}/versions/diff", params=params)

    # --- lineage
    def lineage(
        self,
        workspace_id: str,
        node_kind: str | None = None,
        node_id: str | None = None,
        *,
        direction: str = "both",
        depth: int = 4,
    ) -> dict[str, Any]:
        """The lineage graph (nodes with labels, edges), optionally rooted at one item."""
        params: dict[str, Any] = {"direction": direction, "depth": depth}
        if node_kind and node_id:
            params.update(node_kind=node_kind, node_id=node_id)
        return self._http.json("GET", f"/workspaces/{workspace_id}/lineage/graph", params=params)

    def impact(self, workspace_id: str, node_kind: str, node_id: str) -> dict[str, Any]:
        """What is affected if this item changes: runs, models, deployments, predictions."""
        return self._http.json(
            "GET",
            f"/workspaces/{workspace_id}/lineage/impact",
            params={"node_kind": node_kind, "node_id": node_id},
        )


# ----------------------------------------------------------- data labeling


class Labeling(_Resource):
    """Label rows, texts or images with a team: queue, agreement, review, export."""

    def list_projects(self, workspace_id: str) -> list[LabelingProject]:
        body = self._http.json("GET", f"/workspaces/{workspace_id}/labeling/projects")
        return [LabelingProject.from_dict(p) for p in body or []]

    def get_project(self, project_id: str) -> LabelingProject:
        return LabelingProject.from_dict(self._http.json("GET", f"/labeling/projects/{project_id}"))

    def create_project(
        self,
        workspace_id: str,
        *,
        name: str,
        dataset_id: str,
        modality: str,
        task: str,
        labels: Sequence[str | Mapping[str, Any]],
        instructions: str = "",
        text_column: str | None = None,
        display_columns: Sequence[str] | None = None,
        annotators_per_item: int = 1,
        consensus: str = "unanimous",
        max_items: int | None = None,
    ) -> LabelingProject:
        """Start a labeling project over a dataset (``modality``: tabular, text or image)."""
        body = {
            "name": name,
            "data_source_id": dataset_id,
            "modality": modality,
            "task": task,
            "schema": {"labels": [dict(x) if isinstance(x, Mapping) else x for x in labels], "instructions": instructions},
            "text_column": text_column,
            "display_columns": list(display_columns) if display_columns else None,
            "annotators_per_item": annotators_per_item,
            "consensus": consensus,
            "max_items": max_items,
        }
        body = {k: v for k, v in body.items() if v is not None}
        path = f"/workspaces/{workspace_id}/labeling/projects"
        return LabelingProject.from_dict(self._http.json("POST", path, json=body))

    def add_member(self, project_id: str, user_id: str, role: str = "annotator") -> dict[str, Any]:
        """Make a workspace member an ``annotator`` or ``reviewer`` of the project."""
        return self._http.json("PUT", f"/labeling/projects/{project_id}/members/{user_id}", json={"role": role})

    def next_item(self, project_id: str) -> dict[str, Any]:
        """The next item for the caller; ``item`` is ``None`` when the queue is empty."""
        return self._http.json("GET", f"/labeling/projects/{project_id}/next")

    def answer(
        self, project_id: str, item_id: str, label: Any = None, *, skip: bool = False, seconds: float | None = None
    ) -> dict[str, Any]:
        body = {"label": label, "skip": skip, "seconds": seconds}
        path = f"/labeling/projects/{project_id}/items/{item_id}/answer"
        return self._http.json("POST", path, json=body)

    def review(self, project_id: str, *, status: str = "conflict", offset: int = 0, limit: int = 20) -> dict[str, Any]:
        params = {"status": status, "offset": offset, "limit": limit}
        return self._http.json("GET", f"/labeling/projects/{project_id}/review", params=params)

    def adjudicate(self, project_id: str, item_id: str, label: Any, *, note: str | None = None) -> dict[str, Any]:
        path = f"/labeling/projects/{project_id}/items/{item_id}/adjudicate"
        return self._http.json("POST", path, json={"label": label, "note": note})

    def prelabel(
        self,
        project_id: str,
        *,
        deployment_id: str | None = None,
        extract_job_id: str | None = None,
        rows: Sequence[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Add suggestions from a deployed model, a finished AI labeling job, or your own rows."""
        if deployment_id:
            body: dict[str, Any] = {"kind": "model", "deployment_id": deployment_id}
        elif extract_job_id:
            body = {"kind": "llm", "extract_job_id": extract_job_id}
        else:
            body = {"kind": "import", "rows": [dict(r) for r in rows or []]}
        return self._http.json("PUT", f"/labeling/projects/{project_id}/prelabels", json=body)

    def progress(self, project_id: str) -> LabelingProgress:
        return LabelingProgress.from_dict(self._http.json("GET", f"/labeling/projects/{project_id}/progress"))

    def rank_queue(self, project_id: str, *, measure: str = "least_confidence") -> dict[str, Any]:
        """Active learning: put the items the model is least sure about first."""
        path = f"/labeling/projects/{project_id}/active-learning/run"
        return self._http.json("POST", path, json={"measure": measure})

    def export(self, project_id: str, *, column: str | None = None, only_labeled: bool = True) -> dict[str, Any]:
        """Write the labels (with who, when and the pre-label shown) as a new dataset version."""
        body = {"column": column, "only_labeled": only_labeled}
        return self._http.json("POST", f"/labeling/projects/{project_id}/export", json=body)


# ---------------------------------------------------------------- training from code

#: Folders never packed into an uploaded code folder.
CODE_EXCLUDE = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        ".venv",
        "venv",
        "node_modules",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".ipynb_checkpoints",
        ".DS_Store",
    }
)
#: Folders never packed into an imported model folder.
MODEL_EXCLUDE = frozenset({".git", "__pycache__", ".ipynb_checkpoints", ".DS_Store"})
#: Server caps of an uploaded code folder (the server checks them again).
MAX_CODE_BYTES = 200 * 1024 * 1024
MAX_CODE_FILES = 5000
#: Bodies up to this size are sent from memory; larger ones are streamed from disk.
_IN_MEMORY_BODY = 16 * 1024 * 1024
_ARCHIVE_SUFFIXES = (".zip", ".tar.gz", ".tgz", ".tar")


def _is_archive(name: str) -> bool:
    return name.lower().endswith(_ARCHIVE_SUFFIXES)


def zip_folder(
    folder: str | os.PathLike[str],
    *,
    exclude: frozenset[str] | set[str] = CODE_EXCLUDE,
    max_files: int = MAX_CODE_FILES,
    max_bytes: int = MAX_CODE_BYTES,
) -> tuple[BinaryIO, int, int]:
    """Zip the *contents* of ``folder`` into a temporary file.

    Returns ``(file, size_bytes, file_count)``; the caller closes the file (it
    is deleted on close). Folder and file names in ``exclude`` are skipped,
    links are skipped (the server refuses them), and the caps are checked
    while packing so a too-large folder fails before anything is sent.
    """
    import zipfile

    root = Path(folder)
    if not root.is_dir():
        raise NotADirectoryError(f"not a folder: {root}")
    tmp = tempfile.TemporaryFile(prefix="mlflow-es-", suffix=".zip")
    count = 0
    raw_total = 0
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for dirpath, dirnames, filenames in os.walk(root):
                here = Path(dirpath)
                dirnames[:] = sorted(
                    d for d in dirnames if d not in exclude and not (here / d).is_symlink()
                )
                for name in sorted(filenames):
                    full = here / name
                    if name in exclude or name.endswith((".pyc", ".pyo")) or full.is_symlink():
                        continue
                    count += 1
                    if count > max_files:
                        raise ValueError(f"{root} has more than {max_files} files")
                    raw_total += full.stat().st_size
                    if raw_total > max_bytes:
                        raise ValueError(f"{root} is larger than {max_bytes // (1024 * 1024)} MB")
                    zf.write(full, full.relative_to(root).as_posix())
        size = tmp.tell()
        if count == 0:
            raise ValueError(f"{root} has no files to upload")
        if size > max_bytes:
            raise ValueError(f"the zipped folder is larger than {max_bytes // (1024 * 1024)} MB")
        tmp.seek(0)
    except BaseException:
        tmp.close()
        raise
    return tmp, size, count


def _body_from(handle: BinaryIO, size: int) -> Callable[[], Any]:
    """A per-attempt body factory: bytes for small files, 1 MB chunks otherwise."""
    if size <= _IN_MEMORY_BODY:
        handle.seek(0)
        data = handle.read()
        return lambda: data

    def chunks() -> Iterator[bytes]:
        handle.seek(0)
        while True:
            block = handle.read(1024 * 1024)
            if not block:
                return
            yield block

    return chunks


def _open_upload(
    path: str | os.PathLike[str],
    *,
    exclude: frozenset[str] | set[str],
    max_files: int,
    max_bytes: int,
) -> tuple[BinaryIO, int, str]:
    """``(handle, size, filename)`` of a folder (zipped) or of a single file."""
    src = Path(path)
    if src.is_dir():
        handle, size, _ = zip_folder(src, exclude=exclude, max_files=max_files, max_bytes=max_bytes)
        return handle, size, f"{src.resolve().name or 'folder'}.zip"
    if not src.is_file():
        raise FileNotFoundError(f"no such file or folder: {src}")
    size = src.stat().st_size
    if size > max_bytes:
        raise ValueError(f"{src} is larger than {max_bytes // (1024 * 1024)} MB")
    return src.open("rb"), size, src.name


class TrainingEnvironments(_Resource):
    """Named, versioned software environments a training job runs in.

    ``kind`` is ``pip`` (``spec`` = requirements.txt text), ``conda``
    (environment.yml text) or ``image`` (a container image reference). A
    version never changes: creating a name again with a new spec adds a
    version; the same spec returns the existing one.
    """

    def list(
        self, workspace_id: str, *, include_archived: bool = False
    ) -> list[TrainingEnvironment]:
        """Every version of every environment, newest first."""
        body = self._http.json(
            "GET",
            f"/workspaces/{workspace_id}/training-environments",
            params={"include_archived": "true" if include_archived else None},
        )
        return [TrainingEnvironment.from_dict(e) for e in _items(body)]

    def create(
        self,
        workspace_id: str,
        name: str,
        *,
        kind: str,
        spec: str,
        python_version: str | None = None,
        gpu: bool = False,
        description: str | None = None,
    ) -> TrainingEnvironment:
        if kind not in ("pip", "conda", "image"):
            raise ValueError("kind must be one of: pip, conda, image")
        body: dict[str, Any] = {"name": name, "kind": kind, "spec": spec, "gpu": bool(gpu)}
        if python_version is not None:
            body["python_version"] = python_version
        if description is not None:
            body["description"] = description
        path = f"/workspaces/{workspace_id}/training-environments"
        return TrainingEnvironment.from_dict(self._http.json("POST", path, json=body))

    def get(self, environment_id: str) -> TrainingEnvironment:
        path = f"/training-environments/{environment_id}"
        return TrainingEnvironment.from_dict(self._http.json("GET", path))

    def builds(self, environment_id: str) -> list[dict[str, Any]]:
        """Container images agents built or pulled for this version, newest first (at most 50).

        Each item has ``image_digest``, ``image_ref``, ``source`` (``built`` | ``pulled`` | ``local``),
        ``base_image``, ``build_seconds``, ``size_bytes`` and ``use_count``.
        """
        return _items(self._http.json("GET", f"/training-environments/{environment_id}/builds"))

    def archive(self, environment_id: str) -> None:
        """Hide a version from new jobs (409 while an active job still uses it)."""
        self._http.json("DELETE", f"/training-environments/{environment_id}")


def _items(body: Any) -> list[dict[str, Any]]:
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        for key in ("items", "data", "results"):
            if isinstance(body.get(key), list):
                return body[key]
    return []


class Compute(_Resource):
    """Managed compute: Kubernetes clusters, pools that scale to zero, project quotas.

    Reading needs workspace membership; changing clusters, pools and quotas needs a
    workspace admin. Kubeconfigs are write-only (never returned).
    """

    def overview(self, workspace_id: str) -> dict[str, Any]:
        """``{clusters, pools, limits, server}`` of the workspace."""
        return self._http.json("GET", f"/workspaces/{workspace_id}/compute")

    def pools(self, workspace_id: str) -> list[dict[str, Any]]:
        return list(self._http.json("GET", f"/workspaces/{workspace_id}/compute/pools"))

    def create_cluster(
        self,
        workspace_id: str,
        name: str,
        *,
        kubeconfig: str | None = None,
        namespace: str = "mymlflow-compute",
        context: str | None = None,
        in_cluster: bool = False,
    ) -> dict[str, Any]:
        """Connect a cluster with a kubeconfig (token / client certificate) or in-cluster access."""
        if in_cluster == bool(kubeconfig):
            raise ValueError("give kubeconfig= or in_cluster=True")
        body: dict[str, Any] = {"name": name, "kind": "in_cluster" if in_cluster else "kubeconfig",
                                "namespace": namespace}
        if kubeconfig:
            body["kubeconfig"] = kubeconfig
        if context:
            body["context"] = context
        return self._http.json("POST", f"/workspaces/{workspace_id}/compute/clusters", json=body)

    def check_cluster(self, workspace_id: str, cluster_id: str) -> dict[str, Any]:
        """Reach the cluster and check the executor's permissions."""
        return self._http.json("POST", f"/workspaces/{workspace_id}/compute/clusters/{cluster_id}/check")

    def create_pool(self, workspace_id: str, cluster_id: str, name: str, **fields: Any) -> dict[str, Any]:
        """Add a pool; ``fields``: ``purposes``, ``cpu``, ``memory_gb``, ``gpu_count``, ``gpu_type``,
        ``spot``, ``spot_provider``, ``min_nodes``, ``max_nodes``, ``idle_seconds``, ... ."""
        body = {"cluster_id": cluster_id, "name": name, **fields}
        return self._http.json("POST", f"/workspaces/{workspace_id}/compute/pools", json=body)

    def update_pool(self, workspace_id: str, pool_id: str, **fields: Any) -> dict[str, Any]:
        return self._http.json("PATCH", f"/workspaces/{workspace_id}/compute/pools/{pool_id}", json=fields)

    def delete_pool(self, workspace_id: str, pool_id: str) -> None:
        self._http.json("DELETE", f"/workspaces/{workspace_id}/compute/pools/{pool_id}")

    def nodes(self, workspace_id: str, pool_id: str, *, include_stopped: bool = False) -> list[dict[str, Any]]:
        return list(self._http.json(
            "GET", f"/workspaces/{workspace_id}/compute/pools/{pool_id}/nodes",
            params={"include_stopped": "true" if include_stopped else None},
        ))

    def queue(self, workspace_id: str, pool_id: str) -> list[dict[str, Any]]:
        """Work waiting for the pool and why (``wait``: ``quota_cpu``, ``pool_full``, ...)."""
        return list(self._http.json("GET", f"/workspaces/{workspace_id}/compute/pools/{pool_id}/queue"))

    def scale_down(self, workspace_id: str, pool_id: str) -> int:
        """Stop the pool's idle nodes now; returns how many stopped."""
        body = self._http.json("POST", f"/workspaces/{workspace_id}/compute/pools/{pool_id}/scale-down")
        return int(body.get("stopped", 0))

    def usage(self, workspace_id: str) -> dict[str, Any]:
        """Per project: quota, what its pool nodes hold now, local trials and queued work."""
        return self._http.json("GET", f"/workspaces/{workspace_id}/compute/usage")

    def get_quota(self, project_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/projects/{project_id}/compute-quota")

    def set_quota(self, project_id: str, *, priority: str = "normal", **limits: Any) -> dict[str, Any]:
        """``limits``: ``max_cpu``, ``max_memory_gb``, ``max_gpus``, ``max_concurrent_jobs``,
        ``trial_cpu``, ``trial_memory_gb``, ``max_concurrent_trials`` (``None`` = no limit)."""
        return self._http.json("PUT", f"/projects/{project_id}/compute-quota",
                               json={"priority": priority, **limits})

    def reset_quota(self, project_id: str) -> None:
        self._http.json("DELETE", f"/projects/{project_id}/compute-quota")


class TrainingRegistry(_Resource):
    """The optional container registry of a workspace, where agents push the environment images they build.

    Agents that build images (``MLFLOW_AGENT_BUILD_IMAGES=1``) then push each new image and other
    agents pull it by digest instead of building it again. Only workspace admins can change it;
    the password is never returned.
    """

    def get(self, workspace_id: str) -> dict[str, Any]:
        """``{configured, url, username, has_password, password_hint, updated_at}`` (``configured`` False when none)."""
        return dict(self._http.json("GET", f"/workspaces/{workspace_id}/training-registry") or {})

    def set(
        self, workspace_id: str, *, url: str, username: str, password: str | None = None
    ) -> dict[str, Any]:
        """Set the registry (``host[:port][/path]``, no scheme). Omit ``password`` to keep the stored one."""
        body: dict[str, Any] = {"url": url, "username": username}
        if password is not None:
            body["password"] = password
        return dict(self._http.json("PUT", f"/workspaces/{workspace_id}/training-registry", json=body) or {})

    def delete(self, workspace_id: str) -> None:
        """Stop pushing images (what was pushed stays in the registry)."""
        self._http.json("DELETE", f"/workspaces/{workspace_id}/training-registry")


class TrainingJobs(_Resource):
    """Your own training code, run on the workspace's compute agents."""

    def upload_code(
        self,
        workspace_id: str,
        path: str | os.PathLike[str],
        *,
        exclude: frozenset[str] | set[str] | None = None,
        timeout: float = 900.0,
    ) -> dict[str, Any]:
        """Upload a code folder (zipped here) or a ready ``.zip`` / ``.tar.gz``.

        Returns the bundle ``{id, filename, sha256, size_bytes, file_count,
        created_at}``; pass ``bundle_id=`` to :meth:`create`. Version-control
        folders, virtualenvs, caches and links are left out of a folder
        (``exclude`` replaces that list). At most 200 MB and 5000 files.
        """
        src = Path(path)
        if src.is_file() and not _is_archive(src.name):
            raise ValueError("upload a folder, a .zip or a .tar.gz archive")
        handle, size, filename = _open_upload(
            src,
            exclude=CODE_EXCLUDE if exclude is None else exclude,
            max_files=MAX_CODE_FILES,
            max_bytes=MAX_CODE_BYTES,
        )
        try:
            body = self._http.json(
                "PUT",
                f"/workspaces/{workspace_id}/training-code",
                params={"filename": filename},
                content=_body_from(handle, size),
                headers={"Content-Type": "application/octet-stream", "Content-Length": str(size)},
                timeout=timeout,
            )
        finally:
            handle.close()
        return dict(body or {})

    def create(
        self,
        workspace_id: str,
        *,
        project_id: str,
        name: str,
        command: str,
        source: Mapping[str, Any] | None = None,
        bundle_id: str | None = None,
        repository_id: str | None = None,
        ref: str | None = None,
        subdir: str | None = None,
        environment_id: str | None = None,
        inputs: Sequence[Mapping[str, Any]] | None = None,
        hyperparameters: Mapping[str, Any] | None = None,
        env: Mapping[str, str] | None = None,
        connection_ids: Sequence[str] | None = None,
        resources: Mapping[str, Any] | None = None,
        distribution: Mapping[str, Any] | None = None,
        agent_ids: Sequence[str] | None = None,
        max_retries: int | None = None,
        timeout_minutes: int | None = None,
        register: str | Mapping[str, Any] | None = None,
        compute: Mapping[str, Any] | None = None,
    ) -> TrainingJob:
        """Submit a training job (returns at once with ``status='queued'``).

        The code comes from ``source`` as the API takes it, or from the
        shorthands: ``bundle_id`` (from :meth:`upload_code`) or
        ``repository_id`` + ``ref`` (a linked Git repository), each with an
        optional ``subdir``.

        Parameters
        ----------
        command
            What runs in the code folder, e.g. ``python train.py --epochs 5``.
        inputs
            ``[{"name": "train", "kind": "dataset", "id": "..."}]``; each lands
            as ``<name>.csv`` in ``$MLFLOW_INPUT_DIR``.
        resources
            ``{"cpu", "memory_gb", "gpu_count", "gpu_type"}`` an agent must offer.
        distribution
            ``{"kind": "torchrun", "nodes": 2, "processes_per_node": 4,
            "master_port": 29500}``; omitted = one process on one node.
        agent_ids
            Pin the agents (one per node); omitted = the scheduler picks.
        compute
            Run on a managed compute pool instead:
            ``{"pool_id": "...", "spot": "never|prefer|require",
            "checkpoint": {"enabled": True, "interval_seconds": 300}}``. The job's
            code gets ``MLFLOW_CHECKPOINT_DIR`` and, after a preemption,
            ``MLFLOW_RESUME=1``.
        register
            A model name (or ``{"name", "description"}``): a package written to
            ``$MLFLOW_OUTPUT_DIR`` becomes a new version of that model.
        """
        if source is None:
            if bundle_id and repository_id:
                raise ValueError("give bundle_id or repository_id, not both")
            if bundle_id:
                source = {"kind": "upload", "bundle_id": bundle_id}
            elif repository_id:
                source = {"kind": "git", "repository_id": repository_id, "ref": ref}
            else:
                raise ValueError("give source=, bundle_id= or repository_id=")
            if subdir:
                source = {**source, "subdir": subdir}
        body: dict[str, Any] = {
            "project_id": project_id,
            "name": name,
            "source": dict(source),
            "command": command,
        }
        optional: dict[str, Any] = {
            "environment_id": environment_id,
            "inputs": [dict(i) for i in inputs] if inputs is not None else None,
            "hyperparameters": dict(hyperparameters) if hyperparameters is not None else None,
            "env": dict(env) if env is not None else None,
            "connection_ids": list(connection_ids) if connection_ids is not None else None,
            "resources": dict(resources) if resources is not None else None,
            "distribution": dict(distribution) if distribution is not None else None,
            "agent_ids": list(agent_ids) if agent_ids is not None else None,
            "compute": dict(compute) if compute is not None else None,
            "max_retries": max_retries,
            "timeout_minutes": timeout_minutes,
            "register": {"name": register} if isinstance(register, str) else (
                dict(register) if register is not None else None
            ),
        }
        body.update({k: v for k, v in optional.items() if v is not None})
        path = f"/workspaces/{workspace_id}/training-jobs"
        return TrainingJob.from_dict(self._http.json("POST", path, json=body))

    def list(
        self,
        workspace_id: str,
        *,
        project_id: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[TrainingJob]:
        """Jobs of a workspace, newest first (optionally one project / status)."""
        body = self._http.json(
            "GET",
            f"/workspaces/{workspace_id}/training-jobs",
            params={"project_id": project_id, "status": status, "limit": limit},
        )
        return [TrainingJob.from_dict(j) for j in _items(body)]

    def get(self, job_id: str) -> TrainingJob:
        return TrainingJob.from_dict(self._http.json("GET", f"/training-jobs/{job_id}"))

    def logs(self, job_id: str, *, after: int = 0, limit: int = 500) -> dict[str, Any]:
        """One page of log lines: ``{lines: [{seq, node, stream, text, at}], next, done}``.

        Pass the returned ``next`` as ``after`` to read on from there.
        """
        body = self._http.json(
            "GET", f"/training-jobs/{job_id}/logs", params={"after": after, "limit": limit}
        )
        return dict(body or {"lines": [], "next": after, "done": False})

    def follow_logs(
        self,
        job_id: str,
        *,
        after: int = 0,
        poll_interval: float = 2.0,
        timeout: float | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Yield log lines as they arrive until the job has finished and all are read.

        Raises :class:`~mlflow_es.errors.WaitTimeoutError` after ``timeout``
        seconds (``None`` waits for as long as the job runs).
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        cursor = after
        while True:
            page = self.logs(job_id, after=cursor)
            lines = list(page.get("lines") or [])
            yield from lines
            nxt = page.get("next")
            if isinstance(nxt, int) and nxt > cursor:
                cursor = nxt
            elif lines and isinstance(lines[-1].get("seq"), int):
                cursor = max(cursor, lines[-1]["seq"])
            if page.get("done") and not lines:
                return
            if lines:
                continue  # more may be waiting: read on without sleeping
            if deadline is not None and time.monotonic() >= deadline:
                raise WaitTimeoutError(f"logs of training job {job_id} still open after {timeout}s")
            self._http.sleep(poll_interval)

    def cancel(self, job_id: str) -> TrainingJob:
        """Stop every node of the job (a cancelled job is never retried)."""
        return TrainingJob.from_dict(self._http.json("POST", f"/training-jobs/{job_id}/cancel"))

    def retry(self, job_id: str) -> TrainingJob:
        """Submit the same job again; the new job's ``retry_of`` is the old id."""
        return TrainingJob.from_dict(self._http.json("POST", f"/training-jobs/{job_id}/retry"))

    def wait(
        self,
        job_id: str,
        *,
        timeout: float = 24 * 3600.0,
        poll_interval: float = 5.0,
        max_poll_interval: float = 60.0,
        backoff: float = 1.5,
        raise_on_failure: bool = True,
        on_poll: Callable[[TrainingJob], None] | None = None,
    ) -> TrainingJob:
        """Poll until the job is ``succeeded``, ``failed`` or ``cancelled``.

        Raises :class:`~mlflow_es.errors.TrainingJobFailedError` for a failed
        or cancelled job unless ``raise_on_failure=False``, and
        :class:`~mlflow_es.errors.WaitTimeoutError` after ``timeout`` seconds.
        """
        job = _poll(
            lambda: self.get(job_id),
            lambda j: j.is_terminal,
            timeout=timeout,
            poll_interval=poll_interval,
            max_poll_interval=max_poll_interval,
            backoff=backoff,
            sleep=self._http.sleep,
            what=f"training job {job_id}",
            on_poll=on_poll,
        )
        if raise_on_failure and not job.succeeded:
            raise TrainingJobFailedError(job)
        return job


class ModelPackages(_Resource):
    """Models in our package format: trained by a job or imported, served on your agents.

    The server never loads these files (they may hold pickles): a package is
    served and batch-scored on a workspace agent. An ONNX package can also
    become an ordinary server-side model with :meth:`server_model`.
    """

    def list(self, workspace_id: str) -> list[ModelPackage]:
        body = self._http.json("GET", f"/workspaces/{workspace_id}/model-packages")
        return [ModelPackage.from_dict(p) for p in _items(body)]

    def get(self, package_id: str) -> ModelPackage:
        return ModelPackage.from_dict(self._http.json("GET", f"/model-packages/{package_id}"))

    def import_file(
        self,
        workspace_id: str,
        path: str | os.PathLike[str],
        *,
        name: str,
        flavor: str | None = None,
        signature: Mapping[str, Any] | None = None,
        gpu: bool = False,
        register: bool = True,
        environment_id: str | None = None,
        timeout: float = 900.0,
    ) -> ModelPackage:
        """Import a model trained elsewhere.

        ``path`` is one model file (``.pkl``/``.joblib``, ``.pt``/``.pth``
        TorchScript, ``.keras``/``.h5``, ``.json``/``.ubj``, ``.txt``,
        ``.cbm``, ``.onnx``), an archive, or a folder (zipped here: a package
        written by :func:`mlflow_es.packages.save_package`, a SavedModel or a
        Hugging Face model folder). ``flavor`` may be left out for a package
        folder: its manifest says it. ``environment_id``: the environment the
        model is served in (else the agent's Python, or one built from the
        package's requirements).
        """
        src = Path(path)
        if flavor is None and src.is_dir():
            manifest = src / "mymlflow-package.json"
            if manifest.is_file():
                import json as _json

                flavor = str(_json.loads(manifest.read_text(encoding="utf-8")).get("flavor") or "")
        if not flavor:
            raise ValueError("flavor is required (sklearn, xgboost, lightgbm, catboost, pytorch, ...)")
        handle, size, filename = _open_upload(
            src, exclude=MODEL_EXCLUDE, max_files=MAX_CODE_FILES, max_bytes=2 * 1024**3
        )
        params: dict[str, Any] = {
            "name": name,
            "flavor": flavor,
            "filename": filename,
            "register": "true" if register else "false",
            "gpu": "true" if gpu else "false",
        }
        if environment_id:
            params["environment_id"] = environment_id
        if signature is not None:
            import json as _json

            params["signature"] = _json.dumps(dict(signature), separators=(",", ":"))
        try:
            body = self._http.json(
                "POST",
                f"/workspaces/{workspace_id}/model-packages/import",
                params=params,
                content=_body_from(handle, size),
                headers={"Content-Type": "application/octet-stream", "Content-Length": str(size)},
                timeout=timeout,
            )
        finally:
            handle.close()
        return ModelPackage.from_dict(body)

    def serve(
        self,
        package_id: str,
        *,
        agent_id: str | None = None,
        gpu: bool | None = None,
        environment_id: str | None = None,
    ) -> ModelPackage:
        """Start serving on a workspace agent (any suitable one unless ``agent_id``).

        The model runs in ``environment_id``, else in the package's own environment.
        """
        body: dict[str, Any] = {}
        if environment_id is not None:
            body["environment_id"] = environment_id
        if agent_id is not None:
            body["agent_id"] = agent_id
        if gpu is not None:
            body["gpu"] = bool(gpu)
        path = f"/model-packages/{package_id}/serve"
        return ModelPackage.from_dict(self._http.json("POST", path, json=body))

    def stop(self, package_id: str) -> ModelPackage:
        return ModelPackage.from_dict(self._http.json("POST", f"/model-packages/{package_id}/stop"))

    def delete(self, package_id: str) -> None:
        """Delete the package, its file and its registry version.

        Refused (409 ``model_package_in_use``) while served, deployed or in production.
        """
        self._http.json("DELETE", f"/model-packages/{package_id}")

    def predict(
        self, package_id: str, rows: Mapping[str, Any] | Sequence[Mapping[str, Any]]
    ) -> Prediction:
        """Score up to 1000 rows on the agent serving the package."""
        out = _rows(rows)
        if len(out) > 1000:
            raise ValueError("at most 1000 rows per prediction")
        path = f"/model-packages/{package_id}/predict"
        return Prediction.from_dict(self._http.json("POST", path, json={"rows": out}))

    def batch(
        self,
        package_id: str,
        input_id: str,
        *,
        input_kind: str = "dataset",
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        """Score a whole dataset on an agent; returns ``{job_id, status}``."""
        body: dict[str, Any] = {"input": {"kind": input_kind, "id": input_id}}
        if agent_id is not None:
            body["agent_id"] = agent_id
        return dict(self._http.json("POST", f"/model-packages/{package_id}/batch", json=body) or {})

    def batches(self, package_id: str) -> list[dict[str, Any]]:
        """Batch scorings of a package: ``[{job_id, status, rows, created_at, finished_at, error}]``."""
        return _items(self._http.json("GET", f"/model-packages/{package_id}/batches"))

    def download_batch(
        self, job_id: str, path: str | os.PathLike[str] | None = None
    ) -> bytes | Path:
        """The scored CSV: bytes, or streamed to ``path``."""
        route = f"/package-batches/{job_id}/download"
        if path is not None:
            return self._http.download_to(route, path)
        return self._http.download(route).content

    def server_model(
        self,
        package_id: str,
        *,
        name: str | None = None,
        input_columns: Sequence[str] | None = None,
        classes: Sequence[Any] | None = None,
        task: str | None = None,
    ) -> RegisteredModel:
        """ONNX packages only: make a model the server itself can deploy."""
        body: dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if input_columns is not None:
            body["input_columns"] = list(input_columns)
        if classes is not None:
            body["classes"] = list(classes)
        if task is not None:
            body["task"] = task
        path = f"/model-packages/{package_id}/server-model"
        return RegisteredModel.from_dict(self._http.json("POST", path, json=body))


# ------------------------------------------------------------ optimization


class Optimization(_Resource):
    """Hyperparameter optimization studies: search, early stopping, ask / report / tell.

    A study tunes one trained model (``source_trial_id``) on the server, or is *external*:
    you ask for candidates, run them anywhere (a script, a training job, a compute agent) and
    tell the result. :meth:`optimize` is that loop for a Python function.
    """

    def options(self, workspace_id: str, *, task: str = "classification") -> dict[str, Any]:
        return self._http.json("GET", f"/workspaces/{workspace_id}/optimization/options", params={"task": task})

    def defaults(self, run_id: str, trial_id: str) -> dict[str, Any]:
        """The model's default, editable search space."""
        return self._http.json("GET", f"/runs/{run_id}/trials/{trial_id}/optimization-defaults")

    def create(
        self,
        project_id: str,
        *,
        name: str | None = None,
        source_trial_id: str | None = None,
        space: Sequence[Mapping[str, Any]] | None = None,
        objectives: Sequence[Mapping[str, Any]] | None = None,
        constraints: Sequence[Mapping[str, Any]] | None = None,
        sampler: str | Mapping[str, Any] | None = None,
        pruner: str | Mapping[str, Any] | None = None,
        max_trials: int | None = None,
        timeout_s: int | None = None,
        parallelism: int | None = None,
        folds: int | None = None,
        resource: str | None = None,
        launcher: Mapping[str, Any] | None = None,
        start: bool = True,
    ) -> OptimizationStudy:
        spec: dict[str, Any] = {}
        for key, value in (
            ("space", space), ("objectives", objectives), ("constraints", constraints),
            ("sampler", sampler), ("pruner", pruner), ("resource", resource),
        ):
            if value is not None:
                spec[key] = value
        budget = {
            k: v for k, v in (("max_trials", max_trials), ("timeout_s", timeout_s), ("parallelism", parallelism))
            if v is not None
        }
        if budget:
            spec["budget"] = budget
        if folds is not None:
            spec["cv"] = {"folds": folds}
        body: dict[str, Any] = {"spec": spec, "start": start}
        if name:
            body["name"] = name
        if source_trial_id:
            body["source_trial_id"] = source_trial_id
        if launcher:
            body["launcher"] = dict(launcher)
        return OptimizationStudy.from_dict(
            self._http.json("POST", f"/projects/{project_id}/optimization-studies", json=body)
        )

    def get(self, study_id: str) -> OptimizationStudy:
        return OptimizationStudy.from_dict(self._http.json("GET", f"/optimization-studies/{study_id}"))

    def list(self, project_id: str, *, status: str | None = None, limit: int = 50) -> list[OptimizationStudy]:
        params: dict[str, Any] = {"limit": limit}
        if status:
            params["status"] = status
        body = self._http.json("GET", f"/projects/{project_id}/optimization-studies", params=params)
        return [OptimizationStudy.from_dict(x) for x in body["items"]]

    def trials(self, study_id: str, *, state: str | None = None) -> list[OptimizationTrial]:
        params = {"state": state} if state else None
        body = self._http.json("GET", f"/optimization-studies/{study_id}/trials", params=params)
        return [OptimizationTrial.from_dict(x) for x in body["items"]]

    def analysis(self, study_id: str) -> dict[str, Any]:
        """History, parameter importance, parallel coordinates, curves and the best / Pareto trials."""
        return self._http.json("GET", f"/optimization-studies/{study_id}/analysis")

    def best(self, study_id: str) -> list[OptimizationTrial]:
        """The best trial, or the Pareto front when the study has several goals."""
        return [OptimizationTrial.from_dict(x) for x in self.get(study_id).raw.get("best_trials") or []]

    def importance(self, study_id: str) -> dict[str, float]:
        return dict(self.analysis(study_id).get("importance") or {})

    def cancel(self, study_id: str) -> OptimizationStudy:
        return OptimizationStudy.from_dict(self._http.json("POST", f"/optimization-studies/{study_id}/cancel"))

    def resume(
        self, study_id: str, *, max_trials: int | None = None, timeout_s: int | None = None
    ) -> OptimizationStudy:
        body = {k: v for k, v in (("max_trials", max_trials), ("timeout_s", timeout_s)) if v is not None}
        return OptimizationStudy.from_dict(
            self._http.json("POST", f"/optimization-studies/{study_id}/resume", json=body)
        )

    def delete(self, study_id: str) -> None:
        self._http.request("DELETE", f"/optimization-studies/{study_id}")

    def train_best(self, study_id: str, *, trial_number: int | None = None) -> dict[str, Any]:
        """Fit the best configuration as a new trial of the source run."""
        body = {} if trial_number is None else {"trial_number": trial_number}
        return self._http.json("POST", f"/optimization-studies/{study_id}/train-best", json=body)

    # ask / report / tell

    def ask(self, study_id: str, *, worker: str | None = None) -> OptimizationTrial | None:
        """The next candidate, or ``None`` when the study has nothing left to run."""
        body = self._http.json("POST", f"/optimization-studies/{study_id}/ask", json={"worker": worker})
        return OptimizationTrial.from_dict(body["trial"]) if body.get("trial") else None

    def report(self, trial_id: str, step: int, value: float) -> bool:
        """Store an intermediate value; ``True`` means stop this trial and tell it ``pruned``."""
        body = self._http.json("POST", f"/optimization-trials/{trial_id}/report", json={"step": step, "value": value})
        return bool(body["should_prune"])

    def tell(
        self,
        trial_id: str,
        values: float | Sequence[float] | None = None,
        *,
        state: str = "complete",
        metrics: Mapping[str, float] | None = None,
        error: str | None = None,
    ) -> OptimizationTrial:
        body: dict[str, Any] = {"state": state}
        if values is not None:
            body["values"] = values if isinstance(values, (int, float)) else list(values)
        if metrics:
            body["metrics"] = dict(metrics)
        if error:
            body["error"] = error
        return OptimizationTrial.from_dict(self._http.json("POST", f"/optimization-trials/{trial_id}/tell", json=body))

    def optimize(
        self,
        study_id: str,
        fn: Callable[[dict[str, Any], Callable[[int, float], bool]], Any],
        *,
        n_trials: int | None = None,
        worker: str | None = None,
    ) -> int:
        """Run ``fn(params, report)`` for candidates of an external study until it stops.

        ``fn`` returns the value (or a list of values for several goals), or
        ``(values, metrics_dict)``. Call ``report(step, value)`` inside it to report progress;
        when it returns ``True``, raise :class:`TrialPruned` (or just return). Run several copies
        of this loop, on different machines, to evaluate in parallel. Returns the trials run.
        """
        done = 0
        while n_trials is None or done < n_trials:
            trial = self.ask(study_id, worker=worker)
            if trial is None:
                break
            done += 1

            def report(step: int, value: float, _id: str = trial.id) -> bool:
                return self.report(_id, step, value)

            try:
                out = fn(dict(trial.params), report)
            except TrialPruned:
                self.tell(trial.id, state="pruned")
                continue
            except Exception as exc:  # noqa: BLE001 - one bad candidate does not end the study
                self.tell(trial.id, state="fail", error=f"{type(exc).__name__}: {exc}"[:300])
                continue
            metrics = None
            if isinstance(out, tuple) and len(out) == 2 and isinstance(out[1], Mapping):
                out, metrics = out
            self.tell(trial.id, out, metrics=metrics)
        return done


class TrialPruned(Exception):
    """Raise inside an :meth:`Optimization.optimize` function to stop a trial as pruned."""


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


# ---------------------------------------------------------------- notebooks


class Notebooks(_Resource):
    """Notebook servers (real Jupyter on your compute agents), versions, jobs and git sync.

    Servers run on a compute agent of the workspace, never on the API host. Starting one needs an
    interactive session (``Client.login`` / a browser sign-in), not an API key: a kernel's own key
    cannot start servers.
    """

    # ---- servers

    def sizes(self, workspace_id: str, *, agent_id: str | None = None) -> dict[str, Any]:
        """CPU / RAM / GPU sizes with ``available`` and a ``reason`` code when not."""
        return self._http.json(
            "GET", f"/workspaces/{workspace_id}/notebook-servers/sizes", params={"agent_id": agent_id}
        )

    def usage(self, workspace_id: str) -> dict[str, Any]:
        """Servers, server hours and job runs used against the limits."""
        return self._http.json("GET", f"/workspaces/{workspace_id}/notebook-servers/usage")

    def list_servers(self, workspace_id: str, *, all: bool = False) -> list[NotebookServer]:
        rows = self._http.json(
            "GET", f"/workspaces/{workspace_id}/notebook-servers", params={"all": "true" if all else None}
        )
        return [NotebookServer.from_dict(r) for r in rows]

    def start_server(
        self,
        workspace_id: str,
        *,
        size: str = "small",
        flavor: str = "jupyterlab",
        agent_id: str | None = None,
        idle_timeout_seconds: int | None = None,
        access: str = "full",
        name: str | None = None,
        env: Mapping[str, str] | None = None,
        ssh_public_keys: Sequence[str] | None = None,
        wait: bool = False,
        timeout: float = 600.0,
    ) -> NotebookServer:
        """Start your server. ``access="read_only"`` gives the kernel a read-only API key.

        ``ssh_public_keys`` (up to 5 OpenSSH public key lines) turns SSH on: VS Code
        Remote-SSH and ``mymlflow ssh`` can then log in with the matching private key.
        """
        body: dict[str, Any] = {"size": size, "flavor": flavor, "access": access}
        for k, v in (
            ("agent_id", agent_id),
            ("idle_timeout_seconds", idle_timeout_seconds),
            ("name", name),
            ("env", dict(env) if env else None),
            ("ssh_public_keys", list(ssh_public_keys) if ssh_public_keys else None),
        ):
            if v is not None:
                body[k] = v
        srv = NotebookServer.from_dict(
            self._http.json("POST", f"/workspaces/{workspace_id}/notebook-servers", json=body)
        )
        return self.wait_running(srv.id, timeout=timeout) if wait else srv

    def get_server(self, server_id: str) -> NotebookServer:
        return NotebookServer.from_dict(self._http.json("GET", f"/notebook-servers/{server_id}"))

    def stop_server(self, server_id: str) -> NotebookServer:
        """Stop it; the home volume is kept for the next start."""
        return NotebookServer.from_dict(self._http.json("DELETE", f"/notebook-servers/{server_id}"))

    def open_server(self, server_id: str) -> dict[str, Any]:
        """``{"url", "expires_in"}``: load the URL in a browser within a minute."""
        return self._http.json("POST", f"/notebook-servers/{server_id}/open")

    def connect(self, server_id: str) -> dict[str, Any]:
        """How an IDE reaches the server: ``vscode`` (browser), ``ssh`` (alias, ssh_config, proxy command)."""
        return dict(self._http.json("GET", f"/notebook-servers/{server_id}/connect") or {})

    def ssh_ticket(self, server_id: str) -> dict[str, Any]:
        """``{"ticket", "expires_in", "path"}``: opens the SSH WebSocket once, within a minute."""
        return dict(self._http.json("POST", f"/notebook-servers/{server_id}/ssh-ticket") or {})

    def wait_running(
        self,
        server_id: str,
        *,
        timeout: float = 600.0,
        poll_interval: float = 2.0,
        max_poll_interval: float = 10.0,
    ) -> NotebookServer:
        """Poll until ``running``; raises when it ends as ``failed`` / ``stopped``."""
        srv = _poll(
            lambda: self.get_server(server_id),
            lambda s: s.is_running or s.is_terminal,
            timeout=timeout,
            poll_interval=poll_interval,
            max_poll_interval=max_poll_interval,
            backoff=1.5,
            sleep=self._http.sleep,
            what=f"notebook server {server_id}",
        )
        if not srv.is_running:
            raise MlflowEsError(f"notebook server {server_id} is {srv.status}: {srv.error or srv.stop_reason}")
        return srv

    # ---- versions

    def versions(self, notebook_id: str) -> list[NotebookVersion]:
        rows = self._http.json("GET", f"/notebooks/{notebook_id}/versions")
        return [NotebookVersion.from_dict(r) for r in rows]

    def get_version(self, notebook_id: str, version: int) -> dict[str, Any]:
        """The version's metadata plus its ``content`` (the .ipynb JSON)."""
        return self._http.json("GET", f"/notebooks/{notebook_id}/versions/{version}")

    def restore_version(self, notebook_id: str, version: int) -> dict[str, Any]:
        return self._http.json("POST", f"/notebooks/{notebook_id}/versions/{version}/restore")

    def diff_versions(self, notebook_id: str, a: int, b: int) -> dict[str, Any]:
        """Cell-level changes from version ``a`` to ``b``."""
        return self._http.json("GET", f"/notebooks/{notebook_id}/versions/{a}/diff/{b}")

    def save(self, notebook_id: str, content: Mapping[str, Any], *, message: str | None = None) -> dict[str, Any]:
        """Save ``.ipynb`` JSON as a new version."""
        body: dict[str, Any] = {"content": dict(content)}
        if message:
            body["message"] = message
        return self._http.json("PUT", f"/notebooks/{notebook_id}/content", json=body)

    # ---- parameters, runs (jobs)

    def parameters(self, notebook_id: str) -> dict[str, Any]:
        """The ``parameters`` cell as ``{name: {type, default}}``."""
        return self._http.json("GET", f"/notebooks/{notebook_id}/parameters")["parameters"]

    def submit_run(
        self,
        notebook_id: str,
        *,
        parameters: Mapping[str, Any] | None = None,
        version: int | None = None,
        agent_id: str | None = None,
        wait: bool = False,
        timeout: float = 3600.0,
    ) -> NotebookRun:
        """Queue a parameterised run on a compute agent; the executed notebook is stored."""
        body: dict[str, Any] = {"parameters": dict(parameters or {})}
        if version is not None:
            body["version"] = version
        if agent_id is not None:
            body["agent_id"] = agent_id
        run = NotebookRun.from_dict(self._http.json("POST", f"/notebooks/{notebook_id}/runs", json=body))
        return self.wait_run(run.id, timeout=timeout) if wait else run

    def list_runs(self, notebook_id: str) -> list[NotebookRun]:
        return [NotebookRun.from_dict(r) for r in self._http.json("GET", f"/notebooks/{notebook_id}/runs")]

    def get_run(self, run_id: str) -> NotebookRun:
        return NotebookRun.from_dict(self._http.json("GET", f"/notebook-runs/{run_id}"))

    def cancel_run(self, run_id: str) -> NotebookRun:
        return NotebookRun.from_dict(self._http.json("POST", f"/notebook-runs/{run_id}/cancel"))

    def run_output(self, run_id: str) -> bytes:
        """The executed ``.ipynb`` of a finished run."""
        return self._http.request("GET", f"/notebook-runs/{run_id}/output").content

    def wait_run(
        self,
        run_id: str,
        *,
        timeout: float = 3600.0,
        poll_interval: float = 2.0,
        max_poll_interval: float = 30.0,
        raise_on_failure: bool = True,
    ) -> NotebookRun:
        run = _poll(
            lambda: self.get_run(run_id),
            lambda r: r.is_terminal,
            timeout=timeout,
            poll_interval=poll_interval,
            max_poll_interval=max_poll_interval,
            backoff=1.5,
            sleep=self._http.sleep,
            what=f"notebook run {run_id}",
        )
        if raise_on_failure and not run.succeeded:
            raise RunFailedError(run)
        return run

    def schedule(
        self,
        workspace_id: str,
        notebook_id: str,
        *,
        interval_seconds: int | None = None,
        cron: str | None = None,
        parameters: Mapping[str, Any] | None = None,
        version: int | None = None,
        agent_id: str | None = None,
        enabled: bool = True,
    ) -> dict[str, Any]:
        """Run the notebook on a schedule (``kind="notebook_run"`` of the schedules API; UTC cron)."""
        if (interval_seconds is None) == (cron is None):
            raise ValueError("pass exactly one of interval_seconds or cron")
        spec: dict[str, Any] = {"parameters": dict(parameters or {})}
        if version is not None:
            spec["version"] = version
        if agent_id is not None:
            spec["agent_id"] = agent_id
        body = {
            "kind": "notebook_run",
            "target_id": notebook_id,
            "schedule": {"interval_seconds": interval_seconds} if cron is None else {"cron": cron},
            "spec": spec,
            "enabled": enabled,
        }
        return self._http.json("POST", f"/workspaces/{workspace_id}/schedules", json=body)

    # ---- pipeline step, export, git

    def pipeline_step(self, notebook_id: str) -> dict[str, Any]:
        """The notebook as a declarative pipeline step (``kind: "notebook"``)."""
        return self._http.json("GET", f"/notebooks/{notebook_id}/pipeline-step")

    def export_script(self, notebook_id: str) -> str:
        return self._http.request("GET", f"/notebooks/{notebook_id}/export.py").text

    def git_push(
        self, notebook_id: str, *, message: str | None = None, strip_outputs: bool = True
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"strip_outputs": strip_outputs}
        if message:
            body["message"] = message
        return self._http.json("POST", f"/notebooks/{notebook_id}/git/push", json=body)

    def git_pull(self, notebook_id: str) -> dict[str, Any]:
        """Import the repository's copy as a new version."""
        return self._http.json("POST", f"/notebooks/{notebook_id}/git/pull")

    # ---- browser notebooks

    def lite_key(self, workspace_id: str) -> dict[str, Any]:
        """A short-lived read + tracking key for ``mlflow_es_lite.connect`` (needs a session)."""
        return self._http.json("POST", f"/workspaces/{workspace_id}/notebook-lite-key")


class DeployTargets(_Resource):
    """Deploy where you run: connections to Kubernetes, SageMaker, Azure ML, Vertex AI and
    Cloud Run, the models deployed to them (revisions, traffic, rollback, autoscaling),
    GPU pools, serving runtimes applied to Kubernetes, and edge export."""

    # ------------------------------------------------------------ connections

    def list(self, workspace_id: str) -> dict[str, Any]:
        """``{items, limits, kinds}`` of the workspace's deploy targets."""
        return dict(self._http.json("GET", f"/workspaces/{workspace_id}/deploy-targets") or {"items": []})

    def create(
        self,
        workspace_id: str,
        name: str,
        kind: str,
        config: Mapping[str, Any],
        credentials: Mapping[str, Any] | str,
    ) -> dict[str, Any]:
        """Connect a target (admins). ``kind``: kubernetes, sagemaker, azureml, vertex, cloudrun.
        ``credentials`` are sealed server-side; ``"ambient"`` uses the server's own identity
        when the operator allowed it."""
        body = {"name": name, "kind": kind, "config": dict(config), "credentials": credentials}
        path = f"/workspaces/{workspace_id}/deploy-targets"
        return dict(self._http.json("POST", path, json=body) or {})

    def get(self, target_id: str) -> dict[str, Any]:
        return dict(self._http.json("GET", f"/deploy-targets/{target_id}") or {})

    def update(self, target_id: str, **fields: Any) -> dict[str, Any]:
        """Change ``name``, ``config`` or replace ``credentials``."""
        return dict(self._http.json("PATCH", f"/deploy-targets/{target_id}", json=dict(fields)) or {})

    def delete(self, target_id: str) -> None:
        self._http.request("DELETE", f"/deploy-targets/{target_id}")

    def test(self, target_id: str) -> dict[str, Any]:
        """Call the platform with the stored credentials: ``{ok, detail, identity}``."""
        return dict(self._http.json("POST", f"/deploy-targets/{target_id}/test") or {})

    # ------------------------------------------------------------ deployments

    def list_deployments(self, target_id: str) -> dict[str, Any]:
        return dict(self._http.json("GET", f"/deploy-targets/{target_id}/deployments") or {"items": []})

    def list_workspace_deployments(self, workspace_id: str) -> dict[str, Any]:
        path = f"/workspaces/{workspace_id}/target-deployments"
        return dict(self._http.json("GET", path) or {"items": []})

    def deploy(self, target_id: str, name: str, **settings: Any) -> dict[str, Any]:
        """Deploy to a target. ``settings``: ``engine`` (kit, vllm, image), ``image``,
        ``registered_model_version_id`` or ``trial_id``, ``env``, ``resources``, ``autoscale``,
        ``gpu_pool_id``, ``vllm``, ``monitor``, ``emergency_override``."""
        body = {"name": name, **settings}
        return dict(self._http.json("POST", f"/deploy-targets/{target_id}/deployments", json=body) or {})

    def get_deployment(self, deployment_id: str) -> dict[str, Any]:
        return dict(self._http.json("GET", f"/target-deployments/{deployment_id}") or {})

    def sync(self, deployment_id: str) -> dict[str, Any]:
        """Read the state, URL and traffic from the target now."""
        return dict(self._http.json("POST", f"/target-deployments/{deployment_id}/sync") or {})

    def add_revision(self, deployment_id: str, *, traffic_percent: int = 100, **settings: Any) -> dict[str, Any]:
        """A new revision; ``traffic_percent`` below 100 makes it a canary."""
        body = {"traffic_percent": traffic_percent, **settings}
        path = f"/target-deployments/{deployment_id}/revisions"
        return dict(self._http.json("POST", path, json=body) or {})

    def set_traffic(self, deployment_id: str, traffic: Mapping[str, int], **extra: Any) -> dict[str, Any]:
        """``{revision_id: percent}`` adding up to 100."""
        body = {"traffic": dict(traffic), **extra}
        return dict(self._http.json("PUT", f"/target-deployments/{deployment_id}/traffic", json=body) or {})

    def rollback(self, deployment_id: str, to_revision_id: str | None = None) -> dict[str, Any]:
        body = {"to_revision_id": to_revision_id} if to_revision_id else {}
        return dict(self._http.json("POST", f"/target-deployments/{deployment_id}/rollback", json=body) or {})

    def scaling(
        self,
        deployment_id: str,
        *,
        autoscale: Mapping[str, Any] | None = None,
        resources: Mapping[str, Any] | None = None,
        gpu_pool_id: str | None = None,
    ) -> dict[str, Any]:
        """Change autoscaling and/or resources; the platform applies them to the target."""
        body: dict[str, Any] = {}
        if autoscale is not None:
            body["autoscale"] = dict(autoscale)
        if resources is not None:
            body["resources"] = dict(resources)
        if gpu_pool_id is not None:
            body["gpu_pool_id"] = gpu_pool_id
        return dict(self._http.json("PATCH", f"/target-deployments/{deployment_id}/scaling", json=body) or {})

    def delete_deployment(self, deployment_id: str, *, forget: bool = False) -> None:
        """Remove the endpoint on the target (``forget=True`` drops only the record)."""
        self._http.request(
            "DELETE", f"/target-deployments/{deployment_id}", params={"forget": "true"} if forget else None
        )

    def wait_ready(
        self, deployment_id: str, *, timeout: float = 1800.0, poll_interval: float = 10.0
    ) -> dict[str, Any]:
        """Poll until the deployment is ``ready``; raises ``MlflowEsError`` on ``failed``."""

        def done(d: Any) -> bool:
            if d.get("state") == "failed":
                raise MlflowEsError(str(d.get("state_detail") or "deployment failed"))
            return d.get("state") == "ready"

        return _poll(
            lambda: self.get_deployment(deployment_id),
            done,
            timeout=timeout,
            poll_interval=poll_interval,
            max_poll_interval=60.0,
            backoff=1.5,
            sleep=self._http.sleep,
            what=f"deployment {deployment_id}",
        )

    # ------------------------------------------------------------ GPU pools + runtimes

    def list_gpu_pools(self, workspace_id: str) -> dict[str, Any]:
        return dict(self._http.json("GET", f"/workspaces/{workspace_id}/gpu-pools") or {"items": []})

    def create_gpu_pool(
        self, workspace_id: str, name: str, accelerator: str, gpu_capacity: int, node_selector: Mapping[str, str] | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"name": name, "accelerator": accelerator, "gpu_capacity": gpu_capacity}
        if node_selector:
            body["node_selector"] = dict(node_selector)
        return dict(self._http.json("POST", f"/workspaces/{workspace_id}/gpu-pools", json=body) or {})

    def update_gpu_pool(self, pool_id: str, **fields: Any) -> dict[str, Any]:
        return dict(self._http.json("PATCH", f"/gpu-pools/{pool_id}", json=dict(fields)) or {})

    def delete_gpu_pool(self, pool_id: str) -> None:
        self._http.request("DELETE", f"/gpu-pools/{pool_id}")

    def apply_runtime(self, runtime_id: str, target_id: str, image: str | None = None) -> dict[str, Any]:
        """Apply a serving runtime's manifests to a Kubernetes target."""
        body: dict[str, Any] = {"target_id": target_id}
        if image:
            body["image"] = image
        return dict(self._http.json("POST", f"/serving-runtimes/{runtime_id}/apply-to-target", json=body) or {})

    def runtime_llm(self, runtime_id: str) -> dict[str, Any]:
        """Gateway provider settings of a vLLM runtime."""
        return dict(self._http.json("GET", f"/serving-runtimes/{runtime_id}/llm") or {})

    # ------------------------------------------------------------ edge export

    def edge_preview(self, run_id: str, trial_id: str, quantization: str = "dynamic_int8") -> dict[str, Any]:
        """Size before/after quantization and how the quantized model agrees with the original."""
        path = f"/runs/{run_id}/trials/{trial_id}/edge-export/preview"
        return dict(self._http.json("GET", path, params={"quantization": quantization}) or {})

    def edge_export(
        self,
        run_id: str,
        trial_id: str,
        *,
        quantization: str = "dynamic_int8",
        ort_format: bool = False,
        accept_mismatch: bool = False,
    ) -> bytes:
        """The edge bundle (zip bytes)."""
        params = {
            "quantization": quantization,
            "ort_format": "true" if ort_format else "false",
            "accept_mismatch": "true" if accept_mismatch else "false",
        }
        return self._http.download(f"/runs/{run_id}/trials/{trial_id}/edge-export", params=params).content

    # ------------------------------------------------------------ monitoring by model reference

    def register_external(
        self,
        workspace_id: str,
        name: str,
        platform: str,
        *,
        trial_id: str | None = None,
        model_ref: Mapping[str, Any] | None = None,
        url: str | None = None,
    ) -> dict[str, Any]:
        """Register a model hosted elsewhere for monitoring: a platform ``trial_id`` or a
        ``model_ref`` (name, version, uri, framework, task, target, columns). The ingestion
        key is in the answer once."""
        body: dict[str, Any] = {"name": name, "platform": platform}
        if trial_id:
            body["trial_id"] = trial_id
        if model_ref is not None:
            body["model_ref"] = dict(model_ref)
        if url:
            body["url"] = url
        path = f"/workspaces/{workspace_id}/external-deployments"
        return dict(self._http.json("POST", path, json=body) or {})
class Scale(_Resource):
    """Data that does not fit in memory: partitioned copies, samples and partitioned batch scoring.

    Large datasets are plain dicts as the API returns them (``id``, ``status``,
    ``rows``, ``partitions``, ``memory`` ...). Long jobs answer 202; poll
    :meth:`dataset` until ``status`` is ``ready`` or ``failed``.
    """

    def limits(self, workspace_id: str) -> dict[str, Any]:
        """Row caps, memory budget, installed engines and execution backends."""
        return self._http.json("GET", f"/workspaces/{workspace_id}/scale/limits")

    def source(self, data_source_id: str) -> dict[str, Any]:
        """Large-data facts of a data source: its active copy and memory estimate."""
        return self._http.json("GET", f"/data-sources/{data_source_id}/scale")

    def materialize(
        self,
        data_source_id: str,
        *,
        columns: Sequence[str] | None = None,
        filters: Sequence[Mapping[str, Any]] | None = None,
        on_cap: str = "fail",
    ) -> dict[str, Any]:
        """Stream a source into partitioned Parquet (filters run in the database)."""
        body = {"columns": list(columns or []), "filters": [dict(f) for f in filters or []], "on_cap": on_cap}
        return self._http.json("POST", f"/data-sources/{data_source_id}/scale/materialize", json=body)

    def dataset(self, dataset_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/scale-datasets/{dataset_id}")

    def delete(self, dataset_id: str) -> None:
        self._http.json("DELETE", f"/scale-datasets/{dataset_id}")

    def profile(self, dataset_id: str, *, refresh: bool = False) -> dict[str, Any]:
        """Column statistics computed partition by partition."""
        return self._http.json(
            "GET", f"/scale-datasets/{dataset_id}/profile", params={"refresh": refresh}, timeout=600.0
        )

    def sample_preview(
        self,
        dataset_id: str,
        *,
        strategy: str = "auto",
        rows: int | None = None,
        task: str | None = None,
        target: str | None = None,
        time_column: str | None = None,
    ) -> dict[str, Any]:
        """How a training sample would be drawn (strategy, size, class mix)."""
        body = {
            "strategy": strategy,
            "rows": rows,
            "task": task,
            "target": target,
            "time_column": time_column,
        }
        return self._http.json("POST", f"/scale-datasets/{dataset_id}/sample-preview", json=body)

    def run(self, run_id: str) -> dict[str, Any]:
        """What a run trained on: sample vs all rows, algorithms that can refit on all rows."""
        return self._http.json("GET", f"/runs/{run_id}/scale")

    def full_fit(self, run_id: str, trial_id: str, *, epochs: int | None = None) -> dict[str, Any]:
        """Refit a trial's algorithm on every row (a new ``full_data`` trial)."""
        body = {"epochs": epochs} if epochs else {}
        return self._http.json("POST", f"/runs/{run_id}/trials/{trial_id}/full-fit", json=body)

    def batch(
        self,
        deployment_id: str,
        *,
        scale_dataset_id: str | None = None,
        data_source_id: str | None = None,
        backend: str = "auto",
        partition_rows: int | None = None,
    ) -> dict[str, Any]:
        """Score a large dataset in partitions (202); follow it with :meth:`partitions`."""
        body = {
            "scale_dataset_id": scale_dataset_id,
            "data_source_id": data_source_id,
            "backend": backend,
            "partition_rows": partition_rows,
        }
        return self._http.json("POST", f"/deployments/{deployment_id}/batch/partitioned", json=body)

    def partitions(self, batch_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/batch-jobs/{batch_id}/partitions")

    def resume(self, batch_id: str) -> dict[str, Any]:
        """Re-queue failed and stalled partitions; finished ones are kept."""
        return self._http.json("POST", f"/batch-jobs/{batch_id}/resume")


class Integrations(_Resource):
    """Cloud buckets, Databricks and the Hugging Face / Weights & Biases hubs of a workspace."""

    def connections(self, workspace_id: str) -> list[dict[str, Any]]:
        """Connections of a workspace (the secret is never included)."""
        body = self._http.json("GET", f"/workspaces/{workspace_id}/connections")
        return body if isinstance(body, list) else []

    def browse(
        self, workspace_id: str, connection_id: str, path: str = "", *, cursor: str | None = None, limit: int = 200
    ) -> dict[str, Any]:
        """One level of a bucket (folders and files) or of a Databricks Unity Catalog."""
        params: dict[str, Any] = {"path": path, "limit": limit}
        if cursor:
            params["cursor"] = cursor
        return self._http.json(
            "GET", f"/workspaces/{workspace_id}/connections/{connection_id}/browse", params=params
        )

    def export_to_bucket(
        self,
        workspace_id: str,
        connection_id: str,
        *,
        source_type: str,
        source_id: str,
        path: str,
        format: str = "onnx",
    ) -> dict[str, Any]:
        """Write a batch-prediction output (``batch_prediction``) or a model export (``model_version``)."""
        body = {"source_type": source_type, "source_id": source_id, "path": path, "format": format}
        return self._http.json(
            "POST", f"/workspaces/{workspace_id}/connections/{connection_id}/export", json=body
        )

    def huggingface_preview(
        self, workspace_id: str, repo_id: str, *, kind: str = "dataset", connection_id: str | None = None
    ) -> dict[str, Any]:
        body = {"repo_id": repo_id, "kind": kind, "connection_id": connection_id}
        return self._http.json(
            "POST", f"/workspaces/{workspace_id}/integrations/huggingface/preview", json=body
        )

    def import_huggingface_dataset(
        self, workspace_id: str, repo_id: str, *, accept_license: bool = False, **options: Any
    ) -> dict[str, Any]:
        body = {"repo_id": repo_id, "accept_license": accept_license, **options}
        return self._http.json(
            "POST", f"/workspaces/{workspace_id}/integrations/huggingface/datasets/import", json=body
        )

    def import_huggingface_model(
        self, workspace_id: str, repo_id: str, *, accept_license: bool = False, **options: Any
    ) -> dict[str, Any]:
        body = {"repo_id": repo_id, "accept_license": accept_license, **options}
        return self._http.json(
            "POST", f"/workspaces/{workspace_id}/integrations/huggingface/models/import", json=body
        )

    def push_model_to_huggingface(self, workspace_id: str, **body: Any) -> dict[str, Any]:
        """Needs ``connection_id``, ``version_id``, ``repo_id`` and ``license``."""
        return self._http.json(
            "POST", f"/workspaces/{workspace_id}/integrations/huggingface/models/push", json=body
        )

    def import_wandb_runs(self, workspace_id: str, **body: Any) -> dict[str, Any]:
        """Needs ``connection_id``, ``entity``, ``project`` and ``project_id``."""
        return self._http.json("POST", f"/workspaces/{workspace_id}/integrations/wandb/import", json=body)

    def export_run(self, workspace_id: str, run_id: str, **body: Any) -> dict[str, Any]:
        """Send a run to W&B or Comet; needs ``connection_id`` and ``project``."""
        return self._http.json(
            "POST", f"/workspaces/{workspace_id}/integrations/runs/{run_id}/export", json=body
        )


# ---------------------------------------------------------------- AutoML


class Automl(_Resource):
    """AutoML run insights: leaderboard columns, search log, blueprint, compare, challenger."""

    def limits(
        self, experiment_id: str | None = None, *, workspace_id: str | None = None
    ) -> dict[str, Any]:
        """Modes, the account caps on models and minutes, and the search shape."""
        params = {
            k: v for k, v in (("experiment_id", experiment_id), ("workspace_id", workspace_id)) if v
        } or None
        return self._http.json("GET", "/automl/limits", params=params)

    def insights(self, run_id: str, *, metric: str | None = None) -> dict[str, Any]:
        """Cross-validation vs holdout, time, latency, size, frontiers and recommendations."""
        params = {"metric": metric} if metric else None
        return self._http.json("GET", f"/runs/{run_id}/automl/insights", params=params)

    def log(self, run_id: str) -> dict[str, Any]:
        """What the search tried, per stage, and why each candidate stopped."""
        return self._http.json("GET", f"/runs/{run_id}/automl/log")

    def compare(self, run_id: str, trial_ids: Sequence[str]) -> dict[str, Any]:
        """Two to six trials side by side."""
        params = {"trial_ids": ",".join(trial_ids)}
        return self._http.json("GET", f"/runs/{run_id}/automl/compare", params=params)

    def blueprint(self, run_id: str, trial_id: str) -> dict[str, Any]:
        """The trained pipeline as a graph of steps."""
        return self._http.json("GET", f"/runs/{run_id}/trials/{trial_id}/blueprint")

    def challenger(
        self,
        run_id: str,
        trial_id: str,
        deployment_id: str,
        *,
        mode: str = "shadow",
        split_percent: int | None = None,
        name: str | None = None,
        label: str | None = None,
    ) -> dict[str, Any]:
        """Promote the trial if needed and add it as a challenger of a deployment."""
        body: dict[str, Any] = {"deployment_id": deployment_id, "mode": mode}
        if split_percent is not None:
            body["split_percent"] = split_percent
        if name:
            body["name"] = name
        if label:
            body["label"] = label
        return self._http.json("POST", f"/runs/{run_id}/trials/{trial_id}/challenger", json=body)

    def autodoc(
        self, run_id: str, trial_id: str, *, format: str = "html", lang: str = "en"
    ) -> bytes:
        """Technical documentation of a model as ``html``, ``pdf`` or ``docx`` (file bytes)."""
        params = {"format": format, "lang": lang}
        return self._http.download(
            f"/runs/{run_id}/trials/{trial_id}/autodoc", params=params
        ).content

    def training_notebook(self, run_id: str, trial_id: str) -> bytes:
        """A ``.ipynb`` that retrains the chosen model with the engine API (file bytes)."""
        return self._http.download(f"/runs/{run_id}/trials/{trial_id}/export/training_notebook").content

    def autodoc_template(self, workspace_id: str) -> dict[str, Any]:
        """The workspace's documentation template (sections, texts, whether it has a logo)."""
        return self._http.json("GET", f"/workspaces/{workspace_id}/autodoc-template")

    def set_autodoc_template(
        self,
        workspace_id: str,
        *,
        sections: Sequence[str],
        title: str = "",
        header_text: str = "",
        footer_text: str = "",
        logo_png_b64: str | None = None,
    ) -> dict[str, Any]:
        """Save the template (workspace admins). ``logo_png_b64``: None keeps it, ``""`` removes it."""
        body: dict[str, Any] = {
            "sections": list(sections),
            "title": title,
            "header_text": header_text,
            "footer_text": footer_text,
        }
        if logo_png_b64 is not None:
            body["logo_png_b64"] = logo_png_b64
        return self._http.json("PUT", f"/workspaces/{workspace_id}/autodoc-template", json=body)


# ----------------------------------------------------- registry governance


class Governance(_Resource):
    """Aliases, promotion across workspaces and installations, CI status, column lineage,
    OpenLineage, catalog sync, audit streams and comments on models and deployments."""

    # --- aliases
    def aliases(self, model_id: str) -> list[dict[str, Any]]:
        """Aliases (``champion``...) of a registered model and the version each points at."""
        return list(self._http.json("GET", f"/registered-models/{model_id}/aliases") or [])

    def set_alias(
        self, model_id: str, alias: str, *, version: int | None = None, version_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Create the alias or move it to ``version`` (number) or ``version_id``."""
        body = {"version": version, "version_id": version_id}
        return self._http.json("PUT", f"/registered-models/{model_id}/aliases/{alias}", json=body)

    def delete_alias(self, model_id: str, alias: str) -> list[dict[str, Any]]:
        return self._http.json("DELETE", f"/registered-models/{model_id}/aliases/{alias}")

    def event_names(self) -> dict[str, Any]:
        """Registry events a webhook or a CI link can listen to."""
        return self._http.json("GET", "/registry-events")

    # --- transfers
    def copy_version(
        self, model_id: str, version_id: str, workspace_id: str, *, name: str | None = None
    ) -> dict[str, Any]:
        """Copy a version into another workspace of this installation (staging there)."""
        return self._http.json(
            "POST",
            f"/registered-models/{model_id}/versions/{version_id}/copy",
            json={"workspace_id": workspace_id, "name": name},
        )

    def export_bundle(
        self, model_id: str, version_id: str, path: str | os.PathLike[str] | None = None
    ) -> bytes | Path:
        """The signed bundle of a version: bytes, or saved to ``path`` (returns the path)."""
        response = self._http.request("GET", f"/registered-models/{model_id}/versions/{version_id}/bundle")
        if path is None:
            return response.content
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(response.content)
        return target

    def inspect_bundle(self, workspace_id: str, source: FileInput) -> dict[str, Any]:
        """What a bundle holds and whether this workspace would accept it (stores nothing)."""
        factory, _name = _file_factory(source, "model.mlbundle.zip")
        return self._http.json("POST", f"/workspaces/{workspace_id}/model-bundles/inspect", files=factory)

    def import_bundle(
        self, workspace_id: str, source: FileInput, *, name: str | None = None
    ) -> dict[str, Any]:
        """Import a signed bundle as a new ``staging`` version (the validator gate applies)."""
        factory, _name = _file_factory(source, "model.mlbundle.zip")
        return self._http.json(
            "POST", f"/workspaces/{workspace_id}/model-bundles", files=factory, params={"name": name}
        )

    def transfers(self, workspace_id: str, *, model_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        params = {"model_id": model_id, "limit": limit}
        return list(self._http.json("GET", f"/workspaces/{workspace_id}/model-transfers", params=params) or [])

    def transfer_settings(self, workspace_id: str) -> dict[str, Any]:
        """Whether sources must be validated, this installation's public key, imports today."""
        return self._http.json("GET", f"/workspaces/{workspace_id}/transfer-settings")

    def set_transfer_settings(self, workspace_id: str, *, require_validated_source: bool) -> dict[str, Any]:
        return self._http.json(
            "PUT",
            f"/workspaces/{workspace_id}/transfer-settings",
            json={"require_validated_source": require_validated_source},
        )

    def trusted_keys(self, workspace_id: str) -> list[dict[str, Any]]:
        return list(self._http.json("GET", f"/workspaces/{workspace_id}/transfer-keys") or [])

    def trust_key(self, workspace_id: str, public_key: str, label: str) -> dict[str, Any]:
        """Trust the (base64) public key of another installation."""
        return self._http.json(
            "POST",
            f"/workspaces/{workspace_id}/transfer-keys",
            json={"public_key": public_key, "label": label},
        )

    def untrust_key(self, workspace_id: str, key_row_id: str) -> None:
        self._http.json("DELETE", f"/workspaces/{workspace_id}/transfer-keys/{key_row_id}")

    # --- CI commit status
    def ci_links(self, workspace_id: str) -> list[dict[str, Any]]:
        return list(self._http.json("GET", f"/workspaces/{workspace_id}/registry-ci-links") or [])

    def create_ci_link(
        self,
        workspace_id: str,
        git_repository_id: str,
        *,
        registered_model_id: str | None = None,
        context: str = "mymlflow/registry",
        events: Sequence[str] | None = None,
        enabled: bool = True,
    ) -> dict[str, Any]:
        body = {
            "git_repository_id": git_repository_id,
            "registered_model_id": registered_model_id,
            "context": context,
            "events": list(events) if events is not None else None,
            "enabled": enabled,
        }
        return self._http.json("POST", f"/workspaces/{workspace_id}/registry-ci-links", json=body)

    def update_ci_link(self, link_id: str, **fields: Any) -> dict[str, Any]:
        return self._http.json("PATCH", f"/registry-ci-links/{link_id}", json=fields)

    def delete_ci_link(self, link_id: str) -> None:
        self._http.json("DELETE", f"/registry-ci-links/{link_id}")

    def test_ci_link(self, link_id: str, sha: str) -> dict[str, Any]:
        """Send a ``pending`` commit status on ``sha`` to check the repository and token."""
        return self._http.json("POST", f"/registry-ci-links/{link_id}/test", json={"sha": sha})

    # --- lineage
    def version_column_lineage(self, model_id: str, version_id: str) -> dict[str, Any]:
        """Which source columns reach a model version, through which steps."""
        return self._http.json("GET", f"/registered-models/{model_id}/versions/{version_id}/column-lineage")

    def spec_column_lineage(self, spec_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/pipeline-specs/{spec_id}/column-lineage")

    def column_impact(self, workspace_id: str, data_source_id: str, column: str) -> dict[str, Any]:
        """Specs, models and deployments that read a column of a data source."""
        return self._http.json(
            "GET",
            f"/workspaces/{workspace_id}/lineage/column-impact",
            params={"data_source_id": data_source_id, "column": column},
        )

    def cross_workspace_lineage(self, workspace_id: str) -> dict[str, Any]:
        """Copies, exports and imports of this workspace as edges."""
        return self._http.json("GET", f"/workspaces/{workspace_id}/lineage/cross-workspace")

    def openlineage(
        self,
        workspace_id: str,
        *,
        since: str | None = None,
        limit: int = 100,
        version_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """OpenLineage ``COMPLETE`` run events (JSON), one per training run that made a version."""
        params = {"since": since, "limit": limit, "version_id": version_id}
        return list(self._http.json("GET", f"/workspaces/{workspace_id}/lineage/openlineage", params=params) or [])

    def emit_openlineage(
        self,
        workspace_id: str,
        url: str,
        *,
        api_key: str | None = None,
        version_id: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        """Have the server post the events to an OpenLineage collector."""
        body = {"url": url, "api_key": api_key, "version_id": version_id, "limit": limit}
        return self._http.json("POST", f"/workspaces/{workspace_id}/lineage/openlineage/emit", json=body)

    # --- catalogs
    def catalogs(self, workspace_id: str) -> list[dict[str, Any]]:
        return list(self._http.json("GET", f"/workspaces/{workspace_id}/catalog-connections") or [])

    def create_catalog(
        self,
        workspace_id: str,
        kind: str,
        name: str,
        config: Mapping[str, Any],
        secret: str,
        *,
        enabled: bool = True,
    ) -> dict[str, Any]:
        """``kind`` is ``unity_catalog`` or ``purview``; ``secret`` is the token / client secret."""
        body = {"kind": kind, "name": name, "config": dict(config), "secret": secret, "enabled": enabled}
        return self._http.json("POST", f"/workspaces/{workspace_id}/catalog-connections", json=body)

    def update_catalog(self, conn_id: str, **fields: Any) -> dict[str, Any]:
        return self._http.json("PATCH", f"/catalog-connections/{conn_id}", json=fields)

    def delete_catalog(self, conn_id: str) -> None:
        self._http.json("DELETE", f"/catalog-connections/{conn_id}")

    def test_catalog(self, conn_id: str) -> dict[str, Any]:
        return self._http.json("POST", f"/catalog-connections/{conn_id}/test")

    def sync_catalog(self, conn_id: str) -> dict[str, Any]:
        """Publish models and lineage to the catalog now."""
        return self._http.json("POST", f"/catalog-connections/{conn_id}/sync")

    # --- audit streams
    def audit_sinks(self, workspace_id: str) -> list[dict[str, Any]]:
        return list(self._http.json("GET", f"/workspaces/{workspace_id}/audit-sinks") or [])

    def create_audit_sink(
        self,
        workspace_id: str,
        kind: str,
        name: str,
        config: Mapping[str, Any],
        *,
        secret: str | Mapping[str, str] | None = None,
        start: str = "now",
        enabled: bool = True,
    ) -> dict[str, Any]:
        """``kind``: ``syslog``, ``http`` or ``s3``; ``start``: ``now`` or ``beginning``."""
        body = {
            "kind": kind,
            "name": name,
            "config": dict(config),
            "secret": dict(secret) if isinstance(secret, Mapping) else secret,
            "start": start,
            "enabled": enabled,
        }
        return self._http.json("POST", f"/workspaces/{workspace_id}/audit-sinks", json=body)

    def update_audit_sink(self, sink_id: str, **fields: Any) -> dict[str, Any]:
        return self._http.json("PATCH", f"/audit-sinks/{sink_id}", json=fields)

    def delete_audit_sink(self, sink_id: str) -> None:
        self._http.json("DELETE", f"/audit-sinks/{sink_id}")

    def test_audit_sink(self, sink_id: str) -> dict[str, Any]:
        return self._http.json("POST", f"/audit-sinks/{sink_id}/test")

    def ship_audit_sink(self, sink_id: str) -> dict[str, Any]:
        """Ship the pending audit rows now."""
        return self._http.json("POST", f"/audit-sinks/{sink_id}/ship")

    # --- comments on models and deployments
    def model_comments(self, model_id: str, *, limit: int = 100, offset: int = 0) -> dict[str, Any]:
        return self._http.json(
            "GET", f"/registered-models/{model_id}/comments", params={"limit": limit, "offset": offset}
        )

    def comment_model(self, model_id: str, body: str) -> dict[str, Any]:
        return self._http.json("POST", f"/registered-models/{model_id}/comments", json={"body": body})

    def deployment_comments(self, deployment_id: str, *, limit: int = 100, offset: int = 0) -> dict[str, Any]:
        return self._http.json(
            "GET", f"/deployments/{deployment_id}/comments", params={"limit": limit, "offset": offset}
        )

    def comment_deployment(self, deployment_id: str, body: str) -> dict[str, Any]:
        return self._http.json("POST", f"/deployments/{deployment_id}/comments", json={"body": body})

    def edit_comment(self, comment_id: str, body: str) -> dict[str, Any]:
        return self._http.json("PATCH", f"/comments/{comment_id}", json={"body": body})

    def delete_comment(self, comment_id: str) -> None:
        self._http.json("DELETE", f"/comments/{comment_id}")
