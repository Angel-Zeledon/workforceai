"""Uplift modelling: "who does the discount actually help?".

  GET  /runs/{run_id}/uplift   columns that could be the treatment + the limits (viewer)
  POST /runs/{run_id}/uplift   estimate the effect per person from an experiment (editor)

The data must come from an experiment: a treatment column (got the discount / did not)
and an outcome (the run's target). Nothing is stored and nothing is changed; the answer
is computed on the run's dataset with out-of-fold predictions. Without a believable
experiment the endpoint refuses with a coded error instead of guessing.
"""

from __future__ import annotations

import threading
from typing import Annotated, Any, Literal

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.uplift import engine as E

router = APIRouter(tags=["runs"])

TASKS = ("classification", "regression")
MAX_ROWS = 50_000
MAX_FEATURES = 100
MIN_GROUP_ROWS = 100
LIMITED_GROUP_ROWS = 500
MIN_ARM_SHARE = 0.03  # below this the smaller group is refused
WARN_ARM_SHARE = 0.05  # below this we warn about statistical power
MIN_EVENTS = 20
AUC_REVIEW, AUC_RISK, AUC_REFUSE = 0.60, 0.70, 0.85
MAX_TARGET_ROWS = 200
SHOWN_COLUMNS = 6
TREATED_WORDS = {"1", "true", "yes", "y", "si", "sí", "treated", "treatment", "t", "tratado", "1.0"}


_busy: set[str] = set()
_busy_lock = threading.Lock()


def _enter(workspace: str) -> None:
    """One uplift fit at a time per workspace (it fits several models); others wait their turn."""
    with _busy_lock:
        if workspace in _busy:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "uplift_busy",
                "another uplift analysis of this workspace is still running; try again in a minute",
            )
        _busy.add(workspace)


def _leave(workspace: str) -> None:
    with _busy_lock:
        _busy.discard(workspace)


class UpliftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    treatment: str = Field(min_length=1, max_length=200, description="Column: got the action or not.")
    treated_value: str | None = Field(
        None, max_length=200, description="The value of the column that means 'got the action'."
    )
    positive_class: str | None = Field(
        None, max_length=200, description="Classification: the outcome you want more of (default: last class)."
    )
    method: Literal["t_learner", "s_learner"] = Field("t_learner", description="Estimator layout.")
    model: Literal["gradient_boosting", "random_forest", "linear"] = Field(
        "gradient_boosting", description="Model used inside the method."
    )
    top_percent: float = Field(10, ge=1, le=50, description="Share of people for the targeting list.")
    value_per_outcome: float | None = Field(None, ge=0, le=1e9, description="Margin earned per extra positive outcome (extra purchase).")
    cost_per_contact: float | None = Field(None, ge=0, le=1e9, description="Money per person acted on (message, SMS, call).")
    cost_per_redemption: float | None = Field(
        None,
        ge=0,
        le=1e9,
        description="Money paid for every treated person who gets the positive outcome, including those "
        "who would have got it anyway (a discount). Yes/no outcomes only.",
    )


def _context(run: Any, db: Session) -> tuple[pd.DataFrame, str, str, set[str]]:
    from pycaret_server.api.plots import _resolve_run_task, load_run_frame
    from pycaret_server.model_report import facts as report_facts
    from pycaret_server.model_report import facts_other

    task = _resolve_run_task(run)
    if task not in TASKS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "uplift_not_available_for_task",
            f"uplift does not cover {task!r} models",
            task=task,
        )
    snap = run.snapshot or {}
    df = load_run_frame(run, db)
    if df is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "could_not_load_the_holdout_dataset",
            "could not load the holdout dataset",
        )
    target = report_facts._target_of(snap)
    if not target or target not in df.columns:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "run_snapshot_is_missing_the_target_column_2",
            "run snapshot is missing the target column",
        )
    gone = facts_other.dropped_columns(snap) | {
        str((snap.get("setup_params") or {}).get("_date_column") or "")
    }
    return df, target, task, gone


def _is_treated_like(v: str) -> bool:
    return str(v).strip().lower() in TREATED_WORDS


def _candidates(df: pd.DataFrame, target: str) -> list[dict[str, Any]]:
    out = []
    for c in df.columns:
        if c == target:
            continue
        vals = [str(v) for v in df[c].dropna().unique()[:3]]
        if len(vals) != 2:
            continue
        guess = [v for v in vals if _is_treated_like(v)]
        out.append(
            {
                "column": str(c),
                "values": sorted(vals),
                "suggested_treated": guess[0] if len(guess) == 1 else None,
            }
        )
    out.sort(key=lambda r: (r["suggested_treated"] is None, r["column"]))
    return out[:100]


@router.get("/runs/{run_id}/uplift")
def get_uplift_options(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Two-valued columns that could say who got the action, and the limits the analysis enforces."""
    from pycaret_server.api.runs import _run_access

    run = _run_access(run_id, user, db, "viewer")
    df, target, task, _gone = _context(run, db)
    out: dict[str, Any] = {
        "task": task,
        "target": target,
        "candidates": _candidates(df, target),
        "limits": {
            "min_group_rows": MIN_GROUP_ROWS,
            "limited_group_rows": LIMITED_GROUP_ROWS,
            "min_arm_share": MIN_ARM_SHARE,
            "warn_arm_share": WARN_ARM_SHARE,
            "min_events": MIN_EVENTS,
            "max_rows": MAX_ROWS,
            "balance_auc_review": AUC_REVIEW,
            "balance_auc_refuse": AUC_REFUSE,
        },
    }
    if task == "classification":
        classes = sorted({str(c) for c in df[target].dropna().unique()})
        out["classes"] = classes
        out["default_positive_class"] = classes[-1] if classes else None
    return out


def _arm_split(df: pd.DataFrame, col: str, treated_value: str | None) -> tuple[pd.Series, str]:
    """(Boolean Series with True = treated, the treated value); NaN rows are left out by the caller."""
    vals = sorted({str(v) for v in df[col].dropna().unique()})
    if len(vals) != 2:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "uplift_treatment_not_two_groups",
            f"the treatment column {col!r} must have exactly two values (treated and control)",
            column=col,
            n_values=len(vals),
        )
    if treated_value is None:
        guess = [v for v in vals if _is_treated_like(v)]
        if len(guess) != 1:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "uplift_treated_value_needed",
                f"say which value of {col!r} means the treated group",
                column=col,
                values=", ".join(vals),
            )
        treated_value = guess[0]
    if treated_value not in vals:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "uplift_unknown_treated_value",
            f"{treated_value!r} is not a value of {col!r}",
            column=col,
            value=treated_value,
        )
    return df[col].astype(str) == treated_value, treated_value


def _check_groups(n_t: int, n_c: int) -> None:
    for name, n in (("treated", n_t), ("control", n_c)):
        if n < MIN_GROUP_ROWS:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "uplift_group_too_small",
                f"the {name} group has only {n} rows; at least {MIN_GROUP_ROWS} are needed",
                n=n,
                minimum=MIN_GROUP_ROWS,
            )
    share = min(n_t, n_c) / (n_t + n_c)
    if share < MIN_ARM_SHARE:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "uplift_groups_unbalanced",
            f"the smaller group is only {share * 100:.0f}% of the rows; at least "
            f"{MIN_ARM_SHARE * 100:.0f}% is needed",
            share_pct=round(share * 100),
            minimum_pct=round(MIN_ARM_SHARE * 100),
        )


def _json_value(v: Any) -> Any:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    if isinstance(v, np.generic):
        v = v.item()
    if isinstance(v, (int, float, bool)):
        return round(v, 4) if isinstance(v, float) else v
    return str(v)[:40]


def _r(x: float | None, d: int = 5) -> float | None:
    return None if x is None else round(float(x), d)


def analyze(df: pd.DataFrame, target: str, task: str, gone: set[str], p: UpliftRequest) -> dict[str, Any]:
    if p.treatment == target:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "uplift_treatment_cannot_be_the_target",
            "the treatment column cannot be the outcome column",
        )
    if p.treatment not in df.columns:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "unknown_column_column",
            f"unknown column {p.treatment!r}",
            column=p.treatment,
        )
    if p.model == "linear" and p.method == "s_learner":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "uplift_method_needs_another_model",
            "a straight-line model cannot tell people apart with the single-model method; "
            "use the two-model method or another model",
        )
    warnings: list[dict[str, Any]] = []
    # Outcome: yes/no of the chosen class, or the number itself.
    binary = task == "classification"
    positive = None
    if binary:
        classes = sorted({str(c) for c in df[target].dropna().unique()})
        positive = p.positive_class if p.positive_class is not None else (classes[-1] if classes else None)
        if positive not in classes:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "uplift_unknown_class",
                f"{p.positive_class!r} is not a value of the outcome",
                positive_class=str(p.positive_class),
            )
        yfull = (df[target].astype(str) == positive).astype(int)
    else:
        yfull = pd.to_numeric(df[target], errors="coerce")
    treated_full, treated_label = _arm_split(df, p.treatment, p.treated_value)
    keep = df[p.treatment].notna() & df[target].notna() & yfull.notna()
    dropped = int((~keep).sum())
    if dropped:
        warnings.append({"kind": "rows_dropped", "params": {"rows": dropped}})
    d = df[keep]
    t_all = treated_full[keep].to_numpy(dtype=bool)
    y_all = yfull[keep].to_numpy(dtype=int if binary else float)
    _check_groups(int(t_all.sum()), int((~t_all).sum()))
    if binary:
        for name, mask in (("treated", t_all), ("control", ~t_all)):
            pos = int(y_all[mask].sum())
            if min(pos, int(mask.sum()) - pos) < MIN_EVENTS:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "uplift_outcome_too_rare",
                    f"the {name} group has too few yes or no outcomes to compare "
                    f"(at least {MIN_EVENTS} of each are needed)",
                    minimum=MIN_EVENTS,
                )
    if len(d) > MAX_ROWS:
        pick = np.sort(np.random.RandomState(E.SEED).choice(len(d), MAX_ROWS, replace=False))
        d, t_all, y_all = d.iloc[pick], t_all[pick], y_all[pick]
        warnings.append({"kind": "rows_sampled", "params": {"rows": MAX_ROWS}})
    inputs = [c for c in d.columns if c not in (target, p.treatment) and str(c) not in gone]
    if len(inputs) > MAX_FEATURES:
        inputs = inputs[:MAX_FEATURES]
        warnings.append({"kind": "columns_capped", "params": {"columns": MAX_FEATURES}})
    if not inputs:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "uplift_no_features",
            "there are no other columns to tell people apart",
        )
    X = d[inputs].reset_index(drop=True)
    d = d.reset_index(drop=True)
    n = len(X)
    n_t, n_c = int(t_all.sum()), int((~t_all).sum())
    if min(n_t, n_c) < LIMITED_GROUP_ROWS:
        warnings.append({"kind": "small_groups", "params": {"rows": LIMITED_GROUP_ROWS}})

    # Was the action handed out like a coin toss? If features predict it, the groups are not comparable.
    sub = np.arange(n) if n <= 20_000 else np.sort(np.random.RandomState(1).choice(n, 20_000, replace=False))
    auc = E.balance_auc(X.iloc[sub].reset_index(drop=True), t_all[sub])
    if auc >= AUC_REFUSE:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "uplift_treatment_not_random",
            "who got the action is almost fully explained by the other columns, so this does not "
            "look like an experiment",
            auc=round(auc, 2),
        )
    balance = "risk" if auc >= AUC_RISK else "review" if auc >= AUC_REVIEW else "ok"
    if balance != "ok":
        warnings.append({"kind": "treatment_not_random", "params": {"auc": round(auc, 2), "level": balance}})

    uplift = E.cross_fit(X, t_all, y_all, method=p.method, model=p.model, binary=binary)
    y_f = y_all.astype(float)
    ate = E.diff_in_means(t_all, y_f)
    ci = (
        (ate["effect"] - 1.96 * ate["se"], ate["effect"] + 1.96 * ate["se"])
        if ate["effect"] is not None
        else (None, None)
    )
    grid = E.curves(uplift, t_all, y_f, E.GRID)
    fine = E.curves(uplift, t_all, y_f, E.FINE)
    coef = E.qini_coefficient(fine, n)
    dec = E.deciles(uplift, t_all, y_f)
    thr = max(0.002, 0.1 * float(np.mean(y_f))) if binary else 0.1 * float(np.std(y_f))
    seg = E.segments(uplift, thr)
    sel = E.selection_effect(uplift, t_all, y_f, p.top_percent / 100.0)
    gain = None
    verdict = "none"
    if sel["observed_uplift"] is not None and ate["effect"] is not None and sel["se"]:
        gain = sel["observed_uplift"] - ate["effect"]
        verdict = "clear" if gain > 1.64 * sel["se"] else "weak" if gain > 0 else "none"
    ate_sig = ci[0] is not None and (ci[0] > 0 or ci[1] < 0)
    if not ate_sig:
        warnings.append({"kind": "no_average_effect", "params": {}})
    if (sel["observed_uplift"] or 0) < 0 and ate["effect"] is not None and ate["effect"] > 0:
        warnings.append({"kind": "negative_top", "params": {}})

    shown = inputs[:SHOWN_COLUMNS]
    rows = []
    for i in sel["indices"][:MAX_TARGET_ROWS]:
        rows.append(
            {
                "row": int(d.index[int(i)]) + 1,
                "uplift": _r(uplift[int(i)]),
                "values": {str(c): _json_value(X.iloc[int(i)][c]) for c in shown},
            }
        )
    pw = E.power(t_all, y_f)
    share = min(n_t, n_c) / n
    if share < WARN_ARM_SHARE:
        warnings.append(
            {
                "kind": "small_control_group" if pw["needed_control"] is not None else "small_control_group_basic",
                "params": {
                    "share_pct": round(share * 100, 1),
                    "rows": min(n_t, n_c),
                    "needed": None if pw["needed_control"] is None else int(pw["needed_control"] if n_c <= n_t else pw["needed_treated"]),
                },
            }
        )
    econ = None
    if p.value_per_outcome is not None and p.cost_per_contact is not None:
        econ = E.economics(
            uplift,
            t_all,
            y_f,
            p.value_per_outcome,
            p.cost_per_contact,
            (p.cost_per_redemption or 0.0) if binary else 0.0,
        )
        for k in (
            "best_fraction",
            "best_profit_per_1000",
            "best_incremental_per_1000",
            "contact_all_profit_per_1000",
        ):
            econ[k] = _r(econ[k], 4)
        for grp in ("best_interval", "contact_all_interval"):
            econ[grp] = {k: _r(v, 2) for k, v in econ[grp].items()}
        for pt in econ["curve"]:
            pt["fraction"], pt["profit_per_1000"] = _r(pt["fraction"], 4), _r(pt["profit_per_1000"], 2)

    return {
        "task": task,
        "method": p.method,
        "model": p.model,
        "outcome": {
            "column": target,
            "kind": "binary" if binary else "numeric",
            "positive_class": positive,
        },
        "treatment": {
            "column": p.treatment,
            "treated_value": treated_label,
            "n_treated": n_t,
            "n_control": n_c,
            "treated_share": _r(n_t / n, 4),
        },
        "rows_used": n,
        "folds": E.FOLDS,
        "balance": {"auc": _r(auc, 3), "verdict": balance},
        "average_effect": {
            "treated": _r(ate["treated"]),
            "control": _r(ate["control"]),
            "effect": _r(ate["effect"]),
            "ci_low": _r(ci[0]),
            "ci_high": _r(ci[1]),
            "significant": bool(ate_sig),
            "min_detectable_effect": _r(pw["mde"]),
        },
        "curves": {
            "fraction": [_r(v, 3) for v in grid["fraction"]],
            "qini": [_r(v, 3) for v in grid["qini"]],
            "random": [_r(v, 3) for v in grid["random"]],
            "uplift": [_r(v, 3) for v in grid["uplift"]],
        },
        "qini_coefficient": _r(coef, 5),
        "deciles": [
            {**x, "predicted_uplift": _r(x["predicted_uplift"]), "observed_uplift": _r(x["observed_uplift"])}
            for x in dec
        ],
        "segments": {k: _r(v, 4) for k, v in seg.items()},
        "segment_threshold": _r(thr),
        "targeting": {
            "top_percent": p.top_percent,
            "selected": sel["k"],
            "predicted_uplift": _r(sel["predicted_uplift"]),
            "observed_uplift": _r(sel["observed_uplift"]),
            "gain_over_everyone": _r(gain),
            "n_treated": sel["n_treated"],
            "n_control": sel["n_control"],
            "shown_columns": [str(c) for c in shown],
            "rows": rows,
        },
        "economics": econ,
        "verdict": verdict,
        "warnings": warnings,
    }


def _run_with_budget(
    ws: str, df: pd.DataFrame, target: str, task: str, gone: set[str], p: UpliftRequest, seconds: float
) -> dict[str, Any]:
    """Run the analysis in a worker thread and give up waiting after ``seconds`` (coded 408).

    A thread cannot be killed, so the fit may finish in the background; the workspace stays
    marked busy until it does (a retry gets 429 ``uplift_busy`` instead of piling up fits).
    """
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            box["value"] = analyze(df, target, task, gone, p)
        except BaseException as exc:  # handed back to the request thread
            box["error"] = exc
        finally:
            _leave(ws)

    t = threading.Thread(target=work, name="uplift-fit", daemon=True)
    try:
        t.start()
    except BaseException:
        _leave(ws)
        raise
    t.join(seconds)
    if t.is_alive():
        raise ApiError(
            status.HTTP_408_REQUEST_TIMEOUT,
            "uplift_time_budget",
            f"the uplift analysis took longer than {int(seconds)} seconds and was stopped; "
            "try fewer rows, fewer columns or the simpler model",
            seconds=int(seconds),
        )
    if "error" in box:
        raise box["error"]
    return box["value"]


@router.post("/runs/{run_id}/uplift")
def run_uplift(
    run_id: str,
    payload: UpliftRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Estimate, from an experiment, how much the action changes each person's outcome.

    Refuses (422, coded) when the data does not look like an experiment: no two-group
    treatment column, a group too small or too lopsided, too few outcomes, or an action
    that was clearly not handed out at random. Nothing is stored.
    """
    from pycaret_server.api.runs import _run_access

    settings = get_settings()
    enforce_limit(
        request,
        "uplift",
        str(getattr(user, "id", "anon")),
        settings.rate_limit_uplift,
        settings.rate_limit_uplift_window_seconds,
    )
    run = _run_access(run_id, user, db, "editor")
    df, target, task, gone = _context(run, db)
    money = (payload.value_per_outcome, payload.cost_per_contact, payload.cost_per_redemption)
    if any(m is not None for m in money):
        payload = payload.model_copy(
            update={
                "value_per_outcome": payload.value_per_outcome or 0.0,
                "cost_per_contact": payload.cost_per_contact or 0.0,
                "cost_per_redemption": payload.cost_per_redemption or 0.0,
            }
        )
    from pycaret_server.runs.orchestrator import _run_workspace_id

    ws = str(_run_workspace_id(run.id) or run.id)
    _enter(ws)
    return _run_with_budget(ws, df, target, task, gone, payload, settings.uplift_fit_seconds)
