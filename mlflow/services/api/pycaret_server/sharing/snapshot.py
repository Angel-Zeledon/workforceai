"""The frozen payload of a share link, built from an explicit allowlist.

Nothing here is copied wholesale from a database row or a run snapshot: each
public field is read by name, cleaned and capped. :func:`validate_payload` is
the second fence: it refuses any key or chart kind that is not on the
allowlist, so a future edit that adds a field must also add it here (and a
test names the forbidden ones).

Never included: row values, ids (run, trial, project, workspace, user), user
emails or names, the workspace, project and experiment names, data source
details (connection, file path, upload name), setup parameters and step
parameters. Column names (the target) and the data source name are optional.

Charts are aggregate only: a chart that draws one mark per data row
(residuals, predicted-vs-real, embeddings, anomaly scores, a raw series) is
never shared. Class labels (target values) only appear when asked for.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

PAYLOAD_VERSION = 2
MAX_MODELS = 30
MAX_STEPS = 40
MAX_METRICS = 12

ALLOWED_TOP = frozenset(
    {"v", "pipeline_name", "task", "dataset", "steps", "ranking", "charts", "metric_names"}
)
ALLOWED_DATASET = frozenset({"rows", "columns", "target", "name"})
ALLOWED_MODEL = frozenset({"rank", "model", "kind", "recipe", "metrics", "is_best", "is_baseline"})
ALLOWED_CHART = frozenset({"position", "kind", "model"})

TASKS = frozenset({"classification", "regression", "clustering", "anomaly", "time_series"})
KINDS = frozenset({"compare", "tuned", "ensembled", "blended", "stacked", "manual", "calibrated", "mitigated"})

#: Metric names that may be published (fixed vocabulary: a free name could carry a class label).
ALLOWED_METRICS = frozenset(
    {
        "Accuracy", "AUC", "PR-AUC", "Recall", "Prec.", "Precision", "F1", "Kappa", "MCC",
        "Balanced Accuracy", "Log Loss", "MAE", "MSE", "RMSE", "R2", "RMSLE", "MAPE",
        "SMAPE", "MASE", "RMSSE", "Silhouette", "Calinski-Harabasz", "Davies-Bouldin",
        "Homogeneity", "Rand Index", "Completeness", "TT (Sec)",
    }
)  # fmt: skip

#: ``kind`` of the chart drawn from the ranking itself (one bar per model), model index -1.
RANKING_BARS = "ranking_bars"
#: Plot kinds that are aggregates (counts, rates, curves, per-column scores). Nothing else is
#: ever drawn for a share. ``confusion_matrix`` and the curves can carry class labels
#: (anonymised unless the option is on); ``feature_importance`` carries column names.
AGGREGATE_KINDS = frozenset(
    {
        "confusion_matrix",
        "roc_curve",
        "pr_curve",
        "calibration_curve",
        "feature_importance",
        "learning_curve",
        "cluster_distribution",
        RANKING_BARS,
    }
)
#: Charts of the best model, in display order, per task.
MAIN_CHARTS: dict[str, tuple[str, ...]] = {
    "classification": ("confusion_matrix", "roc_curve", "feature_importance", RANKING_BARS),
    "regression": ("feature_importance", "learning_curve", RANKING_BARS),
    "clustering": ("cluster_distribution", RANKING_BARS),
    "anomaly": (RANKING_BARS,),
    "time_series": (RANKING_BARS,),
}
#: Charts that print column names: left out unless column names are shown.
COLUMN_CHARTS = frozenset({"feature_importance", "permutation_importance"})
#: Charts per model when every model's charts are included.
PER_MODEL_CHARTS = 2
MAX_CHART_MODELS = 10

_SPACE_LIKE = {"Cc", "Zs"}
_DROP = {"Cf", "Cs", "Co", "Cn", "Zl", "Zp"}
_METRIC_NAME = re.compile(r"^[A-Za-z0-9 .%_()/+-]{1,40}$")


def clean_text(value: Any, limit: int) -> str | None:
    """Single-line printable text, capped; ``None`` when empty.

    Control characters become spaces; bidirectional overrides, zero-width and
    other format characters, private-use and unassigned code points are
    removed (they can make a name read as something else).
    """
    if not isinstance(value, str):
        return None
    out = []
    for ch in value:
        cat = unicodedata.category(ch)
        if cat in _SPACE_LIKE:
            out.append(" ")
        elif cat not in _DROP:
            out.append(ch)
    text = " ".join("".join(out).split())[:limit].strip()
    return text or None


def _number(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, 6) if f == f and f not in (float("inf"), float("-inf")) else None


def clean_metrics(raw: Any) -> dict[str, float]:
    out: dict[str, float] = {}
    if not isinstance(raw, dict):
        return out
    for k, v in raw.items():
        if k not in ALLOWED_METRICS or not _METRIC_NAME.match(k):
            continue
        f = _number(v)
        if f is not None:
            out[k] = f
        if len(out) >= MAX_METRICS:
            break
    return out


def step_names(steps: Any) -> list[str]:
    """Plain names of the enabled preparation steps (never their parameters or columns)."""
    names: list[str] = []
    if not isinstance(steps, list):
        return names
    for s in steps:
        if not isinstance(s, dict) or not s.get("type") or s.get("enabled", True) is False:
            continue
        raw = str(s["type"])
        name: str | None
        try:
            import pycaret.steps  # noqa: F401  (registers the built-in steps)
            from pycaret.steps.base import get_step

            name = clean_text(get_step(raw).name, 60)
        except Exception:  # noqa: BLE001 - unknown or retired step: humanise the id
            name = None
        names.append(name or clean_text(raw.replace("_", " ").capitalize(), 60) or "Step")
        if len(names) >= MAX_STEPS:
            break
    return names


def validate_payload(payload: dict[str, Any]) -> None:
    """Raise ``ValueError`` when the payload has a key, chart or shape outside the allowlist."""

    def keys(obj: Any, allowed: frozenset[str], where: str) -> None:
        if not isinstance(obj, dict):
            raise ValueError(f"{where}: not an object")
        extra = set(obj) - allowed
        if extra:
            raise ValueError(f"{where}: fields not allowed: {sorted(extra)}")

    keys(payload, ALLOWED_TOP, "payload")
    keys(payload.get("dataset"), ALLOWED_DATASET, "dataset")
    for m in payload.get("ranking", []):
        keys(m, ALLOWED_MODEL, "ranking")
        for k, v in m.get("metrics", {}).items():
            if k not in ALLOWED_METRICS or not isinstance(v, float):
                raise ValueError("ranking.metrics: allowed names and numbers only")
    for c in payload.get("charts", []):
        keys(c, ALLOWED_CHART, "charts")
        if c.get("kind") not in AGGREGATE_KINDS:
            raise ValueError(f"charts: kind not allowed: {c.get('kind')!r}")
    if payload.get("task") not in TASKS:
        raise ValueError("task: unknown")


def task_of(run: Any, experiment: Any) -> str:
    snap = run.snapshot or {}
    task = str(snap.get("task") or snap.get("task_type") or "").lower()
    if task not in TASKS and experiment is not None:
        task = str(getattr(experiment, "task_type", None) or getattr(experiment, "task", "") or "")
        task = task.lower()
    return task


def target_of(snap: dict[str, Any]) -> str | None:
    target = snap.get("target")
    if not target and snap.get("sklearn_dataset"):
        try:
            from pycaret_server.runs.plans import load_sklearn_dataset

            _, target = load_sklearn_dataset(snap["sklearn_dataset"])
        except Exception:  # noqa: BLE001
            target = None
    return str(target) if target else None


def build_payload(
    db: Any,
    run: Any,
    experiment: Any,
    trials: list[Any],
    *,
    workspace_id: str,
    show_column_names: bool,
    show_dataset_name: bool,
) -> dict[str, Any]:
    """The public payload, quick to build (no dataset read, no model load).

    ``trials`` are the succeeded trials of the run, best first. The dataset
    shape and the charts are filled in later by the render job.
    """
    from pycaret_server.api.runs import _trial_recipe
    from pycaret_server.db import DataSource, PipelineSpec

    snap = run.snapshot or {}
    spec = db.get(PipelineSpec, run.pipeline_spec_id) if run.pipeline_spec_id else None
    pipeline_name = clean_text(spec.name if spec is not None else None, 80) or "Pipeline"

    inline = snap.get("data_inline_rows")
    rows = int(inline) if isinstance(inline, int) and inline > 0 else None
    target = target_of(snap) if show_column_names else None
    ds_name = None
    if show_dataset_name and snap.get("data_source_id"):
        ds = db.get(DataSource, snap["data_source_id"])
        if ds is not None and ds.workspace_id == workspace_id:
            ds_name = clean_text(ds.name, 80)

    ranking: list[dict[str, Any]] = []
    for t in trials[:MAX_MODELS]:
        recipe = _trial_recipe(t)
        ranking.append(
            {
                "rank": int(t.rank) if isinstance(t.rank, int) and not t.is_baseline else None,
                "model": clean_text(t.name, 80) or clean_text(t.model_id, 64) or "model",
                "kind": t.kind if t.kind in KINDS else "compare",
                "recipe": clean_text(recipe.get("name") if isinstance(recipe, dict) else None, 60),
                "metrics": clean_metrics(t.metrics),
                "is_best": bool(t.is_best),
                "is_baseline": bool(t.is_baseline),
            }
        )
    metric_names: list[str] = []
    for m in ranking:
        for k in m["metrics"]:
            if k not in metric_names:
                metric_names.append(k)
    return {
        "v": PAYLOAD_VERSION,
        "pipeline_name": pipeline_name,
        "task": task_of(run, experiment),
        "dataset": {"rows": rows, "columns": None, "target": target, "name": ds_name},
        "steps": step_names(snap.get("pipeline_spec_steps")),
        "ranking": ranking,
        "metric_names": metric_names[:MAX_METRICS],
        "charts": [],
    }


def chart_plan(
    task: str, ranking: list[dict[str, Any]], *, show_column_names: bool, include_all_models: bool
) -> list[tuple[int, str]]:
    """``(ranking index, chart kind)`` to draw: the best model's, then optionally the rest.

    The index is -1 for :data:`RANKING_BARS` (one chart for all models).
    """
    kinds = [k for k in MAIN_CHARTS.get(task, ()) if show_column_names or k not in COLUMN_CHARTS]
    best = next((i for i, m in enumerate(ranking) if m["is_best"] and not m["is_baseline"]), None)
    if best is None:
        best = next((i for i, m in enumerate(ranking) if not m["is_baseline"]), None)
    if best is None:
        return []
    plan: list[tuple[int, str]] = []
    for k in kinds:
        plan.append((-1 if k == RANKING_BARS else best, k))
    if include_all_models:
        per_model = [k for k in kinds if k != RANKING_BARS][:PER_MODEL_CHARTS]
        others = [i for i, m in enumerate(ranking) if i != best and not m["is_baseline"]]
        for i in others[: MAX_CHART_MODELS - 1]:
            plan.extend((i, k) for k in per_model)
    return plan


def preview(
    payload: dict[str, Any],
    plan: list[tuple[int, str]],
    *,
    show_column_names: bool,
    show_dataset_name: bool,
    show_class_labels: bool,
) -> dict[str, Any]:
    """What a link made with these options would publish (shown before creating)."""
    ranking = payload["ranking"]
    return {
        "pipeline_name": payload["pipeline_name"],
        "task": payload["task"],
        "steps": payload["steps"],
        "models": [m["model"] for m in ranking],
        "recipes": sorted({m["recipe"] for m in ranking if m["recipe"]}),
        "metrics": payload["metric_names"],
        "charts": [
            {"kind": k, "model": ranking[i]["model"] if 0 <= i < len(ranking) else None}
            for i, k in plan
        ],
        "dataset": {
            "rows": True,
            "columns": True,
            "target": bool(payload["dataset"]["target"]) and show_column_names,
            "name": payload["dataset"]["name"] if show_dataset_name else None,
        },
        "column_names": show_column_names,
        "class_labels": show_class_labels,
    }
