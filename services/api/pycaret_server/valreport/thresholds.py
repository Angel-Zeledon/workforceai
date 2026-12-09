"""Traffic-light thresholds of every test, their defaults and how a value becomes a light.

A test is ``higher`` (bigger is better: green when value >= green, amber when
>= amber) or ``lower`` (smaller is better: green when value <= green, amber
when <= amber). Anything past amber is red; a test that could not be measured
is grey and carries a reason code. The defaults are written into every report
so a reader sees which limits were used.
"""

from __future__ import annotations

from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

GREEN, AMBER, RED, GREY = "green", "amber", "red", "grey"
_ORDER = {GREY: 0, GREEN: 1, AMBER: 2, RED: 3}

#: ``key: (direction, green, amber)``.
DEFAULTS: dict[str, tuple[str, float, float]] = {
    # classification (two classes)
    "auc": ("higher", 0.70, 0.60),
    "ks": ("higher", 0.30, 0.20),
    "pr_auc_lift": ("higher", 2.0, 1.2),
    "auc_drop": ("lower", 0.05, 0.10),
    "calibration": ("higher", 0.05, 0.01),
    "calibration_ratio": ("lower", 0.10, 0.25),
    "rank_ordering": ("lower", 0.0, 1.0),
    "psi_score": ("lower", 0.10, 0.25),
    "csi_max": ("lower", 0.10, 0.25),
    "segment_auc_min": ("higher", 0.70, 0.60),
    "sensitivity_max": ("lower", 0.05, 0.10),
    "override_rate": ("lower", 0.10, 0.20),
    # regression
    "r2": ("higher", 0.50, 0.25),
    "r2_drop": ("lower", 0.05, 0.10),
    "segment_mae_ratio": ("lower", 1.25, 1.50),
}

CLASSIFICATION_TESTS = (
    "auc",
    "ks",
    "pr_auc_lift",
    "auc_drop",
    "calibration",
    "calibration_ratio",
    "rank_ordering",
    "psi_score",
    "csi_max",
    "segment_auc_min",
    "sensitivity_max",
)
REGRESSION_TESTS = (
    "r2",
    "r2_drop",
    "calibration_ratio",
    "rank_ordering",
    "psi_score",
    "csi_max",
    "segment_mae_ratio",
    "sensitivity_max",
)
MONITORING_CLASSIFICATION_TESTS = (
    "auc",
    "ks",
    "auc_drop",
    "calibration",
    "calibration_ratio",
    "rank_ordering",
    "psi_score",
    "csi_max",
    "override_rate",
)
MONITORING_REGRESSION_TESTS = ("r2", "r2_drop", "calibration_ratio", "rank_ordering", "psi_score", "csi_max")


def merged(overrides: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Defaults with the report's overrides applied: ``{key: {direction, green, amber}}``."""
    out = {k: {"direction": d, "green": g, "amber": a} for k, (d, g, a) in DEFAULTS.items()}
    for key, value in (overrides or {}).items():
        if key in out and isinstance(value, dict):
            for side in ("green", "amber"):
                if isinstance(value.get(side), int | float) and not isinstance(value.get(side), bool):
                    out[key][side] = float(value[side])
    return out


def validate(overrides: Any) -> dict[str, dict[str, float]]:
    """Clean override thresholds or raise ``valreport_bad_threshold``."""
    if overrides is None:
        return {}
    if not isinstance(overrides, dict):
        raise _bad("thresholds")
    out: dict[str, dict[str, float]] = {}
    for key, value in overrides.items():
        if key not in DEFAULTS or not isinstance(value, dict):
            raise _bad(str(key)[:60])
        direction = DEFAULTS[key][0]
        try:
            green, amber = float(value["green"]), float(value["amber"])
        except (KeyError, TypeError, ValueError) as exc:
            raise _bad(key) from exc
        if not (0 <= green <= 100 and 0 <= amber <= 100):
            raise _bad(key)
        if (direction == "higher" and amber > green) or (direction == "lower" and amber < green):
            raise _bad(key)
        out[key] = {"green": green, "amber": amber}
    return out


def _bad(key: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "valreport_bad_threshold",
        f"invalid threshold for {key!r}: green and amber must be numbers in order",
        test=key,
    )


def light(key: str, value: float | None, table: dict[str, dict[str, Any]]) -> str:
    """The light of ``value`` for test ``key``; grey when there is no value."""
    if value is None:
        return GREY
    t = table[key]
    if t["direction"] == "higher":
        return GREEN if value >= t["green"] else AMBER if value >= t["amber"] else RED
    if key in ("psi_score", "csi_max", "sensitivity_max"):  # strict "below" limits
        return GREEN if value < t["green"] else AMBER if value < t["amber"] else RED
    return GREEN if value <= t["green"] else AMBER if value <= t["amber"] else RED


def worst(lights: list[str]) -> str:
    """Overall light: the worst measured one; grey when nothing was measured."""
    return max(lights, key=lambda x: _ORDER.get(x, 0), default=GREY)


def summary_row(
    key: str, value: float | None, table: dict[str, dict[str, Any]], *, reason: str | None = None, **extra: Any
) -> dict[str, Any]:
    """One row of the report's test summary."""
    lit = light(key, value, table)
    row: dict[str, Any] = {
        "key": key,
        "value": value,
        "light": lit,
        "direction": table[key]["direction"],
        "green": table[key]["green"],
        "amber": table[key]["amber"],
        "reason": reason if lit == GREY else None,
    }
    row.update({k: v for k, v in extra.items() if v is not None})
    return row
