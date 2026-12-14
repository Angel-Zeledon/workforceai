"""Shared design-of-experiments helpers: factor reading, design assembly, two-level generators, aliasing."""

from __future__ import annotations

import itertools
import re
from typing import Any

from pycaret_server.science import params
from pycaret_server.science import result as R
from pycaret_server.science.errors import ToolError, bad_input, unsupported
from pycaret_server.science.result import L

MAX_RUNS = 5000
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def too_large(what: str = "runs") -> ToolError:
    return ToolError("science_too_large", f"The design would have more than {MAX_RUNS} {what}.",
                     f"El diseño tendría más de {MAX_RUNS} corridas.", max=MAX_RUNS)


def read_factors(p: dict[str, Any], k_default: int, k_min: int, k_max: int) -> tuple[list[str], list[float], list[float], dict[str, list[Any]]]:
    """Factors from the optional ``factors`` table (name, low, high[, levels]) or ``n_factors`` letters."""
    v = p.get("factors")
    if isinstance(v, dict) and v.get("columns"):
        cols = params.table(p, "factors", min_rows=1, max_rows=60)
        n = len(next(iter(cols.values())))
        names = [str(x).strip() for x in cols.get("name", [LETTERS[i] for i in range(n)])]
        if "low" not in cols or "high" not in cols:
            if "levels" not in cols:
                raise bad_input("The factors table needs 'low' and 'high' columns.", "La tabla de factores necesita las columnas 'low' y 'high'.")
            lows = highs = [0.0] * n
        else:
            lows = [_f(x) for x in cols["low"]]
            highs = [_f(x) for x in cols["high"]]
        if len(set(names)) != n or any(not s for s in names):
            raise bad_input("Factor names must be unique and not empty.", "Los nombres de factor deben ser únicos y no vacíos.")
        k = n
        extra = cols
    else:
        k = params.integer(p, "n_factors", k_default, lo=k_min, hi=k_max) or k_default
        names = [LETTERS[i] if i < 26 else f"X{i + 1}" for i in range(k)]
        lows, highs, extra = [-1.0] * k, [1.0] * k, {}
    if not k_min <= k <= k_max:
        raise bad_input(f"This design needs between {k_min} and {k_max} factors.", f"Este diseño necesita entre {k_min} y {k_max} factores.")
    return names, lows, highs, extra


def _f(x: Any) -> float:
    try:
        return float(str(x).replace(",", ".")) if isinstance(x, str) else float(x)
    except (TypeError, ValueError):
        raise bad_input(f"{x!r} is not a number.", f"{x!r} no es un número.") from None


def two_level(k: int) -> Any:
    """All 2^k runs in standard (Yates) order, first factor changing fastest."""
    import numpy as np

    n = 2 ** k
    i = np.arange(n)[:, None]
    return np.where((i >> np.arange(k)[None, :]) & 1, 1.0, -1.0)


def expand(coded: Any, types: list[str], replicates: int, n_center: int) -> tuple[Any, list[str]]:
    import numpy as np

    k = coded.shape[1]
    base = np.vstack([coded] * replicates) if replicates > 1 else coded
    tt = types * replicates
    if n_center > 0:
        base = np.vstack([base, np.zeros((n_center, k))])
        tt = tt + ["center"] * n_center
    if base.shape[0] > MAX_RUNS:
        raise too_large()
    return base, tt


def build(title: Any, coded: Any, names: list[str], lows: list[float], highs: list[float], types: list[str],
          p: dict[str, Any], extras: list[Any] | None = None, metrics: dict[str, float] | None = None,
          warnings: list[Any] | None = None, real: Any = None, blocks_after: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    import numpy as np

    n, k = coded.shape
    if n > MAX_RUNS:
        raise too_large()
    seed = params.integer(p, "seed", 1, lo=0, hi=2**31 - 1) or 0
    rnd = params.boolean(p, "randomize", True)
    idx = np.argsort(np.random.default_rng(seed).permutation(n)) if rnd else np.arange(n)
    lo, hi = np.array(lows, dtype=float), np.array(highs, dtype=float)
    if real is None:
        real = (lo + hi) / 2 + coded * (hi - lo) / 2
    cs, rs = coded[idx], real[idx]
    ts = [types[i] for i in idx]
    cols = [L("Run", "Corrida"), L("Std order", "Orden estándar"), L("Type", "Tipo")]
    rows_r = [[j + 1, int(idx[j]) + 1, ts[j], *rs[j].tolist()] for j in range(n)]
    rows_c = [[j + 1, int(idx[j]) + 1, ts[j], *cs[j].tolist()] for j in range(n)]
    maxcorr = 0.0
    if k > 1 and n > 2:
        sd = coded.std(axis=0)
        if (sd > 1e-12).all():
            c = np.corrcoef(coded, rowvar=False)
            np.fill_diagonal(c, 0.0)
            maxcorr = float(np.abs(np.nan_to_num(c)).max())
    blocks: list[dict[str, Any]] = [R.scalars(title, [(L("Runs", "Corridas"), n), (L("Factors", "Factores"), k),
                                                        (L("Max |correlation| between columns", "Máx. |correlación| entre columnas"), maxcorr),
                                                        *(extras or [])])]
    blocks.append(R.table(L("Design (real values, run order)", "Diseño (valores reales, orden de corrida)"), cols + names, rows_r,
                          note=L("Rows are in the randomised run order; 'Std order' is the standard order.",
                                 "Las filas van en el orden de corrida aleatorizado; 'Orden estándar' es el orden estándar.")))
    blocks.append(R.table(L("Design (coded -1..+1)", "Diseño (codificado -1..+1)"), cols + names, rows_c))
    if k >= 2:
        blocks.append(R.plot(L("Design points", "Puntos del diseño"), [R.series(L("Runs", "Corridas"), rs[:, 0], rs[:, 1], kind="scatter")],
                             x_label=names[0], y_label=names[1]))
    blocks += blocks_after or []
    m = {"n_runs": float(n), "n_factors": float(k), "max_abs_correlation": maxcorr}
    m.update(metrics or {})
    return R.finish(blocks, m, warnings)


# ------------------------------------------------------------ aliasing

_GEN_RE = re.compile(r"([A-Za-z])\s*=\s*([+-]?)\s*([A-Za-z]+)")

#: standard (k, p) -> generators
STANDARD: dict[tuple[int, int], str] = {
    (3, 1): "C=AB", (4, 1): "D=ABC", (5, 1): "E=ABCD", (5, 2): "D=AB, E=AC", (6, 1): "F=ABCDE",
    (6, 2): "E=ABC, F=BCD", (6, 3): "D=AB, E=AC, F=BC", (7, 1): "G=ABCDEF", (7, 2): "F=ABC, G=ABD",
    (7, 3): "E=ABC, F=BCD, G=ACD", (7, 4): "D=AB, E=AC, F=BC, G=ABC",
}


def parse_generators(text: str, k: int) -> list[tuple[str, frozenset[str], int]]:
    gens = []
    rest = _GEN_RE.sub("", text)
    if re.sub(r"[\s,;]", "", rest):
        raise bad_input("Generators look like 'D=ABC' or 'E=-BCD', separated by commas.",
                        "Los generadores tienen la forma 'D=ABC' o 'E=-BCD', separados por comas.")
    for m in _GEN_RE.finditer(text):
        g, sign, word = m.group(1).upper(), m.group(2), m.group(3).upper()
        if len(set(word)) != len(word):
            raise bad_input(f"Generator {g}={word} repeats a letter.", f"El generador {g}={word} repite una letra.")
        gens.append((g, frozenset(word), -1 if sign == "-" else 1))
    p = len(gens)
    nb = k - p
    if p < 1 or nb < 2:
        raise bad_input("Give at least one generator and leave at least two base factors.",
                        "Da al menos un generador y deja al menos dos factores base.")
    base, new = set(LETTERS[:nb]), set(LETTERS[nb:k])
    if {g for g, _, _ in gens} != new or len(new) != p:
        raise bad_input(f"With {k} factors and {p} generators the generated factors must be {', '.join(sorted(new))}, one generator each.",
                        f"Con {k} factores y {p} generadores los factores generados deben ser {', '.join(sorted(new))}, un generador cada uno.")
    for g, w, _ in gens:
        if not w <= base:
            raise bad_input(f"Generator {g} may only use the base factors {''.join(sorted(base))}.",
                            f"El generador {g} solo puede usar los factores base {''.join(sorted(base))}.")
    return sorted(gens, key=lambda t: t[0])


def defining_words(gens: list[tuple[str, frozenset[str], int]]) -> list[tuple[frozenset[str], int]]:
    """All words of the defining relation (every product of the generator words), with signs."""
    base = [(frozenset({g}) | w, s) for g, w, s in gens]
    out: dict[frozenset[str], int] = {}
    for r in range(1, len(base) + 1):
        for combo in itertools.combinations(base, r):
            word: frozenset[str] = frozenset()
            sign = 1
            for w, s in combo:
                word = word ^ w
                sign *= s
            out[word] = sign
    return sorted(out.items(), key=lambda t: (len(t[0]), "".join(sorted(t[0]))))


def alias_classes(words: list[tuple[frozenset[str], int]], k: int, order: int) -> list[tuple[str, int]]:
    """Alias classes containing an effect up to ``order`` (text such as ``A + BCD``, size)."""
    seen: set[frozenset[tuple[frozenset[str], int]]] = set()
    out: list[tuple[str, int, int]] = []
    for r in range(1, order + 1):
        for eff in itertools.combinations(LETTERS[:k], r):
            e = frozenset(eff)
            members = {e: 1}
            for w, s in words:
                members[e ^ w] = s
            key = frozenset(members.items())
            if key in seen:
                continue
            seen.add(key)
            ordered = sorted(members.items(), key=lambda t: (len(t[0]), "".join(sorted(t[0]))))
            lead = ordered[0]
            txt = "".join(sorted(lead[0]))
            for m, s in ordered[1:]:
                txt += (" + " if s * lead[1] > 0 else " − ") + "".join(sorted(m))
            out.append((txt, len(members), len(lead[0])))
    out.sort(key=lambda t: (t[2], t[0]))
    return [(a, b) for a, b, _ in out]


def hadamard_design(n: int, k: int) -> Any:
    """Plackett-Burman columns for ``n`` runs: Hadamard sizes plus the published 12/20/24 generator rows."""
    import numpy as np

    rows = {12: "++-+++---+-", 20: "++--++++-+-+----++-", 24: "+++++-+-++--++--+-+----"}
    if n in rows:
        g = np.array([1.0 if c == "+" else -1.0 for c in rows[n]])
        m = np.vstack([np.roll(g, i) for i in range(n - 1)] + [-np.ones(n - 1)])
    else:
        from scipy.linalg import hadamard

        if n & (n - 1) or n < 4:
            raise unsupported(f"{n} runs is not supported; use 4, 8, 12, 16, 20, 24, 32 or 64.", f"{n} corridas no está soportado; usa 4, 8, 12, 16, 20, 24, 32 o 64.")
        m = hadamard(n).astype(float)[:, 1:]
    if not np.allclose(m.T @ m, n * np.eye(m.shape[1])):
        raise unsupported("The generator row for that size failed the orthogonality check.", "La fila generadora de ese tamaño no pasó la verificación de ortogonalidad.")
    return m[:, :k]
