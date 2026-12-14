"""signal tools: spectra and time signals (FFT, filters, peaks, baselines, integration, ...).

NumPy and SciPy are imported inside the functions. SciPy's module is always ``sps`` here: this
file is ``pycaret_server.science.tools.signal`` and never touches the standard-library ``signal``.
"""

from __future__ import annotations

import math
from typing import Any

from pycaret_server.science import params as prm
from pycaret_server.science import result as R
from pycaret_server.science.catalog import P, Tool, opts
from pycaret_server.science.errors import bad_input, numeric_failure
from pycaret_server.science.result import L
from pycaret_server.science.tools._signal_core import (
    PLOT_POINTS,
    als_baseline,
    load_xy,
    plot_idx,
    poly_baseline,
    range_mask,
    rolling_min_baseline,
    thin_note,
    thin_rows,
    trapezoid,
)


def _np() -> Any:
    import numpy as np

    return np


def _sps() -> Any:
    from scipy import signal as sps

    return sps


def _xy_table(np: Any, title: Any, names: list[Any], arrays: list[Any]) -> dict[str, Any]:
    n = len(arrays[0])
    idx = thin_rows(np, n)
    return R.table(title, names, [[float(a[i]) for a in arrays] for i in idx], note=thin_note(n, len(idx)))


def _line_plot(np: Any, title: Any, x: Any, curves: list[tuple[Any, Any]], xl: Any, yl: Any) -> dict[str, Any]:
    idx = plot_idx(np, curves[0][1])
    return R.plot(title, [R.series(nm, x[idx], y[idx]) for nm, y in curves], x_label=xl, y_label=yl)


# ----- common parameters

_DATA = P("data", "table", "Data", "Datos", "The table that holds your measurements, pasted or taken from a dataset.",
          "La tabla con tus mediciones, pegada o tomada de un conjunto de datos.")
_Y = P("y", "column", "Signal column (y)", "Columna de señal (y)", "The column with the measured values: intensity, absorbance, voltage...",
       "La columna con los valores medidos: intensidad, absorbancia, voltaje...", table_param="data")


def _x(required: bool = True, what_en: str = "wavelength, wavenumber, 2-theta or time", what_es: str = "longitud de onda, número de onda, 2-theta o tiempo") -> Any:
    return P("x", "column", "x column", "Columna x", f"The column with the x axis ({what_en}). Rows are sorted by x.",
             f"La columna del eje x ({what_es}). Las filas se ordenan por x.", table_param="data", required=required)


_FS = P("sample_rate", "number", "Sample rate", "Frecuencia de muestreo",
        "Samples per x unit (Hz if x is seconds). Leave empty to take it from the median step of the x column.",
        "Muestras por unidad de x (Hz si x son segundos). Déjalo vacío para tomarlo del paso mediano de la columna x.", required=False, min=1e-12)


def _odd(w: int, n: int, warns: list[Any]) -> int:
    w = max(3, min(w, n if n % 2 else n - 1))
    if w % 2 == 0:
        w += 1 if w + 1 <= n else -1
        warns.append(L("The window was made odd.", "La ventana se ajustó a un número impar."))
    return w


# ----------------------------------------------------------------------------- fft_spectrum

def _fft(p: dict[str, Any]) -> dict[str, Any]:
    np, sps = _np(), _sps()
    s = load_xy(p, need_x=False)
    win = prm.choice(p, "window", ["hann", "hamming", "blackman", "boxcar", "flattop"], "hann")
    detrend = prm.choice(p, "detrend", ["mean", "linear", "none"], "mean")
    top_n = prm.integer(p, "top_n", 5, lo=1, hi=50) or 5
    nper = prm.integer(p, "nperseg", 256, lo=16, hi=65536) or 256
    fmax = prm.number(p, "max_freq", lo=0)
    y, n, fs = s.y.astype(float), s.n, s.fs
    if detrend == "mean":
        y = y - y.mean()
    elif detrend == "linear":
        y = sps.detrend(y, type="linear")
    w = sps.get_window(win, n)
    spec = np.fft.rfft(y * w)
    amp = 2.0 * np.abs(spec) / float(w.sum())
    amp[0] /= 2.0
    if n % 2 == 0:
        amp[-1] /= 2.0
    freqs = np.fft.rfftfreq(n, d=1.0 / fs)
    lim = freqs <= fmax if fmax else np.ones(len(freqs), dtype=bool)
    peaks: list[list[Any]] = []
    cand = [k for k in range(1, len(amp) - 1) if amp[k] > amp[k - 1] and amp[k] >= amp[k + 1]]
    cand = [k for k in cand if amp[k] > 0.01 * float(amp.max()) and lim[k]]
    cand.sort(key=lambda k: -amp[k])
    for rank, k in enumerate(cand[:top_n], 1):
        a0, a1, a2 = amp[k - 1], amp[k], amp[k + 1]
        den = a0 - 2 * a1 + a2
        d = 0.5 * (a0 - a2) / den if den != 0 else 0.0
        f = (k + d) * fs / n
        peaks.append([rank, f, float(a1 - 0.25 * (a0 - a2) * d), (1.0 / f) if f > 0 else None])
    blocks: list[dict[str, Any]] = []
    xi = np.where(lim)[0]
    idx = xi[plot_idx(np, amp[xi])]
    blocks.append(R.plot(L("Amplitude spectrum", "Espectro de amplitud"), [R.series(L("Amplitude", "Amplitud"), freqs[idx], amp[idx])],
                         x_label=L("Frequency", "Frecuencia"), y_label=L("Amplitude", "Amplitud")))
    f_w, pxx = sps.welch(y, fs=fs, window=win, nperseg=min(nper, n), detrend=False)
    lw = f_w <= fmax if fmax else np.ones(len(f_w), dtype=bool)
    blocks.append(R.plot(L("Power spectral density (Welch)", "Densidad espectral de potencia (Welch)"),
                         [R.series("PSD", f_w[lw], pxx[lw])], x_label=L("Frequency", "Frecuencia"), y_label="PSD", y_log=True))
    blocks.append(R.table(L("Dominant frequencies", "Frecuencias dominantes"),
                          [L("Rank", "Puesto"), L("Frequency", "Frecuencia"), L("Amplitude", "Amplitud"), L("Period", "Periodo")], peaks))
    m: dict[str, Any] = {"sample_rate": fs, "n_points": n, "frequency_resolution": fs / n}
    if peaks:
        m["dominant_frequency"], m["dominant_amplitude"] = peaks[0][1], peaks[0][2]
    return R.finish(blocks, m, s.warnings)


# ----------------------------------------------------------------------------- filter

def _filter(p: dict[str, Any]) -> dict[str, Any]:
    np, sps = _np(), _sps()
    from scipy import ndimage

    s = load_xy(p, need_x=False, min_n=8)
    method = prm.choice(p, "method", ["lowpass", "highpass", "bandpass", "bandstop", "savgol", "moving_average", "median"], "lowpass")
    order = prm.integer(p, "order", 4, lo=1, hi=12) or 4
    cut = prm.number(p, "cutoff", lo=1e-300)
    cut2 = prm.number(p, "cutoff_high", lo=1e-300)
    win = prm.integer(p, "window", 11, lo=3, hi=100001) or 11
    poly = prm.integer(p, "polyorder", 3, lo=1, hi=10) or 3
    y, n, fs = s.y.astype(float), s.n, s.fs
    warns = list(s.warnings)
    if method in ("lowpass", "highpass", "bandpass", "bandstop"):
        band = method in ("bandpass", "bandstop")
        if cut is None or (band and cut2 is None):
            raise bad_input("Give the cutoff frequency (and the upper cutoff for band filters).",
                            "Indica la frecuencia de corte (y la de corte superior en los filtros de banda).")
        wn: Any = [cut, cut2] if band else cut
        if band and not cut < cut2:  # type: ignore[operator]
            raise bad_input("The lower cutoff must be below the upper cutoff.", "El corte inferior debe ser menor que el superior.")
        if max(cut, cut2 or 0) >= fs / 2:
            raise bad_input(f"Cutoffs must be below half the sample rate ({fs / 2:g}).", f"Los cortes deben ser menores que la mitad de la frecuencia de muestreo ({fs / 2:g}).")
        sos = sps.butter(order, wn, btype=method, fs=fs, output="sos")
        try:
            out = sps.sosfiltfilt(sos, y)
        except ValueError:
            raise bad_input("The signal is too short for this filter order.", "La señal es demasiado corta para este orden de filtro.") from None
    else:
        w = _odd(win, n, warns)
        if method == "savgol":
            if poly >= w:
                raise bad_input("The polynomial order must be smaller than the window.", "El orden del polinomio debe ser menor que la ventana.")
            out = sps.savgol_filter(y, w, poly)
        elif method == "moving_average":
            out = ndimage.uniform_filter1d(y, w, mode="nearest")
        else:
            out = ndimage.median_filter(y, size=w, mode="nearest")
    resid = y - out
    blocks = [_line_plot(np, L("Before and after filtering", "Antes y después de filtrar"), s.x, [(L("Original", "Original"), y), (L("Filtered", "Filtrada"), out)],
                         L("x", "x"), "y"),
              _xy_table(np, L("Filtered signal", "Señal filtrada"), ["x", L("original", "original"), L("filtered", "filtrada")], [s.x, y, out])]
    return R.finish(blocks, {"rms_removed": float(np.sqrt(np.mean(resid**2))), "std_before": float(y.std()), "std_after": float(out.std()), "sample_rate": fs}, warns)


# ----------------------------------------------------------------------------- find_peaks

def _area_between(np: Any, x: Any, y: Any, a: float, b: float) -> float:
    m = (x > a) & (x < b)
    xs = np.concatenate([[a], x[m], [b]])
    ys = np.concatenate([[np.interp(a, x, y)], y[m], [np.interp(b, x, y)]])
    base = ys[0] + (ys[-1] - ys[0]) * (xs - xs[0]) / (xs[-1] - xs[0]) if xs[-1] > xs[0] else ys[0]
    return trapezoid(np, ys - base, xs)


def _find_peaks(p: dict[str, Any]) -> dict[str, Any]:
    np, sps = _np(), _sps()
    s = load_xy(p, min_n=5)
    valleys = prm.boolean(p, "valleys", False)
    min_h = prm.number(p, "min_height")
    min_p = prm.number(p, "min_prominence", lo=0)
    min_d = prm.number(p, "min_distance", lo=0)
    smooth = prm.integer(p, "smooth", 0, lo=0, hi=10001) or 0
    max_peaks = prm.integer(p, "max_peaks", 100, lo=1, hi=500) or 100
    x, y0 = s.x, s.y.astype(float)
    warns = list(s.warnings)
    ys = -y0 if valleys else y0
    if smooth >= 3:
        w = _odd(smooth, s.n, warns)
        if w > 3:
            ys = sps.savgol_filter(ys, w, min(3, w - 1))
    prom = min_p if min_p is not None else 0.05 * float(np.ptp(ys))
    dist = max(1, int(round(min_d / s.dx))) if min_d else None
    peaks, props = sps.find_peaks(ys, height=min_h if min_h is None or not valleys else -min_h, distance=dist, prominence=prom)
    if len(peaks) == 0:
        return R.finish([R.plot(L("Signal", "Señal"), [R.series("y", x[plot_idx(np, y0)], y0[plot_idx(np, y0)])])],
                        {"n_peaks": 0}, warns + [L("No peaks found: lower the prominence or height limit.", "No se encontraron picos: baja el límite de prominencia o de altura.")])
    pr = props["prominences"]
    wd, _, lips, rips = sps.peak_widths(ys, peaks, rel_height=0.5, prominence_data=(pr, props["left_bases"], props["right_bases"]))
    ii = np.arange(s.n)
    xl, xr = np.interp(lips, ii, x), np.interp(rips, ii, x)
    rows = []
    for k, pk in enumerate(peaks):
        pos = float(x[pk])
        if 0 < pk < s.n - 1:
            a0, a1, a2 = ys[pk - 1], ys[pk], ys[pk + 1]
            den = a0 - 2 * a1 + a2
            if den != 0:
                pos = float(x[pk] + 0.5 * (a0 - a2) / den * s.dx)
        fw = float(xr[k] - xl[k])
        lo = max(float(x[props["left_bases"][k]]), pos - 2.0 * fw)
        hi = min(float(x[props["right_bases"][k]]), pos + 2.0 * fw)
        area = _area_between(np, x, ys, lo, hi) if hi > lo else 0.0
        rows.append([pos, float(y0[pk]), float(pr[k]), fw, area * (-1 if valleys else 1), float(xl[k]), float(xr[k])])
    order = sorted(range(len(rows)), key=lambda k: -rows[k][2])[:max_peaks]
    rows = sorted((rows[k] for k in order), key=lambda r: r[0])
    table = [[i + 1] + r for i, r in enumerate(rows)]
    idx = plot_idx(np, y0)
    blocks = [
        R.plot(L("Signal with detected peaks", "Señal con los picos detectados"),
               [R.series(L("Signal", "Señal"), x[idx], y0[idx]), R.series(L("Peaks", "Picos"), [r[0] for r in rows], [r[1] for r in rows], kind="scatter")],
               x_label="x", y_label="y"),
        R.table(L("Peaks", "Picos"), ["#", L("Position", "Posición"), L("Height", "Altura"), L("Prominence", "Prominencia"), "FWHM",
                                      L("Area", "Área"), L("Left half-height", "Mitad izquierda"), L("Right half-height", "Mitad derecha")], table,
                note=L("FWHM is measured at half the prominence; the area is the trapezoid integral over the peak (within two FWHM of its centre) above the straight line between its ends.",
                       "El FWHM se mide a la mitad de la prominencia; el área es la integral trapezoidal del pico (a menos de dos FWHM de su centro) sobre la recta que une sus extremos.")),
    ]
    best = max(rows, key=lambda r: r[2])
    return R.finish(blocks, {"n_peaks": len(rows), "strongest_position": best[0], "strongest_height": best[1], "strongest_fwhm": best[3]}, warns)


# ----------------------------------------------------------------------------- baseline_correct

def _baseline(p: dict[str, Any]) -> dict[str, Any]:
    np = _np()
    s = load_xy(p, min_n=10, max_n=300_000)
    method = prm.choice(p, "method", ["als", "polynomial", "rolling_min"], "als")
    lam = prm.number(p, "lam", 1e5, lo=1.0, hi=1e12) or 1e5
    asym = prm.number(p, "asymmetry", 0.01, lo=1e-6, hi=0.5) or 0.01
    degree = prm.integer(p, "degree", 3, lo=0, hi=12) or 3
    window = prm.integer(p, "window", max(3, s.n // 10), lo=3, hi=300000) or 3
    x, y = s.x, s.y.astype(float)
    if method == "als":
        base = als_baseline(np, y, lam, asym, 30)
    elif method == "polynomial":
        base = poly_baseline(np, x, y, degree, 100)
    else:
        base = rolling_min_baseline(np, y, window)
    corr = y - base
    blocks = [_line_plot(np, L("Baseline correction", "Corrección de línea base"),
                         x, [(L("Original", "Original"), y), (L("Baseline", "Línea base"), base), (L("Corrected", "Corregida"), corr)], "x", "y"),
              _xy_table(np, L("Corrected signal", "Señal corregida"), ["x", L("original", "original"), L("baseline", "línea base"), L("corrected", "corregida")], [x, y, base, corr])]
    return R.finish(blocks, {"baseline_mean": float(base.mean()), "baseline_max": float(base.max()), "corrected_min": float(corr.min()),
                             "corrected_max": float(corr.max()), "negative_fraction": float(np.mean(corr < 0))}, s.warnings)


# ----------------------------------------------------------------------------- smooth_derivative

def _derivative(p: dict[str, Any]) -> dict[str, Any]:
    np, sps = _np(), _sps()
    s = load_xy(p, min_n=7)
    order = prm.integer(p, "deriv_order", 1, lo=0, hi=2) or 0
    poly = prm.integer(p, "polyorder", 3, lo=1, hi=8) or 3
    warns = list(s.warnings)
    w = _odd(prm.integer(p, "window", 11, lo=3, hi=100001) or 11, s.n, warns)
    if poly >= w:
        raise bad_input("The polynomial order must be smaller than the window.", "El orden del polinomio debe ser menor que la ventana.")
    if order > poly:
        raise bad_input("The derivative order cannot exceed the polynomial order.", "El orden de la derivada no puede superar el orden del polinomio.")
    d = sps.savgol_filter(s.y.astype(float), w, poly, deriv=order, delta=s.dx)
    x = s.x
    ylab = {0: "y", 1: "dy/dx", 2: "d2y/dx2"}[order]
    blocks = [_line_plot(np, L("Savitzky-Golay derivative", "Derivada de Savitzky-Golay"), x, [(L(f"Derivative (order {order})", f"Derivada (orden {order})"), d)], "x", ylab)]
    if order >= 1:
        sgn = np.sign(d)
        k = np.where((sgn[:-1] * sgn[1:]) < 0)[0][:100]
        zc = []
        for i in k:
            xz = float(x[i] - d[i] * (x[i + 1] - x[i]) / (d[i + 1] - d[i]))
            if order == 2:
                kind = L("inflection point", "punto de inflexión")
            else:
                kind = L("maximum", "máximo") if d[i] > 0 else L("minimum", "mínimo")
            zc.append([xz, kind])
        blocks.append(R.table(L("Zero crossings", "Cruces por cero"), [L("x", "x"), L("Type", "Tipo")], zc))
    blocks.append(_xy_table(np, L("Result", "Resultado"), ["x", L("derivative", "derivada")], [x, d]))
    return R.finish(blocks, {"max_abs": float(np.max(np.abs(d))), "window": w}, warns)


# ----------------------------------------------------------------------------- integrate_area

def _integrate(p: dict[str, Any]) -> dict[str, Any]:
    np = _np()
    from scipy import integrate

    s = load_xy(p, min_n=3)
    lo = prm.number(p, "x_min")
    hi = prm.number(p, "x_max")
    method = prm.choice(p, "method", ["trapezoid", "simpson"], "trapezoid")
    base = prm.choice(p, "baseline", ["none", "linear", "constant"], "none")
    x, y = s.x, s.y.astype(float)
    a = x[0] if lo is None else lo
    b = x[-1] if hi is None else hi
    if not a < b:
        raise bad_input("x_min must be below x_max.", "x_min debe ser menor que x_max.")
    if a < x[0] or b > x[-1]:
        raise bad_input("The limits are outside the data range.", "Los límites están fuera del rango de los datos.", x_min=float(x[0]), x_max=float(x[-1]))
    m = (x > a) & (x < b)
    xs = np.concatenate([[a], x[m], [b]])
    ys = np.concatenate([[np.interp(a, x, y)], y[m], [np.interp(b, x, y)]])
    if base == "linear":
        ys = ys - (ys[0] + (ys[-1] - ys[0]) * (xs - xs[0]) / (xs[-1] - xs[0]))
    elif base == "constant":
        ys = ys - ys.min()
    area = float(integrate.simpson(ys, x=xs)) if method == "simpson" and len(xs) >= 3 else trapezoid(np, ys, xs)
    total = trapezoid(np, y, x)
    cum = integrate.cumulative_trapezoid(ys, xs, initial=0.0)
    idx = plot_idx(np, ys)
    blocks = [
        R.scalars(L("Area", "Área"), [(L("Area between the limits", "Área entre los límites"), area), (L("From", "Desde"), float(a)), (L("To", "Hasta"), float(b)),
                                      (L("Share of the total area", "Fracción del área total"), area / total if total else None)]),
        R.plot(L("Signal and cumulative integral", "Señal e integral acumulada"),
               [R.series(L("Signal", "Señal"), xs[idx], ys[idx]), R.series(L("Cumulative integral", "Integral acumulada"), xs[idx], cum[idx])],
               x_label="x", y_label="y"),
    ]
    return R.finish(blocks, {"area": area, "total_area": total}, s.warnings)


# ----------------------------------------------------------------------------- spectrogram

def _spectrogram(p: dict[str, Any]) -> dict[str, Any]:
    np, sps = _np(), _sps()
    s = load_xy(p, need_x=False, min_n=32)
    win = prm.choice(p, "window", ["hann", "hamming", "blackman", "boxcar"], "hann")
    nper = min(prm.integer(p, "nperseg", 256, lo=8, hi=8192) or 256, s.n)
    ov = prm.number(p, "overlap", 0.5, lo=0, hi=0.95) or 0.0
    f, t, sxx = sps.spectrogram(s.y.astype(float), fs=s.fs, window=win, nperseg=nper, noverlap=int(nper * ov), detrend="constant")
    z = 10.0 * np.log10(sxx + 1e-20)
    t = t + float(s.x[0]) if s.has_x else t
    blocks = [R.heatmap(L("Spectrogram (dB)", "Espectrograma (dB)"), z, t, f, x_label=L("Time / x", "Tiempo / x"), y_label=L("Frequency", "Frecuencia"))]
    pf = float(f[int(np.argmax(sxx.mean(axis=1)))])
    return R.finish(blocks, {"peak_frequency": pf, "n_frames": len(t), "n_frequencies": len(f), "sample_rate": s.fs}, s.warnings)


# ----------------------------------------------------------------------------- resample_interpolate

def _resample(p: dict[str, Any]) -> dict[str, Any]:
    np, sps = _np(), _sps()
    from scipy import interpolate

    s = load_xy(p, min_n=4)
    mode = prm.choice(p, "mode", ["interpolate", "decimate"], "interpolate")
    kind = prm.choice(p, "kind", ["linear", "cubic", "pchip", "nearest"], "linear")
    n_out = prm.integer(p, "n_points", None, lo=2, hi=2_000_000)
    step = prm.number(p, "step", lo=1e-300)
    q = prm.integer(p, "factor", 2, lo=2, hi=200) or 2
    xu, iu = np.unique(s.x, return_index=True)
    yu = s.y.astype(float)[iu]
    a = prm.number(p, "x_min", float(xu[0]))
    b = prm.number(p, "x_max", float(xu[-1]))
    if not (a is not None and b is not None and a < b):
        raise bad_input("x_min must be below x_max.", "x_min debe ser menor que x_max.")
    a, b = max(a, float(xu[0])), min(b, float(xu[-1]))
    if mode == "decimate":
        n_u = len(xu)
        xg = np.linspace(xu[0], xu[-1], n_u)
        yg = np.interp(xg, xu, yu)
        if len(yg) < 4 * q:
            raise bad_input("The factor is too large for this many points.", "El factor es demasiado grande para tantos puntos.")
        yd = sps.decimate(yg, q, ftype="fir", zero_phase=True)
        xd = xg[::q][: len(yd)]
        xo, yo = xd, yd
    else:
        if n_out is None and step is None:
            n_out = len(xu)
        if step is not None:
            n_out = int(math.floor((b - a) / step)) + 1
            if n_out > 2_000_000:
                raise bad_input("That step gives more than 2 million points.", "Ese paso da más de 2 millones de puntos.")
        xo = np.linspace(a, b, int(n_out))
        if kind == "linear":
            yo = np.interp(xo, xu, yu)
        elif kind == "cubic":
            yo = interpolate.CubicSpline(xu, yu)(xo)
        elif kind == "pchip":
            yo = interpolate.PchipInterpolator(xu, yu)(xo)
        else:
            yo = interpolate.interp1d(xu, yu, kind="nearest")(xo)
    blocks = [_line_plot(np, L("Resampled signal", "Señal remuestreada"), xo, [(L("Resampled", "Remuestreada"), yo)], "x", "y"),
              _xy_table(np, L("Resampled data", "Datos remuestreados"), ["x", "y"], [xo, yo])]
    return R.finish(blocks, {"n_in": len(xu), "n_out": len(xo), "step_out": float(xo[1] - xo[0])}, s.warnings)


# ----------------------------------------------------------------------------- cross_correlation

def _xcorr(p: dict[str, Any]) -> dict[str, Any]:
    np, sps = _np(), _sps()
    s = load_xy(p, need_x=False, min_n=8)
    s2 = load_xy({**p, "y": p.get("y2")}, need_x=False, min_n=8)
    a, b = s.y.astype(float), s2.y.astype(float)
    if len(a) != len(b):
        raise bad_input("The two signals must have the same length.", "Las dos señales deben tener la misma longitud.")
    maxlag = prm.number(p, "max_lag", lo=0)
    a0, b0 = a - a.mean(), b - b.mean()
    denom = math.sqrt(float(np.sum(a0**2)) * float(np.sum(b0**2)))
    if denom == 0:
        raise numeric_failure("One of the signals is constant.", "Una de las señales es constante.")
    c = sps.correlate(b0, a0, mode="full", method="fft") / denom
    lags = sps.correlation_lags(len(b0), len(a0), mode="full")
    keep = np.ones(len(lags), dtype=bool) if maxlag is None else np.abs(lags * s.dx) <= maxlag
    cl, ll = c[keep], lags[keep]
    k = int(np.argmax(np.abs(cl))) if prm.boolean(p, "use_abs", False) else int(np.argmax(cl))
    lag = float(ll[k])
    if 0 < k < len(cl) - 1:
        a0_, a1_, a2_ = cl[k - 1], cl[k], cl[k + 1]
        den = a0_ - 2 * a1_ + a2_
        if den != 0:
            lag += 0.5 * (a0_ - a2_) / den
    tl = ll * s.dx
    idx = plot_idx(np, cl)
    blocks = [R.plot(L("Normalised cross-correlation", "Correlación cruzada normalizada"), [R.series("r", tl[idx], cl[idx])],
                     x_label=L("Lag (x units)", "Retardo (unidades de x)"), y_label="r"),
              R.scalars(L("Peak", "Pico"), [(L("Lag", "Retardo"), lag * s.dx), (L("Lag (samples)", "Retardo (muestras)"), lag), (L("Correlation at the peak", "Correlación en el pico"), float(cl[k]))])]
    warns = s.warnings + [L("A positive lag means the second signal is delayed with respect to the first.", "Un retardo positivo significa que la segunda señal va retrasada respecto a la primera.")]
    return R.finish(blocks, {"lag": lag * s.dx, "lag_samples": lag, "peak_correlation": float(cl[k])}, warns)


# ----------------------------------------------------------------------------- normalize_scale

def _normalize(p: dict[str, Any]) -> dict[str, Any]:
    np = _np()
    s = load_xy(p, min_n=3)
    method = prm.choice(p, "method", ["minmax", "area", "snv", "vector", "max"], "minmax")
    lo, hi = prm.number(p, "x_min"), prm.number(p, "x_max")
    out_lo, out_hi = prm.number(p, "out_min", 0.0), prm.number(p, "out_max", 1.0)
    x, y = s.x, s.y.astype(float)
    m = range_mask(np, x, lo, hi)
    if m.sum() < 2:
        raise bad_input("The reference range holds fewer than 2 points.", "El rango de referencia tiene menos de 2 puntos.")
    r = y[m]
    if method == "minmax":
        if not out_lo < out_hi:  # type: ignore[operator]
            raise bad_input("out_min must be below out_max.", "out_min debe ser menor que out_max.")
        span = float(r.max() - r.min())
        if span == 0:
            raise numeric_failure("The reference range is constant.", "El rango de referencia es constante.")
        z = out_lo + (y - r.min()) / span * (out_hi - out_lo)  # type: ignore[operator]
        info = [(L("Minimum", "Mínimo"), float(r.min())), (L("Maximum", "Máximo"), float(r.max()))]
    elif method == "area":
        ar = abs(trapezoid(np, r, x[m]))
        if ar == 0:
            raise numeric_failure("The area of the reference range is zero.", "El área del rango de referencia es cero.")
        z = y / ar
        info = [(L("Area", "Área"), ar)]
    elif method == "snv":
        sd = float(r.std(ddof=1))
        if sd == 0:
            raise numeric_failure("The reference range is constant.", "El rango de referencia es constante.")
        z = (y - r.mean()) / sd
        info = [(L("Mean", "Media"), float(r.mean())), (L("Standard deviation", "Desviación estándar"), sd)]
    elif method == "vector":
        nr = float(np.sqrt(np.sum(r**2)))
        if nr == 0:
            raise numeric_failure("The reference range is all zeros.", "El rango de referencia es todo ceros.")
        z = y / nr
        info = [(L("Vector norm", "Norma del vector"), nr)]
    else:
        mx = float(np.max(np.abs(r)))
        if mx == 0:
            raise numeric_failure("The reference range is all zeros.", "El rango de referencia es todo ceros.")
        z = y / mx
        info = [(L("Largest absolute value", "Mayor valor absoluto"), mx)]
    blocks = [R.scalars(L("Scaling constants", "Constantes de escalado"), info),
              _line_plot(np, L("Normalised signal", "Señal normalizada"), x, [(L("Normalised", "Normalizada"), z)], "x", "y"),
              _xy_table(np, L("Normalised data", "Datos normalizados"), ["x", L("original", "original"), L("normalised", "normalizada")], [x, y, z])]
    return R.finish(blocks, {"scaled_min": float(z.min()), "scaled_max": float(z.max())}, s.warnings)


# ----------------------------------------------------------------------------- noise_stats

def _noise(p: dict[str, Any]) -> dict[str, Any]:
    np = _np()
    s = load_xy(p, min_n=10)
    nlo, nhi = prm.number(p, "noise_min"), prm.number(p, "noise_max")
    slo, shi = prm.number(p, "signal_min"), prm.number(p, "signal_max")
    k = prm.number(p, "k", 3.0, lo=1, hi=20) or 3.0
    x, y = s.x, s.y.astype(float)
    warns = list(s.warnings)
    if nlo is not None or nhi is not None:
        m = range_mask(np, x, nlo, nhi)
        if m.sum() < 5:
            raise bad_input("The noise region holds fewer than 5 points.", "La región de ruido tiene menos de 5 puntos.")
        xr, yr = x[m], y[m]
        coef = np.polyfit(xr, yr, 1)
        resid = yr - np.polyval(coef, xr)
        sigma = float(resid.std(ddof=2))
        level = float(yr.mean())
        how = L("standard deviation around a straight line in the noise region", "desviación estándar alrededor de una recta en la región de ruido")
    else:
        d = np.diff(y)
        sigma = float(1.4826 * np.median(np.abs(d - np.median(d))) / math.sqrt(2.0))
        level = float(np.median(y))
        how = L("robust estimate from the point-to-point differences (no region given)", "estimación robusta desde las diferencias punto a punto (sin región indicada)")
    if sigma == 0:
        raise numeric_failure("The noise is zero: the signal looks noise-free or constant.", "El ruido es cero: la señal parece no tener ruido o ser constante.")
    ms = range_mask(np, x, slo, shi)
    if ms.sum() < 1:
        raise bad_input("The signal region is empty.", "La región de señal está vacía.")
    peak = float(y[ms].max())
    sig = peak - level
    snr = sig / sigma
    blocks = [R.scalars(L("Noise and detection limits", "Ruido y límites de detección"), [
        (L("Noise (1 sigma)", "Ruido (1 sigma)"), sigma), (L("Baseline level", "Nivel de línea base"), level), (L("Signal height", "Altura de señal"), sig),
        (L("Signal to noise", "Señal a ruido"), snr), (L("Signal to noise (dB)", "Señal a ruido (dB)"), 20 * math.log10(snr) if snr > 0 else None),
        (L(f"Limit of detection ({k:g} sigma)", f"Límite de detección ({k:g} sigma)"), k * sigma),
        (L("Limit of quantification (10 sigma)", "Límite de cuantificación (10 sigma)"), 10 * sigma)]),
        R.text(L(f"Noise: {how[ 'en']}.", f"Ruido: {how['es']}."))]
    blocks.append(_line_plot(np, L("Signal", "Señal"), x, [("y", y)], "x", "y"))
    return R.finish(blocks, {"noise_sigma": sigma, "snr": snr, "lod": k * sigma, "loq": 10 * sigma}, warns)


# ----------------------------------------------------------------------------- catalog

def _gauss(x: float, c: float, s: float, h: float) -> float:
    return h * math.exp(-0.5 * ((x - c) / s) ** 2)


def _ex_sine() -> dict[str, Any]:
    t = [i / 100.0 for i in range(200)]
    return {"columns": {"t": t, "v": [round(math.sin(2 * math.pi * 5 * a) + 0.5 * math.sin(2 * math.pi * 20 * a), 5) for a in t]}}


def _ex_spec() -> dict[str, Any]:
    xs = [400 + 2.0 * i for i in range(201)]
    ys = []
    for i, x in enumerate(xs):
        v = _gauss(x, 480, 12, 1.0) + _gauss(x, 560, 15, 0.6) + _gauss(x, 650, 10, 0.8) + 0.1 + 0.0004 * (x - 400)
        ys.append(round(v + 0.01 * math.sin(i * 12.9898), 5))
    return {"columns": {"wavelength": xs, "absorbance": ys}}


def _ex_pair() -> dict[str, Any]:
    t = [i * 0.05 for i in range(160)]
    return {"columns": {"t": t, "a": [round(_gauss(v, 2.0, 0.3, 1.0) + _gauss(v, 5.0, 0.5, 0.7), 5) for v in t],
                        "b": [round(_gauss(v, 2.3, 0.3, 1.0) + _gauss(v, 5.3, 0.5, 0.7), 5) for v in t]}}


_SPEC = {"data": _ex_spec(), "x": "wavelength", "y": "absorbance"}
_SIN = {"data": _ex_sine(), "x": "t", "y": "v"}


def _num(name: str, en: str, es: str, h_en: str, h_es: str, **kw: Any) -> Any:
    return P(name, "number", en, es, h_en, h_es, required=False, **kw)


TOOLS: list[Tool] = [
    Tool("signal.fft_spectrum", "signal", L("Frequency spectrum (FFT and PSD)", "Espectro de frecuencias (FFT y PSD)"),
         L("Amplitude spectrum, Welch power density and the dominant frequencies of a signal.", "Espectro de amplitud, densidad de potencia de Welch y las frecuencias dominantes de una señal."),
         (_DATA, _Y, _x(False, "time", "tiempo"), _FS,
          P("window", "choice", "Window", "Ventana", "Taper applied before the FFT. Hann is a good default; boxcar (none) only suits signals that fit the record exactly.",
            "Ventana aplicada antes de la FFT. Hann es una buena opción; boxcar (ninguna) solo sirve si la señal cabe exacta en el registro.", required=False, default="hann",
            choices=opts(("hann", "Hann", "Hann"), ("hamming", "Hamming", "Hamming"), ("blackman", "Blackman", "Blackman"), ("boxcar", "None (boxcar)", "Ninguna (boxcar)"), ("flattop", "Flat top", "Flat top"))),
          P("detrend", "choice", "Remove", "Quitar", "What to subtract before transforming: the mean (usual), a straight line, or nothing.",
            "Qué restar antes de transformar: la media (lo habitual), una recta o nada.", required=False, default="mean",
            choices=opts(("mean", "Mean", "Media"), ("linear", "Linear trend", "Tendencia lineal"), ("none", "Nothing", "Nada"))),
          P("top_n", "integer", "Dominant peaks", "Picos dominantes", "How many of the strongest spectral peaks to list.", "Cuántos de los picos espectrales más fuertes listar.", required=False, default=5, min=1, max=50),
          P("nperseg", "integer", "Welch segment", "Segmento de Welch", "Samples per Welch segment: longer gives finer frequency detail, shorter gives a smoother estimate.",
            "Muestras por segmento de Welch: más largo da más detalle en frecuencia, más corto da una estimación más suave.", required=False, default=256, min=16, max=65536),
          _num("max_freq", "Highest frequency shown", "Frecuencia máxima mostrada", "Cuts the plots and the peak list at this frequency. Empty shows up to half the sample rate.",
               "Corta las gráficas y la lista de picos en esta frecuencia. Vacío muestra hasta la mitad de la frecuencia de muestreo.", min=0)),
         _fft, example={**_SIN, "top_n": 3}),
    Tool("signal.filter", "signal", L("Filter or smooth a signal", "Filtrar o suavizar una señal"),
         L("Butterworth low, high, band-pass and band-stop (zero phase), Savitzky-Golay, moving average or median, with a before and after plot.",
           "Butterworth pasa-bajos, pasa-altos, pasa-banda y rechaza-banda (fase cero), Savitzky-Golay, media móvil o mediana, con gráfica antes y después."),
         (_DATA, _Y, _x(False, "time", "tiempo"), _FS,
          P("method", "choice", "Method", "Método", "Butterworth filters work in frequency (cutoffs in the units of the sample rate); the others work on a window of points.",
            "Los filtros Butterworth trabajan en frecuencia (cortes en las unidades de la frecuencia de muestreo); los demás usan una ventana de puntos.", required=False, default="lowpass",
            choices=opts(("lowpass", "Low-pass", "Pasa-bajos"), ("highpass", "High-pass", "Pasa-altos"), ("bandpass", "Band-pass", "Pasa-banda"), ("bandstop", "Band-stop", "Rechaza-banda"),
                         ("savgol", "Savitzky-Golay", "Savitzky-Golay"), ("moving_average", "Moving average", "Media móvil"), ("median", "Median", "Mediana"))),
          _num("cutoff", "Cutoff", "Corte", "Cutoff frequency (the lower edge for band filters). Must be below half the sample rate.", "Frecuencia de corte (el borde inferior en filtros de banda). Debe ser menor que la mitad de la frecuencia de muestreo.", min=0),
          _num("cutoff_high", "Upper cutoff", "Corte superior", "Upper edge of band-pass and band-stop filters.", "Borde superior de los filtros pasa-banda y rechaza-banda.", min=0),
          P("order", "integer", "Filter order", "Orden del filtro", "Steepness of the Butterworth roll-off. 4 is a good start; the filter runs forward and backward, so the phase is unchanged.",
            "Pendiente de caída del Butterworth. 4 es un buen inicio; el filtro corre hacia adelante y hacia atrás, así que la fase no cambia.", required=False, default=4, min=1, max=12),
          P("window", "integer", "Window (points)", "Ventana (puntos)", "Odd number of points for Savitzky-Golay, moving average and median.", "Número impar de puntos para Savitzky-Golay, media móvil y mediana.", required=False, default=11, min=3, max=100001),
          P("polyorder", "integer", "Polynomial order", "Orden del polinomio", "Order of the local polynomial in Savitzky-Golay. It must be smaller than the window.", "Orden del polinomio local en Savitzky-Golay. Debe ser menor que la ventana.", required=False, default=3, min=1, max=10)),
         _filter, example={**_SIN, "method": "lowpass", "cutoff": 10, "order": 4}),
    Tool("signal.find_peaks", "signal", L("Find peaks", "Encontrar picos"),
         L("Detect peaks (or valleys) and report position, height, prominence, FWHM and area for each.", "Detecta picos (o valles) y da posición, altura, prominencia, FWHM y área de cada uno."),
         (_DATA, _Y, _x(), _num("min_height", "Minimum height", "Altura mínima", "Ignore peaks lower than this value.", "Ignora los picos más bajos que este valor."),
          _num("min_prominence", "Minimum prominence", "Prominencia mínima", "How far a peak must stand above its surroundings. Empty uses 5% of the signal range.",
               "Cuánto debe sobresalir un pico de su entorno. Vacío usa el 5% del rango de la señal.", min=0),
          _num("min_distance", "Minimum distance", "Distancia mínima", "Smallest separation between two peaks, in x units. The taller one is kept.", "Separación mínima entre dos picos, en unidades de x. Se conserva el más alto.", min=0),
          P("smooth", "integer", "Smoothing window", "Ventana de suavizado", "Points of a Savitzky-Golay smoothing applied before detection (0 or empty for none). Useful on noisy data.",
            "Puntos de un suavizado Savitzky-Golay antes de detectar (0 o vacío para ninguno). Útil con datos ruidosos.", required=False, default=0, min=0, max=10001),
          P("valleys", "bool", "Find valleys", "Buscar valles", "Detect minima instead of maxima (for example transmittance dips).", "Detecta mínimos en lugar de máximos (por ejemplo caídas de transmitancia).", required=False, default=False),
          P("max_peaks", "integer", "Most peaks", "Máximo de picos", "Keep at most this many peaks, the most prominent ones.", "Conserva como máximo este número de picos, los más prominentes.", required=False, default=100, min=1, max=500)),
         _find_peaks, example={**_SPEC, "min_prominence": 0.2}),
    Tool("signal.baseline_correct", "signal", L("Baseline correction", "Corrección de línea base"),
         L("Remove a drifting baseline by asymmetric least squares, an iterative polynomial or a rolling minimum, and see baseline and result together.",
           "Quita una línea base con deriva por mínimos cuadrados asimétricos, un polinomio iterativo o un mínimo móvil, y ve línea base y resultado juntos."),
         (_DATA, _Y, _x(),
          P("method", "choice", "Method", "Método", "Asymmetric least squares follows smooth curved baselines; the polynomial suits gentle drift; the rolling minimum suits broad, slowly varying backgrounds.",
            "Mínimos cuadrados asimétricos sigue líneas base curvas y suaves; el polinomio sirve para derivas suaves; el mínimo móvil para fondos anchos que varían lento.", required=False, default="als",
            choices=opts(("als", "Asymmetric least squares", "Mínimos cuadrados asimétricos"), ("polynomial", "Polynomial (clipped)", "Polinomio (con recorte)"), ("rolling_min", "Rolling minimum", "Mínimo móvil"))),
          _num("lam", "Smoothness (lambda)", "Suavidad (lambda)", "ALS: larger makes the baseline stiffer. Typical values run from 1e3 to 1e7.", "ALS: más grande vuelve la línea base más rígida. Valores típicos de 1e3 a 1e7.", default=1e5, min=1, max=1e12),
          _num("asymmetry", "Asymmetry (p)", "Asimetría (p)", "ALS: weight of points above the baseline. Small values (0.001 to 0.05) keep peaks out of the baseline.", "ALS: peso de los puntos sobre la línea base. Valores pequeños (0.001 a 0.05) dejan los picos fuera de la línea base.", default=0.01, min=1e-6, max=0.5),
          P("degree", "integer", "Polynomial degree", "Grado del polinomio", "Degree of the polynomial baseline.", "Grado del polinomio de la línea base.", required=False, default=3, min=0, max=12),
          P("window", "integer", "Window (points)", "Ventana (puntos)", "Rolling minimum window. It must be wider than the broadest peak. Empty uses a tenth of the data.", "Ventana del mínimo móvil. Debe ser más ancha que el pico más ancho. Vacío usa una décima parte de los datos.", required=False, min=3, max=300000)),
         _baseline, example={**_SPEC, "method": "als", "lam": 1e5, "asymmetry": 0.01}),
    Tool("signal.smooth_derivative", "signal", L("Smoothed derivative", "Derivada suavizada"),
         L("Savitzky-Golay smoothing and first or second derivative, with the zero crossings that mark peaks and inflections.", "Suavizado de Savitzky-Golay y primera o segunda derivada, con los cruces por cero que marcan picos e inflexiones."),
         (_DATA, _Y, _x(),
          P("deriv_order", "integer", "Derivative order", "Orden de la derivada", "0 smooths only, 1 gives the slope, 2 the curvature.", "0 solo suaviza, 1 da la pendiente, 2 la curvatura.", required=False, default=1, min=0, max=2),
          P("window", "integer", "Window (points)", "Ventana (puntos)", "Odd number of points of the local fit. Wider is smoother but flattens narrow features.", "Número impar de puntos del ajuste local. Más ancho suaviza más pero aplana rasgos angostos.", required=False, default=11, min=3, max=100001),
          P("polyorder", "integer", "Polynomial order", "Orden del polinomio", "Order of the local polynomial; it must be at least the derivative order and below the window.", "Orden del polinomio local; debe ser al menos el orden de la derivada y menor que la ventana.", required=False, default=3, min=1, max=8)),
         _derivative, example={**_SPEC, "deriv_order": 1, "window": 9}),
    Tool("signal.integrate_area", "signal", L("Area under a curve", "Área bajo la curva"),
         L("Integrate a signal between two limits by trapezoid or Simpson rule, optionally after removing a baseline, with the cumulative integral.",
           "Integra una señal entre dos límites con la regla del trapecio o de Simpson, con línea base opcional y la integral acumulada."),
         (_DATA, _Y, _x(), _num("x_min", "From x", "Desde x", "Lower limit. Empty starts at the first point.", "Límite inferior. Vacío empieza en el primer punto."),
          _num("x_max", "To x", "Hasta x", "Upper limit. Empty ends at the last point.", "Límite superior. Vacío termina en el último punto."),
          P("method", "choice", "Rule", "Regla", "Trapezoid is robust on noisy data; Simpson is more accurate on smooth, evenly spaced data.", "El trapecio es robusto con datos ruidosos; Simpson es más preciso con datos suaves y equiespaciados.", required=False, default="trapezoid",
            choices=opts(("trapezoid", "Trapezoid", "Trapecio"), ("simpson", "Simpson", "Simpson"))),
          P("baseline", "choice", "Baseline", "Línea base", "Subtract nothing, the straight line between the two limits, or the lowest value inside them before integrating.",
            "No restar nada, la recta entre los dos límites o el valor más bajo dentro de ellos antes de integrar.", required=False, default="none",
            choices=opts(("none", "None", "Ninguna"), ("linear", "Straight line", "Recta"), ("constant", "Lowest value", "Valor mínimo")))),
         _integrate, example={**_SPEC, "x_min": 440, "x_max": 520, "baseline": "linear"}),
    Tool("signal.spectrogram", "signal", L("Spectrogram", "Espectrograma"),
         L("Short-time Fourier transform of a signal shown as a time-frequency heat map in dB.", "Transformada de Fourier de tiempo corto de una señal, mostrada como mapa de calor tiempo-frecuencia en dB."),
         (_DATA, _Y, _x(False, "time", "tiempo"), _FS,
          P("window", "choice", "Window", "Ventana", "Taper of each segment.", "Ventana de cada segmento.", required=False, default="hann",
            choices=opts(("hann", "Hann", "Hann"), ("hamming", "Hamming", "Hamming"), ("blackman", "Blackman", "Blackman"), ("boxcar", "None (boxcar)", "Ninguna (boxcar)"))),
          P("nperseg", "integer", "Segment length", "Longitud del segmento", "Samples per segment: longer sharpens frequency, shorter sharpens time.", "Muestras por segmento: más largo afina la frecuencia, más corto afina el tiempo.", required=False, default=256, min=8, max=8192),
          _num("overlap", "Overlap", "Solapamiento", "Fraction of each segment shared with the next (0 to 0.95).", "Fracción de cada segmento compartida con el siguiente (0 a 0.95).", default=0.5, min=0, max=0.95)),
         _spectrogram, example={**_SIN, "nperseg": 32}),
    Tool("signal.resample_interpolate", "signal", L("Resample or decimate", "Remuestrear o diezmar"),
         L("Interpolate onto a uniform grid (linear, spline, PCHIP, nearest) or decimate with an anti-alias filter.", "Interpola sobre una malla uniforme (lineal, spline, PCHIP, vecino) o diezma con un filtro anti-aliasing."),
         (_DATA, _Y, _x(),
          P("mode", "choice", "Mode", "Modo", "Interpolate to a new grid, or keep every q-th point after low-pass filtering.", "Interpolar a una malla nueva, o conservar uno de cada q puntos tras filtrar pasa-bajos.", required=False, default="interpolate",
            choices=opts(("interpolate", "Interpolate", "Interpolar"), ("decimate", "Decimate", "Diezmar"))),
          P("kind", "choice", "Interpolation", "Interpolación", "Linear is safe; cubic spline is smooth but can overshoot; PCHIP never overshoots.", "Lineal es seguro; spline cúbico es suave pero puede sobrepasar; PCHIP nunca sobrepasa.", required=False, default="linear",
            choices=opts(("linear", "Linear", "Lineal"), ("cubic", "Cubic spline", "Spline cúbico"), ("pchip", "PCHIP", "PCHIP"), ("nearest", "Nearest", "Vecino más cercano"))),
          P("n_points", "integer", "Points", "Puntos", "Number of points of the new grid. Empty keeps the original count (or use the step).", "Número de puntos de la malla nueva. Vacío conserva la cantidad original (o usa el paso).", required=False, min=2, max=2000000),
          _num("step", "Step", "Paso", "Spacing of the new grid, in x units. It replaces the number of points.", "Separación de la malla nueva, en unidades de x. Reemplaza el número de puntos.", min=1e-300),
          _num("x_min", "From x", "Desde x", "Start of the new grid. Empty uses the first x.", "Inicio de la malla nueva. Vacío usa la primera x."),
          _num("x_max", "To x", "Hasta x", "End of the new grid. Empty uses the last x.", "Fin de la malla nueva. Vacío usa la última x."),
          P("factor", "integer", "Decimation factor", "Factor de diezmado", "Keep one point out of every q (2 to 200) after an anti-alias FIR filter.", "Conserva un punto de cada q (2 a 200) tras un filtro FIR anti-aliasing.", required=False, default=2, min=2, max=200)),
         _resample, example={**_SPEC, "mode": "interpolate", "kind": "pchip", "n_points": 100}),
    Tool("signal.cross_correlation", "signal", L("Cross-correlation and lag", "Correlación cruzada y retardo"),
         L("Find the lag between two signals from the peak of their normalised cross-correlation.", "Halla el retardo entre dos señales desde el pico de su correlación cruzada normalizada."),
         (_DATA, _Y, P("y2", "column", "Second signal", "Segunda señal", "The column to compare with the first one. A positive lag means it is delayed.", "La columna a comparar con la primera. Un retardo positivo significa que va retrasada.", table_param="data"),
          _x(False, "time", "tiempo"), _FS,
          _num("max_lag", "Largest lag", "Retardo máximo", "Only look for the peak within this lag, in x units.", "Busca el pico solo dentro de este retardo, en unidades de x.", min=0),
          P("use_abs", "bool", "Use absolute value", "Usar valor absoluto", "Pick the strongest correlation even if it is negative (anti-phase).", "Elige la correlación más fuerte aunque sea negativa (en antifase).", required=False, default=False)),
         _xcorr, example={"data": _ex_pair(), "x": "t", "y": "a", "y2": "b"}),
    Tool("signal.normalize_scale", "signal", L("Normalise or scale", "Normalizar o escalar"),
         L("Min-max, area, SNV, vector or maximum scaling, with an optional reference range.", "Escalado min-max, por área, SNV, vectorial o por máximo, con rango de referencia opcional."),
         (_DATA, _Y, _x(),
          P("method", "choice", "Method", "Método", "Min-max maps the reference range onto an interval; area makes the area 1; SNV gives mean 0 and standard deviation 1; vector divides by the norm; maximum by the largest absolute value.",
            "Min-max lleva el rango de referencia a un intervalo; área hace el área igual a 1; SNV da media 0 y desviación 1; vectorial divide por la norma; máximo por el mayor valor absoluto.", required=False, default="minmax",
            choices=opts(("minmax", "Min-max", "Min-max"), ("area", "Unit area", "Área unitaria"), ("snv", "SNV", "SNV"), ("vector", "Vector norm", "Norma vectorial"), ("max", "Maximum", "Máximo"))),
          _num("x_min", "Reference from x", "Referencia desde x", "Take the scaling constants from this x onwards. Empty uses all the data.", "Toma las constantes de escalado desde esta x. Vacío usa todos los datos."),
          _num("x_max", "Reference to x", "Referencia hasta x", "Take the scaling constants up to this x. Empty uses all the data.", "Toma las constantes de escalado hasta esta x. Vacío usa todos los datos."),
          _num("out_min", "Output minimum", "Mínimo de salida", "Min-max only: value given to the lowest point.", "Solo min-max: valor que recibe el punto más bajo.", default=0.0),
          _num("out_max", "Output maximum", "Máximo de salida", "Min-max only: value given to the highest point.", "Solo min-max: valor que recibe el punto más alto.", default=1.0)),
         _normalize, example={**_SPEC, "method": "minmax"}),
    Tool("signal.noise_stats", "signal", L("Noise, SNR and detection limit", "Ruido, SNR y límite de detección"),
         L("Estimate the noise from a flat region, the signal to noise ratio and the 3-sigma limit of detection.", "Estima el ruido de una región plana, la relación señal a ruido y el límite de detección de 3 sigma."),
         (_DATA, _Y, _x(),
          _num("noise_min", "Noise region from x", "Región de ruido desde x", "Start of a region with no peaks. Leave both limits empty to estimate noise from point-to-point differences.", "Inicio de una región sin picos. Deja ambos límites vacíos para estimar el ruido desde las diferencias punto a punto."),
          _num("noise_max", "Noise region to x", "Región de ruido hasta x", "End of the region with no peaks.", "Fin de la región sin picos."),
          _num("signal_min", "Signal region from x", "Región de señal desde x", "Where to look for the signal maximum. Empty uses all the data.", "Dónde buscar el máximo de la señal. Vacío usa todos los datos."),
          _num("signal_max", "Signal region to x", "Región de señal hasta x", "End of the signal region.", "Fin de la región de señal."),
          _num("k", "Detection factor (k)", "Factor de detección (k)", "Limit of detection = k times the noise (3 is the usual convention).", "Límite de detección = k veces el ruido (3 es la convención habitual).", default=3.0, min=1, max=20)),
         _noise, example={**_SPEC, "noise_min": 740, "noise_max": 800, "signal_min": 440, "signal_max": 520}),
]
