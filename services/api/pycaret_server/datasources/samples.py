"""Sample datasets shipped with the product ("Add data" > Sample datasets).

Nothing is downloaded at run time: every table is either a statsmodels
built-in whose own ``COPYRIGHT`` says *public domain*, or is generated here
deterministically from numpy / scikit-learn generators (our own data, CC0).
``samples_manifest.json`` records, per dataset, the source and the licence;
``tests/test_samples.py`` enforces the licence allowlist, that every id has a
builder, and that rows / columns in the manifest are true.

Datasets whose licence is not public domain / CC0 / BSD (iris, wine, breast
cancer: CC BY 4.0; star98, spector, cpunish ...: permission only) are left out
on purpose.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

MANIFEST_PATH = Path(__file__).with_name("samples_manifest.json")
#: Licences a sample may carry.
ALLOWED_LICENCES = frozenset({"public-domain", "CC0-1.0", "BSD-3-Clause"})
TASKS = ("classification", "regression", "time_series", "anomaly", "clustering", "text")


@lru_cache(maxsize=1)
def manifest() -> list[dict[str, Any]]:
    """The manifest entries, in display order."""
    return json.loads(MANIFEST_PATH.read_text(encoding="utf8"))["datasets"]


#: Gallery task -> task of a pipeline built from it (text classification is a
#: classification whose feature is a text column).
_PIPELINE_TASK = {"text": "classification"}


def pipeline_task(entry: dict[str, Any]) -> str:
    """The pipeline task to suggest for a gallery entry."""
    return _PIPELINE_TASK.get(entry["task"], entry["task"])


def get_entry(sample_id: str) -> dict[str, Any] | None:
    return next((e for e in manifest() if e["id"] == sample_id), None)


def build(sample_id: str) -> pd.DataFrame:
    """The table of one sample (deterministic)."""
    fn = BUILDERS.get(sample_id)
    if fn is None:
        raise KeyError(sample_id)
    return fn()


# ------------------------------------------------------------ statsmodels


def _sm(name: str) -> pd.DataFrame:
    import importlib

    mod = importlib.import_module(f"statsmodels.datasets.{name}")
    return mod.load_pandas().data.reset_index(drop=True)


def _longley() -> pd.DataFrame:
    df = _sm("longley")
    df.columns = ["employment", "gnp_deflator", "gnp", "unemployed", "armed_forces", "population", "year"]
    return df


def _engel() -> pd.DataFrame:
    return _sm("engel")


def _stackloss() -> pd.DataFrame:
    df = _sm("stackloss")
    df.columns = ["stack_loss", "air_flow", "water_temp", "acid_conc"]
    return df


def _statecrime() -> pd.DataFrame:
    import importlib

    df = importlib.import_module("statsmodels.datasets.statecrime").load_pandas().data
    return df.rename_axis("state").reset_index()


def _grunfeld() -> pd.DataFrame:
    df = _sm("grunfeld")
    df["year"] = df["year"].astype(int)
    return df


def _anes96() -> pd.DataFrame:
    df = _sm("anes96")
    return df.drop(columns=["logpopul"])


def _sunspots() -> pd.DataFrame:
    df = _sm("sunspots")
    return pd.DataFrame(
        {
            "date": pd.to_datetime(df["YEAR"].astype(int).astype(str) + "-01-01").dt.strftime("%Y-%m-%d"),
            "sunspots": df["SUNACTIVITY"].to_numpy(),
        }
    )


def _co2() -> pd.DataFrame:
    import importlib

    df = importlib.import_module("statsmodels.datasets.co2").load_pandas().data
    s = df["co2"].interpolate(limit_direction="both")
    return pd.DataFrame({"date": pd.DatetimeIndex(s.index).strftime("%Y-%m-%d"), "co2_ppm": s.to_numpy()})


def _nile() -> pd.DataFrame:
    df = _sm("nile")
    return pd.DataFrame(
        {
            "date": pd.to_datetime(df["year"].astype(int).astype(str) + "-01-01").dt.strftime("%Y-%m-%d"),
            "river_volume": df["volume"].to_numpy(),
        }
    )


def _macrodata() -> pd.DataFrame:
    df = _sm("macrodata")
    month = (df["quarter"].astype(int) - 1) * 3 + 1
    date = pd.to_datetime(
        df["year"].astype(int).astype(str) + "-" + month.astype(str).str.zfill(2) + "-01"
    )
    out = df.drop(columns=["year", "quarter"])
    out.insert(0, "date", date.dt.strftime("%Y-%m-%d"))
    return out


# ------------------------------------------------------------- generated


def _rng(seed: int) -> np.random.Generator:
    return np.random.default_rng(seed)


def _churn() -> pd.DataFrame:
    r = _rng(11)
    n = 1500
    tenure = r.integers(1, 73, n)
    plan = r.choice(["basic", "standard", "premium"], n, p=[0.45, 0.35, 0.2])
    base = {"basic": 25, "standard": 45, "premium": 80}
    monthly = np.array([base[p] for p in plan]) + r.normal(0, 4, n)
    tickets = r.poisson(1.2, n)
    contract = r.choice(["monthly", "yearly"], n, p=[0.65, 0.35])
    logit = (
        -0.8
        - 0.04 * tenure
        + 0.35 * tickets
        + 0.015 * (monthly - 40)
        + np.where(contract == "monthly", 0.9, -0.6)
    )
    churned = r.random(n) < 1 / (1 + np.exp(-logit))
    return pd.DataFrame(
        {
            "tenure_months": tenure,
            "plan": plan,
            "monthly_charge": monthly.round(2),
            "support_tickets": tickets,
            "contract": contract,
            "churned": np.where(churned, "yes", "no"),
        }
    )


def _loan_default() -> pd.DataFrame:
    r = _rng(12)
    n = 2000
    income = np.exp(r.normal(10.6, 0.5, n)).round(0)
    age = r.integers(21, 70, n)
    amount = (income * r.uniform(0.1, 1.2, n)).round(0)
    credit = np.clip(r.normal(680, 70, n), 300, 850).round(0)
    purpose = r.choice(["car", "home", "education", "business", "other"], n)
    ratio = amount / income
    logit = -2.0 + 2.2 * ratio - 0.012 * (credit - 650) - 0.01 * (age - 40)
    default = r.random(n) < 1 / (1 + np.exp(-logit))
    return pd.DataFrame(
        {
            "age": age,
            "annual_income": income,
            "loan_amount": amount,
            "credit_score": credit,
            "purpose": purpose,
            "defaulted": np.where(default, "yes", "no"),
        }
    )


def _two_moons() -> pd.DataFrame:
    from sklearn.datasets import make_moons

    x, y = make_moons(n_samples=1000, noise=0.25, random_state=13)
    return pd.DataFrame({"x1": x[:, 0].round(4), "x2": x[:, 1].round(4), "label": y})


def _house_prices() -> pd.DataFrame:
    r = _rng(14)
    n = 1500
    area = r.normal(120, 45, n).clip(30, 400)
    rooms = np.clip((area / 30 + r.normal(0, 0.7, n)).round(), 1, 9).astype(int)
    age = r.integers(0, 80, n)
    district = r.choice(["center", "north", "south", "east", "west"], n)
    bonus = {"center": 90_000, "north": 20_000, "south": 0, "east": 40_000, "west": 10_000}
    price = (
        1500 * area
        + 8000 * rooms
        - 900 * age
        + np.array([bonus[d] for d in district])
        + r.normal(0, 20_000, n)
    )
    return pd.DataFrame(
        {
            "area_m2": area.round(1),
            "rooms": rooms,
            "age_years": age,
            "district": district,
            "price": price.round(0),
        }
    )


def _friedman() -> pd.DataFrame:
    from sklearn.datasets import make_friedman1

    x, y = make_friedman1(n_samples=800, n_features=8, noise=1.0, random_state=15)
    df = pd.DataFrame(x.round(4), columns=[f"x{i + 1}" for i in range(8)])
    df["y"] = y.round(4)
    return df


def _daily_sales() -> pd.DataFrame:
    r = _rng(16)
    days = pd.date_range("2023-01-01", periods=730, freq="D")
    trend = np.linspace(100, 160, len(days))
    weekly = np.array([0, -5, -3, 0, 8, 25, 18])[days.dayofweek]
    yearly = 12 * np.sin(2 * np.pi * (days.dayofyear / 365.25) - 1.2)
    sales = trend + weekly + yearly + r.normal(0, 5, len(days))
    return pd.DataFrame({"date": days.strftime("%Y-%m-%d"), "sales": sales.round(1)})


def _card_transactions() -> pd.DataFrame:
    r = _rng(17)
    n = 2000
    amount = np.exp(r.normal(3.4, 0.7, n))
    hour = np.clip(r.normal(14, 4.5, n), 0, 23).astype(int)
    distance = np.exp(r.normal(1.5, 0.8, n))
    n_out = 40
    idx = r.choice(n, n_out, replace=False)
    amount[idx] = r.uniform(900, 4000, n_out)
    hour[idx] = r.integers(0, 5, n_out)
    distance[idx] = r.uniform(300, 4000, n_out)
    return pd.DataFrame(
        {
            "amount": amount.round(2),
            "hour_of_day": hour,
            "distance_from_home_km": distance.round(1),
            "merchant_type": r.choice(["grocery", "fuel", "online", "restaurant", "travel"], n),
        }
    )


def _sensor_readings() -> pd.DataFrame:
    r = _rng(18)
    n = 1500
    t = np.arange(n)
    temp = 60 + 3 * np.sin(t / 40) + r.normal(0, 0.8, n)
    vib = 0.5 + 0.05 * np.sin(t / 25) + r.normal(0, 0.03, n)
    pressure = 101 + r.normal(0, 1.0, n)
    idx = r.choice(n, 30, replace=False)
    temp[idx] += r.uniform(12, 25, 30)
    vib[idx] += r.uniform(0.4, 1.0, 30)
    return pd.DataFrame(
        {
            "temperature_c": temp.round(2),
            "vibration_g": vib.round(3),
            "pressure_kpa": pressure.round(2),
        }
    )


def _customer_segments() -> pd.DataFrame:
    r = _rng(19)
    centers = [
        (28, 400, 6, 0.45),  # young, frequent, small baskets, coupon lovers
        (45, 1800, 2, 0.1),  # big spenders, occasional
        (62, 900, 4, 0.2),  # older, regular
        (35, 250, 1, 0.6),  # rare, discount driven
    ]
    rows = []
    for i, (age, spend, visits, disc) in enumerate(centers):
        k = 300
        rows.append(
            pd.DataFrame(
                {
                    "age": np.clip(r.normal(age, 5, k), 18, 85).round(),
                    "annual_spend": np.clip(r.normal(spend, spend * 0.2, k), 20, None).round(0),
                    "visits_per_month": np.clip(r.normal(visits, 1, k), 0, None).round(1),
                    "discount_share": np.clip(r.normal(disc, 0.08, k), 0, 1).round(2),
                }
            )
        )
    return pd.concat(rows, ignore_index=True).sample(frac=1, random_state=19).reset_index(drop=True)


def _blobs() -> pd.DataFrame:
    from sklearn.datasets import make_blobs

    x, _ = make_blobs(n_samples=900, centers=5, n_features=3, cluster_std=1.2, random_state=20)
    return pd.DataFrame(x.round(4), columns=["x1", "x2", "x3"])


_TICKETS = {
    "billing": (
        ["invoice", "charged twice", "refund", "payment failed", "credit card", "receipt", "subscription price"],
        ["I was {a} and need help", "Question about my {a}", "There is a problem with the {a}", "Please check the {a}"],
    ),
    "bug": (
        ["crashes", "error message", "does not load", "blank screen", "button does nothing", "export fails", "slow response"],
        ["The app {a} when I open the report", "Since the update the page {a}", "I get this: {a}", "Reporting that the {a} on mobile"],
    ),
    "feature": (
        ["dark mode", "csv export", "calendar view", "api access", "bulk upload", "email alerts", "team folders"],
        ["Could you add {a}?", "It would be great to have {a}", "Please consider {a} in a future release", "We would love {a}"],
    ),
    "account": (
        ["password reset", "cannot sign in", "change my email", "delete my account", "two factor", "invite a colleague"],
        ["I need a {a}", "Help with {a}", "Trouble with {a}", "How do I do a {a}?"],
    ),
}
_FILLER = ["thanks", "urgent", "as soon as possible", "please advise", "this is the second time", "we are a small team"]


def _support_tickets() -> pd.DataFrame:
    r = _rng(21)
    cats = list(_TICKETS)
    rows = []
    for _ in range(1200):
        c = cats[int(r.integers(len(cats)))]
        terms, templates = _TICKETS[c]
        text = templates[int(r.integers(len(templates)))].format(a=terms[int(r.integers(len(terms)))])
        if r.random() < 0.5:
            text += ", " + _FILLER[int(r.integers(len(_FILLER)))]
        rows.append((text, c))
    return pd.DataFrame(rows, columns=["text", "category"])


_POS = ["love it", "works great", "excellent quality", "very happy", "fast delivery", "worth the price", "highly recommend"]
_NEG = ["broke after a week", "terrible quality", "very disappointed", "not as described", "slow delivery", "waste of money", "would not recommend"]
_NEU = ["it is okay", "average product", "arrived on time", "does the job", "nothing special"]
_ITEMS = ["the headphones", "this blender", "the backpack", "the keyboard", "this lamp", "the water bottle"]


def _product_reviews() -> pd.DataFrame:
    r = _rng(22)
    rows = []
    for _ in range(1200):
        s = r.choice(["positive", "negative", "neutral"], p=[0.45, 0.35, 0.2])
        bank = {"positive": _POS, "negative": _NEG, "neutral": _NEU}[str(s)]
        a, b = (bank[int(i)] for i in r.choice(len(bank), 2, replace=False))
        item = _ITEMS[int(r.integers(len(_ITEMS)))]
        rows.append((f"{item.capitalize()}: {a}, {b}.", str(s)))
    return pd.DataFrame(rows, columns=["review", "sentiment"])


BUILDERS: dict[str, Callable[[], pd.DataFrame]] = {
    "longley": _longley,
    "engel": _engel,
    "stackloss": _stackloss,
    "statecrime": _statecrime,
    "grunfeld": _grunfeld,
    "anes96": _anes96,
    "sunspots": _sunspots,
    "co2": _co2,
    "nile": _nile,
    "macrodata": _macrodata,
    "churn_sim": _churn,
    "loan_default_sim": _loan_default,
    "two_moons": _two_moons,
    "house_prices_sim": _house_prices,
    "friedman1": _friedman,
    "daily_sales_sim": _daily_sales,
    "card_transactions_sim": _card_transactions,
    "sensor_readings_sim": _sensor_readings,
    "customer_segments_sim": _customer_segments,
    "blobs_5": _blobs,
    "support_tickets_sim": _support_tickets,
    "product_reviews_sim": _product_reviews,
}
