"""T-learner / S-learner uplift on top of ordinary sklearn models, with honest evaluation.

Every row is scored by models that never saw it (3-fold cross-fitting), so the
curves, deciles and the targeting list are out-of-sample. Observed uplift is always
the plain difference between treated and control rows of the same slice.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

METHODS = ("t_learner", "s_learner")
MODELS = ("gradient_boosting", "random_forest", "linear")
FOLDS = 3
GRID = 21  # points returned for charts (every 5 %)
FINE = 101  # points used for areas and the economics search
MIN_DECILE_ARM = 20
SEED = 42


def _pre(X: pd.DataFrame, scale: bool):
    from sklearn.compose import ColumnTransformer
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler

    num = [c for c in X.columns if pd.api.types.is_numeric_dtype(X[c]) and not pd.api.types.is_bool_dtype(X[c])]
    cat = [c for c in X.columns if c not in num]
    num_steps: list[Any] = [("imp", SimpleImputer(strategy="median"))]
    if scale:
        num_steps.append(("sc", StandardScaler()))
    cat_steps = [
        ("imp", SimpleImputer(strategy="most_frequent")),
        ("oh", OneHotEncoder(handle_unknown="ignore", max_categories=20, sparse_output=False)),
    ]
    return ColumnTransformer(
        [("num", Pipeline(num_steps), num), ("cat", Pipeline(cat_steps), cat)], remainder="drop"
    )


def _estimator(model: str, binary: bool):
    from sklearn.ensemble import (
        HistGradientBoostingClassifier,
        HistGradientBoostingRegressor,
        RandomForestClassifier,
        RandomForestRegressor,
    )
    from sklearn.linear_model import LogisticRegression, Ridge

    if model == "gradient_boosting":
        cls = HistGradientBoostingClassifier if binary else HistGradientBoostingRegressor
        return cls(max_iter=100, learning_rate=0.1, max_depth=4, min_samples_leaf=40, random_state=SEED)
    if model == "random_forest":
        cls = RandomForestClassifier if binary else RandomForestRegressor
        return cls(n_estimators=100, min_samples_leaf=30, n_jobs=1, random_state=SEED)
    return LogisticRegression(max_iter=500) if binary else Ridge()


def _make(model: str, binary: bool, X: pd.DataFrame):
    from sklearn.pipeline import Pipeline

    return Pipeline([("pre", _pre(X, scale=model == "linear")), ("m", _estimator(model, binary))])


def _predict(pipe: Any, X: pd.DataFrame, binary: bool) -> np.ndarray:
    if binary:
        proba = pipe.predict_proba(X)
        classes = list(pipe.classes_)
        return proba[:, classes.index(1)] if 1 in classes else np.zeros(len(X))
    return np.asarray(pipe.predict(X), dtype=float)


def cross_fit(
    X: pd.DataFrame,
    t: np.ndarray,
    y: np.ndarray,
    *,
    method: str,
    model: str,
    binary: bool,
) -> np.ndarray:
    """Predicted uplift (effect of treatment on the outcome) of every row, out of fold."""
    from sklearn.model_selection import StratifiedKFold

    strata = t.astype(int) * 2 + (y > 0).astype(int) if binary else t.astype(int)
    out = np.zeros(len(X), dtype=float)
    skf = StratifiedKFold(n_splits=FOLDS, shuffle=True, random_state=SEED)
    for tr, te in skf.split(X, strata):
        Xtr, Xte = X.iloc[tr], X.iloc[te]
        ttr, ytr = t[tr], y[tr]
        if method == "t_learner":
            mt = _make(model, binary, Xtr).fit(Xtr[ttr], ytr[ttr])
            mc = _make(model, binary, Xtr).fit(Xtr[~ttr], ytr[~ttr])
            out[te] = _predict(mt, Xte, binary) - _predict(mc, Xte, binary)
        else:
            Xs = Xtr.assign(__t__=ttr.astype(int))
            m = _make(model, binary, Xs).fit(Xs, ytr)
            p1 = _predict(m, Xte.assign(__t__=1), binary)
            p0 = _predict(m, Xte.assign(__t__=0), binary)
            out[te] = p1 - p0
    return out


def balance_auc(X: pd.DataFrame, t: np.ndarray) -> float:
    """How well the features alone predict who was treated (0.5 = like a coin toss)."""
    from sklearn.metrics import roc_auc_score
    from sklearn.model_selection import StratifiedKFold

    skf = StratifiedKFold(n_splits=3, shuffle=True, random_state=SEED)
    score = np.zeros(len(X))
    for tr, te in skf.split(X, t):
        m = _make("gradient_boosting", True, X.iloc[tr]).fit(X.iloc[tr], t[tr].astype(int))
        score[te] = _predict(m, X.iloc[te], True)
    return float(roc_auc_score(t.astype(int), score))


def diff_in_means(t: np.ndarray, y: np.ndarray) -> dict[str, float | None]:
    """Treated mean minus control mean with a 95 % interval (normal approximation)."""
    yt, yc = y[t], y[~t]
    if len(yt) < 2 or len(yc) < 2:
        return {"treated": None, "control": None, "effect": None, "se": None}
    eff = float(yt.mean() - yc.mean())
    se = float(np.sqrt(yt.var(ddof=1) / len(yt) + yc.var(ddof=1) / len(yc)))
    return {"treated": float(yt.mean()), "control": float(yc.mean()), "effect": eff, "se": se}


def _cum(order: np.ndarray, t: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, ...]:
    ts, ys = t[order], y[order]
    nt = np.cumsum(ts).astype(float)
    nc = np.cumsum(~ts).astype(float)
    yt = np.cumsum(np.where(ts, ys, 0.0))
    yc = np.cumsum(np.where(~ts, ys, 0.0))
    return nt, nc, yt, yc


def curves(uplift: np.ndarray, t: np.ndarray, y: np.ndarray, points: int) -> dict[str, np.ndarray]:
    """Qini and uplift curves at ``points`` evenly spaced fractions of the population."""
    n = len(uplift)
    order = np.argsort(-uplift, kind="stable")
    nt, nc, yt, yc = _cum(order, t, y)
    fr = np.linspace(0, 1, points)
    k = np.clip(np.ceil(fr * n).astype(int), 0, n)
    idx = np.maximum(k - 1, 0)
    ntk, nck, ytk, yck = nt[idx], nc[idx], yt[idx], yc[idx]
    ntk[k == 0] = nck[k == 0] = ytk[k == 0] = yck[k == 0] = 0.0
    ratio = np.divide(ntk, nck, out=np.zeros_like(ntk), where=nck > 0)
    qini = ytk - yck * ratio
    ut = np.divide(ytk, ntk, out=np.zeros_like(ytk), where=ntk > 0)
    uc = np.divide(yck, nck, out=np.zeros_like(yck), where=nck > 0)
    uplift_curve = (ut - uc) * k
    return {"fraction": fr, "qini": qini, "random": qini[-1] * fr, "uplift": uplift_curve}


def qini_coefficient(c: dict[str, np.ndarray], n: int) -> float:
    """Area between the Qini curve and the random line, per person (0 = no better than random)."""
    gap = c["qini"] - c["random"]
    area = float(np.sum((gap[1:] + gap[:-1]) / 2 * np.diff(c["fraction"])))
    return area / max(n, 1)


def deciles(uplift: np.ndarray, t: np.ndarray, y: np.ndarray) -> list[dict[str, Any]]:
    order = np.argsort(-uplift, kind="stable")
    out = []
    for d, part in enumerate(np.array_split(order, 10), start=1):
        tt, yy = t[part], y[part]
        nt, nc = int(tt.sum()), int((~tt).sum())
        obs = None
        if nt >= MIN_DECILE_ARM and nc >= MIN_DECILE_ARM:
            obs = float(yy[tt].mean() - yy[~tt].mean())
        out.append(
            {
                "decile": d,
                "n": int(len(part)),
                "n_treated": nt,
                "n_control": nc,
                "predicted_uplift": float(uplift[part].mean()) if len(part) else 0.0,
                "observed_uplift": obs,
            }
        )
    return out


def economics(
    uplift: np.ndarray,
    t: np.ndarray,
    y: np.ndarray,
    value: float,
    cost: float,
    redemption_cost: float = 0.0,
) -> dict[str, Any]:
    """Profit per 1000 people if the top ``f`` share is acted on.

    Acting on the top ``k`` people means treating all ``k`` of them. The extra outcomes
    expected are ``k * (rate_treated - rate_control)`` measured inside that slice, which is
    the uplift curve (not the Qini curve, which only counts the treated part)::

        profit = k * [(ut - uc) * value - ut * redemption_cost - cost]

    ``redemption_cost`` is paid for every treated person who gets the good outcome
    (a discount is also redeemed by those who would have bought anyway); it only makes
    sense for yes/no outcomes. ``value`` is earned only on the extra outcomes.
    A 95 % interval of the extra outcomes comes from the two-group standard error.
    """
    n = len(uplift)
    order = np.argsort(-uplift, kind="stable")
    nt, nc, yt, yc = _cum(order, t, y)
    fr = np.linspace(0, 1, FINE)
    k = np.clip(np.ceil(fr * n).astype(int), 0, n)
    idx = np.maximum(k - 1, 0)
    ntk, nck, ytk, yck = nt[idx], nc[idx], yt[idx], yc[idx]
    ut = np.divide(ytk, ntk, out=np.zeros_like(ytk), where=ntk > 0)
    uc = np.divide(yck, nck, out=np.zeros_like(yck), where=nck > 0)
    ut[k == 0] = uc[k == 0] = 0.0
    inc = (ut - uc) * k
    per_1000 = 1000.0 / n
    profit = (inc * value - ut * k * redemption_cost - k * cost) * per_1000
    best = int(np.argmax(profit))
    grid = np.linspace(0, FINE - 1, GRID).astype(int)

    def band(i: int) -> dict[str, float | None]:
        """Interval of the extra outcomes and of the profit at point ``i``."""
        sel = order[: int(k[i])]
        if len(sel) == 0:  # acting on nobody: nothing earned, nothing spent, no uncertainty
            return {"incremental": 0.0, "incremental_low": 0.0, "incremental_high": 0.0,
                    "profit_low": 0.0, "profit_high": 0.0}
        d = diff_in_means(t[sel], y[sel]) if len(sel) else {"se": None}
        if d["se"] is None:
            return {"incremental": float(inc[i]), "incremental_low": None, "incremental_high": None,
                    "profit_low": None, "profit_high": None}
        half = 1.96 * d["se"] * int(k[i])
        fixed = float(ut[i] * k[i] * redemption_cost + k[i] * cost)
        lo, hi = float(inc[i] - half), float(inc[i] + half)
        return {
            "incremental": float(inc[i]),
            "incremental_low": lo,
            "incremental_high": hi,
            "profit_low": (lo * value - fixed) * per_1000,
            "profit_high": (hi * value - fixed) * per_1000,
        }

    best_band, all_band = band(best), band(FINE - 1)
    return {
        "value_per_outcome": value,
        "cost_per_contact": cost,
        "cost_per_redemption": redemption_cost,
        "best_fraction": float(fr[best]),
        "best_profit_per_1000": float(profit[best]),
        "best_incremental_per_1000": best_band["incremental"] * per_1000,
        "best_interval": {
            "incremental_low": None if best_band["incremental_low"] is None else best_band["incremental_low"] * per_1000,
            "incremental_high": None if best_band["incremental_high"] is None else best_band["incremental_high"] * per_1000,
            "profit_low": best_band["profit_low"],
            "profit_high": best_band["profit_high"],
        },
        "contact_all_profit_per_1000": float(profit[-1]),
        "contact_all_interval": {
            "profit_low": all_band["profit_low"],
            "profit_high": all_band["profit_high"],
        },
        "curve": [
            {"fraction": float(fr[i]), "profit_per_1000": float(profit[i])} for i in grid
        ],
    }


def power(t: np.ndarray, y: np.ndarray) -> dict[str, float | None]:
    """Smallest effect this design can detect (80 % power, 5 % level) and the rows needed.

    ``needed_control`` / ``needed_treated`` keep the current group ratio and are the sizes
    at which the observed average effect would be detected; ``None`` when there is no
    positive observed effect to size for.
    """
    d = diff_in_means(t, y)
    if d["se"] is None or d["se"] <= 0:
        return {"mde": None, "needed_treated": None, "needed_control": None}
    z = 1.96 + 0.84
    out: dict[str, float | None] = {"mde": float(z * d["se"]), "needed_treated": None, "needed_control": None}
    eff = abs(d["effect"] or 0.0)
    if eff > 0:
        scale = (z * d["se"] / eff) ** 2
        out["needed_treated"] = float(np.ceil(int(t.sum()) * scale))
        out["needed_control"] = float(np.ceil(int((~t).sum()) * scale))
    return out


def segments(uplift: np.ndarray, threshold: float) -> dict[str, float]:
    n = max(len(uplift), 1)
    return {
        "persuadables": float((uplift >= threshold).sum() / n),
        "sleeping_dogs": float((uplift <= -threshold).sum() / n),
        "neutral": float(((uplift > -threshold) & (uplift < threshold)).sum() / n),
    }


def selection_effect(uplift: np.ndarray, t: np.ndarray, y: np.ndarray, top_fraction: float) -> dict[str, Any]:
    """Observed uplift inside the top share, with its standard error."""
    n = len(uplift)
    k = max(int(np.ceil(top_fraction * n)), 1)
    sel = np.argsort(-uplift, kind="stable")[:k]
    d = diff_in_means(t[sel], y[sel])
    return {
        "k": k,
        "indices": sel,
        "predicted_uplift": float(uplift[sel].mean()),
        "observed_uplift": d["effect"],
        "se": d["se"],
        "n_treated": int(t[sel].sum()),
        "n_control": int((~t[sel]).sum()),
    }
