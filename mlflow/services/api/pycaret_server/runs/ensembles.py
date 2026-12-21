"""Blend / Stack ensembles built from a finished run's trials.

The results screen lets a user pick 2-10 succeeded trials of one run and
combine them. The combination runs as a *new trial in the same run*:

1. ``POST /runs/{run_id}/ensembles`` validates the request
   (:func:`resolve_ensemble`) and persists a queued ``Trial`` (kind
   ``blended`` / ``stacked``, ``parent_trial_ids`` = the members) plus one
   ``Job(kind="ensemble")`` (:func:`create_ensemble_trial`).
2. :func:`execute_ensemble_job` re-fits the experiment with the run's own
   snapshot (same data, same setup params, same ``session_id``) so the
   train/holdout split and CV folds match the members', loads the members'
   fitted pipelines from the object store and calls the engine's
   ``blend_models`` / ``stack_models``. The member artifacts are only read,
   never rewritten; the ensemble gets its own artifact key.

Run status contract: an ensemble is only accepted on a ``succeeded`` run and
never touches ``Run.status`` afterwards. If the ensemble fails, the run stays
``succeeded`` and only the ensemble trial shows ``failed`` with its error.

Validation and the options payload are engine-free (the soft-voting lookup
is injected), so they are unit-testable without fitting anything.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

from pycaret.core.label_pipeline import with_original_labels, without_labels
from sqlalchemy.orm import Session

from pycaret_server.db import Job, Run, Trial, get_session
from pycaret_server.errors import coded_params
from pycaret_server.runs.model_failures import coded_model_failure
from pycaret_server.runs.preflight import sanitize_metrics
from pycaret_server.runs.result_checks import drop_absurd_metrics, result_notes

_log = logging.getLogger(__name__)

MIN_MEMBERS = 2
MAX_MEMBERS = 10

#: Tasks whose engine has native ``blend_models`` / ``stack_models``.
SUPPORTED_TASKS = frozenset({"classification", "regression"})

#: Trial kinds that are themselves ensembles; nesting them is not offered.
ENSEMBLE_TRIAL_KINDS = frozenset({"blended", "stacked"})

BLEND_METHODS: dict[str, list[dict[str, str]]] = {
    "classification": [
        {
            "id": "soft",
            "label": "Soft voting",
            "description": "Averages the predicted class probabilities of every model.",
        },
        {
            "id": "hard",
            "label": "Hard voting",
            "description": "Each model casts one vote; the majority class wins.",
        },
    ],
    "regression": [
        {
            "id": "average",
            "label": "Averaging",
            "description": "Averages the predictions of every model.",
        },
    ],
}

#: Meta-learners offered for stacking, by engine registry id. The first entry
#: is the default (it matches the engine's own ``stack_models`` default).
META_LEARNERS: dict[str, list[dict[str, str]]] = {
    "classification": [
        {"id": "lr", "name": "Logistic Regression"},
        {"id": "rf", "name": "Random Forest"},
        {"id": "dt", "name": "Decision Tree"},
    ],
    "regression": [
        {"id": "lr", "name": "Linear Regression"},
        {"id": "ridge", "name": "Ridge Regression"},
        {"id": "rf", "name": "Random Forest"},
    ],
}

_METHOD_LABEL = {"soft": "soft voting", "hard": "hard voting", "average": "averaging"}


class Reason(NamedTuple):
    """Why something is unavailable: stable ``code`` + ``params`` for the web to
    localize (``runs:ensembles.reason.<code>``), English ``message`` as fallback."""

    code: str
    message: str
    params: dict[str, Any]


class EnsembleRequestError(ValueError):
    """A request the user can fix (mapped to HTTP 422).

    ``code`` / ``params`` are the stable, localizable form of the English message.
    """

    def __init__(self, message: str, code: str = "ensemble_invalid", **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.params = params

    @classmethod
    def from_reason(cls, reason: Reason) -> EnsembleRequestError:
        return cls(reason.message, reason.code, **reason.params)


@dataclass(frozen=True)
class ResolvedEnsemble:
    """A validated ensemble request, ready to persist."""

    kind: str  # "blend" | "stack"
    task: str
    member_ids: list[str]
    method: str | None  # blend: soft | hard | average
    meta_learner: str | None  # stack: engine registry id
    name: str
    model_id: str

    @property
    def trial_kind(self) -> str:
        return "blended" if self.kind == "blend" else "stacked"

    def describe(self, member_model_ids: list[str]) -> dict[str, Any]:
        """Recorded on the trial's ``params["_ensemble"]`` for the UI / audit."""
        return {
            "kind": self.kind,
            "method": self.method,
            "meta_learner": self.meta_learner,
            "member_trial_ids": list(self.member_ids),
            "member_model_ids": list(member_model_ids),
        }


# ------------------------------------------------------------- validation


def _task_of(run: Run) -> str:
    snap = run.snapshot or {}
    return str(snap.get("task") or snap.get("task_type") or "").lower()


def unreproducible_plan_params(plan_params: dict[str, Any] | None) -> str | None:
    """Evaluation settings the members used that ``blend_models`` /
    ``stack_models`` can't reproduce, described for the user (or ``None``).

    Members are fitted with ``create_model(model_id, **plan_params)``; an
    ensemble scored without the same settings would not be comparable.
    """
    found = _unreproducible(plan_params)
    return found[1] if found else None


def _unreproducible(plan_params: dict[str, Any] | None) -> tuple[str, str] | None:
    """``(code, English description)`` of the first setting ensembles can't reproduce."""
    pp = plan_params or {}
    if pp.get("cross_validation") is False:
        return (
            "ensemble_holdout_only",
            "holdout-only scoring (cross-validation turned off)",
        )
    if pp.get("probability_threshold") is not None:
        return "ensemble_custom_threshold", "a custom probability threshold"
    return None


def ensemble_cv_kwargs(plan_params: dict[str, Any] | None) -> dict[str, Any]:
    """The run's ``plan_params`` the ensemble verbs re-apply (fold / groups / round /
    fit_kwargs). Setup-level ``fold_groups`` need nothing here: the ensemble's
    experiment is rebuilt from the run's setup params."""
    pp = plan_params or {}
    out: dict[str, Any] = {}
    if pp.get("fold") is not None:
        out["fold"] = pp["fold"]
    if pp.get("groups") is not None:
        out["groups"] = pp["groups"]
    if isinstance(pp.get("round"), int) and not isinstance(pp.get("round"), bool):
        out["round"] = pp["round"]
    if isinstance(pp.get("fit_kwargs"), dict):
        out["fit_kwargs"] = dict(pp["fit_kwargs"])
    return out


def unsupported(run: Run) -> Reason | None:
    """Coded form of :func:`unsupported_reason`."""
    task = _task_of(run)
    if task not in SUPPORTED_TASKS:
        label = task.replace("_", " ") or "this"
        return Reason(
            "ensemble_task_unsupported",
            f"Blend and stack are only available for classification and regression, not {label} runs.",
            {"task": task},
        )
    if run.status != "succeeded":
        return Reason(
            "ensemble_run_not_succeeded",
            f"The run is {run.status}; wait for it to finish successfully before combining models.",
            {"status": run.status},
        )
    found = _unreproducible((run.snapshot or {}).get("plan_params"))
    if found:
        code, blocker = found
        return Reason(
            code,
            f"This run evaluated its models with {blocker}; ensembles can't reproduce it, "
            "so their scores wouldn't be comparable.",
            {},
        )
    return None


def unsupported_reason(run: Run) -> str | None:
    """Why ensembles can't be built on ``run`` at all, or ``None`` if they can."""
    r = unsupported(run)
    return r.message if r else None


def ineligibility(trial: Trial, run_id: str) -> Reason | None:
    """Coded form of :func:`trial_ineligibility`."""
    if trial.run_id != run_id:
        return Reason("ensemble_trial_other_run", "This model belongs to a different run.", {})
    if getattr(trial, "is_baseline", False):
        return Reason(
            "ensemble_trial_baseline", "Baseline reference models can't be part of an ensemble.", {}
        )
    if (trial.kind or "") in ENSEMBLE_TRIAL_KINDS:
        return Reason(
            "ensemble_trial_nested", "Ensembles can't be nested inside another ensemble.", {}
        )
    if trial.status != "succeeded":
        return Reason(
            "ensemble_trial_not_succeeded",
            "Only models that trained successfully can be combined.",
            {},
        )
    if not trial.stored_path:
        return Reason(
            "ensemble_trial_no_pipeline", "This model has no saved pipeline to combine.", {}
        )
    return None


def trial_ineligibility(trial: Trial, run_id: str) -> str | None:
    """Why ``trial`` can't be an ensemble member, or ``None`` if it can."""
    r = ineligibility(trial, run_id)
    return r.message if r else None


@lru_cache(maxsize=4)
def soft_voting_model_ids(task: str) -> frozenset[str]:
    """Registry ids whose estimator exposes ``predict_proba`` (engine lookup, cached)."""
    if task != "classification":
        return frozenset()
    from pycaret.api import catalogue
    from pycaret.core.tasks import TaskType

    containers = catalogue.model_containers(TaskType(task))
    return frozenset(
        mid for mid, c in containers.items() if getattr(c, "is_soft_voting_supported", False)
    )


def _supports_proba(trial: Trial, proba_ids: Iterable[str]) -> bool:
    return trial.model_id in set(proba_ids)


def _name_for(kind: str, n: int, method: str | None, meta_learner: str | None, task: str) -> str:
    if kind == "blend":
        return f"Blend ({n} models, {_METHOD_LABEL.get(method or '', method or '')})"
    meta_name = next(
        (m["name"] for m in META_LEARNERS.get(task, []) if m["id"] == meta_learner),
        meta_learner or "",
    )
    return f"Stack ({n} models, meta: {meta_name})"


def resolve_ensemble(
    *,
    run: Run,
    trials_by_id: dict[str, Trial],
    kind: str,
    trial_ids: list[str],
    method: str | None,
    meta_learner: str | None,
    proba_ids: Iterable[str],
) -> ResolvedEnsemble:
    """Validate an ensemble request. Raises :class:`EnsembleRequestError`.

    ``trials_by_id`` must hold every requested id that exists (any run);
    missing ids are reported as unknown.
    """
    unsupported_run = unsupported(run)
    if unsupported_run:
        raise EnsembleRequestError.from_reason(unsupported_run)
    task = _task_of(run)
    if kind not in ("blend", "stack"):
        raise EnsembleRequestError("kind must be 'blend' or 'stack'.", "ensemble_invalid_kind")

    ids: list[str] = []
    for tid in trial_ids:
        if tid not in ids:
            ids.append(tid)
    if len(ids) < MIN_MEMBERS:
        raise EnsembleRequestError(
            f"Select at least {MIN_MEMBERS} different models to combine.",
            "ensemble_too_few_models",
            min=MIN_MEMBERS,
        )
    if len(ids) > MAX_MEMBERS:
        raise EnsembleRequestError(
            f"An ensemble can combine at most {MAX_MEMBERS} models.",
            "ensemble_too_many_models",
            max=MAX_MEMBERS,
        )

    members: list[Trial] = []
    for tid in ids:
        t = trials_by_id.get(tid)
        if t is None:
            raise EnsembleRequestError(
                f"Model {tid!r} was not found in this run.",
                "ensemble_model_not_found",
                trial_id=tid,
            )
        why = ineligibility(t, run.id)
        if why:
            raise EnsembleRequestError(
                f"{t.name or t.model_id}: {why.message}",
                "ensemble_member_ineligible",
                model=t.name or t.model_id,
                member_code=why.code,
            )
        members.append(t)

    proba = frozenset(proba_ids)
    if kind == "blend":
        allowed = [m["id"] for m in BLEND_METHODS[task]]
        if method is None:
            if task == "classification":
                method = "soft" if all(_supports_proba(t, proba) for t in members) else "hard"
            else:
                method = "average"
        if method not in allowed:
            raise EnsembleRequestError(
                f"Blend method {method!r} is not valid for {task}; use one of: {', '.join(allowed)}.",
                "ensemble_bad_method",
                method=method,
                task=task,
                allowed=allowed,
            )
        if method == "soft":
            lacking = [t.name or t.model_id for t in members if not _supports_proba(t, proba)]
            if lacking:
                raise EnsembleRequestError(
                    "Soft voting needs class probabilities, which these models don't provide: "
                    f"{', '.join(lacking)}. Use hard voting instead.",
                    "ensemble_soft_needs_proba",
                    names=", ".join(lacking),
                    count=len(lacking),
                )
        meta_learner = None
    else:
        allowed = [m["id"] for m in META_LEARNERS[task]]
        meta_learner = meta_learner or allowed[0]
        if meta_learner not in allowed:
            raise EnsembleRequestError(
                f"Meta-learner {meta_learner!r} is not offered for {task}; "
                f"use one of: {', '.join(allowed)}.",
                "ensemble_bad_meta_learner",
                meta_learner=meta_learner,
                task=task,
                allowed=allowed,
            )
        method = None

    return ResolvedEnsemble(
        kind=kind,
        task=task,
        member_ids=[t.id for t in members],
        method=method,
        meta_learner=meta_learner,
        name=_name_for(kind, len(members), method, meta_learner, task),
        model_id=kind,
    )


def ensemble_options(run: Run, trials: list[Trial], proba_ids: Iterable[str]) -> dict[str, Any]:
    """What the results screen may offer for ``run`` (engine-free)."""
    task = _task_of(run)
    blocked = unsupported(run)
    reason = blocked.message if blocked else None
    proba = frozenset(proba_ids)

    def _trial_row(t: Trial) -> dict[str, Any]:
        why = blocked or ineligibility(t, run.id)
        return {
            "id": t.id,
            "eligible": why is None,
            "reason": why.message if why else None,
            "reason_code": why.code if why else None,
            "reason_params": why.params if why else {},
            "supports_proba": _supports_proba(t, proba) if task == "classification" else None,
        }

    return {
        "supported": reason is None,
        "reason": reason,
        "reason_code": blocked.code if blocked else None,
        "reason_params": blocked.params if blocked else {},
        "task": task,
        "min_members": MIN_MEMBERS,
        "max_members": MAX_MEMBERS,
        "blend_methods": BLEND_METHODS.get(task, []) if reason is None else [],
        "meta_learners": META_LEARNERS.get(task, []) if reason is None else [],
        "trials": [_trial_row(t) for t in trials],
    }


def member_setup_override(db: Session, members: list[Trial]) -> dict[str, Any]:
    """The setup-param override the members were trained with.

    Search runs train each trial on a preprocessing *variant*; members of an
    ensemble must share one so they see the same features. Plain runs have no
    override (``{}``).
    """
    from sqlalchemy import select

    overrides: dict[str, dict[str, Any]] = {}
    for t in members:
        job = db.scalars(
            select(Job).where(Job.correlation_id == t.id, Job.kind == "trial").limit(1)
        ).first()
        overrides[t.id] = dict(((job.payload or {}) if job else {}).get("variant_override") or {})
    distinct = {repr(sorted(o.items())) for o in overrides.values()}
    if len(distinct) > 1:
        raise EnsembleRequestError(
            "These models were trained with different preprocessing variants; "
            "pick models from the same variant.",
            "ensemble_mixed_variants",
        )
    return next(iter(overrides.values()), {})


# ------------------------------------------------------------- persistence


def create_ensemble_trial(
    db: Session,
    run: Run,
    resolved: ResolvedEnsemble,
    members: list[Trial],
    setup_override: dict[str, Any],
    *,
    user_id: str | None = None,
) -> Trial:
    """Persist the queued ensemble Trial + its Job, then submit the Job."""
    from pycaret_server.billing.account_limits import admit_run
    from pycaret_server.billing.plans import check_trial_dispatch
    from pycaret_server.config import get_settings

    snapshot = dict(run.snapshot or {})
    workspace_id = members[0].workspace_id
    setup_params = {**dict(snapshot.get("setup_params") or {}), **setup_override}
    check_trial_dispatch(db, workspace_id, requested=1, use_gpu=bool(setup_params.get("use_gpu")))
    admit_run(db, workspace_id, user_id)
    from pycaret_server import demo

    demo.claim_training(db, workspace_id)  # committed with the Trial below
    trial = Trial(
        run_id=run.id,
        experiment_id=run.experiment_id,
        workspace_id=workspace_id,
        name=resolved.name,
        model_id=resolved.model_id,
        kind=resolved.trial_kind,
        status="queued",
        is_best=False,
        parent_trial_ids=list(resolved.member_ids),
        params={"_ensemble": resolved.describe([t.model_id for t in members])},
        created_by_action_id=str(uuid.uuid4()),
    )
    db.add(trial)
    db.flush()  # assigns trial.id; trial + job commit together below

    queue = "gpu" if setup_params.get("use_gpu") else "default"
    job = Job(
        kind="ensemble",
        status="queued",
        run_id=run.id,
        queue=queue,
        correlation_id=trial.id,
        requested_resources={"gpu": 1} if queue == "gpu" else None,
        payload={
            **snapshot,
            "setup_params": setup_params,
            "run_id": run.id,
            "trial_id": trial.id,
            "experiment_id": run.experiment_id,
            "requested_by": user_id,
            "ensemble": {
                "kind": resolved.kind,
                "method": resolved.method,
                "meta_learner": resolved.meta_learner,
                "member_trial_ids": list(resolved.member_ids),
            },
        },
    )
    db.add(job)
    db.commit()
    db.refresh(trial)
    db.refresh(job)

    try:
        from pycaret_server.api.connections import record_lineage

        for t in members:
            record_lineage(
                db,
                workspace_id=workspace_id,
                source_kind="trial",
                source_id=t.id,
                target_kind="trial",
                target_id=trial.id,
                relation=resolved.trial_kind,
                metadata={"model_id": t.model_id},
            )
    except Exception:  # noqa: BLE001 — lineage is best-effort
        pass

    settings = get_settings()
    if settings.runs_backend == "redis":
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job.id, queue=job.queue, redis_url=settings.redis_url, training=True)
            return trial
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running in-process")

    from pycaret_server.runs.orchestrator import get_orchestrator

    try:
        get_orchestrator().submit_job(job.id, execute_ensemble_job)
    except Exception as exc:  # noqa: BLE001 — never leave a trial queued forever
        from pycaret_server.runs.orchestrator import fail_unsubmitted_jobs

        _log.exception("could not submit ensemble job %s", job.id)
        fail_unsubmitted_jobs(
            [job.id], f"Could not start the ensemble: {type(exc).__name__}: {exc}"
        )
        db.refresh(trial)
    return trial


# --------------------------------------------------------------- execution


def _load_pipeline(uri: str) -> Any:
    try:
        import cloudpickle
    except ImportError:  # cloudpickle is a server core dep; safety net only
        import pickle as cloudpickle  # type: ignore[no-redef]
    from pycaret_server.agents.trust import refuse_quarantine
    from pycaret_server.storage import get_object_store

    refuse_quarantine(uri)
    if "://" in uri:
        return without_labels(cloudpickle.loads(get_object_store().get_bytes(uri)))
    return without_labels(cloudpickle.loads(Path(uri).read_bytes()))


def _check_soft_voting(pipelines: list[Any], names: list[str]) -> None:
    lacking = []
    for p, n in zip(pipelines, names, strict=True):
        est = p.steps[-1][1] if hasattr(p, "steps") else p
        if not hasattr(est, "predict_proba"):
            lacking.append(n)
    if lacking:
        raise ValueError(
            "Soft voting needs class probabilities, which these models don't provide: "
            + ", ".join(lacking)
        )


def ensemble_recipe(members: list[Trial]) -> dict[str, Any]:
    """An ensemble's recipe: every member keeps its own (raw rows go to each).

    Members that share one recipe report it; otherwise ``mode`` is ``"members"``.
    ``members`` always lists each member's trial id, name and recipe.
    """
    listed = [
        {
            "trial_id": m.id,
            "name": m.name or m.model_id,
            "recipe": (m.params or {}).get("_recipe"),
        }
        for m in members
    ]
    recipes = [m["recipe"] for m in listed]
    first = recipes[0] if recipes else None
    if isinstance(first, dict) and all(
        isinstance(r, dict)
        and (r.get("mode"), r.get("variant_id"), r.get("steps"))
        == (first.get("mode"), first.get("variant_id"), first.get("steps"))
        for r in recipes
    ):
        shared = {k: v for k, v in first.items() if k != "applied"}
        return {**shared, "members": listed}
    return {
        "mode": "members",
        "variant_id": None,
        "name": "Each member keeps its own recipe",
        "steps": [],
        "notes": [],
        "members": listed,
    }


def execute_ensemble_job(job_id: str) -> None:
    """Fit one ensemble trial within the time its plan allows for one model."""
    from pycaret_server.runs.orchestrator import run_trial_job_limited

    run_trial_job_limited(job_id, _execute_ensemble_job, whole_run=False)


def _execute_ensemble_job(job_id: str) -> None:
    """Fit one ensemble trial. Shared by the in-process executor and the worker.

    Never changes ``Run.status``: a failure lands on the ensemble trial only.
    """
    from pycaret_server.runs.orchestrator import (
        _check_job_run,
        _check_trial_of_run,
        _cv_mean_metrics,
        _discard_artifact,
        _duration_ms,
        _extract_params,
        _finish_trial_if_active,
        _fire_run_event,
        _fit_experiment_from_payload,
    )
    from pycaret_server.storage import get_object_store

    session = get_session()
    try:
        job = session.get(Job, job_id)
        if job is None:
            return
        payload = job.payload or {}
        spec_in = payload.get("ensemble") or {}
        # The payload is stored (DB, Redis): its run must be the Job's and its
        # trial one of that run's, or nothing is touched.
        _check_job_run(job, payload.get("run_id"))
        trial = session.get(Trial, payload.get("trial_id"))
        run = session.get(Run, payload.get("run_id"))
        if trial is None or run is None:
            return
        _check_trial_of_run(trial, run)
        if trial.status not in ("queued", "running"):
            return  # already terminal (e.g. a retried redis delivery)

        trial.status = "running"
        trial.started_at = trial.started_at or datetime.now(UTC)
        session.commit()

        try:
            members = [session.get(Trial, tid) for tid in spec_in.get("member_trial_ids") or []]
            if any(m is None or not m.stored_path for m in members):
                raise ValueError("a member model or its saved pipeline no longer exists")
            # Members come from the payload: only trials of this run qualify.
            if any(m.run_id != run.id for m in members):  # type: ignore[union-attr]
                raise ValueError("a member model is not part of this run")
            # sklearn's Voting/Stacking meta-estimators fan out over a loky
            # process pool when n_jobs != 1; inside a server worker thread
            # that pool can't unpickle members loaded via cloudpickle (seen
            # on Windows) and it multiplies memory. Parallelism doesn't change
            # the metrics, so always fit the ensemble in-process.
            exp, _spec = _fit_experiment_from_payload(payload, run, setup_override={"n_jobs": 1})

            pipelines = [_load_pipeline(m.stored_path) for m in members]  # type: ignore[union-attr]
            names = [m.name or m.model_id for m in members]  # type: ignore[union-attr]
            cv_kwargs = ensemble_cv_kwargs(payload.get("plan_params"))

            if spec_in.get("kind") == "blend":
                method = spec_in.get("method") or "auto"
                if method == "soft":
                    _check_soft_voting(pipelines, names)
                engine_method = method if method in ("soft", "hard") else "auto"
                result = exp.blend_models(pipelines, method=engine_method, **cv_kwargs)
            elif spec_in.get("kind") == "stack":
                result = exp.stack_models(
                    pipelines, meta_model=spec_in.get("meta_learner") or None, **cv_kwargs
                )
            else:
                raise ValueError(f"unknown ensemble kind {spec_in.get('kind')!r}")

            pipeline = getattr(result, "pipeline", None)
            if pipeline is None:
                raise RuntimeError("the engine returned no fitted ensemble")

            try:
                import cloudpickle
            except ImportError:
                import pickle as cloudpickle  # type: ignore[no-redef]
            blob = cloudpickle.dumps(with_original_labels(pipeline, exp))
            # Keyed by the trial id: a fresh, never-reused key, so no earlier
            # artifact (member or ensemble) is ever overwritten.
            uri = get_object_store().put_bytes(
                f"runs/{run.id}/trials/ensemble-{trial.id}.pkl", blob
            )

            finished = datetime.now(UTC)
            # Same rule as the member trials, so the leaderboard compares
            # like with like.
            metrics, notes = sanitize_metrics(
                _cv_mean_metrics(getattr(result, "metrics", None)), _spec.task.value
            )
            metrics, absurd = drop_absurd_metrics(metrics)
            notes = [
                *_spec.preflight_notes,
                *notes,
                *absurd,
                *result_notes(exp, pipeline, _spec.task.value, metrics),
            ]
            if _finish_trial_if_active(
                session,
                trial.id,
                {
                    "metrics": metrics,
                    "stored_path": uri,
                    "sha256": hashlib.sha256(blob).hexdigest(),
                    "size_bytes": len(blob),
                    "params": {
                        **dict(trial.params or {}),
                        **_extract_params(pipeline),
                        "_recipe": ensemble_recipe(members),  # type: ignore[arg-type]
                        **({"_notes": notes} if notes else {}),
                    },
                    "status": "succeeded",
                    "error": None,
                    "finished_at": finished,
                    "duration_ms": _duration_ms(trial.started_at, finished),
                },
            ):
                _fire_run_event(run.id, "trial.succeeded")
            else:
                _discard_artifact(uri)  # cancelled while it was being built
        except Exception as exc:  # noqa: BLE001
            _log.exception("ensemble job %s failed", job_id)
            session.rollback()
            finished = datetime.now(UTC)
            failure: dict[str, Any] = {
                "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
                "finished_at": finished,
                "duration_ms": _duration_ms(trial.started_at, finished),
            }
            err_code, err_params = coded_params(
                coded_model_failure(exc, model_id=trial.model_id or "ensemble")
            )
            if err_code is not None:
                # Merge: keep the ``_ensemble`` record next to the machine error.
                failure["params"] = {
                    **(trial.params or {}),
                    "_error": {"code": err_code, "params": err_params},
                }
            if _finish_trial_if_active(session, trial.id, failure):
                _fire_run_event(run.id, "trial.failed")
        # A finished Run ranks the new trial among the others.
        try:
            from pycaret_server.runs.orchestrator import reconcile_run_status

            reconcile_run_status(session, run.id)
        except Exception:  # noqa: BLE001 - ranking never fails the job
            _log.exception("re-ranking run %s after ensemble failed", run.id)
    finally:
        session.close()
