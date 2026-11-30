"""The sample dataset gallery: manifest, licences, builders."""

from __future__ import annotations

import importlib
import warnings

import pandas as pd
import pytest

from pycaret_server.datasources import samples

TASKS = {"classification", "regression", "time_series", "anomaly", "clustering", "text"}


def test_manifest_and_builders_match():
    ids = [e["id"] for e in samples.manifest()]
    assert len(ids) == len(set(ids))
    assert set(ids) == set(samples.BUILDERS)
    assert len(ids) >= 20


def test_every_task_has_datasets():
    by_task: dict[str, int] = {}
    for e in samples.manifest():
        by_task[e["task"]] = by_task.get(e["task"], 0) + 1
    assert set(by_task) == TASKS
    assert all(n >= 2 for n in by_task.values()), by_task


def test_only_public_domain_cc0_or_bsd_data():
    for e in samples.manifest():
        assert e["licence"] in samples.ALLOWED_LICENCES, (e["id"], e["licence"])
        assert e["source"].strip() and e["origin"] in ("statsmodels", "scikit-learn", "generated")
        for lang in ("en", "es"):
            assert e["title"][lang].strip() and e["description"][lang].strip()


def test_statsmodels_samples_are_public_domain_by_their_own_copyright_notice():
    checked = 0
    for e in samples.manifest():
        if e["origin"] != "statsmodels":
            continue
        mod = importlib.import_module(f"statsmodels.datasets.{e['id']}")
        assert "public domain" in " ".join(str(mod.COPYRIGHT).split()).lower(), e["id"]
        checked += 1
    assert checked >= 8


@pytest.mark.parametrize("entry", samples.manifest(), ids=lambda e: e["id"])
def test_manifest_is_true_about_the_data(entry):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        df = samples.build(entry["id"])
        again = samples.build(entry["id"])
    assert isinstance(df, pd.DataFrame)
    assert (len(df), df.shape[1]) == (entry["rows"], entry["columns"])
    pd.testing.assert_frame_equal(df, again)  # deterministic
    assert len(set(map(str, df.columns))) == df.shape[1]
    if entry["target"]:
        assert entry["target"] in df.columns
    else:
        assert entry["task"] in ("anomaly", "clustering")
    if entry["task"] == "time_series":
        assert "date" in df.columns or entry["id"] in ()
        assert pd.to_datetime(df["date"]).is_monotonic_increasing
    if entry["task"] == "text":
        assert df[entry["target"]].nunique() >= 3
    if entry["task"] == "classification":
        assert 2 <= df[entry["target"]].nunique() <= 20
    assert df.shape[0] * df.shape[1] < 200_000, "small enough to play with"


def test_ts_samples_have_regular_dates():
    for sid in ("daily_sales_sim", "sunspots", "nile", "macrodata", "co2"):
        d = pd.to_datetime(samples.build(sid)["date"])
        assert d.is_unique and d.is_monotonic_increasing
