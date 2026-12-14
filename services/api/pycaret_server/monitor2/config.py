"""Monitoring v2 settings of a deployment: defaults, validation and the metric catalogue."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError
from pycaret_server.monitor2 import formula as F
from pycaret_server.monitor2 import metrics as M

GRANULARITIES = ("hour", "day", "week")
DEFAULT_LOOKBACK = {"hour": 48, "day": 30, "week": 12}
MAX_LOOKBACK = 90
MAX_LABEL_DELAY_HOURS = 2160
MAX_SEGMENTS = 3
MAX_CUSTOM = 10
MAX_RULES = 20
MAX_CHANNELS = 3
MAX_EXPLAIN_RATE = 0.2
MAX_EXPLAIN_PER_DAY = 2000
MAX_EMBED_COLUMNS = 5
COMPARATORS = ("gt", "gte", "lt", "lte")
CHANNELS = ("slack", "email", "webhook")
#: Schedule cadence per window size (seconds between checks).
CADENCE_SECONDS = {"hour": 3600, "day": 3 * 3600, "week": 12 * 3600}
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,39}$")

#: Every metric a window can carry, its family and whether it needs real answers.
CATALOG: dict[str, dict[str, Any]] = {
    "predictions": {"family": "volume"},
    "error_rate": {"family": "quality"},
    "prediction_psi": {"family": "prediction_drift"},
    "prediction_js": {"family": "prediction_drift"},
    "score_psi": {"family": "prediction_drift"},
    "prediction_mean": {"family": "prediction_drift"},
    "positive_rate": {"family": "prediction_drift"},
    "feature_psi_max": {"family": "input_drift"},
    "dq_missing_rate": {"family": "quality"},
    "dq_out_of_range_rate": {"family": "quality"},
    "dq_new_category_rate": {"family": "quality"},
    "dq_schema_violation_rate": {"family": "quality"},
    "text_length_psi": {"family": "text_drift"},
    "text_token_js": {"family": "text_drift"},
    "text_oov_rate": {"family": "text_drift"},
    "embedding_centroid_distance": {"family": "embedding_drift"},
    "embedding_mmd": {"family": "embedding_drift"},
    "attribution_ndcg": {"family": "attribution_drift"},
    "attribution_shift_max": {"family": "attribution_drift"},
    "label_coverage": {"family": "performance", "labels": True},
    **{
        m: {"family": "performance", "labels": True, "task": "classification"}
        for m in M.CLASSIFICATION_METRICS
    },
    **{
        m: {"family": "performance", "labels": True, "task": "regression"}
        for m in M.REGRESSION_METRICS
    },
}
PERF_METRICS = {k for k, v in CATALOG.items() if v.get("labels")}


def defaults(granularity: str = "day") -> dict[str, Any]:
    return {
        "enabled": False,
        "granularity": granularity,
        "lookback_windows": DEFAULT_LOOKBACK[granularity],
        "baseline": {"kind": "training"},
        "label_delay_hours": 0,
        "min_labelled": 30,
        "min_rows": 100,
        "segments": [],
        "text_columns": [],
        "embedding_columns": [],
        "custom_metrics": [],
        "rules": [],
        "explain_sample_rate": 0.0,
        "explain_max_per_day": 200,
    }


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, code, message, **params)


def _int(body: dict, key: str, default: int, lo: int, hi: int) -> int:
    v = body.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or int(v) != v or not lo <= v <= hi:
        raise _bad(
            "monitor_config_out_of_range",
            f"{key} must be a whole number from {lo} to {hi}",
            key=key,
            min=lo,
            max=hi,
        )
    return int(v)


def _float(body: dict, key: str, default: float, lo: float, hi: float) -> float:
    v = body.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= float(v) <= hi:
        raise _bad(
            "monitor_config_out_of_range",
            f"{key} must be a number from {lo} to {hi}",
            key=key,
            min=lo,
            max=hi,
        )
    return float(v)


def _when(v: Any, key: str) -> str:
    if not isinstance(v, str):
        raise _bad("monitor_baseline_invalid", "the reference window needs a start and an end date")
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError as exc:
        raise _bad(
            "monitor_baseline_invalid", "the reference window needs a start and an end date"
        ) from exc
    # Dates without a zone are UTC (windows are UTC).
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


def validate(body: Any, *, features: list[str] | None, task: str | None) -> dict[str, Any]:
    """A clean config from a request body (unknown keys refused, every value bounded)."""
    if not isinstance(body, dict):
        raise _bad("monitor_config_invalid", "the monitoring settings must be an object")
    known = set(defaults())
    extra = sorted(set(body) - known)
    if extra:
        raise _bad("monitor_config_unknown_key", f"unknown setting {extra[0]!r}", key=extra[0])
    gran = body.get("granularity", "day")
    if gran not in GRANULARITIES:
        raise _bad(
            "monitor_config_out_of_range",
            "granularity must be hour, day or week",
            key="granularity",
            min="hour",
            max="week",
        )
    cfg = defaults(gran)
    cfg["enabled"] = bool(body.get("enabled", False))
    cfg["lookback_windows"] = _int(
        body, "lookback_windows", DEFAULT_LOOKBACK[gran], 1, MAX_LOOKBACK
    )
    cfg["label_delay_hours"] = _int(body, "label_delay_hours", 0, 0, MAX_LABEL_DELAY_HOURS)
    cfg["min_labelled"] = _int(body, "min_labelled", 30, 1, 100_000)
    cfg["min_rows"] = _int(body, "min_rows", 100, 10, 100_000)
    cfg["explain_sample_rate"] = _float(body, "explain_sample_rate", 0.0, 0.0, MAX_EXPLAIN_RATE)
    cfg["explain_max_per_day"] = _int(body, "explain_max_per_day", 200, 0, MAX_EXPLAIN_PER_DAY)

    base = body.get("baseline", {"kind": "training"})
    if not isinstance(base, dict) or base.get("kind") not in ("training", "reference_window"):
        raise _bad(
            "monitor_baseline_invalid", "the baseline is the training data or a reference window"
        )
    if base["kind"] == "reference_window":
        start, end = _when(base.get("start"), "start"), _when(base.get("end"), "end")
        if datetime.fromisoformat(start) >= datetime.fromisoformat(end):
            raise _bad(
                "monitor_baseline_invalid", "the reference window needs a start and an end date"
            )
        cfg["baseline"] = {"kind": "reference_window", "start": start, "end": end}

    segs = body.get("segments") or []
    if (
        not isinstance(segs, list)
        or len(segs) > MAX_SEGMENTS
        or len(set(map(str, segs))) != len(segs)
    ):
        raise _bad(
            "monitor_too_many_segments",
            f"at most {MAX_SEGMENTS} different segment columns",
            max=MAX_SEGMENTS,
        )
    for s in segs:
        if not isinstance(s, str) or (features is not None and s not in features):
            raise _bad(
                "monitor_unknown_column",
                f"{str(s)[:200]!r} is not an input of this model",
                column=str(s)[:200],
            )
    cfg["segments"] = list(segs)

    for key, label in (("text_columns", "text"), ("embedding_columns", "embedding")):
        cols = body.get(key) or []
        if not isinstance(cols, list) or len(cols) > MAX_EMBED_COLUMNS or len(set(map(str, cols))) != len(cols):
            raise _bad(
                "monitor_too_many_embed_columns",
                f"at most {MAX_EMBED_COLUMNS} {label} columns",
                max=MAX_EMBED_COLUMNS,
                kind=label,
            )
        for col in cols:
            if not isinstance(col, str) or (features is not None and col not in features):
                raise _bad(
                    "monitor_unknown_column",
                    f"{str(col)[:200]!r} is not an input of this model",
                    column=str(col)[:200],
                )
        cfg[key] = list(cols)

    customs = body.get("custom_metrics") or []
    if not isinstance(customs, list) or len(customs) > MAX_CUSTOM:
        raise _bad(
            "monitor_too_many_custom_metrics",
            f"at most {MAX_CUSTOM} custom metrics",
            max=MAX_CUSTOM,
        )
    seen: set[str] = set()
    clean_custom = []
    for c in customs:
        if not isinstance(c, dict) or not _NAME.match(str(c.get("name", ""))):
            raise _bad(
                "monitor_custom_metric_name",
                "a custom metric name is letters, digits and _ (max 40)",
            )
        name = str(c["name"])
        if name in seen or name in CATALOG:
            raise _bad(
                "monitor_custom_metric_name",
                "a custom metric name is letters, digits and _ (max 40)",
            )
        seen.add(name)
        if c.get("metric_id"):
            # Defined once in the workspace's custom metrics; resolved when a window is computed.
            clean_custom.append({"name": name, "metric_id": str(c["metric_id"])[:36]})
            continue
        try:
            F.parse(c.get("formula"))
        except F.FormulaError as exc:
            code = exc.code  # FormulaError carries a literal, scanned code
            raise _bad(code, str(exc), **exc.params) from exc
        clean_custom.append({"name": name, "formula": str(c["formula"]).strip()})
    cfg["custom_metrics"] = clean_custom

    rules = body.get("rules") or []
    if not isinstance(rules, list) or len(rules) > MAX_RULES:
        raise _bad("monitor_too_many_rules", f"at most {MAX_RULES} alert rules", max=MAX_RULES)
    valid_metrics = set(CATALOG) | {f"custom:{n}" for n in seen}
    clean_rules = []
    ids: set[str] = set()
    for r in rules:
        clean_rules.append(_rule(r, valid_metrics, task, ids))
    cfg["rules"] = clean_rules
    return cfg


def _rule(r: Any, valid_metrics: set[str], task: str | None, ids: set[str]) -> dict[str, Any]:
    if not isinstance(r, dict):
        raise _bad("monitor_rule_invalid", "an alert rule must be an object")
    name = str(r.get("name") or "").strip()[:128]
    metric = r.get("metric")
    if not name:
        raise _bad("monitor_rule_invalid", "an alert rule needs a name")
    if metric not in valid_metrics:
        raise _bad(
            "monitor_rule_unknown_metric",
            f"unknown metric {str(metric)[:80]!r}",
            metric=str(metric)[:80],
        )
    meta = CATALOG.get(str(metric), {})
    if task and meta.get("task") and meta["task"] != task:
        raise _bad(
            "monitor_rule_metric_wrong_task",
            f"{metric} does not apply to this model",
            metric=metric,
        )
    if r.get("comparator") not in COMPARATORS:
        raise _bad("monitor_rule_invalid", "the comparison must be gt, gte, lt or lte")
    thr = r.get("threshold")
    if isinstance(thr, bool) or not isinstance(thr, (int, float)):
        raise _bad("monitor_rule_invalid", "the threshold must be a number")
    rec = r.get("recovery_threshold")
    if rec is not None and (isinstance(rec, bool) or not isinstance(rec, (int, float))):
        raise _bad("monitor_rule_invalid", "the recovery threshold must be a number")
    if rec is not None:
        # The recovery side must be the safe side of the threshold (else the alert flaps).
        upper = r["comparator"] in ("gt", "gte")
        if (upper and rec > thr) or (not upper and rec < thr):
            raise _bad(
                "monitor_rule_recovery_side",
                "the recovery threshold must be on the safe side of the threshold",
            )
    channels = r.get("channels") or []
    if not isinstance(channels, list) or len(channels) > MAX_CHANNELS:
        raise _bad("monitor_rule_invalid", f"at most {MAX_CHANNELS} channels per rule")
    clean_channels = []
    for ch in channels:
        if (
            not isinstance(ch, dict)
            or ch.get("kind") not in CHANNELS
            or not isinstance(ch.get("config", {}), dict)
        ):
            raise _bad(
                "monitor_rule_invalid", "a channel is slack, email or webhook with its settings"
            )
        clean_channels.append({"kind": ch["kind"], "config": dict(ch.get("config") or {})})
    rid = str(r.get("id") or "").strip()[:64] or uuid.uuid4().hex[:12]
    if rid in ids:
        rid = uuid.uuid4().hex[:12]
    ids.add(rid)
    return {
        "id": rid,
        "name": name,
        "metric": metric,
        "comparator": r["comparator"],
        "threshold": float(thr),
        "recovery_threshold": None if rec is None else float(rec),
        "breach_windows": _int(r, "breach_windows", 2, 1, 10),
        "clear_windows": _int(r, "clear_windows", 2, 1, 10),
        "channels": clean_channels,
        "retrain": bool(r.get("retrain", False)),
        "enabled": bool(r.get("enabled", True)),
    }


def merged(stored: dict[str, Any] | None) -> dict[str, Any]:
    """Stored config completed with today's defaults (new keys appear, nothing is lost)."""
    stored = dict(stored or {})
    base = defaults(
        stored.get("granularity", "day") if stored.get("granularity") in GRANULARITIES else "day"
    )
    base.update({k: v for k, v in stored.items() if k in base})
    return base


def catalog_for(task: str | None, custom: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = [
        {"metric": k, "family": v["family"], "needs_labels": bool(v.get("labels"))}
        for k, v in CATALOG.items()
        if not v.get("task") or not task or v["task"] == task
    ]
    for c in custom:
        out.append({"metric": f"custom:{c['name']}", "family": "custom", "needs_labels": False})
    return out
