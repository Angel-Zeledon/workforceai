"""One entry point that turns a raw orders frame into the full customer analysis."""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any

import pandas as pd

from pycaret_server.customers import analysis, features
from pycaret_server.customers.mapping import ROLES, check_mapping, detect_mapping
from pycaret_server.customers.orders import OrdersError, clean_orders
from pycaret_server.pred_schedules.output import safe_frame

DEFAULT_CHURN_DAYS = 90
DEFAULT_VALUE_DAYS = 365
CHURN_RANGE = (30, 365)
VALUE_RANGE = (30, 730)


@dataclass
class Analysis:
    orders: pd.DataFrame
    summary: pd.DataFrame  # rfm columns included
    stats: dict[str, int]
    mapping: dict[str, str | None]
    churn_days: int
    value_days: int
    result: dict[str, Any]


def resolve_mapping(columns: list[str], given: dict[str, str | None] | None) -> dict[str, str | None]:
    detected = detect_mapping(columns)
    if not given:
        return detected
    out = {role: (given.get(role) or None) for role in ROLES}
    return out


def validate_windows(churn_days: int, value_days: int) -> None:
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
    churn_days: int = DEFAULT_CHURN_DAYS,
    value_days: int = DEFAULT_VALUE_DAYS,
    max_rows: int,
    max_customers: int,
) -> Analysis:
    validate_windows(churn_days, value_days)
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
    orders, stats = clean_orders(df, mapping, max_rows=max_rows, max_customers=max_customers)
    summary = analysis.customer_summary(orders)
    kp = analysis.kpis(orders, summary)
    summary, segments = analysis.rfm(summary)
    abc = analysis.abc(orders, summary)
    cls = analysis._abc_classes(summary["monetary"])  # noqa: SLF001
    summary["abc"] = cls.reindex(summary.index)
    watch = analysis.watch_list(summary)
    findings = analysis.history_findings(orders, summary, stats)
    if not any(f["severity"] == "blocker" for f in findings):
        c, v, train = features.plan_windows(kp["history_days"], churn_days, value_days)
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
        "value_days": value_days,
        "orders_clean": stats,
    }
    return Analysis(orders, summary, stats, mapping, churn_days, value_days, result)


def segments_csv(summary: pd.DataFrame, watch_only: bool = False) -> str:
    cols = ["recency_days", "frequency", "monetary", "avg_gap_days", "r_score", "f_score", "m_score", "segment", "abc"]
    out = summary[cols].copy()
    if watch_only:
        w = analysis.watch_list(summary, limit=10**9)
        out = out.loc[w.index]
        out["lapse_ratio"] = w["lapse_ratio"]
    out["monetary"] = out["monetary"].round(2)
    out = out.sort_values("monetary", ascending=False)
    out.insert(0, "customer_id", out.index.astype(str))
    # Customer ids come from the user's file: no cell may run as a spreadsheet formula.
    buf = io.StringIO()
    safe_frame(out).to_csv(buf, index=False, lineterminator="\n")
    return buf.getvalue()


def training_tables(a: Analysis) -> dict[str, Any]:
    """Churn and value training tables plus the scoring table; raises ``OrdersError`` when not possible."""
    hist = a.result["kpis"]["history_days"]
    blockers = [f for f in a.result["findings"] if f["severity"] == "blocker"]
    if blockers:
        code = blockers[0]["code"]
        if code.startswith("short_history"):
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
    churn_days, value_days, train_days = features.plan_windows(hist, a.churn_days, a.value_days)
    last = a.orders["date"].max()
    cutoff = last - pd.Timedelta(days=max(churn_days, value_days))
    train = features.customer_table(a.orders, cutoff)
    if len(train) < analysis.MIN_CUSTOMERS or train_days < 30:
        raise OrdersError(
            "customers_too_few_customers",
            "there are too few customers before the cut-off date to build prediction tables",
            customers=int(len(train)),
            min=analysis.MIN_CUSTOMERS,
        )
    lab = features.labels(a.orders, cutoff, train.index, churn_days, value_days)
    if lab["churned"].nunique() < 2:
        raise OrdersError(
            "customers_no_variation",
            "every customer behaves the same in the window, so a model has nothing to learn",
        )
    churn = train.join(lab[["churned"]])
    value = train.join(lab[["value_next"]])
    now = features.customer_table(a.orders, last)
    return {
        "churn": churn.reset_index(),
        "value": value.reset_index(),
        "scoring": now.reset_index(),
        "cutoff": cutoff.date().isoformat(),
        "churn_days": churn_days,
        "value_days": value_days,
        "churn_rate": round(float(lab["churned"].mean()), 4),
    }
