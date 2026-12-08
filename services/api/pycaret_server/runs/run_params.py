"""What a run request may pass on to the engine and its estimators.

``plan_params`` and ``setup_params`` are free-form JSON from the caller and
end up as keyword arguments of third-party estimators, some of which read or
write files or open sockets by parameter (CatBoost ``train_dir`` /
``output_borders``, LightGBM ``forcedsplits_filename`` / ``machines``,
``fit(init_model=<path>)``). :func:`check_run_params` runs at the one dispatch
choke point, so the UI, the API, schedules and saved pipelines are all
covered:

- option names of the dispatcher and of ``create_model`` pass;
- anything else must be a documented hyperparameter of a model in the run;
- a name that designates a file, directory, host or callback never passes;
- extra ``fit`` keyword arguments never pass;
- settings the server itself injects (``_pipeline_spec_steps``, ...) and
  objects that cannot come from JSON (``logger``) cannot be smuggled in.
"""

from __future__ import annotations

import os
from typing import Any

from pycaret.core.tasks import TaskType

from pycaret_server.errors import ApiError

#: ``create_model`` options and run options that are not hyperparameters.
_OPTIONS = frozenset(
    {
        "fold",
        "groups",
        "cross_validation",
        "round",
        "verbose",
        "num_clusters",
        "fraction",
        "use_gpu",
        "variants",
        "compare_params",
        "random_state",
        "n_jobs",
        # Model-selection bookkeeping that may ride along from a saved spec.
        "mode",
        "models",
    }
)
#: Name tokens (split on ``_``) of parameters that reach outside the model.
_OUTSIDE_TOKENS = frozenset(
    {
        "file",
        "files",
        "filename",
        "dir",
        "directory",
        "path",
        "borders",
        "snapshot",
        "machine",
        "machines",
        "port",
        "host",
        "url",
        "uri",
        "callback",
        "callbacks",
        "plugin",
    }
)
_OUTSIDE_NAMES = frozenset({"init_model", "xgb_model", "model_file", "memory"})
#: Legitimate hyperparameters whose name contains such a token.
_OUTSIDE_EXCEPTIONS = frozenset({"fit_path"})

#: ``setup_params`` keys starting with ``_`` the server writes itself.
#: ``_duplicates``, ``_bad_dates`` and ``_drop_rare_classes`` are data choices
#: from the saved model selection; the orchestrator consumes them before the
#: engine sees the data, so they never reach an estimator.
_SERVER_SETUP_KEYS = frozenset(
    {
        "_date_column",
        "_time_index",
        "_duplicates",
        "_bad_dates",
        "_drop_rare_classes",
        "_drop_text_targets",
        "_gap_fill",
        "_calendar",
        "_series_column",
        "_series_cap",
    }
)
_FORBIDDEN_SETUP_KEYS = frozenset({"logger", "custom_preprocessing", "task"})


def reaches_outside(name: str) -> bool:
    """True when parameter ``name`` designates a file, host or callback."""
    low = name.lower()
    if low in _OUTSIDE_EXCEPTIONS:
        return False
    return low in _OUTSIDE_NAMES or bool(_OUTSIDE_TOKENS & set(low.split("_")))


def _not_allowed(name: str) -> ApiError:
    return ApiError(
        422,
        "run_param_not_allowed",
        f"the parameter {name!r} is not allowed in a run",
        name=name,
    )


def _known_hyperparameters(task: str, model_ids: list[str]) -> set[str]:
    from pycaret.api.catalogue import model_card

    out: set[str] = set()
    for mid in model_ids:
        card = model_card(TaskType(task), mid)
        if card is not None:
            out.update(p.name for p in card.hyperparameters)
    return out


def _candidate_models(
    task: str, plan: str, model_id: str | None, params: dict[str, Any]
) -> list[str]:
    if plan == "create":
        return [str(model_id)]
    from pycaret_server.runs.decompose import model_ids_for_compare

    include = params.get("include_models") or params.get("include")
    if isinstance(include, list) and include:
        return [str(m) for m in include]
    return list(model_ids_for_compare(task))


def _clamp_jobs(params: dict[str, Any]) -> None:
    """``n_jobs`` never asks for more processes than the machine has cores."""
    n = params.get("n_jobs")
    if isinstance(n, int) and not isinstance(n, bool):
        params["n_jobs"] = min(n, os.cpu_count() or 1)


def check_setup_params(setup_params: dict[str, Any] | None) -> None:
    """422 for a setup key only the server may set."""
    for key in setup_params or {}:
        name = str(key)
        if name in _FORBIDDEN_SETUP_KEYS or (
            name.startswith("_") and name not in _SERVER_SETUP_KEYS
        ):
            raise _not_allowed(name)


def check_run_params(
    *,
    task: str,
    plan: str,
    model_id: str | None,
    plan_params: dict[str, Any] | None,
    setup_params: dict[str, Any] | None,
    dispatch_keys: frozenset[str],
) -> dict[str, Any]:
    """The plan params to dispatch, or 422 ``run_param_not_allowed``.

    ``dispatch_keys`` are the options the dispatcher consumes itself.
    """
    check_setup_params(setup_params)
    params = dict(plan_params or {})
    if params.get("fit_kwargs"):
        raise _not_allowed("fit_kwargs")
    params.pop("fit_kwargs", None)
    for variant in params.get("variants") or []:
        if isinstance(variant, dict):
            check_setup_params(variant)

    options = _OPTIONS | dispatch_keys
    extra = [str(k) for k in params if k not in options]
    for name in extra:
        if reaches_outside(name):
            raise _not_allowed(name)
    if extra:
        known = _known_hyperparameters(task, _candidate_models(task, plan, model_id, params))
        for name in extra:
            if name not in known:
                raise _not_allowed(name)

    by_model = params.get("model_params")
    if isinstance(by_model, dict):
        for mid, own in by_model.items():
            if not isinstance(own, dict) or not own:
                continue
            known = _known_hyperparameters(task, [str(mid)])
            for name in own:
                if reaches_outside(str(name)) or str(name) not in known:
                    raise _not_allowed(str(name))
    _clamp_jobs(params)
    return params
