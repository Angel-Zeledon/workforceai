"""One entry point that turns a raw orders frame into the full customer analysis."""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from pycaret_server.customers import analysis, features
from pycaret_server.customers.mapping import ROLES, check_mapping, detect_mapping
from pycaret_server.customers.orders import OrdersError, clean_orders
from pycaret_server.pred_schedules.output import safe_frame

#: Store inactivity window used when the orders have too few repeat purchases to derive one.
DEFAULT_CHURN_DAYS = 90
DEFAULT_VALUE_DAYS = 365
CHURN_RANGE = (30, 365)
VALUE_RANGE = (30, 730)
CHURN_MODES = ("rhythm", "fixed")
#: ``config.customers_recipe.role`` of the tables a build creates.
RECIPE_ROLES = ("churn", "value", "scoring")


@dataclass
class Analysis:
    orders: pd.DataFrame
    summary: pd.DataFrame  # rfm columns included
    stats: dict[str, Any]
    mapping: dict[str, str | None]
    churn_days: int
    value_days: int
    result: dict[str, Any]
    churn_mode: str = "rhythm"
    prices_include_tax: bool = False
    vat_rate: float | None = None


def resolve_mapping(columns: list[str], given: dict[str, str | None] | None) -> dict[str, str | None]:
    detected = detect_mapping(columns)
    if not given:
        return detected
    # A role the caller did not mention is detected (an older client that only knows the
    # first six roles still gets status, e-mail, tax ...); an explicit null means "unused".
    out = {role: (given.get(role) or None) for role in ROLES if role in given}
    taken = {c for c in out.values() if c}
    for role in ROLES:
        if role not in out:
            col = detected.get(role)
            out[role] = col if col and col not in taken else None
            if out[role]:
                taken.add(out[role])
    return {role: out[role] for role in ROLES}


def churn_window(orders: pd.DataFrame, churn_days: int | None) -> dict[str, Any]:
    """The store inactivity window: the person's choice, else derived from the orders, else 90.

    ``source`` is ``user`` | ``derived`` | ``default``; ``suggested`` is what the orders say
    (``None`` with too few repeat purchases) so the page can show it next to a typed value.
    """
    derived, gaps = features.store_window(orders)
    if churn_days is not None:
        days, source = int(churn_days), "user"
    elif derived is not None:
        days, source = derived, "derived"
    else:
        days, source = DEFAULT_CHURN_DAYS, "default"
    return {"days": days, "source": source, "suggested": derived, "repeat_gaps": gaps}


def validate_windows(churn_days: int | None, value_days: int) -> None:
    if churn_days is None:
        churn_days = DEFAULT_CHURN_DAYS
    if not (CHURN_RANGE[0] <= churn_days <= CHURN_RANGE[1]) or not (
        VALUE_RANGE[0] <= value_days <= VALUE_RANGE[1]
    ):
        raise OrdersError(
            "customers_window_invalid",
            "the churn window must be 30-365 days and the value window 30-730 days",
            churn_min=CHURN_RANGE[0],
            churn_max=CHURN_RANGE[1],
            value_min=VALUE_RANGE[0],
            value_max=VALUE_RANGE[1],
        )


def analyse(
    df: pd.DataFrame,
    given_mapping: dict[str, str | None] | None,
    *,
    churn_days: int | None = None,
    value_days: int = DEFAULT_VALUE_DAYS,
    churn_mode: str = "rhythm",
    max_rows: int,
    max_customers: int,
    prices_include_tax: bool = False,
    vat_rate: float | None = None,
) -> Analysis:
    """Clean the orders and compute every no-ML view.

    ``churn_days`` ``None`` derives the store inactivity window from the orders (8 in 10
    returning customers order again within it); ``churn_mode`` ``rhythm`` gives each repeat
    customer twice their own usual gap instead, ``fixed`` uses the store window for all.
    """
    validate_windows(churn_days, value_days)
    if churn_mode not in CHURN_MODES:
        churn_mode = "rhythm"
    columns = [str(c) for c in df.columns]
    mapping = resolve_mapping(columns, given_mapping)
    problems = check_mapping(mapping, columns)
    if problems:
        missing = [p.split(":", 1)[1] for p in problems if p.startswith("missing:")]
        if missing:
            raise OrdersError(
                "customers_columns_missing",
                "say which columns hold the customer, the date and the amount",
                roles=", ".join(missing),
            )
        raise OrdersError(
            "customers_mapping_invalid",
            "the column choice is not valid: each role needs a different existing column",
            problems=", ".join(problems),
        )
    orders, stats = clean_orders(
        df,
        mapping,
        max_rows=max_rows,
        max_customers=max_customers,
        prices_include_tax=prices_include_tax,
        vat_rate=vat_rate,
    )
    summary = analysis.customer_summary(orders)
    kp = analysis.kpis(orders, summary, stats)
    window = churn_window(orders, churn_days)
    churn_days = window["days"]
    summary, segments = analysis.rfm(summary)
    abc = analysis.abc(orders, summary)
    cls = analysis._abc_classes(summary["monetary"])  # noqa: SLF001
    summary["abc"] = cls.reindex(summary.index)
    watch = analysis.watch_list(summary)
    findings = analysis.history_findings(orders, summary, stats)
    used_value = value_days
    if not any(f["severity"] == "blocker" for f in findings):
        c, v, train = features.plan_windows(kp["history_days"], churn_days, value_days)
        used_value = v
        if v != value_days:
            findings.append(analysis.finding("value_window_reduced", "info", asked=value_days, used=v))
        if train < 30:
            findings.append(analysis.finding("models_need_history", "warning", days=kp["history_days"]))
    result = {
        "mapping": mapping,
        "columns": columns,
        "kpis": kp,
        "findings": findings,
        "segments": segments,
        "abc": abc,
        "cohorts": analysis.cohorts(orders),
        "watch_list": [
            {
                "customer": str(i),
                "orders": int(r["frequency"]),
                "spent": round(float(r["monetary"]), 2),
                "days_since_last": int(r["recency_days"]),
                "usual_gap_days": round(float(r["avg_gap_days"]), 1),
                "lapse_ratio": float(r["lapse_ratio"]),
            }
            for i, r in watch.head(50).iterrows()
        ],
        "watch_total": int(len(watch)),
        "churn_days": churn_days,
        "churn_window": window,
        "churn_mode": churn_mode,
        "value_days": value_days,
        "rfm_cuts": analysis.rfm_cuts(summary),
        "value_warnings": analysis.value_model_warnings(orders, summary),
        "prices_include_tax": prices_include_tax,
        "vat_rate": vat_rate,
        "value_outlook": analysis.value_outlook(orders, summary, used_value),
        "orders_clean": stats,
    }
    return Analysis(
        orders,
        summary,
        stats,
        mapping,
        churn_days,
        value_days,
        result,
        churn_mode,
        prices_include_tax,
        vat_rate,
    )


MAX_CONTROL_PERCENT = 50


def control_groups(ids: pd.Index, percent: int, salt: str) -> pd.Series:
    """``contact`` / ``control`` per customer, random but reproducible.

    The product's one control-group draw (``action_monitor.in_control``) on ``salt`` (the
    orders data source) + customer id: the same customer stays in the same group every
    week, and models built from these orders hold out the same customers in their batch
    files and scheduled lists (the comparison an uplift analysis needs later).
    """
    from pycaret_server.action_monitor import in_control

    picked = [in_control(salt, cid, percent) for cid in ids]
    return pd.Series(np.where(picked, "control", "contact"), index=ids)


def segments_csv(
    summary: pd.DataFrame, watch_only: bool = False, *, control_percent: int = 0, salt: str = ""
) -> str:
    return frame_csv(segments_frame(summary, watch_only, control_percent=control_percent, salt=salt))


def frame_csv(out: pd.DataFrame) -> str:
    # Customer ids come from the user's file: no cell may run as a spreadsheet formula.
    buf = io.StringIO()
    safe_frame(out).to_csv(buf, index=False, lineterminator="\n")
    return buf.getvalue()


def segments_frame(
    summary: pd.DataFrame, watch_only: bool = False, *, control_percent: int = 0, salt: str = ""
) -> pd.DataFrame:
    """One row per customer (``customer_id`` first), the download's columns."""
    cols = ["recency_days", "frequency", "monetary", "avg_gap_days", "r_score", "f_score", "m_score", "segment", "abc"]
    out = summary[cols].copy()
    if watch_only:
        w = analysis.watch_list(summary, limit=10**9)
        out = out.loc[w.index]
        out["lapse_ratio"] = w["lapse_ratio"]
    out["monetary"] = out["monetary"].round(2)
    out = out.sort_values("monetary", ascending=False)
    out.insert(0, "customer_id", out.index.astype(str))
    if control_percent:
        out["group"] = control_groups(out.index, int(control_percent), salt).to_numpy()
    return out


def _blocked(a: Analysis) -> None:
    hist = a.result["kpis"]["history_days"]
    blockers = [f for f in a.result["findings"] if f["severity"] == "blocker"]
    if not blockers:
        return
    if blockers[0]["code"].startswith("short_history"):
        raise OrdersError(
            "customers_history_too_short",
            "there is not enough history to build prediction tables",
            days=hist,
            min=analysis.MIN_HISTORY_DAYS,
        )
    raise OrdersError(
        "customers_too_few_customers",
        "there are too few customers to build prediction tables",
        customers=a.result["kpis"]["customers"],
        min=analysis.MIN_CUSTOMERS,
    )


def value_target(a: Analysis) -> str:
    """``margin_next`` when a cost column gives margin, else ``spend_next`` (net revenue)."""
    return "margin_next" if a.stats.get("has_cost") else "spend_next"


def _stack(
    a: Analysis,
    cutoffs: list[pd.Timestamp],
    target: str,
    value_days: int,
) -> tuple[pd.DataFrame, int, list[pd.Timestamp]]:
    """Rows of every cut-off: active customers whose window is complete.

    Returns ``(rows, incomplete, used_cutoffs)``; a cut-off with no complete row is skipped
    (its windows all run past the last order).
    """
    last = a.orders["date"].max()
    money = "margin" if a.stats.get("has_cost") else "amount"
    parts: list[pd.DataFrame] = []
    used: list[pd.Timestamp] = []
    incomplete = 0
    for cutoff in cutoffs:
        t = features.customer_table(a.orders, cutoff)
        w = features.customer_windows(t, a.churn_days, a.churn_mode)
        keep = features.active_mask(t, w)
        if target == "churned":
            complete = w <= (last - cutoff).days
            incomplete += int((keep & ~complete).sum())
            keep = keep & complete
        t = t[keep]
        if t.empty:
            continue
        used.append(cutoff)
        lab = features.labels(
            a.orders, cutoff, t.index, a.churn_days, value_days, windows=w[keep], money=money
        )
        rows = t.join(lab[["churned"]] if target == "churned" else lab[["value_next"]].rename(columns={"value_next": target}))
        rows.insert(0, "snapshot_date", cutoff.date().isoformat())
        parts.append(rows)
    if not parts:
        return pd.DataFrame(columns=["customer_id", "snapshot_date", target]), incomplete, used
    return pd.concat(parts).reset_index(), incomplete, used


def scoring_table(a: Analysis) -> tuple[pd.DataFrame, int]:
    """Active customers as of the last order date (``snapshot_date``); ``(table, inactive)``."""
    last = a.orders["date"].max()
    t = features.customer_table(a.orders, last)
    w = features.customer_windows(t, a.churn_days, a.churn_mode)
    act = features.active_mask(t, w)
    now = t[act].copy()
    now.insert(0, "snapshot_date", last.date().isoformat())
    return now.reset_index(), int((~act).sum())


def training_tables(a: Analysis) -> dict[str, Any]:
    """Churn and value training tables plus the scoring table; raises ``OrdersError`` when not possible.

    - Only customers still plausibly active at each cut-off are rows (silent for at most
      three of their windows); the others are already gone, not a case to predict.
    - ``churned``: no order within the customer's own window (``rhythm``) or the store
      window (``fixed``); rows whose window runs past the last order are left out.
    - Up to four cut-offs a quarter apart are stacked (``snapshot_date``), so one season
      does not define the model; validation keeps each customer in one fold.
    """
    _blocked(a)
    hist = a.result["kpis"]["history_days"]
    churn_days, value_days, train_days = features.plan_windows(hist, a.churn_days, a.value_days)
    first, last = a.orders["date"].min(), a.orders["date"].max()
    churn_cuts = features.snapshot_cutoffs(first, last, churn_days)
    value_cuts = features.snapshot_cutoffs(first, last, value_days)
    if not churn_cuts or not value_cuts or train_days < 30:
        raise OrdersError(
            "customers_history_too_short",
            "there is not enough history before the cut-off date to build prediction tables",
            days=hist,
            min=analysis.MIN_HISTORY_DAYS,
        )
    target = value_target(a)
    churn, incomplete, churn_cuts = _stack(a, churn_cuts, "churned", value_days)
    value, _, _value_cuts = _stack(a, value_cuts, target, value_days)
    if len(churn) < analysis.MIN_CUSTOMERS or len(value) < analysis.MIN_CUSTOMERS:
        raise OrdersError(
            "customers_too_few_customers",
            "there are too few active customers before the cut-off date to build prediction tables",
            customers=int(min(len(churn), len(value))),
            min=analysis.MIN_CUSTOMERS,
        )
    if churn["churned"].nunique() < 2 or not churn_cuts:
        raise OrdersError(
            "customers_no_variation",
            "every customer behaves the same in the window, so a model has nothing to learn",
        )
    now, inactive = scoring_table(a)
    return {
        "churn": churn,
        "value": value,
        "scoring": now,
        "cutoff": churn_cuts[0].date().isoformat(),
        "cutoffs": [c.date().isoformat() for c in churn_cuts],
        "data_until": last.date().isoformat(),
        "churn_days": churn_days,
        "churn_mode": a.churn_mode,
        "value_days": value_days,
        "value_target": target,
        "churn_rate": round(float(churn["churned"].mean()), 4),
        "inactive_not_scored": inactive,
        "incomplete_windows": incomplete,
    }


def recipe_of(a: Analysis, given_churn_days: int | None, role: str, source_id: str) -> dict[str, Any]:
    """What a built table is made of, so a refresh can make it again from new orders."""
    return {
        "orders_source_id": source_id,
        "role": role,
        "mapping": dict(a.mapping),  # every role, nulls included: a rebuild detects nothing new
        "churn_days": given_churn_days,
        "churn_mode": a.churn_mode,
        "value_days": a.value_days,
        "prices_include_tax": a.prices_include_tax,
        "vat_rate": a.vat_rate,
        "version": 1,
    }


def rebuild(df: pd.DataFrame, recipe: dict[str, Any], *, max_rows: int, max_customers: int) -> pd.DataFrame:
    """The table of ``recipe["role"]`` recomputed from the current orders (raises ``OrdersError``)."""
    a = analyse(
        df,
        recipe.get("mapping") or None,
        churn_days=recipe.get("churn_days"),
        value_days=int(recipe.get("value_days") or DEFAULT_VALUE_DAYS),
        churn_mode=str(recipe.get("churn_mode") or "rhythm"),
        max_rows=max_rows,
        max_customers=max_customers,
        prices_include_tax=bool(recipe.get("prices_include_tax")),
        vat_rate=recipe.get("vat_rate"),
    )
    role = recipe.get("role")
    if role == "scoring":
        _blocked(a)
        return scoring_table(a)[0]
    tables = training_tables(a)
    return tables["churn" if role == "churn" else "value"]
