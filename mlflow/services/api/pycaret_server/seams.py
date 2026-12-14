"""Cross-feature seams wired at integration (INT21b).

Several features were built on parallel branches against thin interfaces with a safe
default. This module plugs the real implementations in, once, the first time any of
the seams is used (``install`` is idempotent and cheap):

* pipedag ``validate`` step with ``suite_id``  -> dataval suites (:class:`DatavalSuiteBackend`);
* pipedag ``python`` step and ``train`` mode ``custom`` -> dltrain training jobs
  (:class:`DltrainCustomJobBackend`);
* hpo ``external`` studies with ``launcher.kind == "training_job"`` -> one dltrain job per
  trial (:class:`DltrainTrialLauncher`);
* finetune training jobs -> dltrain jobs on the chosen GPU agent (:class:`DltrainFinetuneSubmitter`);
  the script's ``@@FT`` lines arrive through the job's logs;
* model breadth (wave 14): ``@@CHK`` lines of Python-metric / estimator checks and ``@@VF`` lines of vision
  fine-tuning jobs reach their records the same way (log listeners, no new submitter).

INT21c adds:

* repro's dataset-version lookup -> dataval's immutable dataset versions
  (:func:`dataval_dataset_version`);
* cost management's idle stop -> notebook servers (``notebooks.servers.stop_idle_notebooks``);
* hpo trial launchers -> scale execution backends (launcher kind ``scale_backend``,
  :class:`ScaleBackendTrialLauncher`).

Every class only translates between the two contracts; placement, evaluation caps,
tracking runs, key minting and audit stay in :mod:`pycaret_server.dltrain.jobs`.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import shlex
import tarfile
import tempfile
import threading
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

_log = logging.getLogger(__name__)
_lock = threading.Lock()
_installed = False

#: Error codes of dltrain's caps that mean "try again later", not "this trial failed".
WAIT_CODES = frozenset({"training_job_limit", "training_jobs_busy"})

#: Prefix of the lines the fine-tune script prints (``finetune.train_script.PREFIX``).
FT_PREFIX = "@@FT "


def install() -> None:
    """Register every seam once (pipedag backends, hpo launcher, finetune submitter, log hooks)."""
    global _installed
    if _installed:
        return
    with _lock:
        if _installed:
            return
        _installed = True
        # Registry events (version / stage / alias / approval) as webhooks and commit statuses.
        from pycaret_server.govern2 import events as registry_events

        registry_events.install()
        from pycaret.core.hpo.interface import LAUNCHERS, register_launcher

        from pycaret_server.dltrain import jobs as dl_jobs
        from pycaret_server.finetune import submit as ft_submit
        from pycaret_server.pipedag import interfaces

        interfaces.install_defaults(
            validation=DatavalSuiteBackend(), custom_jobs=DltrainCustomJobBackend()
        )
        if "training_job" not in LAUNCHERS:
            register_launcher("training_job", DltrainTrialLauncher.factory)
        if "scale_backend" not in LAUNCHERS:
            register_launcher("scale_backend", ScaleBackendTrialLauncher.factory)
        ft_submit.install_default(DltrainFinetuneSubmitter())
        dl_jobs.add_log_listener(finetune_log_listener)
        dl_jobs.add_finish_listener(finetune_finish_listener)
        # Model breadth (wave 14): check jobs of Python metrics / estimators, vision fine-tuning.
        from pycaret_server import agentcheck
        from pycaret_server.visionft import service as vision

        dl_jobs.add_log_listener(agentcheck.log_listener)
        dl_jobs.add_log_listener(vision.log_listener)
        dl_jobs.add_finish_listener(vision.finish_listener)

        from pycaret_server.repro import service as repro_service

        repro_service.register_dataset_version_resolver(dataval_dataset_version)

        from pycaret_server.costs import notebook_hook
        from pycaret_server.notebooks import servers as nb_servers

        notebook_hook.set_server_idle_stopper(nb_servers.stop_idle_notebooks)


def reset_for_tests() -> None:
    """Forget the install flag (tests that swap seams call ``install`` again afterwards)."""
    global _installed
    _installed = False


# ------------------------------------------------------------------ repro <-> dataval


def _bare_sha256(value: str) -> str:
    v = value.strip().lower()
    return v[7:] if v.startswith("sha256:") else v


def dataval_dataset_version(db: Session, data_source_id: str, data_hash: str) -> dict[str, Any]:
    """Which immutable dataset version (dataval) holds the bytes a run trained on.

    Hashes are compared with or without the ``sha256:`` prefix. A version still ``held``
    by a failing validation suite is only chosen when no served version has the same bytes.
    ``{}`` when no version matches (repro then keeps the run's computed hash).
    """
    from pycaret_server.db.models import Dataset

    if not data_source_id or not data_hash:
        return {}
    bare = _bare_sha256(data_hash)
    rows = list(
        db.scalars(
            select(Dataset)
            .where(
                Dataset.data_source_id == data_source_id,
                Dataset.content_hash.in_((bare, f"sha256:{bare}")),
            )
            .order_by(Dataset.version.desc())
        ).all()
    )
    if not rows:
        return {}
    row = next((r for r in rows if (r.status or "active") != "held"), rows[0])
    return {"dataset_id": row.id, "data_version": row.version}


# ------------------------------------------------------------------ hpo <-> scale


def _allowed_scale_function(ref: str) -> bool:
    """Is ``module:function`` in the operator's ``hpo_scale_functions`` allow-list?"""
    from pycaret_server.config import get_settings

    allowed = [a.strip() for a in (get_settings().hpo_scale_functions or "").split(",") if a.strip()]
    if not ref or ":" not in ref:
        return False
    module = ref.split(":", 1)[0]
    return any(ref == a or (a.endswith(".*") and module == a[:-2]) for a in allowed)


def check_scale_launcher_config(config: dict[str, Any]) -> None:
    """422 at study creation for a ``scale_backend`` launcher the operator did not allow."""
    from fastapi import status

    from pycaret_server.errors import ApiError
    from pycaret_server.scale.backends import _BACKENDS

    backend = str(config.get("backend") or "queue")
    if backend not in _BACKENDS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "hpo_scale_backend_unknown",
            "unknown execution backend",
            backend=backend[:20],
        )
    ref = str(config.get("function") or "")
    if not _allowed_scale_function(ref):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "hpo_scale_function_not_allowed",
            "this trial function is not allowed on this server",
            function=ref[:120],
        )


def _resolve_function(ref: str) -> Any:
    import importlib

    module, _, name = ref.partition(":")
    fn = importlib.import_module(module)
    for part in name.split("."):
        fn = getattr(fn, part)
    if not callable(fn):
        raise TypeError(f"{ref} is not callable")
    return fn


class ScaleBackendTrialLauncher:
    """Each hpo trial is one call ``fn(params)`` on a scale execution backend.

    ``launcher.config``: ``backend`` (``queue`` | ``local`` | ``ray`` | ``dask`` or one added
    with ``scale.backends.register_backend``; default ``queue``) and ``function``
    (``module:function``, importable on the server and on the cluster workers, and allowed by
    ``PYCARET_HPO_SCALE_FUNCTIONS``). The function returns a number, a list (one value per
    goal) or ``{"values", "metrics", "intermediate"}``. ``backend.map`` never raises: a failed
    call comes back as an exception object and the trial fails with its text. A remote call
    cannot be interrupted, so ``cancel`` only stops waiting for it.
    """

    def __init__(self, workspace_id: str, study_spec: dict[str, Any], config: dict[str, Any]) -> None:
        self.workspace_id = workspace_id
        self.config = {k: v for k, v in dict(config or {}).items() if not str(k).startswith("_")}
        self.backend_name = str(self.config.get("backend") or "queue")
        self.function = str(self.config.get("function") or "")
        self._handles: dict[int, dict[str, Any]] = {}
        self._seq = 0
        self._lock = threading.Lock()

    @classmethod
    def factory(cls, workspace_id: str, study_spec: dict[str, Any], config: dict[str, Any]) -> ScaleBackendTrialLauncher:
        return cls(workspace_id, study_spec, config)

    def launch(self, params: dict[str, Any]) -> int:
        with self._lock:
            self._seq += 1
            handle = self._seq
            self._handles[handle] = {"state": "running", "intermediate": {}}
        if not _allowed_scale_function(self.function):
            self._finish(handle, {"state": "failed", "error": "hpo_scale_function_not_allowed", "intermediate": {}})
            return handle
        try:
            from pycaret_server.scale.backends import get_backend

            backend = get_backend(self.backend_name)
            backend.check()
            fn = _resolve_function(self.function)
        except Exception as exc:  # noqa: BLE001 - ScaleError (missing extra, no cluster), import errors
            code = getattr(exc, "code", None) or type(exc).__name__
            self._finish(handle, {"state": "failed", "error": f"{code}: {exc}"[:300], "intermediate": {}})
            return handle

        def work() -> None:
            try:
                (out,) = backend.map(fn, [dict(params)])
            except Exception as exc:  # noqa: BLE001 - a backend bug must still end the trial
                out = exc
            self._finish(handle, self._outcome(out))

        threading.Thread(target=work, name=f"hpo-scale-{handle}", daemon=True).start()
        return handle

    @staticmethod
    def _outcome(out: Any) -> dict[str, Any]:
        if isinstance(out, BaseException):
            return {"state": "failed", "error": f"{type(out).__name__}: {out}"[:300], "intermediate": {}}
        if isinstance(out, dict):
            return {
                "state": "complete",
                "values": out.get("values", out.get("value")),
                "metrics": out.get("metrics") or {},
                "intermediate": out.get("intermediate") or {},
            }
        return {"state": "complete", "values": out, "intermediate": {}}

    def _finish(self, handle: int, state: dict[str, Any]) -> None:
        with self._lock:
            if self._handles.get(handle, {}).get("state") == "cancelled":
                return
            self._handles[handle] = state

    def poll(self, handle: int) -> dict[str, Any]:
        with self._lock:
            return dict(self._handles.get(handle) or {"state": "failed", "error": "unknown trial"})

    def cancel(self, handle: int) -> None:
        with self._lock:
            if self._handles.get(handle, {}).get("state") == "running":
                self._handles[handle] = {"state": "cancelled", "intermediate": {}}


# ------------------------------------------------------------------ shared helpers


def _user(db: Session, user_id: str | None) -> Any:
    from pycaret_server.db import User

    user = db.get(User, user_id) if user_id else None
    if user is None or not getattr(user, "is_active", True):
        from fastapi import status

        from pycaret_server.errors import ApiError

        raise ApiError(status.HTTP_403_FORBIDDEN, "forbidden", "the person who started this is no longer active")
    return user


def _default_project(db: Session, workspace_id: str) -> str | None:
    """Oldest project of the workspace: where jobs started by a workspace-level feature are filed."""
    from pycaret_server.db import Project

    return db.scalar(
        select(Project.id).where(Project.workspace_id == workspace_id).order_by(Project.created_at).limit(1)
    )


def _job_name(prefix: str, ref: str) -> str:
    clean = "".join(ch if ch.isalnum() or ch in "-_." else "-" for ch in f"{prefix}-{ref}")
    return clean.strip("-_.")[:120] or prefix


def _hyperparameters(raw: Any) -> dict[str, Any]:
    """Scalars pass through; anything else travels as JSON text (dltrain only takes scalars)."""
    out: dict[str, Any] = {}
    for k, v in (raw or {}).items() if isinstance(raw, dict) else []:
        key = "".join(ch if ch.isalnum() or ch in "_.-" else "_" for ch in str(k))[:64]
        if not key or not (key[0].isalpha() or key[0] == "_"):
            key = f"p_{key}"[:64]
        if v is None or isinstance(v, (bool, int, float, str)):
            out[key] = v if not isinstance(v, str) else v[:1000]
        else:
            out[key] = json.dumps(v, separators=(",", ":"), default=str)[:1000]
    return out


def _entrypoint_command(entrypoint: str) -> str:
    """``path/to/script.py`` runs as a script; ``package.module:function`` calls the function with
    the hyperparameters as keyword arguments (they also reach the code as ``HP_*`` variables)."""
    entry = entrypoint.strip()
    if ":" in entry and not entry.endswith(".py"):
        module, func = entry.split(":", 1)
        code = (
            "import importlib, json, os; "
            f"fn = getattr(importlib.import_module({module.strip()!r}), {func.strip()!r}); "
            "fn(**json.loads(os.environ.get('MLFLOW_HYPERPARAMETERS') or '{}'))"
        )
        return shlex.join(["python", "-c", code])
    return shlex.join(["python", entry])


def _job_state(job: Any) -> str:
    return {"queued": "queued", "running": "running", "succeeded": "succeeded"}.get(job.status, "failed")


# --------------------------------------------------------- pipedag <- dataval


class DatavalSuiteBackend:
    """pipedag ``validate`` with ``suite_id``: run the dataval suite on the step's data source."""

    def run_suite(self, db: Session, workspace_id: str, suite_id: str, data_source_id: str) -> dict[str, Any]:
        from fastapi import status

        from pycaret_server.dataval import service as dv
        from pycaret_server.dataval.models import DataSuite
        from pycaret_server.db import DataSource
        from pycaret_server.errors import ApiError

        suite = db.get(DataSuite, suite_id)
        ds = db.get(DataSource, data_source_id)
        if suite is None or suite.workspace_id != workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "validation_suite_not_found", "validation suite not found")
        if ds is None or ds.workspace_id != workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
        dv.check_daily_runs(db, workspace_id)
        # A suite is written for one data source; a pipeline may point it at another one with the
        # same columns (a refreshed copy). The rules decide; nothing is stored on the suite.
        run = dv.evaluate_suite(db, suite, ds, stage="manual", notify=False, commit=True)
        results = list(run.results or [])
        passed = run.status in ("pass", "warn")
        summary = (
            f"{suite.name}: {run.status} ({run.passed or 0} passed, {run.warned or 0} warnings, "
            f"{run.failed or 0} failed)"
        )
        if run.error:
            summary += f"; error {run.error}"
        return {
            "passed": passed,
            "summary": summary,
            "report_id": run.id,
            "checks": [
                {
                    "name": f"{r.get('type')}:{r.get('rule_id') or ''}".rstrip(":"),
                    "passed": r.get("status") != "fail",
                    "detail": str(r.get("message") or "")[:300],
                }
                for r in results[:200]
            ],
        }


# ----------------------------------------------------- pipedag <- dltrain jobs


class DltrainCustomJobBackend:
    """pipedag ``python`` steps and ``train`` mode ``custom`` run as dltrain training jobs."""

    def submit(self, db: Session, workspace_id: str, spec: dict[str, Any]) -> str:
        from pycaret_server.dltrain import jobs

        user = _user(db, spec.get("user_id"))
        project_id = spec.get("project_id") or _default_project(db, workspace_id)
        body: dict[str, Any] = {
            "project_id": project_id,
            "name": _job_name(f"pipeline-{spec.get('kind') or 'step'}", str(spec.get("pipeline_run_id") or "")[:8]),
            "source": {"kind": "git", "repository_id": spec.get("repo_id"), "ref": spec.get("ref")},
            "command": _entrypoint_command(str(spec.get("entrypoint") or "")),
            "hyperparameters": _hyperparameters(spec.get("args")),
            "max_retries": 0,
        }
        if spec.get("agent_id"):
            body["agent_ids"] = [spec["agent_id"]]
        for key in ("environment_id", "resources", "inputs", "timeout_minutes"):
            if spec.get(key):
                body[key] = spec[key]
        if spec.get("kind") == "train" and spec.get("register_name"):
            body["register"] = {"name": spec["register_name"]}
        job = jobs.submit(db, user, workspace_id, body)
        return job.id

    def poll(self, db: Session, external_id: str) -> dict[str, Any]:
        from pycaret_server.db import TrainingJob

        db.expire_all()
        job = db.get(TrainingJob, external_id)
        if job is None:
            return {"state": "failed", "error": "the training job no longer exists"}
        state = _job_state(job)
        out: dict[str, Any] = {"state": state}
        if state == "succeeded":
            out["output"] = _job_output(db, job)
        elif state == "failed":
            out["error"] = job.error or job.error_code or f"training job {job.status}"
        return out

    def cancel(self, db: Session, external_id: str) -> None:
        from pycaret_server.db import TrainingJob
        from pycaret_server.dltrain import jobs

        job = db.get(TrainingJob, external_id)
        if job is not None and job.status not in jobs.TERMINAL:
            jobs.cancel(db, job, None)


def _job_output(db: Session, job: Any) -> dict[str, Any]:
    from pycaret_server.db import ModelPackage, TrackingMetricLatest

    pkg = db.get(ModelPackage, job.package_id) if job.package_id else None
    metrics = {}
    if job.tracking_run_id:
        metrics = {
            m.key: m.value
            for m in db.scalars(
                select(TrackingMetricLatest).where(TrackingMetricLatest.run_id == job.tracking_run_id)
            )
        }
    return {
        "training_job_id": job.id,
        "tracking_run_id": job.tracking_run_id,
        "package_id": job.package_id,
        "registered_model_version_id": getattr(pkg, "registered_model_version_id", None),
        "metrics": metrics,
    }


# ------------------------------------------------------------ hpo <- dltrain


class DltrainTrialLauncher:
    """One dltrain training job per hpo trial.

    The study's ``launcher.config`` carries the job template: ``source``, ``command``,
    ``environment_id``, ``resources``, ``inputs``, ``agent_ids``, ``timeout_minutes``. The
    trial's parameters become ``hyperparameters`` (``HP_*`` / ``MLFLOW_HYPERPARAMETERS`` in the
    code); the code logs the objective metric(s) on its tracking run (``JobRun.from_env()``),
    every logged step is forwarded to the pruner, and the last value is the result. When the
    workspace is at its concurrent training-job cap the launch waits instead of failing.
    """

    def __init__(self, workspace_id: str, study_spec: dict[str, Any], config: dict[str, Any]) -> None:
        self.workspace_id = workspace_id
        self.config = dict(config or {})
        objs = (study_spec or {}).get("objectives") or []
        self.metrics = [o.get("metric") if isinstance(o, dict) else str(o) for o in objs] or ["objective"]
        self.study_id = str(self.config.pop("_study_id", "") or "")
        self.project_id = self.config.pop("_project_id", None)
        self.user_id = self.config.pop("_user_id", None)
        self._seq = 0

    @classmethod
    def factory(cls, workspace_id: str, study_spec: dict[str, Any], config: dict[str, Any]) -> DltrainTrialLauncher:
        return cls(workspace_id, study_spec, config)

    def _body(self, params: dict[str, Any], n: int) -> dict[str, Any]:
        c = self.config
        body: dict[str, Any] = {
            "project_id": c.get("project_id") or self.project_id,
            "name": _job_name("hpo", f"{self.study_id[:8]}-{n}"),
            "source": c.get("source"),
            "command": c.get("command"),
            "hyperparameters": _hyperparameters(params),
            "max_retries": 0,
        }
        for key in ("environment_id", "resources", "inputs", "agent_ids", "timeout_minutes", "env", "connection_ids"):
            if c.get(key):
                body[key] = c[key]
        return body

    def launch(self, params: dict[str, Any]) -> dict[str, Any]:
        self._seq += 1
        handle: dict[str, Any] = {"params": dict(params), "n": self._seq, "job_id": None}
        self._try_submit(handle)
        return handle

    def _try_submit(self, handle: dict[str, Any]) -> None:
        from pycaret_server.db.session import get_session
        from pycaret_server.dltrain import jobs
        from pycaret_server.errors import ApiError

        with get_session() as db:
            try:
                job = jobs.submit(db, _user(db, self.user_id), self.workspace_id, self._body(handle["params"], handle["n"]))
            except ApiError as exc:
                if exc.code in WAIT_CODES:
                    handle["waiting"] = exc.code
                    return
                handle["error"] = f"{exc.code}: {exc.detail}"
                return
            handle["job_id"] = job.id
            handle.pop("waiting", None)

    def poll(self, handle: dict[str, Any]) -> dict[str, Any]:
        from pycaret_server.db import TrackingMetric, TrainingJob
        from pycaret_server.db.session import get_session

        if handle.get("error"):
            return {"state": "failed", "error": handle["error"], "intermediate": {}}
        if not handle.get("job_id"):
            self._try_submit(handle)
            if handle.get("error"):
                return {"state": "failed", "error": handle["error"], "intermediate": {}}
            return {"state": "running", "intermediate": {}}
        with get_session() as db:
            job = db.get(TrainingJob, handle["job_id"])
            if job is None:
                return {"state": "failed", "error": "the training job no longer exists", "intermediate": {}}
            run_id = job.tracking_run_id
            history: dict[int, float] = {}
            last: dict[str, float] = {}
            if run_id:
                rows = db.execute(
                    select(TrackingMetric.key, TrackingMetric.step, TrackingMetric.value)
                    .where(TrackingMetric.run_id == run_id, TrackingMetric.key.in_(self.metrics))
                    .order_by(TrackingMetric.step, TrackingMetric.id)
                ).all()
                for key, step, value in rows:
                    last[key] = float(value)
                    if key == self.metrics[0]:
                        history[int(step)] = float(value)
            state = _job_state(job)
            if state == "succeeded":
                missing = [m for m in self.metrics if m not in last]
                if missing:
                    return {
                        "state": "failed",
                        "error": f"the job did not log {', '.join(missing)}",
                        "intermediate": history,
                    }
                return {
                    "state": "complete",
                    "values": [last[m] for m in self.metrics],
                    "intermediate": history,
                    "metrics": {"training_job_id": job.id, "gpu_seconds": float(job.gpu_seconds or 0)},
                }
            if state == "failed":
                return {
                    "state": "cancelled" if job.status == "cancelled" else "failed",
                    "error": job.error or job.error_code or "the training job failed",
                    "intermediate": history,
                }
            return {"state": "running", "intermediate": history}

    def cancel(self, handle: dict[str, Any]) -> None:
        from pycaret_server.db import TrainingJob
        from pycaret_server.db.session import get_session
        from pycaret_server.dltrain import jobs

        if not handle.get("job_id"):
            handle["error"] = "cancelled before it started"
            return
        with get_session() as db:
            job = db.get(TrainingJob, handle["job_id"])
            if job is not None and job.status not in jobs.TERMINAL:
                jobs.cancel(db, job, None)


# -------------------------------------------------------- finetune <- dltrain


_RUNNER_README = (
    "mymlflow fine-tuning runner. The command runs pycaret_server.finetune.train_script with the\n"
    "agent's own Python; this archive only gives the training job a working folder.\n"
)


def _runner_bundle(db: Session, workspace_id: str, user_id: str | None) -> str:
    """The tiny code archive every fine-tune job uses as its source (made once per workspace)."""
    from pycaret_server.db import TrainingCodeBundle
    from pycaret_server.dltrain.environments import store_bundle

    name = "mymlflow-finetune-runner.tar.gz"
    found = db.scalar(
        select(TrainingCodeBundle.id)
        .where(TrainingCodeBundle.workspace_id == workspace_id, TrainingCodeBundle.filename == name)
        .limit(1)
    )
    if found:
        return found
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        data = _RUNNER_README.encode()
        info = tarfile.TarInfo("README.txt")
        info.size = len(data)
        info.mode = 0o644
        tar.addfile(info, io.BytesIO(data))
    raw = buf.getvalue()
    fd, tmp = tempfile.mkstemp(suffix=".tar.gz")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
        row = store_bundle(db, workspace_id, user_id, name, tmp, len(raw), hashlib.sha256(raw).hexdigest())
    finally:
        os.unlink(tmp)
    return row.id


class DltrainFinetuneSubmitter:
    """Fine-tune training runs as a dltrain job on the GPU agent fine-tuning picked.

    ``serve`` requests (vLLM endpoints) are not training jobs and keep the default ``jobs`` row.
    The script's ``@@FT`` progress lines and its final ``@@FT {"result": ...}`` line come back
    through the job logs (:func:`finetune_log_listener`).
    """

    def __init__(self) -> None:
        from pycaret_server.finetune.submit import DbJobSubmitter

        self._fallback = DbJobSubmitter()

    def submit(self, db: Session, *, workspace_id: str, agent_id: str, job: Any, kind: str,
               correlation_id: str) -> str:
        if kind != "finetune":
            return self._fallback.submit(
                db, workspace_id=workspace_id, agent_id=agent_id, job=job, kind=kind, correlation_id=correlation_id
            )
        from pycaret_server.dltrain import jobs
        from pycaret_server.finetune.models import FinetuneJob

        ft = db.get(FinetuneJob, correlation_id)
        user = _user(db, getattr(ft, "created_by", None))
        command = list(job.command)
        # The agent puts inputs in ../inputs/<name>.csv and keeps ../output/ (relative to the code).
        if "--spec" in command:
            i = command.index("--spec") + 1
            spec = json.loads(command[i])
            spec["data_file"] = "../inputs/train.csv"
            spec["output_dir"] = "../output"
            command[i] = json.dumps(spec, separators=(",", ":"))
        data = (job.inputs or {}).get("data") or []
        res = job.resources or {}
        body: dict[str, Any] = {
            "project_id": _default_project(db, workspace_id),
            "name": _job_name("finetune", correlation_id[:8]),
            "source": {"kind": "upload", "bundle_id": _runner_bundle(db, workspace_id, user.id)},
            "command": shlex.join(command),
            "env": {k: str(v) for k, v in (job.env or {}).items()},
            "inputs": [
                {"name": "train", "kind": "data_source", "id": d["data_source_id"]}
                for d in data[:1]
                if isinstance(d, dict) and d.get("data_source_id")
            ],
            "resources": {"gpu_count": int(res.get("gpu") or 1)},
            "agent_ids": [agent_id],
            "max_retries": 0,
        }
        if res.get("timeout_seconds"):
            body["timeout_minutes"] = max(1, int(res["timeout_seconds"]) // 60)
        tj = jobs.submit(db, user, workspace_id, body)
        spec = dict(tj.spec or {})
        spec["origin"] = {"kind": "finetune", "id": correlation_id}
        tj.spec = spec
        db.flush()
        return tj.id

    def cancel(self, db: Session, job_id: str) -> None:
        from pycaret_server.db import TrainingJob
        from pycaret_server.dltrain import jobs

        tj = db.get(TrainingJob, job_id)
        if tj is None:
            self._fallback.cancel(db, job_id)
            return
        if tj.status not in jobs.TERMINAL:
            jobs.cancel(db, tj, None)


def _origin(job: Any) -> tuple[str | None, str | None]:
    o = (job.spec or {}).get("origin") or {}
    return o.get("kind"), o.get("id")


def finetune_log_listener(db: Session, job: Any, texts: list[str]) -> None:
    """Forward ``@@FT`` lines of a fine-tune job to the fine-tune record (progress, then result)."""
    kind, ft_id = _origin(job)
    if kind != "finetune" or not ft_id:
        return
    from pycaret_server.finetune import service

    points: list[dict[str, Any]] = []
    for text in texts:
        if not text.startswith(FT_PREFIX):
            continue
        try:
            obj = json.loads(text[len(FT_PREFIX):])
        except ValueError:
            continue
        if isinstance(obj, dict) and "result" in obj:
            if points:
                service.record_progress(db, ft_id, points)
                points = []
            service.record_result(db, ft_id, obj["result"])
        elif isinstance(obj, dict):
            points.append(obj)
    if points:
        service.record_progress(db, ft_id, points)


def finetune_finish_listener(db: Session, job: Any) -> None:
    """A fine-tune job that ended without its ``@@FT {"result": ...}`` line failed.

    ``record_failure`` does nothing when the result already arrived (the record is final).
    """
    kind, ft_id = _origin(job)
    if kind != "finetune" or not ft_id:
        return
    from pycaret_server.finetune import service

    detail = "the job ended without a result" if job.status == "succeeded" else (job.error or f"training job {job.status}")
    service.record_failure(db, ft_id, "finetune_training_failed", detail)
