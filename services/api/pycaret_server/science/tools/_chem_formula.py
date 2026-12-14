"""Pure-Python chemistry core (no RDKit): elements, formula parser, stoichiometry, SMILES estimator.

Own code. Used by ``chem.formula_mass`` / ``chem.stoichiometry`` and as the reduced mode of
``chem.validate`` when RDKit is not installed. Atomic weights are the IUPAC conventional values.
"""

from __future__ import annotations

import math
import re
from fractions import Fraction

ELECTRON_MASS = 0.000548579909

# symbol, standard atomic weight, mass of the most abundant isotope (monoisotopic mass)
_TABLE = """
H 1.008 1.00782503207
He 4.002602 4.00260325413
Li 6.94 7.0160034366
Be 9.0121831 9.0121831
B 10.81 11.0093054
C 12.011 12.0
N 14.007 14.0030740048
O 15.999 15.99491461956
F 18.998403163 18.99840316
Ne 20.1797 19.9924401754
Na 22.98976928 22.9897692809
Mg 24.305 23.985041700
Al 26.9815385 26.98153853
Si 28.085 27.9769265325
P 30.973761998 30.97376199842
S 32.06 31.97207117
Cl 35.45 34.96885268
Ar 39.948 39.9623831237
K 39.0983 38.9637064864
Ca 40.078 39.962590863
Sc 44.955908 44.95590828
Ti 47.867 47.94794198
V 50.9415 50.94395704
Cr 51.9961 51.94050623
Mn 54.938044 54.93804391
Fe 55.845 55.93493633
Co 58.933194 58.93319429
Ni 58.6934 57.93534241
Cu 63.546 62.92959772
Zn 65.38 63.92914201
Ga 69.723 68.9255735
Ge 72.630 73.9211778
As 74.921595 74.92159457
Se 78.971 79.9165218
Br 79.904 78.9183376
Kr 83.798 83.9114977
Rb 85.4678 84.9117897
Sr 87.62 87.9056125
Y 88.90584 88.9058403
Zr 91.224 89.9046977
Nb 92.90637 92.906373
Mo 95.95 97.9054048
Tc 98.0 97.9072124
Ru 101.07 101.9043441
Rh 102.90550 102.905498
Pd 106.42 105.9034804
Ag 107.8682 106.9050916
Cd 112.414 113.90336509
In 114.818 114.903878776
Sn 118.710 119.90220163
Sb 121.760 120.903812
Te 127.60 129.906222748
I 126.90447 126.9044719
Xe 131.293 131.9041550856
Cs 132.90545196 132.905451961
Ba 137.327 137.905247
La 138.90547 138.9063563
Ce 140.116 139.9054431
Pr 140.90766 140.9076576
Nd 144.242 141.907729
Pm 145.0 144.9127559
Sm 150.36 151.9197397
Eu 151.964 152.921238
Gd 157.25 157.9241123
Tb 158.92535 158.9253547
Dy 162.500 163.9291819
Ho 164.93033 164.9303288
Er 167.259 165.9302995
Tm 168.93422 168.9342179
Yb 173.045 173.9388664
Lu 174.9668 174.9407752
Hf 178.49 179.946557
Ta 180.94788 180.9479958
W 183.84 183.95093092
Re 186.207 186.9557501
Os 190.23 191.961477
Ir 192.217 192.9629216
Pt 195.084 194.9647917
Au 196.966569 196.96656879
Hg 200.592 201.9706434
Tl 204.38 204.9744278
Pb 207.2 207.9766525
Bi 208.98040 208.9803991
Th 232.0377 232.0380558
U 238.02891 238.0507884
D 2.01410178 2.01410177811
"""

ELEMENTS: dict[str, tuple[float, float]] = {}
for _ln in _TABLE.strip().splitlines():
    _s, _w, _m = _ln.split()
    ELEMENTS[_s] = (float(_w), float(_m))

# Natural isotopic composition (mass, fraction) for the elements common in organic and salt formulas.
ISOTOPES: dict[str, list[tuple[float, float]]] = {
    "H": [(1.00782503207, 0.999885), (2.0141017778, 0.000115)],
    "D": [(2.0141017778, 1.0)],
    "Li": [(6.0151228874, 0.0759), (7.0160034366, 0.9241)],
    "B": [(10.012937, 0.199), (11.0093054, 0.801)],
    "C": [(12.0, 0.9893), (13.0033548378, 0.0107)],
    "N": [(14.0030740048, 0.99636), (15.0001088982, 0.00364)],
    "O": [(15.99491461956, 0.99757), (16.99913170, 0.00038), (17.9991596129, 0.00205)],
    "F": [(18.99840316, 1.0)],
    "Na": [(22.9897692809, 1.0)],
    "Mg": [(23.98504170, 0.7899), (24.98583696, 0.1000), (25.98259297, 0.1101)],
    "Al": [(26.98153853, 1.0)],
    "Si": [(27.9769265325, 0.92223), (28.976494700, 0.04685), (29.97377017, 0.03092)],
    "P": [(30.97376199842, 1.0)],
    "S": [(31.97207117, 0.9499), (32.9714589, 0.0075), (33.967867, 0.0425), (35.96708071, 0.0001)],
    "Cl": [(34.96885268, 0.7576), (36.96590259, 0.2424)],
    "K": [(38.9637064864, 0.932581), (39.963998, 0.000117), (40.961825, 0.067302)],
    "Ca": [(39.962590863, 0.96941), (41.95861783, 0.00647), (42.9587668, 0.00135),
           (43.9554811, 0.02086), (45.9536926, 0.00004), (47.952534, 0.00187)],
    "Fe": [(53.939609, 0.05845), (55.9349363, 0.91754), (56.9353928, 0.02119), (57.9332744, 0.00282)],
    "Cu": [(62.9295975, 0.6915), (64.9277895, 0.3085)],
    "Zn": [(63.9291422, 0.4917), (65.9260334, 0.2773), (66.9271273, 0.0404),
           (67.9248442, 0.1845), (69.9253193, 0.0061)],
    "Br": [(78.9183376, 0.5069), (80.9162897, 0.4931)],
    "I": [(126.904473, 1.0)],
}

MAX_ATOMS = 200_000


class ChemFormulaError(ValueError):
    """A formula / equation / SMILES that cannot be read. ``en`` and ``es`` are full sentences."""

    def __init__(self, en: str, es: str) -> None:
        super().__init__(en)
        self.en = en
        self.es = es


_SUB = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_SUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻−", "0123456789+--")


def _normalize(text: str) -> str:
    s = text.strip()
    s = re.sub(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+$", lambda m: "^" + m.group(0).translate(_SUP), s)
    s = s.translate(_SUB).replace("−", "-")
    return re.sub(r"[·•∙*]", ".", s)


def _split_charge(s: str) -> tuple[str, int]:
    m = re.search(r"\s*\^\s*(?:(\d*)\s*([+-])|([+-])\s*(\d+))\s*$", s)
    if m:
        if m.group(2):
            return s[: m.start()], int(m.group(1) or 1) * (1 if m.group(2) == "+" else -1)
        return s[: m.start()], int(m.group(4)) * (1 if m.group(3) == "+" else -1)
    m = re.search(r"\s+(\d+)\s*([+-])\s*$", s)
    if m:
        return s[: m.start()], int(m.group(1)) * (1 if m.group(2) == "+" else -1)
    m = re.search(r"([+-]+)\s*$", s)
    if m:
        body = s[: m.start()]
        if body and body[-1].isdigit():
            raise ChemFormulaError(
                "Write a charge with a caret, for example SO4^2- or Fe^3+.",
                "Escribe la carga con un acento circunflejo, por ejemplo SO4^2- o Fe^3+.",
            )
        sign = 1 if m.group(1)[0] == "+" else -1
        return body, sign * len(m.group(1))
    return s, 0


def _read_int(s: str, i: int) -> tuple[int, int, bool]:
    j = i
    while j < len(s) and s[j].isdigit():
        j += 1
    if j == i:
        return 1, i, False
    return int(s[i:j]), j, True


def _parse_group(s: str) -> dict[str, int]:
    stack: list[dict[str, int]] = [{}]
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c in "([{":
            stack.append({})
            i += 1
        elif c in ")]}":
            if len(stack) < 2:
                raise ChemFormulaError("Unbalanced parentheses in the formula.", "Paréntesis sin pareja en la fórmula.")
            mult, i, _ = _read_int(s, i + 1)
            grp = stack.pop()
            for el, k in grp.items():
                stack[-1][el] = stack[-1].get(el, 0) + k * mult
        elif c.isupper():
            sym = c
            if i + 1 < n and s[i + 1].islower() and (c + s[i + 1]) in ELEMENTS:
                sym = c + s[i + 1]
            if sym not in ELEMENTS:
                raise ChemFormulaError(f"Unknown element symbol {sym!r}.", f"Símbolo de elemento desconocido: {sym!r}.")
            cnt, i, _ = _read_int(s, i + len(sym))
            stack[-1][sym] = stack[-1].get(sym, 0) + cnt
        elif c.isspace():
            i += 1
        else:
            raise ChemFormulaError(f"Unexpected character {c!r} in the formula (element symbols are capitalised, e.g. Co vs CO).",
                               f"Carácter inesperado {c!r} en la fórmula (los símbolos van con mayúscula inicial, por ejemplo Co frente a CO).")
        if sum(stack[-1].values()) > MAX_ATOMS:
            raise ChemFormulaError("The formula has too many atoms.", "La fórmula tiene demasiados átomos.")
    if len(stack) != 1:
        raise ChemFormulaError("Unbalanced parentheses in the formula.", "Paréntesis sin pareja en la fórmula.")
    return stack[0]


def parse_formula(text: str) -> tuple[dict[str, int], int]:
    """Parse ``"CuSO4.5H2O"``, ``"Ca(OH)2"``, ``"SO4^2-"``. Returns ``(counts, charge)``."""
    if not text or not text.strip():
        raise ChemFormulaError("The formula is empty.", "La fórmula está vacía.")
    if len(text) > 400:
        raise ChemFormulaError("The formula is too long.", "La fórmula es demasiado larga.")
    body, charge = _split_charge(_normalize(text))
    parts: list[str] = []
    depth, cur = 0, ""
    for ch in body:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "." and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    total: dict[str, int] = {}
    for part in parts:
        part = part.strip()
        if not part:
            raise ChemFormulaError("Empty part in the formula.", "Parte vacía en la fórmula.")
        mult, j, _ = _read_int(part, 0)
        for el, k in _parse_group(part[j:]).items():
            total[el] = total.get(el, 0) + k * mult
    if not total:
        raise ChemFormulaError("The formula has no atoms.", "La fórmula no tiene átomos.")
    if sum(total.values()) > MAX_ATOMS:
        raise ChemFormulaError("The formula has too many atoms.", "La fórmula tiene demasiados átomos.")
    return total, charge


def hill_order(counts: dict[str, int]) -> list[str]:
    els = sorted(counts)
    if "C" in counts:
        return [e for e in ("C", "H") if e in counts] + [e for e in els if e not in ("C", "H")]
    return els


def hill_formula(counts: dict[str, int], charge: int = 0) -> str:
    out = "".join(f"{e}{counts[e] if counts[e] != 1 else ''}" for e in hill_order(counts) if counts[e] > 0)
    if charge:
        out += f"^{abs(charge) if abs(charge) != 1 else ''}{'+' if charge > 0 else '-'}"
    return out


def molar_mass(counts: dict[str, int]) -> float:
    return math.fsum(ELEMENTS[e][0] * k for e, k in counts.items())


def mono_mass(counts: dict[str, int], charge: int = 0) -> float:
    return math.fsum(ELEMENTS[e][1] * k for e, k in counts.items()) - charge * ELECTRON_MASS


def composition(counts: dict[str, int]) -> list[tuple[str, int, float, float, float]]:
    """Rows ``(element, count, atomic weight, mass contribution, mass percent)`` in Hill order."""
    total = molar_mass(counts)
    rows = []
    for e in hill_order(counts):
        w = ELEMENTS[e][0]
        part = w * counts[e]
        rows.append((e, counts[e], w, part, 100.0 * part / total if total else 0.0))
    return rows


def _conv(a: dict[int, tuple[float, float]], b: dict[int, tuple[float, float]], cutoff: float) -> dict[int, tuple[float, float]]:
    out: dict[int, tuple[float, float]] = {}
    for n1, (p1, pm1) in a.items():
        for n2, (p2, pm2) in b.items():
            p = p1 * p2
            if p < cutoff:
                continue
            q, qm = out.get(n1 + n2, (0.0, 0.0))
            out[n1 + n2] = (q + p, qm + p2 * pm1 + p1 * pm2)
    return out


def isotope_pattern(counts: dict[str, int], max_peaks: int = 10, cutoff: float = 1e-6) -> tuple[list[tuple[float, float]], list[str]]:
    """Isotope pattern at unit resolution: ``[(mass, relative intensity %)]`` and elements treated as single-isotope."""
    acc: dict[int, tuple[float, float]] = {0: (1.0, 0.0)}
    approx: list[str] = []
    for el in hill_order(counts):
        iso = ISOTOPES.get(el)
        if iso is None:
            approx.append(el)
            iso = [(ELEMENTS[el][1], 1.0)]
        base: dict[int, tuple[float, float]] = {}
        for m, ab in iso:
            k = round(m)
            p, pm = base.get(k, (0.0, 0.0))
            base[k] = (p + ab, pm + ab * m)
        k = counts[el]
        power: dict[int, tuple[float, float]] = {0: (1.0, 0.0)}
        sq = base
        while k:  # binary exponentiation of the element's own distribution
            if k & 1:
                power = _conv(power, sq, cutoff * 1e-3)
            k >>= 1
            if k:
                sq = _conv(sq, sq, cutoff * 1e-3)
        acc = _conv(acc, power, cutoff * 1e-3)
    peaks = sorted((pm / p, p) for p, pm in acc.values() if p > 0)
    top = max(p for _, p in peaks)
    peaks = [(m, 100.0 * p / top) for m, p in peaks if p / top >= 1e-4]
    return peaks[:max_peaks], approx


# ----------------------------------------------------------------------------- stoichiometry

_ARROW = re.compile(r"\s*(?:<->|<=>|⇌|->|=>|→|=)\s*")
_PLUS = re.compile(r"\s+\+\s+|\s*\+\s*(?=[A-Z(\[\d])")


def _species(side: str) -> list[str]:
    out = []
    for raw in _PLUS.split(side.strip()):
        s = raw.strip()
        if not s:
            raise ChemFormulaError("An empty term in the equation.", "Hay un término vacío en la ecuación.")
        m = re.match(r"^(\d+)\s*(?=[A-Z(\[])", s)
        out.append(s[m.end():] if m else s)
    return out


def parse_equation(eq: str) -> tuple[list[str], list[str]]:
    if len(eq) > 600:
        raise ChemFormulaError("The equation is too long.", "La ecuación es demasiado larga.")
    sides = _ARROW.split(eq.strip())
    if len(sides) != 2:
        raise ChemFormulaError("Write the equation with one arrow, for example CH4 + O2 -> CO2 + H2O.",
                           "Escribe la ecuación con una flecha, por ejemplo CH4 + O2 -> CO2 + H2O.")
    left, right = _species(sides[0]), _species(sides[1])
    if len(left) + len(right) > 24:
        raise ChemFormulaError("Too many species (24 at most).", "Demasiadas especies (24 como máximo).")
    return left, right


def balance(left: list[str], right: list[str]) -> list[int]:
    """Integer coefficients ``[reactants..., products...]`` of the balanced equation (exact arithmetic)."""
    species = left + right
    parsed = [parse_formula(s) for s in species]
    elements = sorted({e for c, _ in parsed for e in c})
    rows: list[list[Fraction]] = []
    for e in elements:
        rows.append([Fraction((1 if i < len(left) else -1) * parsed[i][0].get(e, 0)) for i in range(len(species))])
    if any(ch for _, ch in parsed):
        rows.append([Fraction((1 if i < len(left) else -1) * parsed[i][1]) for i in range(len(species))])
    ncol = len(species)
    pivots: list[int] = []
    r = 0
    for c in range(ncol):
        piv = next((i for i in range(r, len(rows)) if rows[i][c] != 0), None)
        if piv is None:
            continue
        rows[r], rows[piv] = rows[piv], rows[r]
        pv = rows[r][c]
        rows[r] = [x / pv for x in rows[r]]
        for i in range(len(rows)):
            if i != r and rows[i][c] != 0:
                f = rows[i][c]
                rows[i] = [a - f * b for a, b in zip(rows[i], rows[r], strict=True)]
        pivots.append(c)
        r += 1
        if r == len(rows):
            break
    free = [c for c in range(ncol) if c not in pivots]
    if not free:
        raise ChemFormulaError("This equation cannot be balanced: no positive combination of the species conserves every element.",
                           "No se puede balancear esta ecuación: ninguna combinación positiva de las especies conserva todos los elementos.")
    if len(free) > 1:
        raise ChemFormulaError("The equation has several independent balances (it mixes more than one reaction). Split it into separate reactions.",
                           "La ecuación tiene varios balances independientes (mezcla más de una reacción). Sepárala en reacciones distintas.")
    f = free[0]
    sol = [Fraction(0)] * ncol
    sol[f] = Fraction(1)
    for i, c in enumerate(pivots):
        sol[c] = -rows[i][f]
    den = 1
    for x in sol:
        den = den * x.denominator // math.gcd(den, x.denominator)
    ints = [int(x * den) for x in sol]
    g = 0
    for v in ints:
        g = math.gcd(g, abs(v))
    ints = [v // g for v in ints] if g else ints
    if all(v <= 0 for v in ints):
        ints = [-v for v in ints]
    if any(v <= 0 for v in ints):
        raise ChemFormulaError("This equation cannot be balanced with positive coefficients (check the species on each side).",
                           "No se puede balancear con coeficientes positivos (revisa las especies de cada lado).")
    return ints


# ----------------------------------------------------------------------------- SMILES (organic subset)

_VALENCES = {"B": (3,), "C": (4,), "N": (3, 5), "O": (2,), "P": (3, 5), "S": (2, 4, 6),
             "F": (1,), "Cl": (1,), "Br": (1,), "I": (1,)}
_BONDS = {"-": 1, "=": 2, "#": 3, "$": 4, ":": 1, "/": 1, "\\": 1}
_BRACKET = re.compile(r"\[(\d*)([A-Za-z][a-z]?|\*)(@{0,2})(?:H(\d*))?((?:[+-]\d*|\+{2,}|-{2,})?)(?::\d+)?\]")


def smiles_composition(smiles: str) -> tuple[dict[str, int], int]:
    """Atom counts (with implicit hydrogens) and net charge of a SMILES string, no RDKit.

    Covers B C N O P S F Cl Br I, aromatic lowercase, bracket atoms, branches, ring closures and
    dot-separated parts. Raises :class:`ChemFormulaError` on anything it cannot read.
    """
    s = smiles.strip()
    if not s:
        raise ChemFormulaError("Empty SMILES.", "SMILES vacío.")
    if len(s) > 500:
        raise ChemFormulaError("SMILES longer than 500 characters.", "SMILES de más de 500 caracteres.")
    atoms: list[dict] = []
    prev: int | None = None
    stack: list[int | None] = []
    pending = 0
    rings: dict[int, tuple[int, int]] = {}
    i, n = 0, len(s)

    def link(a: int, b: int, order: int) -> None:
        atoms[a]["val"] += order
        atoms[b]["val"] += order

    def add(atom: dict) -> None:
        nonlocal prev, pending
        atoms.append(atom)
        idx = len(atoms) - 1
        if prev is not None:
            link(prev, idx, pending or 1)
        prev, pending = idx, 0

    while i < n:
        c = s[i]
        if c == "[":
            m = _BRACKET.match(s, i)
            if not m:
                raise ChemFormulaError(f"Cannot read the bracket atom at position {i + 1}.", f"No se puede leer el átomo entre corchetes en la posición {i + 1}.")
            sym = m.group(2)
            if sym == "*":
                raise ChemFormulaError("Wildcard atoms (*) are not supported.", "Los átomos comodín (*) no están soportados.")
            arom = sym[0].islower()
            el = sym[0].upper() + sym[1:]
            if el == "H" and m.group(1) == "2":
                el = "D"
            if el not in ELEMENTS:
                raise ChemFormulaError(f"Unknown element {sym!r}.", f"Elemento desconocido {sym!r}.")
            hc = 0
            if "H" in s[m.start(): m.end()] and m.group(4) is not None:
                hc = int(m.group(4)) if m.group(4) else 1
            ch = m.group(5) or ""
            q = 0
            if ch:
                q = (int(ch[1:]) if len(ch) > 1 and ch[1:].isdigit() else len(ch)) * (1 if ch[0] == "+" else -1)
            add({"el": el, "arom": arom, "br": True, "h": hc, "q": q, "val": 0})
            i = m.end()
        elif c.isalpha() or c == "*":
            two = s[i: i + 2]
            if two in ("Cl", "Br"):
                el, i = two, i + 2
            elif c in "BCNOPSFI":
                el, i = c, i + 1
            elif c in "bcnops":
                el, i = c.upper(), i + 1
            else:
                raise ChemFormulaError(f"Unexpected character {c!r} at position {i + 1} (use brackets for other elements, e.g. [Na+]).",
                                   f"Carácter inesperado {c!r} en la posición {i + 1} (usa corchetes para otros elementos, por ejemplo [Na+]).")
            add({"el": el, "arom": c.islower(), "br": False, "h": 0, "q": 0, "val": 0})
        elif c in _BONDS:
            pending = _BONDS[c]
            i += 1
        elif c == "(":
            if prev is None:
                raise ChemFormulaError("A branch needs an atom before it.", "Una rama necesita un átomo antes.")
            stack.append(prev)
            i += 1
        elif c == ")":
            if not stack:
                raise ChemFormulaError("Unbalanced parentheses.", "Paréntesis sin pareja.")
            prev = stack.pop()
            i += 1
        elif c == ".":
            prev, pending = None, 0
            i += 1
        elif c.isdigit() or c == "%":
            if c == "%":
                if not s[i + 1: i + 3].isdigit():
                    raise ChemFormulaError("Bad ring number after %.", "Número de anillo no válido tras %.")
                key, i = int(s[i + 1: i + 3]), i + 3
            else:
                key, i = int(c), i + 1
            if prev is None:
                raise ChemFormulaError("A ring closure needs an atom before it.", "Un cierre de anillo necesita un átomo antes.")
            if key in rings:
                a, o1 = rings.pop(key)
                if a == prev:
                    raise ChemFormulaError("A ring closes on the same atom.", "Un anillo se cierra sobre el mismo átomo.")
                link(a, prev, pending or o1 or 1)
            else:
                rings[key] = (prev, pending)
            pending = 0
        else:
            raise ChemFormulaError(f"Unexpected character {c!r} at position {i + 1}.", f"Carácter inesperado {c!r} en la posición {i + 1}.")
    if stack:
        raise ChemFormulaError("Unbalanced parentheses.", "Paréntesis sin pareja.")
    if rings:
        raise ChemFormulaError(f"Ring closure {sorted(rings)[0]} is never closed.", f"El cierre de anillo {sorted(rings)[0]} nunca se cierra.")
    if not atoms:
        raise ChemFormulaError("No atoms found.", "No se encontraron átomos.")
    counts: dict[str, int] = {}
    charge = 0
    for a in atoms:
        h = a["h"]
        if not a["br"]:
            vs = _VALENCES[a["el"]]
            val = a["val"]
            if a["arom"]:
                h = max(0, vs[0] - val - (1 if a["el"] in ("C", "N", "P", "B") else 0))
            else:
                ok = [v for v in vs if v >= val]
                if not ok:
                    raise ChemFormulaError(f"Valence exceeded on a {a['el']} atom.", f"Valencia excedida en un átomo de {a['el']}.")
                h = ok[0] - val
        counts[a["el"]] = counts.get(a["el"], 0) + 1
        if h:
            counts["H"] = counts.get("H", 0) + h
        charge += a["q"]
    return counts, charge
