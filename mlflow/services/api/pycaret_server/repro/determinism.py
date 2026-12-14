"""Warnings about what a run cannot repeat bit for bit.

Each warning is ``{"code", "severity", "params"}``: ``code`` is a stable key the web
translates (``repro.warn.<code>``), ``severity`` is ``info`` | ``warning``. Pure function of
facts already captured, so the same record always yields the same list.
"""

from __future__ import annotations

from typing import Any

#: Model ids whose GPU code path sums floats in a non-fixed order.
GPU_NONDETERMINISTIC = frozenset({"xgboost", "lightgbm", "catboost"})
#: Model ids that train with a deep-learning framework (CUDA kernels are not deterministic by default).
DEEP_PREFIXES = ("torch", "keras", "tabnet", "mlp_torch", "lstm", "transformer")
#: Tree boosters whose multi-threaded histogram building changes float summation order.
THREAD_SENSITIVE = frozenset({"xgboost", "lightgbm"})


def _warn(code: str, severity: str = "warning", **params: Any) -> dict[str, Any]:
    return {"code": code, "severity": severity, "params": params}


def _model_ids(snapshot: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    if snapshot.get("model_id"):
        ids.append(str(snapshot["model_id"]).lower())
    pp = snapshot.get("plan_params") or {}
    for key in ("include", "include_models"):
        for m in pp.get(key) or []:
            ids.append(str(m).lower())
    return ids


def _uses_gpu(snapshot: dict[str, Any]) -> bool:
    sp = snapshot.get("setup_params") or {}
    pp = snapshot.get("plan_params") or {}
    return bool(sp.get("use_gpu") or pp.get("use_gpu"))


def _is_deep(model_id: str) -> bool:
    return model_id.startswith(DEEP_PREFIXES) or "torch" in model_id or "keras" in model_id


def determinism_warnings(
    snapshot: dict[str, Any] | None,
    *,
    seeds: dict[str, Any] | None = None,
    hardware: dict[str, Any] | None = None,
    data_ref: dict[str, Any] | None = None,
    git: dict[str, Any] | None = None,
    image_digest: str | None = None,
    data_hash_known: bool = True,
    env_known: bool = True,
) -> list[dict[str, Any]]:
    """Everything that makes a re-run differ, from the facts of one run."""
    snap = snapshot or {}
    seeds = seeds if seeds is not None else {}
    out: list[dict[str, Any]] = []

    if not seeds:
        out.append(_warn("no_seed"))

    models = _model_ids(snap)
    gpu = _uses_gpu(snap)
    if gpu:
        gpu_models = sorted({m for m in models if m in GPU_NONDETERMINISTIC})
        if gpu_models or not models:
            out.append(_warn("gpu_boosting", models=gpu_models))
        deep = sorted({m for m in models if _is_deep(m)})
        if deep:
            out.append(_warn("gpu_deep_learning", models=deep))
    elif any(_is_deep(m) for m in models):
        out.append(_warn("deep_learning_seeding", "info", models=sorted({m for m in models if _is_deep(m)})))

    pp = snap.get("plan_params") or {}
    sp = snap.get("setup_params") or {}
    n_jobs = pp.get("n_jobs", sp.get("n_jobs"))
    threaded = [m for m in models if m in THREAD_SENSITIVE]
    if threaded and n_jobs not in (1, None):
        out.append(_warn("parallel_boosting", models=sorted(set(threaded)), n_jobs=n_jobs))
    tuning = pp.get("tuning") or {}
    if isinstance(tuning, dict) and tuning.get("method") == "optuna" and n_jobs not in (1, None):
        out.append(_warn("parallel_search", n_jobs=n_jobs))
    if pp.get("time_limit") or pp.get("time_budget") or sp.get("time_limit"):
        out.append(_warn("time_budget"))

    kind = (data_ref or {}).get("kind")
    if kind in ("postgres", "mysql", "sqlserver", "snowflake", "bigquery", "http", "database"):
        out.append(_warn("live_source", "info", kind=kind))
    if not data_hash_known:
        out.append(_warn("data_unhashed"))
    if (git or {}).get("git_dirty"):
        out.append(_warn("dirty_code"))
    if env_known and not image_digest:
        out.append(_warn("no_image_digest", "info"))
    if not env_known:
        out.append(_warn("env_unknown"))
    return out
