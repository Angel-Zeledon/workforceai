"""Phase 0-v2 run dispatcher.

Replaces the legacy ``Trial-owns-Run`` dispatcher. Now:

- Compare runs are *decomposed* into N Trial rows + N Trial-Jobs (one
  per algorithm). Workers run each ``create_model(model_id)``
  independently and stamp their Trial row. The Run's status is
  derived from its Trials' statuses.
- ``create`` runs spawn a single Trial + a single Trial-Job.
- ``search`` (hyperparameter search) runs spawn a single Trial of
  kind=``tuned`` + a single Trial-Job (uses the engine's search-plan
  worker handler).
- ``setup`` runs don't produce Trials; they're a single sanity-check
  Job that runs setup() and exits.

The orchestrator no longer dispatches the Run wholesale — that legacy
path stays only as the *fallback* for ``setup`` plans (the only kind
that doesn't decompose into Trials).
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import status
from pycaret.core.tasks import TaskType
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.schemas import RunCreate
from pycaret_server.billing.account_limits import admit_run, check_inline_data
from pycaret_server.billing.plans import check_trial_dispatch
from pycaret_server.config import get_settings
from pycaret_server.datasources.uploads import CSV_KINDS
from pycaret_server.db import (
    DataSource,
    Experiment,
    Job,
    ModelLibrary,
    PipelineSpec,
    Project,
    Run,
    Trial,
)
from pycaret_server.errors import ApiError
from pycaret_server.runs.decompose import model_ids_for_compare
from pycaret_server.runs.run_params import check_run_params

_log = logging.getLogger(__name__)

# Baseline ("dummy model") trial added to every supervised compare run so
# users can see how much their models beat plain guessing. It goes through
# the same ``create_model`` path using the engine's registered ``dummy``
# container with the strategy overridden per task.
# Keys that only make sense for the dispatcher's decompose / ranking step.
# ``create_model`` forwards unknown kwargs to the estimator, so leaking any of
# these into a per-trial Job raises a TypeError. ``fold`` / ``cross_validation``
# / ``fit_kwargs`` / ``round`` are legitimate ``create_model`` args and stay.
# The full plan_params (incl. ``sort`` / ``optimize``) remain on Run.snapshot.
_COMPARE_ONLY_KEYS = frozenset(
    {
        "include_models",
        "exclude_models",
        "include",
        "exclude",
        "n_select",
        "queue",
        "model_params",
        # One entry per trial when recipes are in play (see ``model_selection``).
        "trial_entries",
        # Per-algorithm tuning rides on the Job payload as ``tuning``.
        "model_tuning",
        "sort",
        "optimize",
        "turbo",
        "errors",
        "budget_time",
        "parallel",
        # AutoML mode / budgets and class balancing: read from the Run snapshot
        # (see ``pycaret_server.automl``), never passed to ``create_model``.
        "automl",
        "imbalance",
        # Model breadth (``pycaret_server.breadth``): consumed at dispatch, frozen into the snapshot.
        "neural",
        "custom_metrics",
        "custom_estimators",
    }
)
BASELINE_NAME = "baseline"
BASELINE_MODEL_ID = "dummy"
_BASELINE_PARAMS: dict[str, dict[str, Any]] = {
    "classification": {"strategy": "most_frequent"},
    "regression": {"strategy": "mean"},
}


def disabled_models(db: Session, workspace_id: str | None, task: str) -> frozenset[str]:
    """Model ids an admin switched off in the workspace's Model library for ``task``.

    Compare and search runs never train these (the library's ``enabled`` toggle).
    Training one model by name (``plan="create"``) is not affected.
    """
    if not workspace_id:
        return frozenset()
    rows = db.scalars(
        select(ModelLibrary.model_id).where(
            ModelLibrary.workspace_id == workspace_id,
            ModelLibrary.task_type == task,
            ModelLibrary.enabled.is_(False),
        )
    ).all()
    return frozenset(rows)


def dispatch_run(
    db: Session,
    experiment: Experiment,
    payload: RunCreate,
    *,
    user_id: str,
    triggered_by: str | None = None,
    triggered_by_id: str | None = None,
    pipeline_spec: PipelineSpec | None = None,
    setup_overrides: dict[str, Any] | None = None,
    recipe_source: dict[str, Any] | None = None,
) -> Run:
    """Validate ``payload``, persist a queued ``Run`` + its Trials +
    their Jobs, and submit. Returns the Run row.

    ``setup_overrides`` are merged over the experiment's setup params for
    this run only (e.g. a Pipeline Studio forecast horizon); they land on
    the Run snapshot so every Trial-Job and any later re-fit sees them.

    ``recipe_source`` (``{"pipeline_spec_steps", "recipe_variants"}``, taken from
    an earlier run's snapshot) lets a server-side replay keep that run's
    recipes without a live spec. ``plan_params.trial_entries`` is honoured only
    when the server built it, i.e. with ``pipeline_spec`` or ``recipe_source``.

    Raises ``HTTPException`` on validation failure (route handlers
    bubble it up; the scheduler converts).
    """
    if payload.plan not in ("setup", "create", "compare", "search"):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "invalid_plan_plan_must_be_one_of",
            f"invalid plan {payload.plan!r}; must be one of setup|create|compare|search",
            plan=payload.plan,
        )
    if payload.plan == "create" and not payload.model_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "plan_create_requires_model_id",
            "plan='create' requires model_id",
        )
    if not (payload.sklearn_dataset or payload.data_inline or payload.data_source_id):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "must_supply_sklearn_dataset_data_inline_or",
            "must supply sklearn_dataset, data_inline, or data_source_id",
        )

    data_source_path: str | None = None
    dataset_version: dict[str, Any] | None = None
    scale_info: dict[str, Any] | None = None
    image_features: dict[str, Any] | None = None
    text_features: dict[str, Any] | None = None
    if payload.data_source_id:
        ds = db.get(DataSource, payload.data_source_id)
        if ds is None:
            raise ApiError(
                status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found"
            )
        project_ws = db.get(Project, experiment.project_id).workspace_id
        if ds.workspace_id != project_ws:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "data_source_belongs_to_a_different_workspace",
                "data source belongs to a different workspace than the experiment",
            )
        if ds.kind == "images":
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "image_source_use_features",
                "train from the prepared features of this image source, not from the images",
            )
        from pycaret_server.datasources.uploads import UPLOAD_KINDS

        if ds.kind in UPLOAD_KINDS and ds.kind not in CSV_KINDS:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "data_source_kind_kind_not_yet_supported",
                f"data source kind {ds.kind!r} not yet supported for runs",
                kind=ds.kind,
            )
        if ds.kind == "derived" and (ds.config or {}).get("status") != "ready":
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "dataprep_input_not_ready",
                f"The prepared dataset {ds.name[:80]} is not ready yet.",
                name=ds.name[:80],
            )
        from pycaret_server.scale import training as scale_training

        scale_copy = scale_training.training_copy(db, ds, payload.sample)
        if scale_copy is not None:
            # A large source (partitioned Parquet copy) trains on a sample drawn
            # out of core; the snapshot records how it was drawn (``scale/``).
            data_source_path, scale_info = scale_training.prepare_training_sample(
                db, ds, scale_copy, task=experiment.task,
                target=payload.target or experiment.target, options=payload.sample,
                allow_draw=scale_training.sync_draw_allowed(scale_copy),
            )
        elif ds.kind in CSV_KINDS:
            data_source_path = (ds.config or {}).get("path")
            # An image classifier remembers which embedding model its features came
            # from; serving needs it even after the feature table is deleted.
            block = (ds.config or {}).get("image_features")
            if isinstance(block, dict):
                image_features = dict(block)
            # Same for a text classifier: serving embeds raw text with the pinned model.
            tblock = (ds.config or {}).get("text_features")
            if isinstance(tblock, dict):
                text_features = dict(tblock)
        else:
            # A database / HTTP source trains on its active snapshot (copied by
            # ``data_refresh``); the first use takes the first copy.
            from pycaret_server.data_refresh import RefreshFailed, active_snapshot_path, to_api_error

            try:
                data_source_path = active_snapshot_path(db, ds, user_id=user_id)
            except RefreshFailed as exc:
                raise to_api_error(exc) from exc
        if not data_source_path:
            raise ApiError(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "data_source_missing_path_in_config",
                "data source missing 'path' in config",
            )
        # The run orchestrator loads this path with no workspace at hand, so
        # it is authorised here: only an upload of the row's own workspace
        # (sdc2). A row forged before the location checks is refused.
        from pycaret_server.datasources.uploads import authorize_upload

        if not authorize_upload(str(data_source_path), ds.workspace_id, db=db):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "the_data_source_s_file_could_not",
                "the data source's file could not be read; upload it again",
            )
        # Validation suites with a `block` policy for training stop the run before any row exists.
        from pycaret_server.dataval import service as dataval

        if payload.plan != "setup":
            dataval.enforce(db, ds, stage="train", user_id=user_id)
        dataset_version = dataval.version_stamp(db, ds)

    if pipeline_spec is not None:
        variants = (pipeline_spec.model_selection_json or {}).get("recipe_variants")
    else:
        variants = (recipe_source or {}).get("recipe_variants")
    _check_trial_entries(
        payload,
        experiment.task,
        variants,
        trusted=pipeline_spec is not None or recipe_source is not None,
    )
    payload.plan_params = check_run_params(
        task=experiment.task,
        plan=payload.plan,
        model_id=payload.model_id,
        plan_params=payload.plan_params,
        setup_params={**(experiment.setup_params or {}), **(setup_overrides or {})},
        dispatch_keys=_COMPARE_ONLY_KEYS,
    )
    automl_block, imbalance_block = _resolve_automl(db, experiment, payload)
    effective_target = payload.target or experiment.target

    snapshot: dict[str, Any] = {
        "task": experiment.task,
        "target": effective_target,
        "setup_params": {**(experiment.setup_params or {}), **(setup_overrides or {})},
        "plan": payload.plan,
        "model_id": payload.model_id,
        "plan_params": dict(payload.plan_params or {}),
        "sklearn_dataset": payload.sklearn_dataset,
        "data_inline": list(payload.data_inline) if payload.data_inline else None,
        "data_inline_rows": len(payload.data_inline) if payload.data_inline else 0,
        "data_source_id": payload.data_source_id,
        "data_source_path": data_source_path,
        "dataset_version": dataset_version,
        "image_features": image_features,
        "text_features": text_features,
        "triggered_by": triggered_by or "user",
        "triggered_by_id": triggered_by_id,
    }
    if scale_info is not None:
        snapshot["scale"] = scale_info
    if automl_block is not None:
        snapshot["automl"] = automl_block
    if imbalance_block is not None:
        snapshot["imbalance"] = imbalance_block
    if pipeline_spec is not None:
        snapshot["pipeline_spec_steps"] = list(pipeline_spec.steps_json or [])
        if variants:
            snapshot["recipe_variants"] = list(variants)
    elif recipe_source is not None and recipe_source.get("pipeline_spec_steps") is not None:
        snapshot["pipeline_spec_steps"] = list(recipe_source["pipeline_spec_steps"])
        if recipe_source.get("recipe_variants"):
            snapshot["recipe_variants"] = list(recipe_source["recipe_variants"])

    # Where to train: the mymlflow server (default) or a compute agent of the workspace.
    project = db.get(Project, experiment.project_id)
    agent = None
    if payload.compute_agent_id:
        from pycaret_server.agents.service import resolve_agent_for_dispatch

        if payload.plan == "setup":
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "agent_plan_not_supported",
                "a setup check runs on the mymlflow server, not on a compute agent",
            )
        agent = resolve_agent_for_dispatch(
            db, project.workspace_id if project else "", payload.compute_agent_id
        )
        snapshot["compute"] = {"type": "agent", "agent_id": agent.id, "agent_name": agent.name}
    elif getattr(payload, "compute_pool_id", None):
        from pycaret_server.compute.service import usable_pool

        if payload.plan == "setup":
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "agent_plan_not_supported",
                "a setup check runs on the mymlflow server, not on a compute agent",
            )
        pool = usable_pool(db, project.workspace_id if project else "", payload.compute_pool_id, "automl")
        snapshot["compute"] = {"type": "pool", "pool_id": pool.id, "pool_name": pool.name}

    # Model breadth: neural networks, custom metrics, bring-your-own estimators (frozen into the snapshot).
    if project is not None and payload.plan_params:
        from pycaret_server import breadth

        clean, extra_ids, extra_snap = breadth.prepare(
            db, project.workspace_id, experiment.task, payload.plan, dict(payload.plan_params),
            on_agent=agent is not None,
        )
        payload.plan_params = clean
        snapshot.update(extra_snap)
        snapshot["plan_params"] = dict(clean)
        if extra_ids:
            if payload.plan == "compare":
                base = clean.get("include_models") or clean.get("include") or model_ids_for_compare(experiment.task)
                clean["include_models"] = [*base, *[m for m in extra_ids if m not in base]]
                clean.pop("include", None)
            elif payload.plan == "search":
                base = clean.get("include_models") or model_ids_for_compare(experiment.task)
                clean["include_models"] = [*base, *[m for m in extra_ids if m not in base]]
            snapshot["plan_params"] = dict(clean)

    # Plan quota (Task 28): refuse before any Run / Trial row exists.
    if project is not None:
        requested, use_gpu = _trial_demand(
            experiment,
            payload,
            disabled=disabled_models(db, project.workspace_id, experiment.task),
        )
        # A compute agent trains on the user's own hardware: the plan's GPU switch is for ours.
        check_trial_dispatch(
            db, project.workspace_id, requested=requested,
            use_gpu=use_gpu and agent is None and not getattr(payload, "compute_pool_id", None),
        )
        check_inline_data(db, project.workspace_id, payload.data_inline)
        # A budget the owner set to block new jobs (cost management): refuse before queuing.
        from pycaret_server.costs.budgets import check_new_job

        check_new_job(
            db,
            project.workspace_id,
            project_id=project.id,
            experiment_id=experiment.id,
            user_id=user_id,
        )
        admit_run(db, project.workspace_id, user_id)
        if automl_block and automl_block.get("mode") not in (None, "manual"):
            from pycaret_server.billing.account_limits import claim_automl_day

            claim_automl_day(db, project.workspace_id, user_id, automl_block.get("max_minutes"))
        # Demo workspaces: one training at a time, a fixed budget (demo.py).
        # The claim is committed together with the Run row below.
        from pycaret_server import demo

        demo.claim_training(db, project.workspace_id)

    r = Run(
        experiment_id=experiment.id,
        status="queued",
        created_by=user_id,
        snapshot=snapshot,
        pipeline_spec_id=pipeline_spec.id if pipeline_spec else None,
        pipeline_spec_version=pipeline_spec.version if pipeline_spec else None,
    )
    db.add(r)
    db.commit()
    db.refresh(r)

    # Lineage: experiment → run, and data_source → run when one's
    # specified. Best-effort — failing to write an edge doesn't fail
    # the dispatch.
    try:
        from pycaret_server.api.connections import record_lineage

        proj = db.get(Project, experiment.project_id)
        ws_id = proj.workspace_id if proj else None
        record_lineage(
            db,
            workspace_id=ws_id,
            source_kind="experiment",
            source_id=experiment.id,
            target_kind="run",
            target_id=r.id,
            relation="dispatched",
            metadata={"plan": payload.plan, "triggered_by": triggered_by or "user"},
        )
        if payload.data_source_id:
            record_lineage(
                db,
                workspace_id=ws_id,
                source_kind="data_source",
                source_id=payload.data_source_id,
                target_kind="run",
                target_id=r.id,
                relation="trained_on",
                metadata={"plan": payload.plan},
            )
            if dataset_version:
                record_lineage(
                    db,
                    workspace_id=ws_id,
                    source_kind="dataset_version",
                    source_id=dataset_version["id"],
                    target_kind="run",
                    target_id=r.id,
                    relation="trained_on",
                    metadata={"version": dataset_version["version"]},
                )
    except Exception:  # noqa: BLE001
        pass

    # Reproducibility: what this run trains on, with and where (immutable, best-effort).
    try:
        from pycaret_server.repro.service import record_run_start

        record_run_start(
            db,
            r,
            workspace_id=ws_id or (project.workspace_id if project else ""),
            ds=db.get(DataSource, payload.data_source_id) if payload.data_source_id else None,
            inline_rows=list(payload.data_inline) if payload.data_inline else None,
            spec_steps=snapshot.get("pipeline_spec_steps"),
            user_id=user_id,
        )
    except Exception:  # noqa: BLE001 - provenance never blocks training
        db.rollback()
        logging.getLogger(__name__).warning("could not record run provenance", exc_info=True)

    # ──────────────── decompose into Trial rows + Trial-Jobs ────────
    if payload.plan == "compare":
        plan_params = dict(payload.plan_params or {})
        include = plan_params.get("include_models") or plan_params.get("include")
        exclude = plan_params.get("exclude_models") or plan_params.get("exclude")
        model_ids = model_ids_for_compare(experiment.task, include=include, exclude=exclude)
        off = disabled_models(db, ws_id, experiment.task)
        model_ids = [m for m in model_ids if m not in off]
        entries = _trial_entries(plan_params, off)
        if not model_ids or (entries is not None and not entries):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "bad_request",
                f"no compare model_ids resolved for task={experiment.task!r}"
                + (" (the rest are disabled in the Model library)" if off else ""),
            )
        _spawn_trials(
            db, r, experiment, model_ids, snapshot, user_id=user_id, kind="compare", entries=entries
        )
    elif payload.plan == "create":
        _spawn_trials(
            db,
            r,
            experiment,
            [str(payload.model_id)],
            snapshot,
            user_id=user_id,
            kind="manual",
            entries=_trial_entries(dict(payload.plan_params or {}), frozenset()) or None,
        )
    elif payload.plan == "search":
        # Search decomposes into a variant × model grid. Each cell
        # gets its own Trial-Job (kind=tuned) that re-fits the
        # experiment with the variant's setup overrides and calls
        # create_model(model_id).
        plan_params = dict(payload.plan_params or {})
        variants = list(plan_params.get("variants") or [{}])
        compare_params = dict(plan_params.get("compare_params") or {})
        include = (
            compare_params.get("include")
            or plan_params.get("include_models")
            or model_ids_for_compare(experiment.task)
        )
        off = disabled_models(db, ws_id, experiment.task)
        include = [m for m in include if m not in off]
        if not include:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "every_candidate_model_is_disabled_in_the",
                "every candidate model is disabled in the Model library",
            )
        _spawn_search_trials(
            db,
            r,
            experiment,
            variants,
            list(include),
            snapshot,
            user_id=user_id,
        )
    elif payload.plan == "setup":
        # Setup only — no Trials produced; the legacy in-process
        # orchestrator runs it directly to confirm the experiment
        # config validates against the data.
        _submit_legacy_setup(r, experiment, payload, data_source_path, snapshot)

    return r


def automl_caps(db: Session, workspace_id: str | None) -> tuple[int | None, int | None]:
    """``(max_models, max_minutes)`` the workspace's account allows one AutoML run."""
    from pycaret_server.config import get_settings

    if db is None or not workspace_id or not get_settings().billing_enabled:
        return None, None
    from pycaret_server.billing.plans import effective_plan, limits_for
    from pycaret_server.db import Workspace

    ws = db.get(Workspace, workspace_id)
    limits = limits_for(effective_plan(ws)) if ws is not None else None
    if limits is None:
        return None, None
    return limits.max_automl_models, limits.max_automl_minutes


def _resolve_automl(
    db: Session, experiment: Experiment, payload: RunCreate
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Validate the ``automl`` / ``imbalance`` blocks and apply the mode's candidates.

    A mode other than ``manual`` replaces the run's algorithm list (and any
    per-recipe entries) with its own; ``max_models`` cuts either list. Only a
    ``compare`` run has a search; ``imbalance`` applies to every plan.
    Returns ``(snapshot automl block, imbalance block)``.
    """
    from pycaret_server.automl import imbalance as imbalance_mod
    from pycaret_server.automl import modes

    params = dict(payload.plan_params or {})
    imbalance_block = imbalance_mod.parse(params.get("imbalance"), experiment.task)
    settings = modes.parse(params.get("automl")) if payload.plan == "compare" else None
    if settings is None:
        return None, imbalance_block
    project = db.get(Project, experiment.project_id)
    off = disabled_models(db, project.workspace_id if project else None, experiment.task)
    entries = params.get("trial_entries")
    manual = (
        [e["id"] for e in entries if isinstance(e, dict) and e.get("id")]
        if settings.mode == "manual" and entries
        else model_ids_for_compare(
            experiment.task,
            include=params.get("include_models") or params.get("include"),
            exclude=params.get("exclude_models") or params.get("exclude"),
        )
    )
    caps = automl_caps(db, project.workspace_id if project else None)
    settings, capped = modes.apply_caps(settings, *caps)
    kept, cut = modes.candidates(experiment.task, settings, manual=manual, disabled=off)
    if not kept:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "automl_no_candidates",
            "no algorithm is available for this AutoML mode on this server",
        )
    if settings.mode == "manual" and entries:
        allowed = set(kept)
        params["trial_entries"] = [e for e in entries if e.get("id") in allowed]
    else:
        params.pop("trial_entries", None)
        params.pop("include", None)
        params["include_models"] = list(kept)
        if settings.mode != "manual":
            params.pop("model_params", None)
            params.pop("model_tuning", None)
    if settings.mode == "quick" and experiment.task in modes.STAGED_TASKS:
        params.setdefault("fold", modes.QUICK_FOLDS)
    payload.plan_params = params
    return modes.plan_block(experiment.task, settings, kept, cut, capped), imbalance_block


def _automl_stage_two(plan_params: dict[str, Any], task: str) -> int:
    """Trials the second AutoML stage will add (counted by the quota check)."""
    from pycaret_server.automl import modes

    try:
        settings = modes.parse(plan_params.get("automl"))
    except ApiError:
        return 0
    if settings is None or not modes.staged(task, settings):
        return 0
    return modes.stage_two_size(settings)


def _trial_demand(
    experiment: Experiment, payload: RunCreate, *, disabled: frozenset[str] = frozenset()
) -> tuple[int, bool]:
    """How many trials ``payload`` will queue, and whether they need a GPU.

    Mirrors the decomposition and queue routing in ``_spawn_trials`` /
    ``_spawn_search_trials`` so the plan check counts what will be queued.
    """
    plan_params = dict(payload.plan_params or {})
    setup_params = experiment.setup_params or {}
    explicit_queue = plan_params.get("queue") or setup_params.get("queue")
    use_gpu = bool(setup_params.get("use_gpu") or plan_params.get("use_gpu"))
    if payload.plan == "compare":
        include = plan_params.get("include_models") or plan_params.get("include")
        exclude = plan_params.get("exclude_models") or plan_params.get("exclude")
        ids = [
            m
            for m in model_ids_for_compare(experiment.task, include=include, exclude=exclude)
            if m not in disabled
        ]
        entries = _trial_entries(plan_params, disabled)
        n_trials = len(entries) if entries is not None else len(ids)
        requested = n_trials + (1 if n_trials and experiment.task in _BASELINE_PARAMS else 0)
        if n_trials:
            requested += min(n_trials, _automl_stage_two(plan_params, experiment.task))
    elif payload.plan == "create":
        requested = 1
    elif payload.plan == "search":
        variants = list(plan_params.get("variants") or [{}])
        compare_params = dict(plan_params.get("compare_params") or {})
        include = (
            compare_params.get("include")
            or plan_params.get("include_models")
            or model_ids_for_compare(experiment.task)
        )
        requested = len(variants) * len([m for m in include if m not in disabled])
        use_gpu = use_gpu or any(bool((v or {}).get("use_gpu")) for v in variants)
    else:
        requested = 0
    if explicit_queue:
        use_gpu = explicit_queue == "gpu"
    return requested, use_gpu


def _check_trial_entries(
    payload: RunCreate, task: str, variants: list[dict[str, Any]] | None, *, trusted: bool
) -> None:
    """``trial_entries`` is server-built: refuse it from anyone else.

    A saved schedule also reaches this with a spec, so every entry goes through
    the same checks as a model of a saved pipeline (id, params, tuning, recipe).
    """
    params = payload.plan_params or {}
    if "trial_entries" not in params:
        return
    if not trusted:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "run_param_not_allowed",
            "the parameter 'trial_entries' is not allowed in a run",
            name="trial_entries",
        )
    entries = params["trial_entries"]
    ok = isinstance(entries, list) and all(
        isinstance(e, dict)
        and isinstance(e.get("key"), str)
        and isinstance(e.get("id"), str)
        and isinstance(e.get("params", {}), dict)
        and (e.get("recipe") is None or isinstance(e.get("recipe"), dict))
        for e in entries
    )
    if not ok:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "run_trial_entries_invalid",
            "trial_entries must be a list of {key, id, recipe, params, tuning} objects",
        )
    # Imported here: ``api.model_selection`` is also used by the API layer.
    from pycaret_server.api.model_selection import validate_model_selection

    models = [
        {
            "id": e["id"],
            "mode": "manual" if e.get("params") else "auto",
            "params": e.get("params") or {},
            "tuning": e.get("tuning"),
            "recipe": e.get("recipe"),
        }
        for e in entries
    ]
    validate_model_selection(task, {"models": models, "recipe_variants": variants})


def _trial_entries(
    plan_params: dict[str, Any], disabled: frozenset[str] | set[str]
) -> list[dict[str, Any]] | None:
    """The per-trial entries of a recipe-aware compare (``None``: classic compare)."""
    entries = plan_params.get("trial_entries")
    if not entries:
        return None
    return [e for e in entries if e.get("id") not in disabled]


def _recipe_for_trial(
    task: str,
    model_id: str,
    snapshot: dict[str, Any],
    recipe: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]] | None, dict[str, Any] | None]:
    """``(steps the trial trains with, recipe summary)``; ``(None, None)`` outside Studio."""
    from pycaret.steps.recipes import resolve_recipe

    steps = snapshot.get("pipeline_spec_steps")
    if steps is None:
        return None, None
    resolved = resolve_recipe(
        TaskType(task), model_id, list(steps), recipe, snapshot.get("recipe_variants")
    )
    return resolved.steps, recipe_summary(resolved)


def recipe_summary(resolved: Any) -> dict[str, Any]:
    """The JSON a trial stores and the API returns for its recipe."""
    return {
        "mode": resolved.mode,
        "variant_id": resolved.variant_id,
        "name": resolved.name,
        "steps": resolved.steps,
        "notes": resolved.notes,
    }


def _spawn_trials(
    db: Session,
    run: Run,
    experiment: Experiment,
    model_ids: list[str],
    snapshot: dict[str, Any],
    *,
    user_id: str,
    kind: str,
    entries: list[dict[str, Any]] | None = None,
) -> None:
    """Persist one Trial + one ``kind="trial"`` Job per model id."""
    project = db.get(Project, experiment.project_id)
    if project is None:
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "experiment_s_project_row_missing",
            "experiment's project row missing",
        )
    workspace_id = project.workspace_id
    settings = get_settings()
    action_id = str(uuid.uuid4())

    plan_params = snapshot.get("plan_params") or {}
    setup_params = experiment.setup_params or {}
    # Auto-route to the gpu queue when the experiment opted into GPU
    # mode and the caller didn't pin a queue. The worker pool decides
    # whether a given worker can actually claim a "gpu" Job; this is
    # just a hint so the dispatch path doesn't need to know.
    explicit_queue = plan_params.get("queue") or setup_params.get("queue")
    use_gpu = bool(
        snapshot.get("use_gpu") or setup_params.get("use_gpu") or plan_params.get("use_gpu")
    )
    queue_hint = explicit_queue or ("gpu" if use_gpu else "default")
    queue_name = (
        str(queue_hint) if queue_hint in ("default", "cpu-heavy", "gpu", "inference") else "default"
    )
    requested_resources = {"gpu": 1} if queue_name == "gpu" else None
    agent_id = (snapshot.get("compute") or {}).get("agent_id")
    if agent_id:
        # Only that agent can claim these jobs; nothing goes to redis or the in-process pool.
        # Checked again here, where the jobs are created, not only where the run was admitted.
        from pycaret_server.agents.service import ensure_agent_usable

        ensure_agent_usable(db, workspace_id, agent_id)
        queue_name, requested_resources = "agent", None
    pool_id = (snapshot.get("compute") or {}).get("pool_id")
    if pool_id and not agent_id:
        queue_name, requested_resources = _pool_queue(workspace_id, experiment.project_id, pool_id)

    if entries is None:
        entries = [{"key": m, "id": m, "recipe": None} for m in model_ids]
    own_by_key = {e["key"]: e for e in entries}
    trials: list[Trial] = []
    for entry in entries:
        model_id = entry["id"]
        t = Trial(
            run_id=run.id,
            experiment_id=experiment.id,
            workspace_id=workspace_id,
            name=entry["key"],
            model_id=model_id,
            kind=kind,
            status="queued",
            is_best=False,
            created_by_action_id=action_id,
            origin="agent" if (agent_id or pool_id) else "server",
            agent_id=agent_id,
        )
        db.add(t)
        trials.append(t)
    baseline_params = _BASELINE_PARAMS.get(experiment.task) if kind == "compare" else None
    if baseline_params is not None:
        bt = Trial(
            run_id=run.id,
            experiment_id=experiment.id,
            workspace_id=workspace_id,
            name=BASELINE_NAME,
            model_id=BASELINE_MODEL_ID,
            kind=kind,
            status="queued",
            is_best=False,
            is_baseline=True,
            created_by_action_id=action_id,
            origin="agent" if (agent_id or pool_id) else "server",
            agent_id=agent_id,
        )
        db.add(bt)
        trials.append(bt)
    db.commit()
    for t in trials:
        db.refresh(t)

    # Lineage: run → trial for each candidate.
    try:
        from pycaret_server.api.connections import record_lineage

        for t in trials:
            record_lineage(
                db,
                workspace_id=workspace_id,
                source_kind="run",
                source_id=run.id,
                target_kind="trial",
                target_id=t.id,
                relation="contains",
                metadata={"model_id": t.model_id, "kind": kind},
            )
    except Exception:  # noqa: BLE001
        pass

    # Strip compare-only knobs from plan_params before each Trial-Job
    # inherits them — ``include_models`` / ``exclude_models`` /
    # ``n_select`` belong on the dispatcher's decompose step, not the
    # engine's ``create_model`` call.
    trial_plan_params = {
        k: v for k, v in (plan_params or {}).items() if k not in _COMPARE_ONLY_KEYS
    }
    # Per-algorithm hyperparameters (manual mode) ride only on that
    # algorithm's own Trial-Job.
    model_params = plan_params.get("model_params") or {}
    # Per-algorithm tuning (``tune_model`` after ``create_model``); never for
    # baseline reference trials.
    model_tuning = plan_params.get("model_tuning") or {}
    trial_snapshot = {**snapshot, "plan_params": trial_plan_params}

    # One Job per Trial. Payload mirrors the snapshot but stamps the
    # specific model_id this Trial is responsible for.
    jobs: list[Job] = []
    for t in trials:
        entry = None if t.is_baseline else own_by_key.get(t.name or "")
        if t.is_baseline:
            own_params = _BASELINE_PARAMS.get(experiment.task) or {}
        elif entry is not None and "params" in entry:
            own_params = entry["params"] or {}
        else:
            own_params = model_params.get(t.model_id) or {}
        job_payload = {
            **trial_snapshot,
            "plan_params": {**trial_plan_params, **own_params},
            "run_id": run.id,
            "trial_id": t.id,
            "experiment_id": experiment.id,
            "model_id": t.model_id,
            "trial_kind": kind,
            "is_baseline": bool(t.is_baseline),
        }
        # Each trial trains on its own recipe (the baseline always on the base steps).
        recipe_ref = None if t.is_baseline or entry is None else entry.get("recipe")
        steps, summary = _recipe_for_trial(
            experiment.task, t.model_id, trial_snapshot, recipe_ref if not t.is_baseline else None
        )
        if summary is not None:
            job_payload["pipeline_spec_steps"] = steps
            job_payload["recipe"] = summary
        if entry is not None and "tuning" in entry:
            own_tuning = entry["tuning"]
        else:
            own_tuning = model_tuning.get(t.model_id)
        if own_tuning and not getattr(t, "is_baseline", False):
            job_payload["tuning"] = dict(own_tuning)
            job_payload["fixed_params"] = sorted(own_params)
        job = Job(
            kind="trial",
            status="queued",
            run_id=run.id,
            payload=job_payload,
            queue=queue_name,
            correlation_id=t.id,
            requested_resources=dict(requested_resources) if requested_resources else None,
            agent_id=agent_id,
        )
        db.add(job)
        jobs.append(job)
    db.commit()
    for j in jobs:
        db.refresh(j)

    # Redis when configured; in-process executor otherwise (or as fallback).
    _enqueue_or_submit(jobs, settings)


def _pool_queue(workspace_id: str, project_id: str, pool_id: str) -> tuple[str, dict[str, Any]]:
    """Queue name and resources of trial jobs that wait for a compute pool node."""
    return "pool", {"pool_id": pool_id, "workspace_id": workspace_id, "project_id": project_id}


def _enqueue_or_submit(jobs: list[Job], settings: Any) -> None:
    """Enqueue on redis when configured; run in-process otherwise.

    If redis fails part-way, only the jobs not yet enqueued fall back to the
    in-process executor, so an already-enqueued job never runs twice.
    """
    # Jobs assigned to a compute agent wait for that agent to claim them; jobs for a
    # compute pool wait for the pool scaler to place them on a node.
    pending = [j for j in jobs if not getattr(j, "agent_id", None) and getattr(j, "queue", None) != "pool"]
    if settings.runs_backend == "redis":
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            while pending:
                enqueue_job(pending[0].id, queue=pending[0].queue, redis_url=settings.redis_url, training=True)
                pending.pop(0)
            return
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running in-process")
    # In-process fallback: submit each Trial-Job to the orchestrator's
    # ThreadPoolExecutor. They run in parallel up to max_workers.
    _submit_trial_jobs(pending)


def _submit_trial_jobs(jobs: list[Job]) -> None:
    """Submit each job in-process; fail the ones that can't be submitted.

    A submit error would otherwise leave the job and its trial ``queued``
    forever. The failing job and every not-yet-submitted one are failed.
    """
    from pycaret_server.runs.orchestrator import fail_unsubmitted_jobs, get_orchestrator

    for i, j in enumerate(jobs):
        try:
            get_orchestrator().submit_trial_job(j.id)
        except Exception as exc:  # noqa: BLE001
            _log.exception("could not submit trial job %s", j.id)
            fail_unsubmitted_jobs(
                [x.id for x in jobs[i:]],
                f"Could not start the trial: {type(exc).__name__}: {exc}",
            )
            return


def _spawn_search_trials(
    db: Session,
    run: Run,
    experiment: Experiment,
    variants: list[dict[str, Any]],
    include: list[str],
    snapshot: dict[str, Any],
    *,
    user_id: str,
) -> None:
    """Decompose a ``search`` Run into a variant × model grid.

    Each (variant, model) combination becomes one Trial of kind
    ``tuned``. The variant's setup-param override rides on the Job
    payload so the worker can merge it with the experiment's
    baseline setup before calling ``create_model``.
    """
    project = db.get(Project, experiment.project_id)
    if project is None:
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "experiment_s_project_row_missing",
            "experiment's project row missing",
        )
    workspace_id = project.workspace_id
    settings = get_settings()
    action_id = str(uuid.uuid4())

    # Same GPU routing rule as the compare path: any variant that flips
    # ``use_gpu`` on in the override pushes the whole search onto the
    # ``gpu`` queue. Mixed search across GPU + CPU variants isn't
    # supported in this cut — pin a queue via plan_params.queue if you
    # need it.
    base_setup = experiment.setup_params or {}
    plan_params = snapshot.get("plan_params") or {}
    explicit_queue = plan_params.get("queue") or base_setup.get("queue")
    use_gpu = (
        bool(base_setup.get("use_gpu"))
        or bool(plan_params.get("use_gpu"))
        or any(bool((v or {}).get("use_gpu")) for v in variants)
    )
    queue_hint = explicit_queue or ("gpu" if use_gpu else "default")
    search_queue = (
        str(queue_hint) if queue_hint in ("default", "cpu-heavy", "gpu", "inference") else "default"
    )
    search_requested_resources = {"gpu": 1} if search_queue == "gpu" else None
    agent_id = (snapshot.get("compute") or {}).get("agent_id")
    if agent_id:
        from pycaret_server.agents.service import ensure_agent_usable

        ensure_agent_usable(db, workspace_id, agent_id)
        search_queue, search_requested_resources = "agent", None
    pool_id = (snapshot.get("compute") or {}).get("pool_id")
    if pool_id and not agent_id:
        search_queue, search_requested_resources = _pool_queue(workspace_id, experiment.project_id, pool_id)

    trials: list[Trial] = []
    job_payloads: list[dict[str, Any]] = []
    for variant_idx, override in enumerate(variants):
        for model_id in include:
            name = f"variant-{variant_idx}-{model_id}"
            t = Trial(
                run_id=run.id,
                experiment_id=experiment.id,
                workspace_id=workspace_id,
                name=name,
                model_id=str(model_id),
                kind="tuned",
                status="queued",
                is_best=False,
                created_by_action_id=action_id,
                origin="agent" if (agent_id or pool_id) else "server",
                agent_id=agent_id,
            )
            db.add(t)
            trials.append(t)
            payload = {
                **snapshot,
                "run_id": run.id,
                "experiment_id": experiment.id,
                "model_id": str(model_id),
                "trial_kind": "tuned",
                "variant_index": variant_idx,
                "variant_override": dict(override or {}),
            }
            job_payloads.append(payload)
    db.commit()
    for t in trials:
        db.refresh(t)

    # Lineage: run → trial for each (variant, model) candidate.
    try:
        from pycaret_server.api.connections import record_lineage

        for t in trials:
            record_lineage(
                db,
                workspace_id=workspace_id,
                source_kind="run",
                source_id=run.id,
                target_kind="trial",
                target_id=t.id,
                relation="contains",
                metadata={"model_id": t.model_id, "kind": "tuned"},
            )
    except Exception:  # noqa: BLE001
        pass

    jobs: list[Job] = []
    for t, p in zip(trials, job_payloads, strict=False):
        p_stamped = {**p, "trial_id": t.id}
        # Strip compare-only knobs from the per-Trial plan_params.
        if "plan_params" in p_stamped:
            pp = dict(p_stamped["plan_params"])
            for k in ("variants", "compare_params", *_COMPARE_ONLY_KEYS):
                pp.pop(k, None)
            p_stamped["plan_params"] = pp
        job = Job(
            kind="trial",
            status="queued",
            run_id=run.id,
            payload=p_stamped,
            queue=search_queue,
            correlation_id=t.id,
            requested_resources=dict(search_requested_resources) if search_requested_resources else None,
            agent_id=agent_id,
        )
        db.add(job)
        jobs.append(job)
    db.commit()
    for j in jobs:
        db.refresh(j)

    _enqueue_or_submit(jobs, settings)


def _submit_legacy_setup(
    run: Run,
    experiment: Experiment,
    payload: RunCreate,
    data_source_path: str | None,
    snapshot: dict[str, Any],
) -> None:
    """Setup-only plan — no Trials. Goes through the legacy
    in-process orchestrator for validation (inprocess mode) or a
    ``kind="run"`` Job (redis mode)."""
    from pycaret_server.runs.orchestrator import RunSpec, get_orchestrator

    spec = RunSpec(
        run_id=run.id,
        experiment_id=experiment.id,
        task=TaskType(experiment.task),
        target=payload.target or experiment.target,
        setup_params=dict(experiment.setup_params or {}),
        plan="setup",
        model_id=payload.model_id,
        plan_params=dict(payload.plan_params or {}),
        sklearn_dataset=payload.sklearn_dataset,
        data_inline=list(payload.data_inline) if payload.data_inline else None,
        data_source_path=data_source_path,
        target_override=payload.target,
    )
    get_orchestrator().submit(spec)
    # Best-effort: drop a Job row so the audit trail in inprocess mode
    # mirrors the redis-mode shape.
    _ = snapshot  # accepted for symmetry with the trial path
