"""Which model is behind a pipeline, a registry version or an endpoint.

One place answers three questions so every surface agrees:

- ``model_block``: the small, additive ``model`` object the API returns next to a
  deployment (algorithm, recipe, trial, run, version). Ids and display names
  only; never a path, a hash, parameters, metrics or dataset details.
- ``suggest_*``: the name / slug a deploy path proposes, so ``lr`` and
  ``lr@auto`` of one run never default to the same one.
- ``free_slug`` / ``free_model_name``: availability lookups that step to
  ``-2``, ``-3`` instead of failing with "already in use".
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import (
    Deployment,
    Experiment,
    Pipeline,
    Project,
    RegisteredModel,
    Run,
    Trial,
)

_log = logging.getLogger(__name__)

MAX_SLUG = 64
MIN_SLUG = 3
_MAX_TRIES = 50
_NAMES: dict[tuple[str, str], str] = {}


def slugify(text: str | None, limit: int = 48) -> str:
    """Lowercase letters, digits and single dashes (may be empty)."""
    # Accents are dropped, not cut: "Estimación" -> "estimacion".
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    return s[:limit].strip("-")


def algorithm_name(task: str | None, model_id: str) -> str:
    """Display name of an algorithm ("Logistic Regression"); the id when unknown."""
    key = (task or "", model_id)
    if key not in _NAMES:
        name = model_id
        try:
            from pycaret.api import catalogue
            from pycaret.core.tasks import TaskType

            container = catalogue.model_containers(TaskType(task or "")).get(model_id)
            if container is not None:
                name = str(getattr(container, "name", None) or model_id)
        except Exception:  # noqa: BLE001 - a name is decoration, never a failure
            _log.debug("no display name for %s/%s", task, model_id, exc_info=True)
        _NAMES[key] = name
    return _NAMES[key]


def recipe_of(trial: Trial | None) -> dict[str, Any]:
    """``{mode, variant_id, name}`` a trial trained with (base for older rows)."""
    rec = (trial.params or {}).get("_recipe") if trial is not None else None
    if isinstance(rec, dict) and rec.get("mode"):
        mode = str(rec["mode"])
        variant = rec.get("variant_id")
        name = rec.get("name") or ("Auto" if mode == "auto" else variant or "Base")
        return {
            "mode": mode,
            "variant_id": str(variant) if variant else None,
            "name": str(name)[:80],
        }
    return {"mode": "base", "variant_id": None, "name": "Base"}


def recipe_tag(recipe: dict[str, Any]) -> str:
    """"" for the base recipe, ``auto`` or the variant id otherwise."""
    if recipe.get("mode") == "auto":
        return "auto"
    if recipe.get("mode") == "custom":
        return str(recipe.get("variant_id") or "")
    return ""


def _task_of(db: Session, run_id: str | None) -> tuple[str | None, Run | None]:
    run = db.get(Run, run_id) if run_id else None
    exp = db.get(Experiment, run.experiment_id) if run is not None else None
    return (exp.task if exp is not None else None), run


def model_block(
    db: Session,
    *,
    pipeline: Pipeline | None,
    trial: Trial | None = None,
    run_id: str | None = None,
    version: int | None = None,
) -> dict[str, Any] | None:
    """The ``model`` object of a deployment / endpoint / predict response."""
    if trial is None and pipeline is not None:
        trial = db.scalar(select(Trial).where(Trial.fitted_pipeline_id == pipeline.id).limit(1))
    run_id = run_id or (trial.run_id if trial is not None else None)
    run_id = run_id or (pipeline.origin_run_id if pipeline is not None else None)
    model_id = (trial.model_id if trial is not None else None) or (
        pipeline.model_id if pipeline is not None else None
    )
    if model_id is None and pipeline is None:
        return None
    task, _run = _task_of(db, run_id)
    recipe = recipe_of(trial)
    return {
        "name": pipeline.name if pipeline is not None else None,
        "version": version if version is not None else (pipeline.version if pipeline else None),
        "algorithm": (
            {"id": model_id, "name": algorithm_name(task, model_id)} if model_id else None
        ),
        "recipe": recipe,
        "trial_id": trial.id if trial is not None else None,
        "run_id": run_id,
    }


def deployment_model_block(db: Session, d: Deployment) -> dict[str, Any] | None:
    """``model_block`` of a deployment; ``None`` (never an error) when it cannot be told."""
    try:
        pipe = db.get(Pipeline, d.pipeline_id) if d.pipeline_id else None
        trial = db.get(Trial, d.trial_id) if d.trial_id else None
        return model_block(db, pipeline=pipe, trial=trial, run_id=d.run_id)
    except Exception:  # noqa: BLE001 - identity is additive; prediction must not fail on it
        _log.warning("model block of %s unavailable", d.id, exc_info=True)
        return None


# ------------------------------------------------------------------ names


def _with_suffix(base: str, n: int, limit: int) -> str:
    suffix = f"-{n}"
    return f"{base[: limit - len(suffix)].rstrip('-')}{suffix}"


def first_free(base: str, taken: Callable[[str], bool], limit: int = MAX_SLUG) -> str:
    """``base``, else ``base-2``, ``base-3``... the first that is not ``taken``."""
    base = base[:limit].strip("-") or "model"
    if not taken(base):
        return base
    for n in range(2, _MAX_TRIES + 2):
        cand = _with_suffix(base, n, limit)
        if not taken(cand):
            return cand
    return _with_suffix(base, _MAX_TRIES + 2, limit)


def identity_tag(model_id: str | None, recipe: dict[str, Any]) -> str:
    """``lr``, ``lr-auto``, ``lr-robust``: algorithm short name plus recipe tag."""
    return "-".join(p for p in (slugify(model_id, 24), slugify(recipe_tag(recipe), 24)) if p)


def with_tag(base: str, tag: str) -> str:
    """``churn`` + ``lr-auto`` -> ``churn-lr-auto``; untouched when it already says so."""
    base = slugify(base, 100)
    if not tag or base == tag or base.endswith(f"-{tag}"):
        return base or tag
    return f"{base}-{tag}" if base else tag


def free_slug(db: Session, base: str) -> str:
    """A valid endpoint slug close to ``base`` that no deployment uses yet."""
    base = slugify(base, MAX_SLUG) or "model"
    if len(base) < MIN_SLUG:
        base = f"{base}-model"

    def taken(s: str) -> bool:
        return db.scalar(select(Deployment.id).where(Deployment.endpoint_slug == s)) is not None

    return first_free(base, taken)


def free_model_name(
    db: Session, workspace_id: str, base: str, model_id: str | None, tag: str
) -> str:
    """A pipeline / registry name for this algorithm and recipe.

    A name already used by the *same* algorithm and recipe is kept: promoting
    again adds a version. One used by another algorithm or recipe is stepped
    (``-2``), so two different models never become versions of one entry.
    """

    def taken(name: str) -> bool:
        latest = db.scalar(
            select(Pipeline)
            .where(Pipeline.workspace_id == workspace_id, Pipeline.name == name)
            .order_by(Pipeline.version.desc())
            .limit(1)
        )
        if latest is None:
            return (
                db.scalar(
                    select(RegisteredModel.id).where(
                        RegisteredModel.workspace_id == workspace_id, RegisteredModel.name == name
                    )
                )
                is not None
            )
        src = db.scalar(select(Trial).where(Trial.fitted_pipeline_id == latest.id).limit(1))
        same = (src.model_id if src is not None else latest.model_id) == model_id and (
            identity_tag(model_id, recipe_of(src)) == tag
        )
        return not same

    return first_free(base, taken, limit=128)


def suggest_trial_name(db: Session, run: Run, trial: Trial) -> str:
    """Name proposed when promoting ``trial``: project + algorithm (+ recipe)."""
    exp = db.get(Experiment, run.experiment_id)
    project = db.get(Project, exp.project_id) if exp is not None else None
    tag = identity_tag(trial.model_id, recipe_of(trial))
    base = with_tag(project.name if project is not None else "", tag)
    return free_model_name(db, trial.workspace_id, base, trial.model_id, tag)


def suggest_slug(db: Session, pipeline: Pipeline, block: dict[str, Any] | None) -> str:
    """Endpoint slug proposed for a pipeline: its name + algorithm (+ recipe)."""
    algo = ((block or {}).get("algorithm") or {}).get("id") or pipeline.model_id
    tag = identity_tag(algo, (block or {}).get("recipe") or {})
    return free_slug(db, with_tag(pipeline.name, tag))
