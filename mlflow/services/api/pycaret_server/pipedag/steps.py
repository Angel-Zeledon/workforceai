"""Step handlers: what each step type does when a run reaches it.

A handler is ``fn(ctx) -> output`` (any JSON value) or returns :class:`Waiting` to be
called again later. It raises :class:`StepError` for a failure with a stable code. Handlers
write to the platform only through the existing services (data refresh, run dispatch,
retraining helpers, model approvals) so every rule those services enforce still applies.
Handlers are re-entrant: ``ctx.state`` is persisted between calls (an external id, a poll
count), so a run adopted after a restart continues instead of starting the work twice.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.pipedag import interfaces

_log = logging.getLogger(__name__)

MAX_LOG_LINE = 2_000


class StepError(Exception):
    """A step failed. ``code`` is stable (``errors.json``); ``params`` fill its sentence."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = True,
        **params: Any,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.params = params
        self.retryable = retryable


@dataclass
class Waiting:
    """Ask the engine to call the handler again after ``poll_seconds``.

    ``release``: free the worker thread meanwhile (a wait for a person); the run is then
    ``waiting`` and the sweep re-adopts it. Otherwise the worker sleeps and polls itself.
    """

    poll_seconds: float = 2.0
    release: bool = False


@dataclass
class StepContext:
    db: Session
    run_id: str
    workspace_id: str
    pipeline_id: str
    user_id: str | None
    step_id: str
    key: str
    type: str
    attempt: int
    params: dict[str, Any]
    run_params: dict[str, Any]
    upstream: dict[str, dict[str, Any]]
    cancel_event: threading.Event
    deadline: float | None = None
    state: dict[str, Any] = field(default_factory=dict)
    logs: list[str] = field(default_factory=list)
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    trigger_kind: str = "manual"

    def log(self, message: str) -> None:
        self.logs.append(str(message)[:MAX_LOG_LINE])

    def artifact(self, kind: str, id_: str, label: str | None = None) -> None:
        item = {"kind": kind, "id": id_, "label": label or id_}
        if item not in self.artifacts:
            self.artifacts.append(item)

    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def timed_out(self) -> bool:
        return self.deadline is not None and time.monotonic() >= self.deadline

    def output_of(self, step_id: str | None, *, what: str = "step") -> Any:
        if not step_id:
            raise StepError(
                "pipeline_param_missing",
                f"{what} needs a step reference",
                retryable=False,
                param=what,
            )
        up = self.upstream.get(step_id)
        if up is None or up.get("status") not in ("succeeded", "cached", "reused"):
            raise StepError(
                "pipeline_upstream_missing",
                f"step {step_id!r} has no output to use",
                retryable=False,
                step_id=step_id,
            )
        return up.get("output")


Handler = Callable[[StepContext], Any]


@dataclass
class HandlerEntry:
    run: Handler
    fingerprint: Callable[[StepContext], Any] | None = None
    cancel: Callable[[StepContext], None] | None = None


HANDLERS: dict[str, HandlerEntry] = {}


def handler(
    type_: str,
    *,
    fingerprint: Callable[[StepContext], Any] | None = None,
    cancel: Callable[[StepContext], None] | None = None,
) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        HANDLERS[type_] = HandlerEntry(fn, fingerprint, cancel)
        return fn

    return register


def register_handler(
    type_: str,
    fn: Handler,
    *,
    fingerprint: Callable[[StepContext], Any] | None = None,
    cancel: Callable[[StepContext], None] | None = None,
) -> None:
    """Replace or add a handler (tests and other modules)."""
    HANDLERS[type_] = HandlerEntry(fn, fingerprint, cancel)


def _not_found(kind: str, id_: Any) -> StepError:
    return StepError(
        "pipeline_resource_not_found",
        f"{kind} {id_} not found",
        retryable=False,
        kind=kind,
        id=str(id_),
    )


def _need(ctx: StepContext, key: str) -> Any:
    value = ctx.params.get(key)
    if value in (None, ""):
        raise StepError(
            "pipeline_param_missing", f"{ctx.type} needs {key}", retryable=False, param=key
        )
    return value


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def _unavailable(exc: Exception) -> StepError:
    """A step needs a module this server does not have (a literal code per module)."""
    if getattr(exc, "code", "") == "pipeline_validation_unavailable":
        return StepError("pipeline_validation_unavailable", str(exc), retryable=False)
    return StepError("pipeline_custom_jobs_unavailable", str(exc), retryable=False)


def _failed(message: str, detail: str, *, retryable: bool = True) -> StepError:
    return StepError("pipeline_step_failed", message, retryable=retryable, detail=detail)


# --------------------------------------------------------------------- data


def _data_source(ctx: StepContext, ds_id: Any) -> Any:
    from pycaret_server.db import DataSource

    ds = ctx.db.get(DataSource, str(ds_id))
    if ds is None or ds.workspace_id != ctx.workspace_id:
        raise _not_found("data source", ds_id)
    return ds


def _snapshot_info(ctx: StepContext, ds: Any) -> dict[str, Any]:
    from pycaret_server import data_refresh

    snap = data_refresh.active_snapshot(ctx.db, ds)
    cfg = ds.config or {}
    return {
        "data_source_id": ds.id,
        "name": ds.name,
        "dataset_id": snap.id if snap is not None else None,
        "version": snap.version if snap is not None else None,
        "rows": (snap.row_count if snap is not None else None) or cfg.get("rows"),
        "content_hash": (snap.content_hash if snap is not None else None) or cfg.get("sha256"),
    }


def _data_fingerprint(ctx: StepContext) -> Any:
    ds_id = ctx.params.get("data_source_id") or ctx.params.get("input_data_source_id")
    if not ds_id:
        return None
    try:
        ds = _data_source(ctx, ds_id)
    except StepError:
        return None
    info = _snapshot_info(ctx, ds)
    return [info["dataset_id"], info["content_hash"], info["version"]]


@handler("data_load")
def data_load(ctx: StepContext) -> Any:
    from pycaret_server import data_refresh

    ds = _data_source(ctx, _need(ctx, "data_source_id"))
    status = "unchanged"
    if ctx.params.get("refresh", True):
        ok, reason = data_refresh.refreshable(ds)
        if ok:
            try:
                result = data_refresh.refresh_data_source(
                    ctx.db, ds, user_id=ctx.user_id, trigger="manual", notify=False
                )
            except data_refresh.RefreshFailed as exc:
                raise _failed(exc.message, exc.code) from exc
            status = result.status
            ctx.log(f"refresh: {result.status} ({result.rows} rows)")
        else:
            ctx.log(f"not refreshable ({reason}); using the active version")
            status = "not_refreshable"
    info = _snapshot_info(ctx, ds)
    ctx.artifact("data_source", ds.id, ds.name)
    if info["dataset_id"]:
        ctx.artifact("dataset", info["dataset_id"], f"v{info['version']}")
    return {**info, "status": status, "changed": status in ("updated", "held")}


def _read_frame(ctx: StepContext, ds: Any, max_rows: int = 1_000_000) -> Any:
    import pandas as pd

    from pycaret_server.api.ask_data import _source_blob  # noqa: PLC2701

    try:
        blob = _source_blob(ds, ctx.db)
    except Exception as exc:  # noqa: BLE001 - an ApiError "no snapshot yet" or a storage error
        raise _failed(
            "the data could not be read", getattr(exc, "code", None) or type(exc).__name__, retryable=False
        ) from exc
    try:
        return pd.read_csv(io.BytesIO(blob), nrows=max_rows, low_memory=False)
    except Exception as exc:  # noqa: BLE001
        raise _failed(
            f"cannot read the data: {type(exc).__name__}", type(exc).__name__, retryable=False
        ) from exc


def run_inline_checks(df: Any, p: dict[str, Any]) -> list[dict[str, Any]]:
    """The schema checks of a ``validate`` step over a DataFrame (pure; unit tested)."""
    checks: list[dict[str, Any]] = []
    rows = int(len(df))
    req = p.get("required_columns") or []
    if req:
        missing = [c for c in req if c not in df.columns]
        checks.append(
            {
                "name": "required_columns",
                "passed": not missing,
                "detail": f"missing: {missing}" if missing else "ok",
            }
        )
    min_rows = _num(p.get("min_rows"))
    if min_rows is not None:
        checks.append(
            {
                "name": "min_rows",
                "passed": rows >= min_rows,
                "detail": f"{rows} rows, need {int(min_rows)}",
            }
        )
    max_null = _num(p.get("max_null_fraction"))
    if max_null is not None and rows:
        worst: tuple[str, float] | None = None
        for col in df.columns:
            frac = float(df[col].isna().mean())
            if worst is None or frac > worst[1]:
                worst = (str(col), frac)
        ok = worst is None or worst[1] <= max_null
        checks.append(
            {
                "name": "max_null_fraction",
                "passed": ok,
                "detail": f"worst column {worst[0]} has {worst[1]:.3f}" if worst else "ok",
            }
        )
    ranges = p.get("ranges") or {}
    if isinstance(ranges, dict):
        for col, rule in ranges.items():
            if col not in df.columns or not isinstance(rule, dict):
                checks.append({"name": f"range:{col}", "passed": False, "detail": "column not found"})
                continue
            series = df[col].dropna()
            lo, hi = _num(rule.get("min")), _num(rule.get("max"))
            try:
                vmin, vmax = float(series.min()), float(series.max())
            except (TypeError, ValueError):
                checks.append({"name": f"range:{col}", "passed": False, "detail": "not numeric"})
                continue
            ok = (lo is None or vmin >= lo) and (hi is None or vmax <= hi)
            checks.append(
                {"name": f"range:{col}", "passed": ok, "detail": f"observed {vmin} .. {vmax}"}
            )
    return checks


@handler("validate", fingerprint=lambda ctx: [_data_fingerprint(ctx), ctx.params])
def validate(ctx: StepContext) -> Any:
    ds = _data_source(ctx, _need(ctx, "data_source_id"))
    checks: list[dict[str, Any]] = []
    inline = any(
        ctx.params.get(k) not in (None, [], {})
        for k in ("required_columns", "min_rows", "max_null_fraction", "ranges")
    )
    rows = None
    if inline or not ctx.params.get("suite_id"):
        df = _read_frame(ctx, ds)
        rows = int(len(df))
        checks.extend(run_inline_checks(df, ctx.params))
        if not checks:
            checks.append(
                {"name": "readable", "passed": True, "detail": f"{rows} rows, {len(df.columns)} columns"}
            )
    report_id = None
    if ctx.params.get("suite_id"):
        try:
            res = interfaces.validation_backend().run_suite(
                ctx.db, ctx.workspace_id, str(ctx.params["suite_id"]), ds.id
            )
        except interfaces.BackendUnavailableError as exc:
            raise _unavailable(exc) from exc
        report_id = res.get("report_id")
        checks.append(
            {
                "name": f"suite:{ctx.params['suite_id']}",
                "passed": bool(res.get("passed")),
                "detail": str(res.get("summary") or ""),
            }
        )
        checks.extend(res.get("checks") or [])
        if report_id:
            ctx.artifact("validation_report", str(report_id))
    passed = all(c.get("passed") for c in checks)
    for c in checks:
        ctx.log(f"{'ok  ' if c.get('passed') else 'FAIL'} {c.get('name')}: {c.get('detail')}")
    out = {
        "passed": passed,
        "rows": rows,
        "checks": checks,
        "report_id": report_id,
        "data_source_id": ds.id,
    }
    if not passed and ctx.params.get("on_fail", "fail") == "fail":
        bad = ", ".join(str(c["name"]) for c in checks if not c.get("passed"))
        raise StepError(
            "pipeline_validation_failed",
            f"validation failed: {bad}",
            retryable=False,
            detail=bad,
        )
    return out


@handler("prepare", fingerprint=lambda ctx: [_data_fingerprint(ctx), ctx.params.get("recipe_id")])
def prepare(ctx: StepContext) -> Any:
    ds = _data_source(ctx, _need(ctx, "data_source_id"))
    recipe = ctx.params.get("recipe_id")
    if not recipe:
        ctx.log("no recipe: data passed through")
        return {**_snapshot_info(ctx, ds), "recipe_id": None, "derived": False}
    # Data-prep recipes run as a worker job (``dataprep_run``).
    from pycaret_server.db import Job
    from pycaret_server.worker import _HANDLERS  # noqa: PLC2701

    fn = _HANDLERS.get("dataprep_run")
    if fn is None:
        raise _failed("data preparation is not available", "dataprep_run", retryable=False)
    job = Job(
        kind="dataprep_run",
        status="queued",
        payload={"recipe_id": str(recipe), "workspace_id": ctx.workspace_id},
        queue="default",
        correlation_id=ctx.run_id,
    )
    ctx.db.add(job)
    ctx.db.commit()
    ctx.db.refresh(job)
    try:
        fn(job, ctx.db)
    except Exception as exc:  # noqa: BLE001
        raise _failed(f"{type(exc).__name__}: {exc}", type(exc).__name__) from exc
    ctx.artifact("dataprep_recipe", str(recipe))
    return {"recipe_id": str(recipe), "derived": True, "job_id": job.id, "data_source_id": ds.id}


# ------------------------------------------------------------------- training


def _terminal_run(status: str) -> bool:
    return status in ("succeeded", "failed", "cancelled")


def best_trial(
    db: Session, run: Any, task: str | None, metric: str | None = None
) -> tuple[Any, str | None, float | None, bool]:
    """``(trial, metric, value, higher_is_better)`` of a finished run's best usable model."""
    from pycaret_server import retraining
    from pycaret_server.db import Trial
    from pycaret_server.runs.ranking import default_metric, run_ranked_by

    trials = db.scalars(select(Trial).where(Trial.run_id == run.id)).all()
    cands = [
        t
        for t in trials
        if t.status == "succeeded"
        and t.metrics
        and t.stored_path
        and not getattr(t, "is_baseline", False)
    ]
    if not cands:
        return None, metric, None, True
    name = metric or run_ranked_by(run) or default_metric(task)
    if name is None:
        name = retraining.pick_primary_metric(None, dict(cands[0].metrics or {}), task)
    if name is None:
        return cands[0], None, None, True
    hib = retraining.higher_is_better(name, task)
    scored = [(t, _num((t.metrics or {}).get(name))) for t in cands]
    scored = [(t, v) for t, v in scored if v is not None]
    if not scored:
        return cands[0], name, None, hib
    win, val = (max if hib else min)(scored, key=lambda tv: tv[1])
    return win, name, val, hib


def _train_fingerprint(ctx: StepContext) -> Any:
    from pycaret_server.db import PipelineSpec

    p = ctx.params
    spec_id = p.get("pipeline_spec_id")
    ver = None
    if spec_id:
        base = ctx.db.get(PipelineSpec, str(spec_id))
        if base is not None:
            latest = ctx.db.scalars(
                select(PipelineSpec)
                .where(PipelineSpec.family_id == base.family_id, PipelineSpec.deleted_at.is_(None))
                .order_by(PipelineSpec.version.desc())
                .limit(1)
            ).first()
            ver = [latest.id, latest.version] if latest is not None else None
    return [ver, _data_fingerprint(ctx), p.get("ref")]


def _cancel_train(ctx: StepContext) -> None:
    run_id = ctx.state.get("training_run_id")
    if run_id:
        from pycaret_server.api.runs import _cancel_active_trials  # noqa: PLC2701
        from pycaret_server.runs.orchestrator import get_orchestrator, reconcile_run_status

        try:
            get_orchestrator().cancel(run_id)
            _cancel_active_trials(ctx.db, run_id)
            reconcile_run_status(ctx.db, run_id)
        except Exception:  # noqa: BLE001 - best effort: the pipeline run is cancelled anyway
            _log.debug("training run cancel failed", exc_info=True)
    ext = ctx.state.get("custom_job_id")
    if ext:
        try:
            interfaces.custom_job_backend().cancel(ctx.db, ext)
        except Exception:  # noqa: BLE001
            _log.debug("custom job cancel failed", exc_info=True)


@handler("train", fingerprint=_train_fingerprint, cancel=_cancel_train)
def train(ctx: StepContext) -> Any:
    if (ctx.params.get("mode") or "automl") == "custom":
        return _custom_job(ctx, "train")
    return _train_automl(ctx)


def _source_of_dataset(db: Session, dataset_id: str | None) -> str | None:
    from pycaret_server.db import Dataset

    ds = db.get(Dataset, dataset_id) if dataset_id else None
    return ds.data_source_id if ds is not None else None


def _train_automl(ctx: StepContext) -> Any:
    from pycaret_server.api.model_selection import run_plan_from_selection, validate_model_selection
    from pycaret_server.api.schemas import RunCreate
    from pycaret_server.db import Experiment, PipelineSpec, Project, Run
    from pycaret_server.runs.dispatch import dispatch_run

    db = ctx.db
    run_id = ctx.state.get("training_run_id")
    if not run_id:
        base = db.get(PipelineSpec, str(_need(ctx, "pipeline_spec_id")))
        if base is None:
            raise _not_found("pipeline recipe", ctx.params.get("pipeline_spec_id"))
        spec = (
            db.scalars(
                select(PipelineSpec)
                .where(PipelineSpec.family_id == base.family_id, PipelineSpec.deleted_at.is_(None))
                .order_by(PipelineSpec.version.desc())
                .limit(1)
            ).first()
            or base
        )
        exp = db.get(Experiment, spec.experiment_id)
        proj = db.get(Project, exp.project_id) if exp is not None else None
        if exp is None or proj is None or proj.workspace_id != ctx.workspace_id:
            raise _not_found("pipeline recipe", base.id)
        selection = dict(spec.model_selection_json or {})
        validate_model_selection(exp.task, selection)
        plan, model_id, plan_params = run_plan_from_selection(selection, exp.task)
        if ctx.params.get("plan"):
            plan = ctx.params["plan"]
        if ctx.params.get("model_id"):
            model_id = ctx.params["model_id"]
        ds_id = ctx.params.get("data_source_id")
        if ds_id:
            _data_source(ctx, ds_id)
        body = RunCreate(
            plan=plan,
            model_id=model_id,
            plan_params=plan_params,
            data_source_id=ds_id or _source_of_dataset(db, spec.dataset_id),
        )
        run = dispatch_run(
            db,
            exp,
            body,
            user_id=ctx.user_id or exp.created_by,
            triggered_by="pipeline",
            triggered_by_id=ctx.run_id,
            pipeline_spec=spec,
        )
        ctx.state.update(training_run_id=run.id, task=exp.task)
        ctx.artifact("run", run.id, "training run")
        ctx.log(f"training run {run.id} started")
        return Waiting(poll_seconds=2.0)
    run = db.get(Run, run_id)
    if run is None:
        raise _not_found("run", run_id)
    db.refresh(run)
    if not _terminal_run(run.status):
        return Waiting(poll_seconds=2.0)
    if run.status != "succeeded":
        raise _failed(f"training run {run.status}: {run.error or ''}".strip(), f"run {run.status}")
    task = ctx.state.get("task")
    trial, metric, value, hib = best_trial(db, run, task)
    if trial is None:
        raise _failed("the training run produced no usable model", "no model", retryable=False)
    ctx.artifact("trial", trial.id, "best model")
    return {
        "mode": "automl",
        "run_id": run.id,
        "status": run.status,
        "task": task,
        "metric": metric,
        "metric_value": value,
        "higher_is_better": hib,
        "best_trial_id": trial.id,
        "best_model_id": trial.model_id,
        "metrics": dict(trial.metrics or {}),
    }


def _custom_job(ctx: StepContext, kind: str) -> Any:
    """Submit ``repo_id`` / ``entrypoint`` to a compute agent and follow it (DLTRAIN interface)."""
    backend = interfaces.custom_job_backend()
    ext = ctx.state.get("custom_job_id")
    try:
        if not ext:
            spec = {
                "kind": kind,
                "repo_id": _need(ctx, "repo_id"),
                "ref": ctx.params.get("ref"),
                "entrypoint": _need(ctx, "entrypoint"),
                "args": ctx.params.get("args") or {},
                "agent_id": ctx.params.get("agent_id"),
                "pipeline_run_id": ctx.run_id,
                # dltrain jobs (INT21b seam): who started it, where it is filed, how it runs.
                "user_id": ctx.user_id,
                "project_id": ctx.params.get("project_id"),
                "environment_id": ctx.params.get("environment_id"),
                "register_name": ctx.params.get("register_name"),
            }
            ext = backend.submit(ctx.db, ctx.workspace_id, spec)
            ctx.state["custom_job_id"] = ext
            ctx.log(f"job {ext} submitted to a compute agent")
            return Waiting(poll_seconds=3.0)
        res = backend.poll(ctx.db, ext)
    except interfaces.BackendUnavailableError as exc:
        raise _unavailable(exc) from exc
    if res.get("logs"):
        ctx.log(str(res["logs"])[-MAX_LOG_LINE:])
    state = res.get("state")
    if state in ("queued", "running"):
        return Waiting(poll_seconds=3.0)
    if state != "succeeded":
        err = str(res.get("error") or state or "the job failed")
        raise _failed(err, err)
    ctx.artifact("custom_job", str(ext))
    out = res.get("output")
    if kind == "train":
        data = dict(out or {})
        data.setdefault("mode", "custom")
        data.setdefault("job_id", ext)
        return data
    return {"job_id": ext, "output": out if out is not None else {}}


@handler(
    "python",
    fingerprint=lambda ctx: [
        ctx.params.get("repo_id"),
        ctx.params.get("ref"),
        ctx.params.get("entrypoint"),
        ctx.params.get("args"),
        ctx.params.get("output_dataset"),
    ],
    cancel=_cancel_train,
)
def python_step(ctx: StepContext) -> Any:
    res = _custom_job(ctx, "function")
    if isinstance(res, Waiting):
        return res
    from pycaret_server.pipedag import dataset_output

    spec = dataset_output.spec_of(ctx.params)
    if spec is not None:
        out = res.get("output") if isinstance(res, dict) else None
        run_id = (out or {}).get("tracking_run_id") if isinstance(out, dict) else None
        res = {**res, "dataset": dataset_output.register(ctx, run_id, spec)}
        ctx.log(f"output kept as dataset version {res['dataset']['version']} ({res['dataset']['status']})")
    return res


# ----------------------------------------------------------------- notebooks


def _notebook_fingerprint(ctx: StepContext) -> Any:
    return [ctx.params.get("notebook_id"), ctx.params.get("version"), ctx.params.get("parameters")]


def _cancel_notebook(ctx: StepContext) -> None:
    run_id = ctx.state.get("notebook_run_id")
    if not run_id:
        return
    from pycaret_server.db import NotebookRun
    from pycaret_server.notebooks import jobs as nb_jobs

    run = ctx.db.get(NotebookRun, run_id)
    if run is not None:
        nb_jobs.cancel_run(ctx.db, run)


def _notebook_user(ctx: StepContext) -> str:
    """Who the notebook run is filed under: the person who started the pipeline run, else its owner."""
    if ctx.user_id:
        return ctx.user_id
    from pycaret_server.pipedag.models import PipedagPipeline

    pipe = ctx.db.get(PipedagPipeline, ctx.pipeline_id)
    if pipe is not None and pipe.created_by:
        return pipe.created_by
    raise StepError(
        "pipeline_param_missing", "a notebook step needs a person to run it", retryable=False, param="user"
    )


@handler("notebook", fingerprint=_notebook_fingerprint, cancel=_cancel_notebook)
def notebook_step(ctx: StepContext) -> Any:
    """Run a saved notebook through the notebooks job API (``notebooks.jobs.submit_run``) and follow it."""
    from pycaret_server.db import Notebook, NotebookRun
    from pycaret_server.errors import ApiError
    from pycaret_server.notebooks import jobs as nb_jobs

    db = ctx.db
    run_id = ctx.state.get("notebook_run_id")
    if not run_id:
        nb_id = _need(ctx, "notebook_id")
        nb = db.get(Notebook, str(nb_id))
        if nb is None or nb.workspace_id != ctx.workspace_id:
            raise _not_found("notebook", nb_id)
        version = ctx.params.get("version")
        parameters = ctx.params.get("parameters")
        if parameters is not None and not isinstance(parameters, dict):
            raise _failed("parameters must be an object", "parameters must be an object", retryable=False)
        try:
            run = nb_jobs.submit_run(
                db,
                nb=nb,
                user_id=_notebook_user(ctx),
                parameters=parameters or None,
                version=int(version) if version not in (None, "") else None,
                agent_id=ctx.params.get("agent_id") or None,
                trigger="pipeline",
            )
        except ApiError as exc:
            db.rollback()
            if exc.code == "notebook_servers_disabled":
                raise StepError(
                    "pipeline_notebooks_unavailable", str(exc.detail), retryable=False
                ) from exc
            # Caps and "no agent" can clear on their own; bad input cannot.
            retry = exc.status_code in (409, 429) or exc.status_code >= 500
            raise _failed(str(exc.detail), f"{exc.code}: {exc.detail}", retryable=retry) from exc
        ctx.state["notebook_run_id"] = run.id
        ctx.artifact("notebook_run", run.id, nb.name)
        ctx.log(f"notebook run {run.id} queued (version {run.version})")
        return Waiting(poll_seconds=5.0)
    run = db.get(NotebookRun, run_id)
    if run is None:
        raise _not_found("notebook run", run_id)
    db.refresh(run)
    if run.status in ("queued", "running"):
        return Waiting(poll_seconds=5.0)
    if run.status != "succeeded":
        err = run.error or f"the notebook run {run.status}"
        if run.error_cells:
            err = f"{err} ({run.error_cells} cell(s) failed)"
        raise _failed(err, err)
    return {
        "notebook_run_id": run.id,
        "notebook_id": run.notebook_id,
        "version": run.version,
        "status": run.status,
        "parameters": run.parameters or {},
        "duration_ms": run.duration_ms,
        "has_output": bool(run.output_uri),
    }


# ----------------------------------------------------------------- evaluation


def _eval_fingerprint(ctx: StepContext) -> Any:
    return [ctx.params, {k: v.get("output") for k, v in ctx.upstream.items()}]


@handler("evaluate", fingerprint=_eval_fingerprint)
def evaluate(ctx: StepContext) -> Any:
    from pycaret_server import retraining
    from pycaret_server.db import Deployment, Experiment, Run, Trial

    db = ctx.db
    p = ctx.params
    src = ctx.output_of(p["run_from"]) if p.get("run_from") else {}
    src = src if isinstance(src, dict) else {}
    run_id = p.get("run_id") or src.get("run_id")
    metric = p.get("metric") or src.get("metric")
    task = src.get("task")
    trial = None
    run = None
    if run_id:
        run = db.get(Run, str(run_id))
        if run is None:
            raise _not_found("run", run_id)
        exp = db.get(Experiment, run.experiment_id)
        task = exp.task if exp is not None else task
        trial, metric, value, hib = best_trial(db, run, task, p.get("metric"))
    else:
        metrics = src.get("metrics") or {}
        if not metric:
            metric = retraining.pick_primary_metric(None, metrics, task)
        value = _num(metrics.get(metric)) if metric else None
        hib = retraining.higher_is_better(metric, task) if metric else True
    if metric is None or value is None:
        raise _failed(
            "the candidate reported no value for the metric", str(metric), retryable=False
        )

    reasons: list[str] = []
    passed = True
    lo, hi = _num(p.get("min")), _num(p.get("max"))
    if lo is not None and value < lo:
        passed = False
        reasons.append(f"{metric} {value:.4f} is below the minimum {lo}")
    if hi is not None and value > hi:
        passed = False
        reasons.append(f"{metric} {value:.4f} is above the maximum {hi}")
    champion_value: float | None = None
    delta: float | None = None
    basis = None
    dep_id = p.get("champion_deployment_id")
    if dep_id:
        dep = db.get(Deployment, str(dep_id))
        if dep is None or dep.workspace_id != ctx.workspace_id:
            raise _not_found("deployment", dep_id)
        cur_metrics = retraining.current_model_metrics(db, dep)
        cand = value
        cur = _num((cur_metrics or {}).get(metric))
        basis = "stored_metrics"
        if p.get("same_holdout", True) and run is not None and trial is not None and cur_metrics:
            try:
                same = retraining.score_same_holdout(db, run, dep, trial, metric, task)
                cur, cand, basis = same.current, same.candidate, "same_holdout"
            except Exception as exc:  # noqa: BLE001 - fall back to the stored scores
                ctx.log(f"same-holdout scoring unavailable ({type(exc).__name__}); using stored metrics")
        if cur is None:
            ctx.log("the champion has no recorded value: the candidate is accepted")
        else:
            champion_value, value = cur, cand
            delta = (cand - cur) if hib else (cur - cand)
            margin = _num(p.get("margin")) or 0.0
            required = margin * abs(cur) if p.get("margin_type") == "relative" else margin
            if not (delta > 0 and delta >= required):
                passed = False
                reasons.append(
                    f"{metric} {cand:.4f} does not beat the champion {cur:.4f} "
                    f"by the required {required:.4f}"
                )
    tail = f" vs champion {champion_value:.4f}" if champion_value is not None else ""
    ctx.log(("PASSED" if passed else "FAILED") + f": {metric}={value:.4f}{tail}")
    out = {
        "passed": passed,
        "metric": metric,
        "value": value,
        "higher_is_better": hib,
        "champion_value": champion_value,
        "delta": delta,
        "basis": basis,
        "reasons": reasons,
        "trial_id": trial.id if trial is not None else src.get("best_trial_id"),
        "run_id": run_id,
    }
    if not passed and p.get("on_fail", "fail") == "fail":
        text = "; ".join(reasons)
        raise StepError(
            "pipeline_gate_failed",
            text,
            retryable=False,
            metric=metric,
            value=round(value, 6),
            detail=text,
        )
    return out


# ------------------------------------------------------------------- release


def _candidate(ctx: StepContext) -> dict[str, Any]:
    src = ctx.output_of(ctx.params.get("from"), what="from")
    if not isinstance(src, dict) or not (src.get("best_trial_id") or src.get("trial_id")):
        raise _failed("the referenced step produced no model", "no trial", retryable=False)
    return src


@handler("register")
def register(ctx: StepContext) -> Any:
    from datetime import UTC, datetime

    from pycaret_server.db import (
        Experiment,
        Project,
        RegisteredModel,
        RegisteredModelVersion,
        Run,
        Trial,
    )

    db = ctx.db
    src = _candidate(ctx)
    trial_id = ctx.params.get("trial_id") or src.get("trial_id") or src.get("best_trial_id")
    trial = db.get(Trial, str(trial_id))
    if trial is None or not trial.stored_path:
        raise _not_found("trial", trial_id)
    run = db.get(Run, trial.run_id)
    exp = db.get(Experiment, run.experiment_id) if run is not None else None
    proj = db.get(Project, exp.project_id) if exp is not None else None
    if run is None or proj is None or proj.workspace_id != ctx.workspace_id:
        raise _not_found("trial", trial.id)
    name = str(_need(ctx, "model_name"))[:128]
    rm = db.scalars(
        select(RegisteredModel).where(
            RegisteredModel.workspace_id == ctx.workspace_id, RegisteredModel.name == name
        )
    ).first()
    existing = None
    if rm is None:
        rm = RegisteredModel(
            workspace_id=ctx.workspace_id,
            project_id=proj.id,
            name=name,
            description=f"Created by pipeline run {ctx.run_id}",
            created_by=ctx.user_id or exp.created_by,
        )
        db.add(rm)
        db.flush()
    else:
        existing = db.scalars(
            select(RegisteredModelVersion).where(
                RegisteredModelVersion.registered_model_id == rm.id,
                RegisteredModelVersion.trial_id == trial.id,
            )
        ).first()
    if existing is not None:  # a rerun registers the same trial once
        ctx.log(f"trial already registered as version {existing.version}")
        rmv = existing
    else:
        last = db.scalars(
            select(RegisteredModelVersion)
            .where(RegisteredModelVersion.registered_model_id == rm.id)
            .order_by(RegisteredModelVersion.version.desc())
            .limit(1)
        ).first()
        rmv = RegisteredModelVersion(
            registered_model_id=rm.id,
            version=(last.version if last else 0) + 1,
            run_id=run.id,
            trial_id=trial.id,
            stored_path=trial.stored_path,
            sha256=trial.sha256,
            size_bytes=trial.size_bytes,
            params=dict(trial.params or {}),
            metrics=dict(trial.metrics or {}),
            status="staging",
            promoted_by=ctx.user_id,
            promoted_at=datetime.now(UTC),
            notes=str(ctx.params.get("notes") or f"Registered by pipeline run {ctx.run_id}")[:1000],
        )
        db.add(rmv)
    db.commit()
    ctx.artifact("registered_model_version", rmv.id, f"{rm.name} v{rmv.version}")
    ctx.log(f"registered {rm.name} v{rmv.version}")
    return {
        "registered_model_id": rm.id,
        "version_id": rmv.id,
        "version": rmv.version,
        "model_name": rm.name,
        "trial_id": trial.id,
        "run_id": run.id,
    }


def _deployment(ctx: StepContext) -> Any:
    from pycaret_server.db import Deployment

    dep = ctx.db.get(Deployment, str(_need(ctx, "deployment_id")))
    if dep is None or dep.workspace_id != ctx.workspace_id:
        raise _not_found("deployment", ctx.params.get("deployment_id"))
    return dep


def _promote_candidate(ctx: StepContext, dep: Any, *, gated: bool) -> tuple[Any, Any]:
    from pycaret_server import retraining
    from pycaret_server.db import RetrainDecision, Run, Trial

    src = _candidate(ctx)
    trial_id = src.get("trial_id") or src.get("best_trial_id")
    trial = ctx.db.get(Trial, trial_id)
    run = ctx.db.get(Run, trial.run_id) if trial is not None else None
    if trial is None or run is None:
        raise _not_found("trial", trial_id)
    rmv_id = None
    if ctx.params.get("register_from"):
        reg = ctx.output_of(ctx.params["register_from"], what="register_from") or {}
        rmv_id = reg.get("version_id")
    # Never added to the session: ``_promote`` only reads it and fills in a few fields.
    decision = RetrainDecision(
        workspace_id=dep.workspace_id,
        deployment_id=dep.id,
        status="pending",
        created_by=ctx.user_id,
        margin=0.0,
        margin_type="absolute",
    )
    pipe = retraining._promote(  # noqa: SLF001
        ctx.db, dep, trial, run, decision, gated=gated, existing_rmv_id=rmv_id
    )
    return pipe, trial


def _cancel_approval(ctx: StepContext) -> None:
    from pycaret_server.db import ModelApproval

    appr = ctx.state.get("approval_id")
    row = ctx.db.get(ModelApproval, appr) if appr else None
    if row is not None and row.state == "pending":
        row.state = "cancelled"
        ctx.db.commit()


@handler("approval", cancel=_cancel_approval)
def approval(ctx: StepContext) -> Any:
    from pycaret_server import model_approvals
    from pycaret_server.db import DeploymentChallenger, ModelApproval

    db = ctx.db
    dep = _deployment(ctx)
    appr_id = ctx.state.get("approval_id")
    if not appr_id:
        pipe, trial = _promote_candidate(ctx, dep, gated=True)
        ch = db.scalars(
            select(DeploymentChallenger).where(
                DeploymentChallenger.deployment_id == dep.id,
                DeploymentChallenger.pipeline_id == pipe.id,
            )
        ).first()
        row = model_approvals.find_pending(
            db, dep.id, model_approvals.PROMOTE_CHALLENGER, ch.id if ch else None
        )
        if ch is None or row is None:
            raise _failed("the approval request could not be opened", "no request", retryable=False)
        if ctx.params.get("note"):
            row.request_note = str(ctx.params["note"])[:500]
            db.commit()
        ctx.state.update(
            approval_id=row.id, pipeline_id=pipe.id, challenger_id=ch.id, trial_id=trial.id
        )
        ctx.artifact("approval", row.id, "approval request")
        ctx.log(f"approval {row.id} requested on {dep.endpoint_slug}")
        return Waiting(poll_seconds=15.0, release=True)
    row = db.get(ModelApproval, appr_id)
    if row is None:
        raise _not_found("approval", appr_id)
    db.refresh(row)
    if row.state == "pending":
        return Waiting(poll_seconds=15.0, release=True)
    out = {
        "approval_id": row.id,
        "state": row.state,
        "pipeline_id": ctx.state.get("pipeline_id"),
        "challenger_id": ctx.state.get("challenger_id"),
        "trial_id": ctx.state.get("trial_id"),
        "decided_by": row.decided_by,
        "reason": row.decision_reason,
        "deployment_id": dep.id,
    }
    if row.state == "approved" or ctx.params.get("on_reject") == "continue":
        return out
    raise StepError(
        "pipeline_approval_rejected",
        f"the approval was {row.state}",
        retryable=False,
        state=row.state,
        detail=row.decision_reason or row.state,
    )


@handler("deploy")
def deploy(ctx: StepContext) -> Any:
    from pycaret_server import model_approvals
    from pycaret_server.db import Deployment

    db = ctx.db
    dep = _deployment(ctx)
    if ctx.params.get("approval_from"):
        appr = ctx.output_of(ctx.params["approval_from"], what="approval_from") or {}
        db.refresh(dep)
        if appr.get("state") != "approved":
            raise StepError(
                "pipeline_approval_required",
                "the approval was not granted",
                retryable=False,
                detail=str(appr.get("state")),
            )
        ctx.artifact("deployment", dep.id, dep.endpoint_slug)
        return {
            "deployment_id": dep.id,
            "pipeline_id": appr.get("pipeline_id"),
            "live": dep.pipeline_id == appr.get("pipeline_id"),
            "via": "approval",
        }
    if model_approvals.is_required(db, dep.workspace_id):
        raise StepError(
            "pipeline_approval_required",
            "this workspace requires an approval before a model goes live: add an approval step",
            retryable=False,
            detail="approval step missing",
        )
    from pycaret_server import validation

    # Independent validation required: the model is parked as a challenger with a validation
    # request (same path as a scheduled retrain), never put live by the pipeline.
    needs_validation = validation.is_active(db, dep.workspace_id, dep.pipeline_id)
    pipe, _trial = _promote_candidate(ctx, dep, gated=needs_validation)
    dep = db.get(Deployment, dep.id)
    db.refresh(dep)
    ctx.artifact("deployment", dep.id, dep.endpoint_slug)
    ctx.artifact("pipeline", pipe.id, f"{pipe.name} v{pipe.version}")
    if needs_validation:
        ctx.log("independent validation is required: the model waits as a challenger")
    return {
        "deployment_id": dep.id,
        "pipeline_id": pipe.id,
        "live": dep.pipeline_id == pipe.id,
        "via": "validation" if needs_validation else "direct",
    }


@handler("batch_predict")
def batch_predict(ctx: StepContext) -> Any:
    from pycaret_server.db import Job
    from pycaret_server.worker import _HANDLERS  # noqa: PLC2701

    dep = _deployment(ctx)
    ds = _data_source(ctx, _need(ctx, "input_data_source_id"))
    fn = _HANDLERS.get("batch_predict")
    if fn is None:
        raise _failed("batch prediction is not available", "batch_predict", retryable=False)
    job = Job(
        kind="batch_predict",
        status="queued",
        payload={"deployment_id": dep.id, "input_data_source_id": ds.id},
        queue="default",
        correlation_id=ctx.run_id,
    )
    ctx.db.add(job)
    ctx.db.commit()
    ctx.db.refresh(job)
    try:
        fn(job, ctx.db)
    except Exception as exc:  # noqa: BLE001
        raise _failed(f"{type(exc).__name__}: {exc}", type(exc).__name__) from exc
    ctx.artifact("job", job.id, "batch prediction")
    return {"job_id": job.id, "deployment_id": dep.id, "input_data_source_id": ds.id}


# ----------------------------------------------------------------------- flow


@handler("notify")
def notify(ctx: StepContext) -> Any:
    from pycaret_server.webhooks import fire_event

    event = str(ctx.params.get("event") or "pipeline.notify")[:64]
    payload = {
        "workspace_id": ctx.workspace_id,
        "pipeline_id": ctx.pipeline_id,
        "pipeline_run_id": ctx.run_id,
        "step_id": ctx.step_id,
        "message": str(_need(ctx, "message"))[:2000],
        "data": ctx.params.get("payload") or {},
    }
    n = fire_event(event, payload)
    ctx.log(f"{event} sent to {n} subscription(s)")
    return {"event": event, "delivered_to": n}


@handler("condition")
def condition(ctx: StepContext) -> Any:
    value = ctx.params.get("expression")
    return {"result": bool(value), "value": value}


# ---------------------------------------------------------------------- cache


def cache_key(ctx: StepContext, params: dict[str, Any]) -> str | None:
    """Hash of everything a cacheable step's result depends on (``None`` = never cache)."""
    entry = HANDLERS.get(ctx.type)
    if entry is None:
        return None
    try:
        fp = entry.fingerprint(ctx) if entry.fingerprint else None
    except Exception:  # noqa: BLE001 - an unreadable fingerprint must never serve a stale hit
        _log.debug("fingerprint failed for %s", ctx.type, exc_info=True)
        return None
    blob = json.dumps(
        {"v": 1, "type": ctx.type, "ws": ctx.workspace_id, "params": params, "fp": fp},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(blob.encode("utf8")).hexdigest()


# ------------------------------------------------------------------- agents-ship: AI agent step


def _register_agent_step_type() -> None:
    """The ``agent`` step type in the palette and validator (kept beside its handler)."""
    from pycaret_server.pipedag.catalog import STEP_TYPES, _p

    STEP_TYPES.setdefault(
        "agent",
        {
            "label": "AI agent",
            "category": "code",
            "description": (
                "Run an AI agent of the workspace on a task and use its final answer. Its tools, "
                "limits and approvals apply: a change waits for an approver, never runs by itself."
            ),
            "cacheable": False,
            "side_effects": True,
            "waits": True,
            "params": [
                _p("agent", required=True, description="agent name or id"),
                _p("version", "number", description="agent version; default the latest"),
                _p("input", "any", description="the task given to the agent"),
                _p("from", description="id of a step whose output is passed to the agent as upstream"),
            ],
        },
    )


_register_agent_step_type()


def _cancel_agent(ctx: StepContext) -> None:
    run_id = ctx.state.get("agent_run_id")
    if not run_id:
        return
    from pycaret_server.agent_runtime.executor import _finish
    from pycaret_server.agent_runtime.models import AgentRtRun

    run = ctx.db.get(AgentRtRun, run_id)
    if run is None or run.status in ("succeeded", "failed", "cancelled"):
        return
    run.cancel_requested = True
    if run.status in ("queued", "waiting_approval"):
        _finish(ctx.db, run, "cancelled", code="agent_cancelled")
    else:
        ctx.db.commit()


@handler("agent", cancel=_cancel_agent)
def agent_step(ctx: StepContext) -> Any:
    """Start an agent run (filed under the pipeline run's person) and follow it to its answer."""
    from pycaret_server.agent_runtime import dispatch, limits, ship
    from pycaret_server.agent_runtime.models import AgentRtAgent, AgentRtRun, AgentRtVersion
    from pycaret_server.db import User
    from pycaret_server.errors import ApiError

    db = ctx.db
    run_id = ctx.state.get("agent_run_id")
    if not run_id:
        ref = str(_need(ctx, "agent"))
        agent = db.get(AgentRtAgent, ref)
        if agent is None or agent.workspace_id != ctx.workspace_id:
            agent = db.scalar(select(AgentRtAgent).where(AgentRtAgent.workspace_id == ctx.workspace_id,
                                                         AgentRtAgent.name == ref))  # fmt: skip
        if agent is None or agent.status != "active":
            raise _not_found("agent", ref)
        number = ctx.params.get("version") or agent.latest_version
        version = db.scalar(select(AgentRtVersion).where(AgentRtVersion.agent_id == agent.id,
                                                         AgentRtVersion.version == int(number)))  # fmt: skip
        if version is None:
            raise _not_found("agent version", number)
        user = db.get(User, _notebook_user(ctx))
        if user is None or not user.is_active:
            raise StepError("pipeline_param_missing", "an agent step needs a person to run it",
                            retryable=False, param="user")  # fmt: skip
        try:
            limits.check_new_run(db, ctx.workspace_id)
            ship.check_budget(db, agent)
        except ApiError as exc:
            db.rollback()
            raise _failed(str(exc.detail), f"{exc.code}: {exc.detail}", retryable=True) from exc
        run_input: Any = ctx.params.get("input")
        if ctx.params.get("from"):
            run_input = {"input": run_input, "upstream": ctx.output_of(ctx.params["from"], what="from")}
        run = dispatch.start_run(db, agent, version, user, run_input,
                                 trigger={"kind": "pipeline", "pipeline_run_id": ctx.run_id,
                                          "step": ctx.key})  # fmt: skip
        ctx.state["agent_run_id"] = run.id
        ctx.artifact("agent_run", run.id, agent.name)
        ctx.log(f"agent run {run.id} queued ({agent.name} v{version.version})")
        return Waiting(poll_seconds=2.0)
    run = db.get(AgentRtRun, run_id)
    if run is None:
        raise _not_found("agent run", run_id)
    db.refresh(run)
    if run.status in ("queued", "running"):
        return Waiting(poll_seconds=2.0)
    if run.status == "waiting_approval":
        ctx.log("the agent waits for a person to approve one of its actions")
        return Waiting(poll_seconds=15.0, release=True)
    if run.status != "succeeded":
        err = f"the agent run {run.status}" + (f" ({run.error_code})" if run.error_code else "")
        raise _failed(err, err, retryable=False)
    out = run.output if isinstance(run.output, dict) else {"answer": run.output}
    return {"agent_run_id": run.id, "answer": out.get("answer"), "steps": run.steps,
            "tool_calls": run.tool_calls, "cost_usd": round(run.cost_micro / 1e6, 6)}  # fmt: skip
