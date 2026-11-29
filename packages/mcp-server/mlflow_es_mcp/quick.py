"""Pure helpers of the developer-path tools (``quick_train``, ``deploy_best``, ``explain_run``).

Nothing here talks to the platform: choosing algorithms for a data size,
inferring a task, putting a metric in plain words and building the
copy-paste snippets. The tools in :mod:`mlflow_es_mcp.server` call the
REST API (through the SDK client) and use these to shape what they return.
"""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from mlflow_es.errors import APIError

#: Rows a ``quick_train`` dataset may have (the REST API has its own, larger cap).
MAX_QUICK_ROWS = 200_000
MIN_QUICK_ROWS = 20
#: Longest a tool call waits for a run: MCP clients give up on a request far sooner than a train.
MAX_WAIT_SECONDS = 110
DEFAULT_WAIT_SECONDS = 90
POLL_SECONDS = 2.0
QUICK_PROJECT = "Quick train (MCP)"

#: Algorithms of the small, fast set per task (ids of the platform catalogue).
_FAST = {
    "classification": ["lr", "dt", "rf", "et", "knn"],
    "regression": ["lr", "ridge", "dt", "rf", "et"],
}
_TASKS = tuple(_FAST)


def choose_models(task: str, rows: int, budget_seconds: float) -> list[str]:
    """A small set of fast algorithms that suits the data size and the time allowed."""
    models = list(_FAST[task])
    if rows > 50_000 or budget_seconds < 40:
        models = [m for m in models if m not in ("knn", "et")]
    elif rows > 10_000:
        models = [m for m in models if m != "knn"]
    return models


def model_selection(models: list[str]) -> dict[str, Any]:
    """The pipeline's ``model_selection``: each algorithm with the automatic recipe."""
    return {"models": [{"id": m, "mode": "auto", "recipe": {"mode": "auto"}} for m in models]}


# --------------------------------------------------------------- CSV text


class InputProblem(ValueError):
    """A refused input, with a stable ``code`` and a one-line ``fix`` (like the API's errors)."""

    def __init__(self, message: str, code: str, fix: str) -> None:
        super().__init__(message)
        self.code, self.fix = code, fix

    def text(self) -> str:
        return f"{self} [code: {self.code}] Fix: {self.fix}."


def check_csv_text(text: str, target: str) -> int:
    """Row count of an inline CSV; raises ``ValueError`` (one-line fix) when it cannot train."""
    stripped = text.lstrip("﻿")
    if not stripped.strip():
        raise InputProblem("csv_text is empty", "csv_empty", "send the CSV with a header row")
    try:
        header = next(csv.reader(io.StringIO(stripped)))
    except (csv.Error, StopIteration) as exc:
        raise InputProblem(
            "csv_text is not readable CSV", "csv_unreadable", "send a header row then data rows"
        ) from exc
    names = [h.strip() for h in header]
    if target not in names:
        raise InputProblem(
            f"target {target!r} is not a column of the CSV; columns are {names[:30]}"
            + (" ..." if len(names) > 30 else ""),
            "target_column_not_found",
            "set target to one of the listed columns",
        )
    # Lines after the header (a quoted newline counts once more: close enough for a cap).
    rows = stripped.strip().count("\n")
    if rows > MAX_QUICK_ROWS:
        raise InputProblem(
            f"the CSV has about {rows} rows; quick_train takes at most {MAX_QUICK_ROWS}",
            "csv_too_large",
            "send a sample, or upload a larger file from the web app",
        )
    if rows < MIN_QUICK_ROWS:
        raise InputProblem(
            f"the CSV has {rows} data rows; at least {MIN_QUICK_ROWS} are needed",
            "csv_too_small",
            "send more rows",
        )
    return rows


# --------------------------------------------------------------- task


def _column(raw: dict[str, Any], target: str) -> dict[str, Any] | None:
    for col in raw.get("columns") or []:
        if isinstance(col, dict) and col.get("name") == target:
            return col
    return None


def infer_task(raw_profile: dict[str, Any], target: str, rows: int) -> tuple[str, str]:
    """``(task, why)`` for a target column, from the dataset profile.

    The platform's own suggestion decides (same rules as the web); when it is
    missing the column's kind and distinct values do.
    """
    sug = raw_profile.get("suggested_task")
    if isinstance(sug, dict) and sug.get("task") in _TASKS:
        return str(sug["task"]), str(sug.get("reason") or "suggested by the dataset profile")[:300]
    col = _column(raw_profile, target) or {}
    unique = col.get("unique")
    kind = str(col.get("kind") or col.get("dtype") or "").lower()
    numeric = kind in ("numeric", "number", "integer", "float") or kind.startswith(("int", "float"))
    if numeric and isinstance(unique, int) and unique > 20:
        return "regression", f"the target is numeric with {unique} distinct values"
    if numeric and isinstance(unique, int):
        return "classification", f"the target is numeric with only {unique} distinct values"
    return "classification", "the target is not numeric, so its values are treated as classes"


def data_warnings(raw_profile: dict[str, Any], limit: int = 5) -> list[str]:
    """Short texts of the profile's warnings (ID-like columns, leakage, imbalance)."""
    out: list[str] = []
    for w in raw_profile.get("warnings") or []:
        if isinstance(w, dict):
            text = w.get("message") or w.get("code") or ""
            col = w.get("column")
            out.append(f"{col}: {text}" if col and col not in str(text) else str(text))
        elif isinstance(w, str):
            out.append(w)
    return [t for t in out if t][:limit]


# --------------------------------------------------------------- metrics

_LOWER_IS_BETTER = {"mae", "mse", "rmse", "rmsle", "mape"}
_DEFAULT_METRIC = {"classification": "Accuracy", "regression": "R2"}


def lookup(metrics: dict[str, Any] | None, name: str) -> float | None:
    for key, value in (metrics or {}).items():
        if str(key).lower() == name.lower() and isinstance(value, int | float):
            return float(value)
    return None


def main_metric(task: str, ranked_by: str | None, metrics_seen: list[dict[str, Any]]) -> str:
    """Name of the metric the leaderboard is judged by (as the trials spell it)."""
    wanted = ranked_by or _DEFAULT_METRIC.get(task, "Accuracy")
    for m in metrics_seen:
        for key in m or {}:
            if str(key).lower() == wanted.lower():
                return str(key)
    return wanted


def say_metric(name: str, value: float | None) -> str:
    """One sentence a developer can read: what the number means."""
    if value is None:
        return f"{name}: not available"
    n = name.lower()
    v = round(value, 4)
    if n == "accuracy":
        return f"Accuracy {v}: about {value * 100:.0f} of every 100 predictions are right."
    if n == "auc":
        return f"AUC {v}: how well it ranks positives above negatives (0.5 = guessing, 1 = perfect)."
    if n == "f1":
        return f"F1 {v}: balance of missed cases and false alarms (1 = perfect)."
    if n in ("recall", "prec."):
        return f"{name} {v}: {'share of real cases it finds' if n == 'recall' else 'share of its alerts that are real'} (1 = perfect)."
    if n == "r2":
        return (
            f"R2 {v}: explains about {max(value, 0) * 100:.0f}% of how the target varies "
            "(0 = no better than always guessing the average, 1 = perfect)."
        )
    if n in ("mae", "rmse"):
        return f"{name} {v}: typical size of the error, in the same unit as the target (lower is better)."
    if n == "mape":
        return f"MAPE {v}: typical error as a fraction of the real value (lower is better)."
    return f"{name} {v}."


def better(name: str, a: float, b: float) -> bool:
    """True when ``a`` is a better value of metric ``name`` than ``b``."""
    return a < b if name.lower() in _LOWER_IS_BETTER else a > b


def recipe_label(trial_raw: dict[str, Any]) -> str:
    rec = trial_raw.get("recipe")
    if isinstance(rec, dict):
        return str(rec.get("name") or rec.get("mode") or "Base")[:60]
    return "Base"


def leaderboard_rows(
    trials: list[Any], metric: str, limit: int = 5
) -> list[dict[str, Any]]:
    """Top rows of a leaderboard: algorithm, recipe, main metric and training time."""
    rows = []
    for t in trials[:limit]:
        raw = getattr(t, "raw", {}) or {}
        secs = None if t.duration_ms is None else round(float(t.duration_ms) / 1000, 1)
        rows.append(
            {
                "rank": t.rank,
                "trial_id": t.id,
                "algorithm": raw.get("model_name") or t.name or t.model_id,
                "model_id": t.model_id,
                "recipe": recipe_label(raw),
                metric: lookup(t.metrics, metric),
                "training_seconds": secs,
                "is_best": bool(t.is_best),
            }
        )
    return rows


def notices_of(trials: list[Any], limit: int = 6) -> list[str]:
    """Recipe notes and other notices already stored on the trials (nothing is recomputed)."""
    seen: list[str] = []
    for t in trials:
        raw = getattr(t, "raw", {}) or {}
        rec = raw.get("recipe")
        for note in (rec.get("notes") if isinstance(rec, dict) else None) or []:
            text = note if isinstance(note, str) else json.dumps(note, default=str)[:200]
            if text not in seen:
                seen.append(text)
    return seen[:limit]


# --------------------------------------------------------------- errors

_FIXES = {
    400: "check the arguments against the tool description",
    401: "the API key is missing, wrong or revoked; create a new one in Settings > API keys",
    403: "this API key cannot do that: it needs the 'write' scope (and a non-demo account)",
    404: "the id does not exist or is not visible to this key; list it first",
    409: "the name is already used; pick another or leave it empty",
    413: "the file is too large; send a smaller sample",
    422: "the data or settings were refused; fix what the message names and retry",
    429: "too many requests; wait the number of seconds in Retry-After and retry",
}


def api_code(exc: Exception) -> str | None:
    """The API's stable error ``code`` (``{"detail", "code", "params"}`` bodies), if any."""
    if not isinstance(exc, APIError):
        return None
    detail: Any = None
    try:
        detail = exc.response.json() if exc.response is not None else None
    except Exception:  # noqa: BLE001 - a non-JSON body just has no code
        return None
    code = detail.get("code") if isinstance(detail, dict) else None
    return code if isinstance(code, str) else None


def fix_for(status: int | None, code: str | None) -> str:
    if code == "demo_restricted" or code == "demo_expired":
        return "demo accounts cannot do this from the MCP; sign up for a full account"
    return _FIXES.get(status or 0, "retry; if it persists contact support with the request id")


def describe_error(exc: Exception, text: str) -> str:
    """``text`` (the API's message) with its code and a one-line fix appended."""
    status = getattr(exc, "status_code", None)
    code = api_code(exc)
    tail = f" [code: {code}]" if code else ""
    return f"{text}{tail} Fix: {fix_for(status, code)}."


# --------------------------------------------------------------- snippets


def predict_url(base_url: str, api_prefix: str, slug: str) -> str:
    return f"{base_url.rstrip('/')}{api_prefix}/deployments/{slug}/predict"


def snippets(url: str, body: dict[str, Any]) -> dict[str, str]:
    """Ready-to-paste calls: curl, JavaScript ``fetch`` and Python with plain ``requests``.

    The key is always the placeholder ``YOUR_API_KEY``; a real one is never in a result.
    """
    pretty = json.dumps(body, indent=2)
    compact = json.dumps(body)
    indented = pretty.replace("\n", "\n  ")
    return {
        "curl": (
            f"curl -X POST '{url}' \\\n"
            "  -H 'X-API-Key: YOUR_API_KEY' \\\n"
            "  -H 'Content-Type: application/json' \\\n"
            f"  -d '{compact}'"
        ),
        "javascript": (
            f"const res = await fetch('{url}', {{\n"
            "  method: 'POST',\n"
            "  headers: { 'X-API-Key': process.env.MLFLOW_ES_API_KEY, "
            "'Content-Type': 'application/json' },\n"
            f"  body: JSON.stringify({indented}),\n"
            "});\n"
            "const result = await res.json();\n"
            "console.log(result.predictions);"
        ),
        "python": (
            "import os\nimport requests\n\n"
            f"res = requests.post(\n    '{url}',\n"
            "    headers={'X-API-Key': os.environ['MLFLOW_ES_API_KEY']},\n"
            f"    json={pretty.replace(chr(10), chr(10) + '    ')},\n"
            "    timeout=30,\n)\n"
            "res.raise_for_status()\n"
            "print(res.json()['predictions'])"
        ),
    }
