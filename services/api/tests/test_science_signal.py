"""Pure tests of the signal science tools (no DB, no app, no files)."""

from __future__ import annotations

import math

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")

from pycaret_server.science import runner  # noqa: E402
from pycaret_server.science.errors import ToolError  # noqa: E402
from pycaret_server.science.tools import signal as sig  # noqa: E402

T = {t.id: t for t in sig.TOOLS}


def _tbl(**cols):
    return {"columns": {k: [float(v) for v in a] for k, a in cols.items()}}


def _scal(res, label_en):
    for b in res["blocks"]:
        if b["type"] == "scalars":
            for it in b["items"]:
                if it["label"]["en"] == label_en:
                    return it["value"]
    raise AssertionError(label_en)


def test_catalog_shape():
    ids = [t.id for t in sig.TOOLS]
    assert len(ids) == len(set(ids)) and all(i.startswith("signal.") for i in ids)
    for t in sig.TOOLS:
        for lang in ("en", "es"):
            assert t.title[lang] and t.summary[lang]
        for p in t.params:
            for lang in ("en", "es"):
                assert 0 < len(p.help[lang]) <= 320, (t.id, p.name)


def test_fft_finds_5hz():
    t = np.arange(1000) / 100.0
    y = 2.0 * np.sin(2 * np.pi * 5 * t) + 0.3 * np.sin(2 * np.pi * 21.3 * t)
    r = T["signal.fft_spectrum"].run({"data": _tbl(t=t, y=y), "x": "t", "y": "y"})
    assert r["metrics"]["dominant_frequency"] == pytest.approx(5.0, abs=0.05)
    assert r["metrics"]["dominant_amplitude"] == pytest.approx(2.0, rel=0.05)


def test_butterworth_removes_high_frequency():
    t = np.arange(2000) / 200.0
    low, high = np.sin(2 * np.pi * 2 * t), 0.5 * np.sin(2 * np.pi * 50 * t)
    r = T["signal.filter"].run({"data": _tbl(t=t, y=low + high), "x": "t", "y": "y", "method": "lowpass", "cutoff": 10})
    rows = r["blocks"][1]["rows"]
    out = np.array([row[2] for row in rows])
    assert np.sqrt(np.mean((out - low) ** 2)) < 0.02
    with pytest.raises(ToolError) as ei:
        T["signal.filter"].run({"data": _tbl(t=t, y=low), "x": "t", "y": "y", "method": "lowpass", "cutoff": 500})
    assert ei.value.code == "science_bad_input"


def test_peaks_position_and_fwhm():
    x = np.arange(0, 10, 0.01)
    y = 1.0 * np.exp(-0.5 * ((x - 3) / 0.4) ** 2) + 0.7 * np.exp(-0.5 * ((x - 7) / 0.6) ** 2)
    r = T["signal.find_peaks"].run({"data": _tbl(x=x, y=y), "x": "x", "y": "y"})
    rows = r["blocks"][1]["rows"]
    assert len(rows) == 2
    assert rows[0][1] == pytest.approx(3.0, abs=0.02) and rows[1][1] == pytest.approx(7.0, abs=0.02)
    assert rows[0][4] == pytest.approx(2.3548 * 0.4, rel=0.03)
    assert rows[1][4] == pytest.approx(2.3548 * 0.6, rel=0.03)
    assert rows[0][5] == pytest.approx(0.4 * math.sqrt(2 * math.pi), rel=0.05)


def test_baseline_removal_reduces_drift():
    x = np.linspace(0, 10, 500)
    peaks = np.exp(-0.5 * ((x - 3) / 0.2) ** 2) + 0.8 * np.exp(-0.5 * ((x - 7) / 0.3) ** 2)
    drift = 0.3 * x + 0.02 * x**2 + 0.5
    for method in ("als", "polynomial"):
        r = T["signal.baseline_correct"].run({"data": _tbl(x=x, y=peaks + drift), "x": "x", "y": "y", "method": method, "degree": 2, "lam": 1e6})
        rows = np.array(r["blocks"][1]["rows"])
        base = rows[:, 3]
        far = (np.abs(x - 3) > 1.5) & (np.abs(x - 7) > 1.5)
        assert np.mean(np.abs(base[far] - drift[far])) < 0.05
        assert np.mean(np.abs(rows[far, 4])) < 0.05


def test_integral_of_gaussian():
    x = np.arange(-6, 6, 0.005)
    y = 2.0 * np.exp(-0.5 * (x / 0.5) ** 2)
    for method in ("trapezoid", "simpson"):
        r = T["signal.integrate_area"].run({"data": _tbl(x=x, y=y), "x": "x", "y": "y", "method": method})
        assert r["metrics"]["area"] == pytest.approx(0.5 * math.sqrt(2 * math.pi) * 2.0, rel=1e-4)


def test_derivative_zero_crossing_at_peak():
    x = np.linspace(0, 10, 400)
    y = np.exp(-0.5 * ((x - 4) / 0.8) ** 2)
    r = T["signal.smooth_derivative"].run({"data": _tbl(x=x, y=y), "x": "x", "y": "y", "window": 15})
    zc = r["blocks"][1]["rows"]
    assert zc[0][0] == pytest.approx(4.0, abs=0.05)


def test_spectrogram_resample_xcorr_normalize_noise():
    t = np.arange(1024) / 128.0
    y = np.sin(2 * np.pi * 16 * t)
    s = T["signal.spectrogram"].run({"data": _tbl(t=t, y=y), "x": "t", "y": "y", "nperseg": 128})
    assert s["metrics"]["peak_frequency"] == pytest.approx(16.0, abs=1.5)
    assert s["blocks"][0]["type"] == "heatmap"
    x = np.array([0, 1, 2, 4, 8.0])
    r = T["signal.resample_interpolate"].run({"data": _tbl(x=x, y=x * 2), "x": "x", "y": "y", "n_points": 9})
    assert r["blocks"][1]["rows"][4] == pytest.approx([4.0, 8.0])
    tt = np.arange(300) * 0.1
    a = np.exp(-0.5 * ((tt - 10) / 1.0) ** 2)
    b = np.exp(-0.5 * ((tt - 11.5) / 1.0) ** 2)
    c = T["signal.cross_correlation"].run({"data": _tbl(t=tt, a=a, b=b), "x": "t", "y": "a", "y2": "b"})
    assert c["metrics"]["lag"] == pytest.approx(1.5, abs=0.05)
    n = T["signal.normalize_scale"].run({"data": _tbl(x=tt, y=a * 5 + 2), "x": "x", "y": "y"})
    assert n["metrics"]["scaled_min"] == pytest.approx(0.0) and n["metrics"]["scaled_max"] == pytest.approx(1.0)
    rng = np.random.default_rng(1)
    noisy = a * 10 + rng.normal(0, 0.1, len(a))
    ns = T["signal.noise_stats"].run({"data": _tbl(x=tt, y=noisy), "x": "x", "y": "y", "noise_min": 20, "noise_max": 30})
    assert ns["metrics"]["noise_sigma"] == pytest.approx(0.1, rel=0.3)
    assert ns["metrics"]["snr"] > 50


def test_errors():
    with pytest.raises(ToolError) as ei:
        T["signal.find_peaks"].run({"data": _tbl(x=[1, 2, 3, 4, 5, 6], y=[1, 2, 3, 2, 1, 0]), "y": "nope", "x": "x"})
    assert ei.value.code == "science_bad_input"
    with pytest.raises(ToolError):
        T["signal.integrate_area"].run({"data": _tbl(x=[1, 2, 3, 4], y=[1, 2, 3, 4]), "x": "x", "y": "y", "x_min": 0, "x_max": 3})


def test_examples_run_in_child():
    for tid in ("signal.fft_spectrum", "signal.find_peaks", "signal.baseline_correct"):
        res = runner.run_tool(tid, T[tid].example, seconds=30)
        assert res["blocks"]
