"""Fairness at the decision: approval rates and error rates per group at a cut-off.

Pure arithmetic on plain arrays. A flag needs the confidence interval to exclude
parity, so a small group is never flagged on noise: a point estimate past the
limit with an interval that still contains parity is ``inconclusive``.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

MIN_GROUP_ROWS = 30
LIMITED_GROUP_ROWS = 100
MIN_CELL_ROWS = 10
FOUR_FIFTHS = 0.80
GAP_LIMIT = 0.10
Z = 1.96
OTHER = "(other)"
MAX_CUSTOM_GROUPS = 12
OPS = ("eq", "ne", "lt", "le", "gt", "ge", "in")

STATUS_ORDER = {"flag": 3, "inconclusive": 2, "ok": 1, "insufficient": 0}


def wilson(k: int, n: int) -> tuple[float, float] | None:
    """95% Wilson interval of a proportion; ``None`` without observations."""
    if n <= 0:
        return None
    p = k / n
    z2 = Z * Z
    den = 1 + z2 / n
    centre = (p + z2 / (2 * n)) / den
    half = Z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / den
    return max(0.0, centre - half), min(1.0, centre + half)


def newcombe(k1: int, n1: int, k2: int, n2: int) -> tuple[float, float, float] | None:
    """Difference p1 - p2 with the Newcombe hybrid-score 95% interval."""
    a, b = wilson(k1, n1), wilson(k2, n2)
    if a is None or b is None:
        return None
    p1, p2 = k1 / n1, k2 / n2
    d = p1 - p2
    lo = d - math.sqrt((p1 - a[0]) ** 2 + (b[1] - p2) ** 2)
    hi = d + math.sqrt((a[1] - p1) ** 2 + (p2 - b[0]) ** 2)
    return d, lo, hi


def ratio_ci(k1: int, n1: int, k2: int, n2: int) -> tuple[float | None, float | None, float | None]:
    """Risk ratio (k1/n1) / (k2/n2) with a log-scale 95% interval (0.5 added when a count is 0)."""
    if n1 <= 0 or n2 <= 0 or k2 == 0 and k1 == 0:
        return None, None, None
    r = (k1 / n1) / (k2 / n2) if k2 else None
    a, b = (k1 + 0.5, k2 + 0.5) if (k1 == 0 or k2 == 0 or k1 == n1 or k2 == n2) else (k1, k2)
    se = math.sqrt(max(0.0, 1 / a - 1 / n1 + 1 / b - 1 / n2))
    centre = math.log((a / n1) / (b / n2))
    return r, math.exp(centre - Z * se), math.exp(centre + Z * se)


def _r(x: float | None, nd: int = 4) -> float | None:
    return None if x is None else round(float(x), nd)


def _ci(t: tuple[float, float] | None) -> list[float] | None:
    return None if t is None else [round(t[0], 4), round(t[1], 4)]


def _worst(statuses: list[str]) -> str:
    return max(statuses, key=lambda s: STATUS_ORDER.get(s, 0)) if statuses else "insufficient"


def decision_metrics(
    labels: Any,
    fav_pred: np.ndarray,
    fav_true: np.ndarray | None = None,
    *,
    min_rows: int = MIN_GROUP_ROWS,
    reference_group: str | None = None,
) -> dict[str, Any]:
    """Per-group approval and error rates with confidence intervals.

    ``fav_pred`` says whether the decision was the favourable one (approve).
    ``fav_true`` (optional, ``NaN``-free bool array; rows without a known real
    outcome can be excluded by passing ``known``) says whether it should have
    been.
    """
    return _metrics(labels, fav_pred, fav_true, None, min_rows, reference_group)


def decision_metrics_known(
    labels: Any,
    fav_pred: np.ndarray,
    fav_true: np.ndarray,
    known: np.ndarray,
    *,
    min_rows: int = MIN_GROUP_ROWS,
    reference_group: str | None = None,
) -> dict[str, Any]:
    """Same as :func:`decision_metrics`; ``known`` marks rows whose real outcome is known."""
    return _metrics(labels, fav_pred, fav_true, known, min_rows, reference_group)


def _metrics(
    labels: Any,
    fav_pred: np.ndarray,
    fav_true: np.ndarray | None,
    known: np.ndarray | None,
    min_rows: int,
    reference_group: str | None,
) -> dict[str, Any]:
    g = np.asarray(labels, dtype=object)
    fp = np.asarray(fav_pred, dtype=bool)
    ft = None if fav_true is None else np.asarray(fav_true, dtype=bool)
    kn = None if ft is None else (np.ones(len(g), dtype=bool) if known is None else np.asarray(known, dtype=bool))
    rows: list[dict[str, Any]] = []
    for value in pd.unique(g):
        m = g == value
        n = int(m.sum())
        k = int(fp[m].sum())
        row: dict[str, Any] = {
            "value": str(value),
            "n": n,
            "small": n < min_rows,
            "limited": min_rows <= n < LIMITED_GROUP_ROWS,
            "approved": k,
            "approval_rate": _r(k / n) if n else None,
            "approval_ci": _ci(wilson(k, n)),
            "labelled": None,
        }
        if ft is not None and kn is not None:
            mk = m & kn
            sa = mk & ft  # should be approved
            sd = mk & ~ft  # should be denied
            n_sa, n_sd = int(sa.sum()), int(sd.sum())
            ok_a = int((fp & sa).sum())  # rightly approved
            wrong_a = int((fp & sd).sum())  # wrongly approved
            row["labelled"] = {
                "n": int(mk.sum()),
                "n_should_approve": n_sa,
                "n_should_deny": n_sd,
                "tpr": _r(ok_a / n_sa) if n_sa else None,
                "tpr_ci": _ci(wilson(ok_a, n_sa)),
                "fnr": _r(1 - ok_a / n_sa) if n_sa else None,
                "fpr": _r(wrong_a / n_sd) if n_sd else None,
                "fpr_ci": _ci(wilson(wrong_a, n_sd)),
                "_k_tpr": ok_a,
                "_k_fpr": wrong_a,
            }
        rows.append(row)
    rows.sort(key=lambda r: (-r["n"], r["value"]))
    eligible = [r for r in rows if not r["small"] and r["n"] > 0]
    ref = None
    rule = "highest_approval_rate"
    if reference_group is not None:
        ref = next((r for r in eligible if r["value"] == reference_group), None)
        rule = "chosen" if ref else rule
    if ref is None and eligible:
        ref = max(eligible, key=lambda r: (r["approval_rate"] or 0, r["n"]))
    flags: list[dict[str, Any]] = []
    for r in rows:
        r["status"] = "insufficient"
        r["air"] = r["air_ci"] = r["approval_difference"] = r["approval_difference_ci"] = None
        r["four_fifths_point"] = None
        if r["small"] or ref is None:
            continue
        if r is ref:
            r["status"] = "reference"
            r["air"] = 1.0
            continue
        air, lo, hi = ratio_ci(r["approved"], r["n"], ref["approved"], ref["n"])
        diff = newcombe(r["approved"], r["n"], ref["approved"], ref["n"])
        r["air"] = _r(air)
        r["air_ci"] = None if lo is None else [round(lo, 4), round(hi, 4)]
        r["approval_difference"] = _r(diff[0]) if diff else None
        r["approval_difference_ci"] = _ci((diff[1], diff[2])) if diff else None
        if air is None:
            r["status"] = "insufficient"
            continue
        r["four_fifths_point"] = air >= FOUR_FIFTHS
        if air >= FOUR_FIFTHS:
            r["status"] = "ok"
        elif hi is not None and hi < 1.0:
            r["status"] = "flag"
            flags.append(
                {
                    "measure": "adverse_impact_ratio",
                    "group": r["value"],
                    "value": r["air"],
                    "ci_low": _r(lo),
                    "ci_high": _r(hi),
                    "status": "flag",
                }
            )
        else:
            r["status"] = "inconclusive"
    _error_parity(rows, flags)
    for r in rows:
        lab = r["labelled"]
        if lab:
            lab.pop("_k_tpr", None)
            lab.pop("_k_fpr", None)
    comparable = [r for r in rows if r["status"] not in ("insufficient",)]
    air_vals = [(r["air"], r["value"]) for r in rows if r["air"] is not None and r["status"] != "reference"]
    min_air = min(air_vals) if air_vals else (None, None)
    diffs = [abs(r["approval_difference"]) for r in rows if r["approval_difference"] is not None]
    statuses = [r["status"] for r in rows if r["status"] != "reference"]
    for r in rows:
        lab = r["labelled"]
        if lab:
            statuses += [lab.get("eo_status", "insufficient"), lab.get("fpr_status", "insufficient")]
    summary = {
        "status": _worst([s for s in statuses if s in STATUS_ORDER and s != "insufficient"]),
        "groups_compared": len(comparable),
        "min_air": min_air[0],
        "min_air_group": min_air[1],
        "max_approval_difference": _r(max(diffs)) if diffs else None,
        "equal_opportunity_difference": _max_gap(rows, "eo_gap"),
        "fpr_difference": _max_gap(rows, "fpr_gap"),
        "flags": flags,
    }
    return {
        "min_group_rows": min_rows,
        "reference_group": ref["value"] if ref else None,
        "reference_rule": rule,
        "groups": rows,
        "summary": summary,
    }


def _max_gap(rows: list[dict[str, Any]], key: str) -> float | None:
    vals = [r["labelled"][key] for r in rows if r["labelled"] and r["labelled"].get(key) is not None]
    return _r(max(vals)) if vals else None


def _error_parity(rows: list[dict[str, Any]], flags: list[dict[str, Any]]) -> None:
    """Equal opportunity (true approval rate) and FPR gaps against the best-off eligible group."""
    lab_rows = [r for r in rows if r["labelled"] and not r["small"]]
    tpr_ok = [r for r in lab_rows if r["labelled"]["n_should_approve"] >= MIN_CELL_ROWS]
    fpr_ok = [r for r in lab_rows if r["labelled"]["n_should_deny"] >= MIN_CELL_ROWS]
    ref_t = max(tpr_ok, key=lambda r: r["labelled"]["tpr"]) if tpr_ok else None
    ref_f = min(fpr_ok, key=lambda r: r["labelled"]["fpr"]) if fpr_ok else None
    for r in rows:
        lab = r["labelled"]
        if not lab:
            continue
        lab["eo_status"] = lab["fpr_status"] = "insufficient"
        lab["eo_gap"] = lab["eo_gap_ci"] = lab["fpr_gap"] = lab["fpr_gap_ci"] = None
        if r["small"]:
            continue
        if ref_t is not None and r in tpr_ok:
            if r is ref_t:
                lab["eo_status"] = "reference"
            else:
                a, b = ref_t["labelled"], lab
                d = newcombe(a["_k_tpr"], a["n_should_approve"], b["_k_tpr"], b["n_should_approve"])
                assert d is not None
                lab["eo_gap"], lab["eo_gap_ci"] = _r(d[0]), _ci((d[1], d[2]))
                if d[0] <= GAP_LIMIT:
                    lab["eo_status"] = "ok"
                elif d[1] > 0:
                    lab["eo_status"] = "flag"
                    flags.append(_gap_flag("equal_opportunity_difference", r["value"], d))
                else:
                    lab["eo_status"] = "inconclusive"
        if ref_f is not None and r in fpr_ok:
            if r is ref_f:
                lab["fpr_status"] = "reference"
            else:
                a, b = ref_f["labelled"], lab
                d = newcombe(b["_k_fpr"], b["n_should_deny"], a["_k_fpr"], a["n_should_deny"])
                assert d is not None
                lab["fpr_gap"], lab["fpr_gap_ci"] = _r(d[0]), _ci((d[1], d[2]))
                if abs(d[0]) <= GAP_LIMIT:
                    lab["fpr_status"] = "ok"
                elif d[1] > 0 or d[2] < 0:
                    lab["fpr_status"] = "flag"
                    flags.append(_gap_flag("fpr_difference", r["value"], d))
                else:
                    lab["fpr_status"] = "inconclusive"


def _gap_flag(measure: str, group: str, d: tuple[float, float, float]) -> dict[str, Any]:
    return {
        "measure": measure,
        "group": group,
        "value": _r(d[0]),
        "ci_low": _r(d[1]),
        "ci_high": _r(d[2]),
        "status": "flag",
    }


# ------------------------------------------------------------------ custom groups


def validate_custom_groups(spec: list[dict[str, Any]], columns: set[str]) -> str | None:
    """``None`` when valid, else a short English reason."""
    if len(spec) > 5:
        return "at most 5 custom attributes"
    for attr in spec:
        name = str(attr.get("name") or "").strip()
        groups = attr.get("groups") or []
        if not name or not groups:
            return "each custom attribute needs a name and at least one group"
        if len(groups) > MAX_CUSTOM_GROUPS:
            return f"at most {MAX_CUSTOM_GROUPS} groups per custom attribute"
        for grp in groups:
            if not str(grp.get("label") or "").strip() or not grp.get("all"):
                return "each group needs a label and at least one rule"
            for rule in grp["all"]:
                if rule.get("op") not in OPS:
                    return f"unknown operator {rule.get('op')!r}"
                if rule.get("column") not in columns:
                    return f"unknown column {rule.get('column')!r}"
                if rule.get("op") == "in" and not isinstance(rule.get("value"), list):
                    return "operator 'in' needs a list"
    return None


def _rule_mask(frame: pd.DataFrame, rule: dict[str, Any]) -> np.ndarray:
    s = frame[rule["column"]]
    op, val = rule["op"], rule.get("value")
    if op in ("lt", "le", "gt", "ge"):
        x = pd.to_numeric(s, errors="coerce")
        v = float(val)
        out = {"lt": x < v, "le": x <= v, "gt": x > v, "ge": x >= v}[op]
        return np.asarray(out.fillna(False), dtype=bool)
    sv = s.astype(str)
    if op == "in":
        return np.asarray(sv.isin([str(v) for v in val]), dtype=bool)
    hit = np.asarray(sv == str(val), dtype=bool)
    if op == "ne":
        return np.asarray(s.notna(), dtype=bool) & ~hit
    return hit


def custom_labels(frame: pd.DataFrame, attr: dict[str, Any]) -> np.ndarray:
    """Group label of every row; the first group whose rules all hold wins."""
    out = np.full(len(frame), OTHER, dtype=object)
    done = np.zeros(len(frame), dtype=bool)
    for grp in attr["groups"]:
        m = np.ones(len(frame), dtype=bool)
        for rule in grp["all"]:
            m &= _rule_mask(frame, rule)
        m &= ~done
        out[m] = str(grp["label"])
        done |= m
    return out
