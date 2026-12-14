"""JCAMP-DX reader: AFFN, PAC, SQZ, DIF and DUP forms of (X++(Y..Y)), plus (XY..XY) and peak tables.

Own implementation of the public format description. Returns plain Python lists.
"""

from __future__ import annotations

import math
import re
from typing import Any

from pycaret_server.science.errors import bad_input, unsupported

MAX_POINTS = 2_000_000

_SQZ = {c: (d, 1) for d, c in enumerate("@ABCDEFGHI")} | {c: (d, -1) for d, c in enumerate("abcdefghi", 1)}
_DIF = {c: (d, 1) for d, c in enumerate("%JKLMNOPQR")} | {c: (d, -1) for d, c in enumerate("jklmnopqr", 1)}
_DUP = {c: d for d, c in enumerate("STUVWXYZs", 1)}
_NUM = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_DIGITS = re.compile(r"[\d.]*")


def split_ldrs(text: str) -> list[tuple[str, str]]:
    """Labelled data records: ``[(NORMALISED LABEL, value text)]`` in file order."""
    out: list[tuple[str, str]] = []
    label: str | None = None
    buf: list[str] = []
    for line in text.splitlines():
        if line.startswith("##"):
            if label is not None:
                out.append((label, "\n".join(buf)))
            head, _, rest = line[2:].partition("=")
            label = re.sub(r"[\s_\-/]", "", head).upper()
            buf = [rest]
        elif label is not None:
            buf.append(line)
    if label is not None:
        out.append((label, "\n".join(buf)))
    clean = []
    for lb, val in out:
        lines = [ln.split("$$", 1)[0] if lb not in ("TITLE",) else ln for ln in val.split("\n")]
        clean.append((lb, "\n".join(lines).strip()))
    return clean


def _tokens(s: str) -> list[tuple[str, float]]:
    """Tokens of the Y part of a line: ``("abs", y)``, ``("dif", d)``, ``("dup", n)`` or ``("na", nan)``."""
    toks: list[tuple[str, float]] = []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c in " \t,;":
            i += 1
        elif c == "?":
            toks.append(("na", math.nan))
            i += 1
        elif c in _SQZ or c in _DIF or c in _DUP:
            if c in _DUP:
                m = _DIGITS.match(s, i + 1)
                digits = str(_DUP[c]) + (m.group(0) if m else "")
                toks.append(("dup", float(int(digits.replace(".", "")))))
                i += 1 + (m.end() - m.start() if m else 0)
                continue
            table, kind = (_SQZ, "abs") if c in _SQZ else (_DIF, "dif")
            d, sign = table[c]
            m = _DIGITS.match(s, i + 1)
            rest = m.group(0) if m else ""
            toks.append((kind, sign * float(f"{d}{rest}")))
            i += 1 + len(rest)
        else:
            m = _NUM.match(s, i)
            if not m:
                raise bad_input(f"Cannot read the data near {s[i:i + 12]!r}.", f"No se pueden leer los datos cerca de {s[i:i + 12]!r}.")
            toks.append(("abs", float(m.group(0))))
            i = m.end()
    return toks


def decode_xydata(body: str) -> tuple[list[float], list[float]]:
    """Decode an (X++(Y..Y)) table: returns the X value of each line start and the flat Y list."""
    ys: list[float] = []
    xs0: list[float] = []
    prev_dif = False
    for line in body.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"[+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?", line)
        if not m:
            raise bad_input(f"A data line does not start with an x value: {line[:30]!r}.", f"Una línea de datos no empieza con un valor x: {line[:30]!r}.")
        xs0.append(float(m.group(0)))
        toks = _tokens(line[m.end():])
        vals: list[float] = []
        last_kind = ""
        last_delta = 0.0
        cur = math.nan
        first = True
        for kind, v in toks:
            if kind == "dup":
                reps = int(v) - 1
                for _ in range(max(0, reps)):
                    if last_kind == "dif":
                        cur += last_delta
                    vals.append(cur)
                continue
            if kind == "dif":
                last_delta = v
                cur = cur + v
                last_kind = "dif"
            else:
                cur = v
                last_kind = "abs"
                if first and prev_dif:
                    first = False
                    continue  # the check value repeating the last point of the previous DIF line
            first = False
            vals.append(cur)
        prev_dif = last_kind == "dif"
        ys.extend(vals)
        if len(ys) > MAX_POINTS:
            raise bad_input("The spectrum has more than 2 million points.", "El espectro tiene más de 2 millones de puntos.")
    return xs0, ys


def _pairs(body: str, width: int) -> list[list[float]]:
    items = [t for t in re.split(r"[\s,;]+", body.strip()) if t]
    try:
        vals = [float(t) for t in items]
    except ValueError:
        raise bad_input("A peak or point table has a value that is not a number.", "Una tabla de puntos o picos tiene un valor que no es un número.") from None
    if len(vals) % width:
        raise bad_input(f"The table does not hold whole groups of {width} values.", f"La tabla no contiene grupos completos de {width} valores.")
    return [vals[i: i + width] for i in range(0, len(vals), width)]


def parse(text: str) -> dict[str, Any]:
    """Parse a JCAMP-DX text. Returns ``{"meta": [(label, value)], "x", "y", "kind", "warnings"}``."""
    ldrs = split_ldrs(text)
    if not ldrs or not any(lb in ("JCAMPDX", "TITLE") for lb, _ in ldrs):
        raise bad_input("This does not look like a JCAMP-DX file (no ##TITLE or ##JCAMP-DX).", "No parece un archivo JCAMP-DX (sin ##TITLE ni ##JCAMP-DX).")
    meta = [(lb, v) for lb, v in ldrs]
    get = {}
    for lb, v in ldrs:
        get.setdefault(lb, v)
    if "NTUPLES" in get:
        raise unsupported("NTUPLES (multi-dimensional) JCAMP-DX files are not supported yet; export a single spectrum.",
                          "Los archivos JCAMP-DX NTUPLES (multidimensionales) aún no están soportados; exporta un solo espectro.")

    def num(label: str, default: float) -> float:
        try:
            return float(get[label].split()[0]) if label in get and get[label].strip() else default
        except ValueError:
            return default

    xf, yf = num("XFACTOR", 1.0), num("YFACTOR", 1.0)
    warns: list[Any] = []
    blocks = sum(1 for lb, _ in ldrs if lb in ("XYDATA", "XYPOINTS", "PEAKTABLE"))
    if blocks > 1:
        warns.append(("Only the first data table of the file was read.", "Solo se leyó la primera tabla de datos del archivo."))
    for lb, v in ldrs:
        if lb not in ("XYDATA", "XYPOINTS", "PEAKTABLE", "DATATABLE"):
            continue
        head, _, body = v.partition("\n")
        form = re.sub(r"\s", "", head).upper()
        if lb == "XYDATA":
            if form not in ("(X++(Y..Y))",):
                raise unsupported(f"The data form {head.strip()!r} is not supported (only (X++(Y..Y))).",
                                  f"La forma de datos {head.strip()!r} no está soportada (solo (X++(Y..Y))).")
            xs0, ys = decode_xydata(body)
            n = len(ys)
            if n == 0:
                raise bad_input("The data table is empty.", "La tabla de datos está vacía.")
            npts = int(num("NPOINTS", n))
            first, last = num("FIRSTX", math.nan), num("LASTX", math.nan)
            if npts != n:
                warns.append((f"NPOINTS says {npts} but {n} values were decoded; using {n}.", f"NPOINTS indica {npts} pero se decodificaron {n} valores; se usan {n}."))
            if math.isfinite(first) and math.isfinite(last) and n > 1:
                xs = [first + (last - first) * i / (n - 1) for i in range(n)]
            elif xs0:
                step = num("DELTAX", 0.0)
                if not step:
                    raise bad_input("Cannot work out the x values (no FIRSTX/LASTX).", "No se pueden calcular los valores x (faltan FIRSTX/LASTX).")
                xs = [xs0[0] * xf + step * i for i in range(n)]
            else:
                raise bad_input("Cannot work out the x values.", "No se pueden calcular los valores x.")
            return {"meta": meta, "x": xs, "y": [v * yf for v in ys], "kind": "spectrum", "warnings": warns, "get": get}
        if lb == "XYPOINTS":
            pts = _pairs(body, 2)
            return {"meta": meta, "x": [a * xf for a, _ in pts], "y": [b * yf for _, b in pts], "kind": "points", "warnings": warns, "get": get}
        if lb == "PEAKTABLE":
            width = 3 if "XYW" in form else 2
            pts = _pairs(body.replace("\n", " "), width)
            return {"meta": meta, "x": [r[0] * xf for r in pts], "y": [r[1] * yf for r in pts], "w": [r[2] for r in pts] if width == 3 else None,
                    "kind": "peaks", "warnings": warns, "get": get}
    raise bad_input("No ##XYDATA, ##XYPOINTS or ##PEAK TABLE was found in the file.", "No se encontró ##XYDATA, ##XYPOINTS ni ##PEAK TABLE en el archivo.")
