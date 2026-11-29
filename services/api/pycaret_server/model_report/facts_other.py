"""Stored facts for forecasting, anomaly-detection and clustering models.

Same rule as :mod:`facts`: every figure is read from the trial, the run's own
dataset or the fitted model (never estimated). A part that cannot be read is
left out and the text layer simply does not write its sentence. Columns that
look like identifiers or personal data are never shown.
"""

from __future__ import annotations

import logging
import re
from typing import Any

_log = logging.getLogger(__name__)

MAX_ROWS = 50_000
MAX_CHART_POINTS = 120
MAX_GROUPS_SHOWN = 8
MAX_TRAITS = 3
MAX_EXAMPLES = 3
MAX_SHOWN_COLUMNS = 3
_BLOCK_TOKENS = {
    "id", "uuid", "guid", "name", "nombre", "apellido", "email", "mail", "correo", "phone",
    "tel", "telefono", "address", "direccion", "dni", "nif", "ssn", "passport", "pasaporte",
    "iban", "card", "tarjeta", "account", "cuenta", "user", "usuario", "customer", "cliente",
    "ip", "token", "password", "key", "lat", "lon", "lng", "zip", "cp",
}  # fmt: skip
_FREQ_WORDS = {"M": "month", "D": "day", "W": "week", "Q": "quarter", "Y": "year", "A": "year",
               "H": "hour", "h": "hour"}  # fmt: skip
_SEASON_OF = {"month": 12, "day": 7, "week": 52, "quarter": 4, "hour": 24}


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def blocked_name(name: str) -> bool:
    """True for a column that looks like an identifier or personal data."""
    low = str(name).lower()
    tokens = [t for t in re.split(r"[^a-z0-9]+", low) if t]
    if any(t in _BLOCK_TOKENS for t in tokens):
        return True
    return low.endswith("id") and len(low) > 2


def dropped_columns(snap: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    for s in snap.get("pipeline_spec_steps") or []:
        if isinstance(s, dict) and s.get("type") == "drop_columns" and s.get("enabled", True):
            out |= {str(c) for c in (s.get("columns") or [])}
    return out


def _input_columns(df: Any, snap: dict[str, Any], target: str | None) -> list[str]:
    date_col = (snap.get("setup_params") or {}).get("_date_column")
    gone = dropped_columns(snap) | {str(date_col or ""), str(target or "")}
    return [c for c in df.columns if str(c) not in gone]


def _safe_numeric(df: Any, cols: list[str]) -> list[str]:
    import pandas as pd

    out = []
    for c in cols:
        s = df[c]
        if blocked_name(c) or not pd.api.types.is_numeric_dtype(s) or pd.api.types.is_bool_dtype(s):
            continue
        n = s.nunique(dropna=True)
        if n < 2:
            continue
        if pd.api.types.is_integer_dtype(s) and n > 0.9 * max(1, int(s.notna().sum())):
            continue  # a running number or an identifier
        out.append(c)
    return out


def _safe_categorical(df: Any, cols: list[str]) -> list[str]:
    import pandas as pd

    out = []
    for c in cols:
        s = df[c]
        if blocked_name(c) or not (
            pd.api.types.is_object_dtype(s)
            or isinstance(s.dtype, pd.CategoricalDtype)
            or pd.api.types.is_string_dtype(s)
        ):
            continue
        if 2 <= s.nunique(dropna=True) <= 12:
            out.append(c)
    return out


def _rounded(x: float) -> float:
    """Three significant digits, so a value reads the way a person would say it."""
    if x == 0:
        return 0.0
    from math import floor, log10

    digits = 2 - int(floor(log10(abs(x))))
    return float(round(x, digits))


# ------------------------------------------------------------------ anomaly
def anomaly_facts(pipeline: Any, df: Any, snap: dict[str, Any], trial: Any) -> dict[str, Any]:
    """How many rows are marked unusual, the score cut, what sets them apart."""
    import numpy as np
    from pycaret.plots.anomaly import _scores_and_labels

    sample = df if len(df) <= MAX_ROWS else df.sample(MAX_ROWS, random_state=0)
    scores, labels = _scores_and_labels(pipeline, sample)
    scores = np.asarray(scores, dtype=float)
    flagged = np.asarray(labels).astype(int) == 1
    n = int(len(sample))
    out: dict[str, Any] = {
        "n_checked": n,
        "n_total": int(len(df)),
        "n_flagged": int(flagged.sum()),
        "score_min": _num(scores.min()) if n else None,
        "score_max": _num(scores.max()) if n else None,
        "threshold": _num(scores[flagged].min()) if flagged.any() else None,
    }
    for key in ("contamination", "fraction"):
        v = _num((getattr(trial, "params", None) or {}).get(key))
        if v is not None and 0 < v < 1:
            out["expected_fraction"] = v
            break
    cols = _input_columns(sample, snap, None)
    num = _safe_numeric(sample, cols)
    if flagged.any() and (~flagged).sum() >= 5:
        traits = []
        for c in num:
            col = sample[c].astype(float)
            sd = _num(col.std())
            if not sd:
                continue
            f_mean, r_med = _num(col[flagged].mean()), _num(col[~flagged].median())
            if f_mean is None or r_med is None:
                continue
            traits.append((abs(f_mean - r_med) / sd, c, f_mean, r_med))
        traits.sort(reverse=True)
        out["traits"] = [
            {"column": c, "flagged": _rounded(fm), "typical": _rounded(rm)}
            for z, c, fm, rm in traits[:MAX_TRAITS]
            if z >= 0.5
        ]
        examples = []
        for i in np.argsort(-scores)[:MAX_EXAMPLES]:
            if not flagged[i]:
                continue
            row = sample.iloc[int(i)]
            picks = []
            for c in num:
                col = sample[c].astype(float)
                sd, med, v = _num(col.std()), _num(col.median()), _num(row[c])
                if sd and med is not None and v is not None:
                    picks.append((abs(v - med) / sd, c, v, med))
            picks.sort(reverse=True)
            vals = [
                {"column": c, "value": _rounded(v), "typical": _rounded(m)}
                for z, c, v, m in picks[:MAX_SHOWN_COLUMNS]
                if z >= 1
            ]
            if vals:
                examples.append(vals)
        out["examples"] = examples
    return out


# --------------------------------------------------------------- clustering
def clustering_facts(pipeline: Any, df: Any, snap: dict[str, Any]) -> dict[str, Any] | None:
    """Group sizes and what sets each group apart from the average."""
    import numpy as np

    bare = pipeline.steps[-1][1] if hasattr(pipeline, "steps") else pipeline
    labels = getattr(bare, "labels_", None)
    if labels is None or len(labels) != len(df):
        try:
            df = df.head(MAX_ROWS)
            labels = pipeline.predict(df)
        except Exception:  # noqa: BLE001
            return None
    labels = np.asarray(labels)
    total = int(len(labels))
    ids = sorted(int(x) for x in set(labels.tolist()) if int(x) != -1)
    if not ids or total == 0:
        return None
    idx = np.arange(total)
    if total > MAX_ROWS:
        idx = np.random.default_rng(0).choice(total, size=MAX_ROWS, replace=False)
    prof = df.iloc[idx].reset_index(drop=True)
    plabels = labels[idx]
    cols = _input_columns(prof, snap, None)
    num = _safe_numeric(prof, cols)
    cat = _safe_categorical(prof, cols)
    overall = {
        c: (_num(prof[c].astype(float).mean()), _num(prof[c].astype(float).std())) for c in num
    }
    groups = []
    for gid in ids:
        mask = plabels == gid
        size = int((labels == gid).sum())
        traits: list[tuple[float, dict[str, Any]]] = []
        if mask.sum() >= 2:
            for c in num:
                om, osd = overall[c]
                gm = _num(prof.loc[mask, c].astype(float).mean())
                if om is None or not osd or gm is None:
                    continue
                z = (gm - om) / osd
                if abs(z) >= 0.3:
                    trait = {
                        "kind": "num",
                        "column": c,
                        "group": _rounded(gm),
                        "overall": _rounded(om),
                        "higher": z > 0,
                    }
                    traits.append((abs(z), trait))
            for c in cat:
                top = prof.loc[mask, c].value_counts(normalize=True, dropna=True)
                if top.empty:
                    continue
                v = top.index[0]
                g_share = float(top.iloc[0])
                o_share = float((prof[c] == v).mean())
                if g_share - o_share >= 0.2:
                    trait = {
                        "kind": "cat",
                        "column": c,
                        "value": str(v),
                        "group": g_share,
                        "overall": o_share,
                    }
                    traits.append((3 * (g_share - o_share), trait))
        traits.sort(key=lambda t: -t[0])
        groups.append(
            {
                "id": gid,
                "size": size,
                "pct": size / total,
                "traits": [t for _, t in traits[:MAX_TRAITS]],
            }
        )
    groups.sort(key=lambda g: -g["size"])
    noise = int((labels == -1).sum())
    return {
        "n_groups": len(groups),
        "n_rows": total,
        "groups": groups[:MAX_GROUPS_SHOWN],
        "noise": noise or None,
    }


# -------------------------------------------------------------- forecasting
def _freq_unit(index: Any) -> str | None:
    import pandas as pd

    if not isinstance(index, pd.PeriodIndex):
        return None
    base = str(index.freqstr).split("-")[0].lstrip("0123456789")
    return _FREQ_WORDS.get(base) or _FREQ_WORDS.get(base[:1])


def forecast_facts(
    pipeline: Any, df: Any, target: str, snap: dict[str, Any], refs: dict[str, Any]
) -> dict[str, Any] | None:
    """What is forecast, the dates, the tested window and the chart series."""
    import pandas as pd

    from pycaret_server.api.model_selection import DEFAULT_FH, time_series_choices
    from pycaret_server.runs.time_series import TimeSeriesDataError, prepare_time_series_frame

    setup = snap.get("setup_params") or {}
    try:
        frame = prepare_time_series_frame(df, target, **time_series_choices(setup))
    except TimeSeriesDataError:
        return None
    y = frame[target].astype(float)
    try:
        fh = int(setup.get("fh", DEFAULT_FH))
    except (TypeError, ValueError):
        fh = DEFAULT_FH
    if fh < 1 or len(y) <= fh + 1:
        return None
    unit = _freq_unit(y.index)

    def stamp(i: int) -> str | None:
        ix = y.index[i]
        return str(ix.to_timestamp().date()) if isinstance(ix, pd.Period) else None

    period = setup.get("seasonal_period")
    season = period if isinstance(period, int) and period > 1 else _SEASON_OF.get(unit or "")
    out: dict[str, Any] = {
        "n_obs": int(len(y)),
        "unit": unit,
        "first": stamp(0),
        "last": stamp(len(y) - 1),
        "horizon": fh,
        "test_first": stamp(len(y) - fh),
        "season": season,
        "refs": refs,
    }
    y_train, y_test = y.iloc[:-fh], y.iloc[-fh:]
    try:
        from sktime.forecasting.base import ForecastingHorizon

        horizon = ForecastingHorizon(list(range(1, fh + 1)), is_relative=True)
        exog = frame.drop(columns=[target])
        kwargs: dict[str, Any] = {"fh": horizon}
        if exog.shape[1] > 0:
            kwargs["X"] = exog.iloc[-fh:]
        pred = pipeline.predict(**kwargs)
        if isinstance(pred, pd.DataFrame):
            pred = pred.iloc[:, 0]
        pred_v = [float(v) for v in pred.to_numpy()]
        # A model refitted on every row forecasts the dates *after* the test
        # window; drawing those next to it would compare different dates.
        same_dates = list(map(str, pred.index)) == list(map(str, y_test.index))
        if len(pred_v) == fh and same_dates:
            out["chart"] = {
                "history": [float(v) for v in y_train.iloc[-MAX_CHART_POINTS:].to_numpy()],
                "actual": [float(v) for v in y_test.to_numpy()],
                "forecast": pred_v,
            }
    except Exception:  # noqa: BLE001 - the chart is optional
        _log.warning("report: forecast chart failed", exc_info=True)
    return out
