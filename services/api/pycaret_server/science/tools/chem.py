"""chem tools: formulas, stoichiometry and (with RDKit) molecules, descriptors, similarity, QSAR.

RDKit and scikit-learn are imported inside the functions that need them. Without RDKit the
formula / stoichiometry tools work in full and ``chem.validate`` falls back to a formula / mass
estimate from a built-in SMILES reader (organic subset). SMILES and SMARTS text only ever goes to
RDKit's parsers (or the small reader in ``_chem_formula``), never to ``eval``.
"""

from __future__ import annotations

import math
import re
import time
from typing import Any

from pycaret_server.science import params as prm
from pycaret_server.science import result as R
from pycaret_server.science.catalog import P, Tool, opts
from pycaret_server.science.errors import ToolError, bad_input, missing_dependency, unsupported
from pycaret_server.science.result import L
from pycaret_server.science.tools import _chem_formula as cf

MAX_SMILES = 5000
MAX_SMILES_LEN = 500
BUDGET_SECONDS = 25.0
BOTH = " / "


# ----------------------------------------------------------------------------- helpers

def _rd() -> Any:
    try:
        from rdkit import Chem, RDLogger
    except ImportError:
        raise missing_dependency("rdkit") from None
    RDLogger.DisableLog("rdApp.*")
    return Chem


def _have_rdkit() -> bool:
    try:
        import rdkit  # noqa: F401
    except ImportError:
        return False
    return True


def read_smiles(p: dict[str, Any], name: str = "smiles", *, max_n: int = MAX_SMILES, required: bool = True) -> list[str]:
    """A SMILES list from a string (one per line) or a JSON list; only the first token of a line is used."""
    v = p.get(name)
    if v is None or v == "" or v == []:
        if required:
            raise bad_input(f"'{name}' needs at least one SMILES.", f"'{name}' necesita al menos un SMILES.", name=name)
        return []
    items = v.replace(",", "\n").splitlines() if isinstance(v, str) else [str(x) for x in v]
    out = []
    for ln in items:
        tok = str(ln).strip().split()
        if tok:
            out.append(tok[0])
    if len(out) > max_n:
        raise ToolError("science_too_large", f"More than {max_n} molecules.", f"Más de {max_n} moléculas.", name=name, max=max_n)
    if required and not out:
        raise bad_input(f"'{name}' needs at least one SMILES.", f"'{name}' necesita al menos un SMILES.", name=name)
    return out


def _parse_error(smi: str) -> str:
    try:
        cf.smiles_composition(smi)
    except cf.ChemFormulaError as exc:
        return f"{exc.en}{BOTH}{exc.es}"
    return f"valence or aromaticity problem{BOTH}problema de valencia o aromaticidad"


def to_mol(Chem: Any, smi: str) -> tuple[Any, str | None]:
    if len(smi) > MAX_SMILES_LEN:
        return None, f"longer than 500 characters{BOTH}más de 500 caracteres"
    m = Chem.MolFromSmiles(smi)
    if m is None:
        return None, _parse_error(smi)
    return m, None


class _Budget:
    def __init__(self, seconds: float = BUDGET_SECONDS) -> None:
        self.t0 = time.monotonic()
        self.seconds = seconds

    def over(self) -> bool:
        return time.monotonic() - self.t0 > self.seconds


def _cut_warning(done: int, total: int) -> dict[str, str]:
    return L(f"Time box reached: {done} of {total} molecules were processed.",
             f"Se alcanzó el límite de tiempo: se procesaron {done} de {total} moléculas.")


_SMILES_HELP = ("One SMILES per line (an optional name after a space is ignored). Up to 5000 molecules, 500 characters each.",
                "Un SMILES por línea (un nombre opcional tras un espacio se ignora). Hasta 5000 moléculas, 500 caracteres cada una.")


def _smiles_param(name: str = "smiles", **kw: Any) -> Any:
    return P(name, "smiles", "SMILES list", "Lista de SMILES", *_SMILES_HELP, **kw)


# ----------------------------------------------------------------------------- formula_mass

def _formula_mass(p: dict[str, Any]) -> dict[str, Any]:
    f = prm.text(p, "formula", required=True, max_len=400) or ""
    npeaks = prm.integer(p, "isotope_peaks", 8, lo=0, hi=30) or 0
    try:
        counts, charge = cf.parse_formula(f)
    except cf.ChemFormulaError as exc:
        raise bad_input(exc.en, exc.es) from None
    mm, mono = cf.molar_mass(counts), cf.mono_mass(counts, charge)
    rows = [[e, k, w, part, pct] for e, k, w, part, pct in cf.composition(counts)]
    blocks: list[dict[str, Any]] = [
        R.scalars(L("Mass and formula", "Masa y fórmula"), [
            (L("Hill formula", "Fórmula de Hill"), cf.hill_formula(counts, charge)),
            (L("Molar mass", "Masa molar"), mm, "g/mol"),
            (L("Monoisotopic mass", "Masa monoisotópica"), mono, "Da"),
            (L("Atoms", "Átomos"), sum(counts.values())),
            (L("Charge", "Carga"), charge),
        ]),
        R.table(L("Composition", "Composición"),
                [L("Element", "Elemento"), L("Atoms", "Átomos"), L("Atomic weight", "Peso atómico"),
                 L("Mass (g/mol)", "Masa (g/mol)"), L("Mass %", "% en masa")], rows),
    ]
    warnings: list[Any] = []
    if npeaks:
        peaks, approx = cf.isotope_pattern(counts, npeaks)
        blocks.append(R.table(L("Isotope pattern (unit resolution)", "Patrón isotópico (resolución unitaria)"),
                              [L("Mass (Da)", "Masa (Da)"), L("Relative intensity %", "Intensidad relativa %")],
                              [[m, i] for m, i in peaks]))
        blocks.append(R.plot(L("Isotope pattern", "Patrón isotópico"),
                             [R.series(L("Intensity", "Intensidad"), [m for m, _ in peaks], [i for _, i in peaks], kind="bar")],
                             x_label=L("Mass (Da)", "Masa (Da)"), y_label=L("Relative intensity %", "Intensidad relativa %")))
        if approx:
            warnings.append(L(f"No isotope data for {', '.join(approx)}: treated as a single isotope.",
                              f"Sin datos isotópicos de {', '.join(approx)}: se tratan como un solo isótopo."))
    return R.finish(blocks, {"molar_mass": mm, "monoisotopic_mass": mono, "atoms": sum(counts.values())}, warnings)


# ----------------------------------------------------------------------------- stoichiometry

_AMOUNT = re.compile(r"^\s*(.+?)\s*[:=]\s*([0-9.,eE+-]+)\s*(g|mg|kg|mol|mmol)?\s*$")


def _tex(name: str) -> str:
    t = re.sub(r"\^\s*(\d*[+-]|[+-]\d*)$", lambda m: "^{" + m.group(1) + "}", name.strip())
    t = re.sub(r"(?<=[A-Za-z\)\]])(\d+)", r"_{\1}", t)
    return t.replace(".", r"\cdot ")


def _stoichiometry(p: dict[str, Any]) -> dict[str, Any]:
    eq = prm.text(p, "equation", required=True, max_len=600) or ""
    try:
        left, right = cf.parse_equation(eq)
        coef = cf.balance(left, right)
        masses = [cf.molar_mass(cf.parse_formula(s)[0]) for s in left + right]
    except cf.ChemFormulaError as exc:
        raise ToolError("science_numeric_failure" if ("cannot be balanced" in exc.en or "independent balances" in exc.en) else "science_bad_input", exc.en, exc.es) from None
    nl = len(left)

    def side(names: list[str], cs: list[int]) -> str:
        return " + ".join((f"{c} " if c != 1 else "") + n for c, n in zip(cs, names, strict=True))

    balanced = f"{side(left, coef[:nl])} -> {side(right, coef[nl:])}"
    tex = " + ".join((f"{c}\\," if c != 1 else "") + _tex(n) for c, n in zip(coef[:nl], left, strict=True))
    tex += " \\longrightarrow " + " + ".join((f"{c}\\," if c != 1 else "") + _tex(n) for c, n in zip(coef[nl:], right, strict=True))
    blocks: list[dict[str, Any]] = [
        R.equation(L("Balanced equation", "Ecuación balanceada"), tex),
        R.text(balanced),
        R.table(L("Species", "Especies"),
                [L("Species", "Especie"), L("Role", "Papel"), L("Coefficient", "Coeficiente"), L("Molar mass (g/mol)", "Masa molar (g/mol)")],
                [[s, L("reactant", "reactivo") if i < nl else L("product", "producto"), coef[i], masses[i]]
                 for i, s in enumerate(left + right)]),
    ]
    metrics: dict[str, Any] = {"n_species": len(coef)}
    warnings: list[Any] = []
    amounts = prm.text(p, "amounts", max_len=2000)
    if amounts:
        given: dict[int, float] = {}
        for ln in amounts.splitlines():
            if not ln.strip():
                continue
            m = _AMOUNT.match(ln)
            if not m:
                raise bad_input(f"Cannot read the amount line {ln!r}. Use 'CH4 = 16 g' or 'O2 = 2 mol'.",
                                f"No se entiende la línea de cantidad {ln!r}. Usa 'CH4 = 16 g' o 'O2 = 2 mol'.")
            name, val, unit = m.group(1).strip(), m.group(2), (m.group(3) or "g")
            try:
                x = float(val.replace(",", "."))
            except ValueError:
                raise bad_input(f"Not a number: {val!r}.", f"No es un número: {val!r}.") from None
            if not math.isfinite(x) or x < 0:
                raise bad_input("Amounts must be non-negative numbers.", "Las cantidades deben ser números no negativos.")
            if name not in left:
                raise bad_input(f"{name!r} is not a reactant of the equation.", f"{name!r} no es un reactivo de la ecuación.")
            i = left.index(name)
            mol = x * {"g": 1.0, "mg": 1e-3, "kg": 1e3}[unit] / masses[i] if unit in ("g", "mg", "kg") else x * (1e-3 if unit == "mmol" else 1.0)
            given[i] = mol
        if not given:
            raise bad_input("Give at least one reactant amount.", "Indica la cantidad de al menos un reactivo.")
        ratios = {i: mol / coef[i] for i, mol in given.items()}
        lim = min(ratios, key=lambda i: ratios[i])
        extent = ratios[lim]
        blocks.append(R.table(L("Reactants", "Reactivos"),
                              [L("Reactant", "Reactivo"), L("Moles given", "Moles dados"), L("Moles / coefficient", "Moles / coeficiente"),
                               L("Limiting", "Limitante"), L("Left over (mol)", "Sobrante (mol)")],
                              [[left[i], given[i], ratios[i], L("yes", "sí") if i == lim else "", given[i] - extent * coef[i]] for i in given]))
        yrows = [[right[j], extent * coef[nl + j], extent * coef[nl + j] * masses[nl + j]] for j in range(len(right))]
        blocks.append(R.table(L("Theoretical yield", "Rendimiento teórico"),
                              [L("Product", "Producto"), L("Moles", "Moles"), L("Mass (g)", "Masa (g)")], yrows))
        metrics["extent_mol"] = extent
        if len(given) < nl:
            warnings.append(L("Reactants without an amount are assumed to be in excess.",
                              "Los reactivos sin cantidad se suponen en exceso."))
        actual = prm.number(p, "actual_yield_g", lo=0)
        prod = prm.text(p, "yield_product", max_len=200)
        if actual is not None:
            if prod is None and len(right) == 1:
                prod = right[0]
            if prod not in right:
                raise bad_input("Name the product that 'actual yield' refers to.", "Indica a qué producto corresponde el 'rendimiento real'.")
            theo = next(r[2] for r in yrows if r[0] == prod)
            if theo > 0:
                metrics["percent_yield"] = 100.0 * actual / theo
                blocks.append(R.scalars(L("Percent yield", "Rendimiento porcentual"),
                                        [(L("Actual", "Real"), actual, "g"), (L("Theoretical", "Teórico"), theo, "g"),
                                         (L("Percent yield", "Rendimiento"), metrics["percent_yield"], "%")]))
        metrics["limiting_index"] = float(lim)
        blocks.insert(2, R.scalars(L("Limiting reagent", "Reactivo limitante"), [(L("Limiting reagent", "Reactivo limitante"), left[lim])]))
    return R.finish(blocks, metrics, warnings)


# ----------------------------------------------------------------------------- RDKit descriptor helpers

def _desc(Chem: Any, m: Any) -> dict[str, float]:
    from rdkit.Chem import Crippen, Descriptors, rdMolDescriptors as rdm

    return {
        "mw": Descriptors.MolWt(m), "logp": Crippen.MolLogP(m), "mr": Crippen.MolMR(m),
        "tpsa": rdm.CalcTPSA(m), "hbd": rdm.CalcNumHBD(m), "hba": rdm.CalcNumHBA(m),
        "rb": rdm.CalcNumRotatableBonds(m), "rings": rdm.CalcNumRings(m), "arom_rings": rdm.CalcNumAromaticRings(m),
        "heavy": m.GetNumHeavyAtoms(), "fsp3": rdm.CalcFractionCSP3(m), "charge": Chem.GetFormalCharge(m),
    }


def _lipinski(d: dict[str, float]) -> int:
    return int(d["mw"] > 500) + int(d["logp"] > 5) + int(d["hbd"] > 5) + int(d["hba"] > 10)


def _veber(d: dict[str, float]) -> bool:
    return d["rb"] <= 10 and d["tpsa"] <= 140


# ----------------------------------------------------------------------------- validate

def _validate(p: dict[str, Any]) -> dict[str, Any]:
    smis = read_smiles(p)
    have = _have_rdkit()
    Chem = _rd() if have else None
    if Chem is not None:
        from rdkit.Chem import Descriptors, rdMolDescriptors as rdm
    bud = _Budget()
    rows: list[list[Any]] = []
    nvalid = 0
    done = 0
    for i, s in enumerate(smis):
        if bud.over():
            break
        done += 1
        if Chem is not None:
            m, err = to_mol(Chem, s)
            if m is None:
                rows.append([i + 1, s, False, "", "", None, None, err])
                continue
            nvalid += 1
            rows.append([i + 1, s, True, Chem.MolToSmiles(m), rdm.CalcMolFormula(m), Descriptors.MolWt(m), Descriptors.ExactMolWt(m), ""])
        else:
            try:
                counts, charge = cf.smiles_composition(s)
            except cf.ChemFormulaError as exc:
                rows.append([i + 1, s, False, "", "", None, None, f"{exc.en}{BOTH}{exc.es}"])
                continue
            nvalid += 1
            rows.append([i + 1, s, True, "", cf.hill_formula(counts, charge), cf.molar_mass(counts), cf.mono_mass(counts, charge), ""])
    warnings: list[Any] = []
    if done < len(smis):
        warnings.append(_cut_warning(done, len(smis)))
    if Chem is None:
        warnings.append(L("RDKit is not installed: reduced mode (formula and mass estimated from the SMILES text, no canonical form, valence checked only for the organic subset).",
                          "RDKit no está instalado: modo reducido (fórmula y masa estimadas del texto SMILES, sin forma canónica, valencia revisada solo en el subconjunto orgánico)."))
    cols = ["#", "SMILES", L("Valid", "Válido"), L("Canonical SMILES", "SMILES canónico"), L("Formula", "Fórmula"),
            L("Mol. weight", "Peso molecular"), L("Exact mass", "Masa exacta"), L("Error", "Error")]
    return R.finish([R.table(L("Validation", "Validación"), cols, rows)],
                    {"n_valid": nvalid, "n_invalid": done - nvalid, "n_total": done}, warnings)


# ----------------------------------------------------------------------------- descriptors

def _descriptors(p: dict[str, Any]) -> dict[str, Any]:
    smis = read_smiles(p)
    want_qed = prm.boolean(p, "qed", False)
    Chem = _rd()
    qed_mod = None
    if want_qed:
        from rdkit.Chem import QED as qed_mod  # noqa: N811
    bud = _Budget()
    rows: list[list[Any]] = []
    xs: list[float] = []
    ys: list[float] = []
    bad = 0
    done = 0
    for i, s in enumerate(smis):
        if bud.over():
            break
        done += 1
        m, err = to_mol(Chem, s)
        if m is None:
            bad += 1
            rows.append([i + 1, s] + [None] * 12 + ["", "", "", None, err])
            continue
        d = _desc(Chem, m)
        v = _lipinski(d)
        q = None
        if qed_mod is not None:
            try:
                q = qed_mod.qed(m)
            except Exception:  # noqa: BLE001
                q = None
        rows.append([i + 1, s, d["mw"], d["logp"], d["mr"], d["tpsa"], d["hbd"], d["hba"], d["rb"], d["rings"],
                     d["arom_rings"], d["heavy"], d["fsp3"], d["charge"],
                     v, L("pass", "cumple") if v <= 1 else L("fail", "no cumple"), L("pass", "cumple") if _veber(d) else L("fail", "no cumple"), q, ""])
        xs.append(d["mw"])
        ys.append(d["logp"])
    cols = ["#", "SMILES", "MolWt", "logP (Crippen)", "MR", "TPSA", "HBD", "HBA", L("Rot. bonds", "Enl. rotables"),
            L("Rings", "Anillos"), L("Arom. rings", "Anillos arom."), L("Heavy atoms", "Átomos pesados"), "Fsp3", L("Charge", "Carga")]
    cols = cols + [L("Lipinski violations", "Violaciones de Lipinski"), L("Rule of five", "Regla de cinco"), "Veber", "QED", L("Error", "Error")]
    # rows hold 12 descriptors; error rows were padded with 12 Nones then 4 extras
    blocks: list[dict[str, Any]] = [R.table(L("Descriptors", "Descriptores"), cols, rows,
                                            note=L("Rule of five passes with at most one violation (MW>500, logP>5, HBD>5, HBA>10); Veber needs rotatable bonds<=10 and TPSA<=140.",
                                                   "La regla de cinco se cumple con una violación como máximo (MW>500, logP>5, HBD>5, HBA>10); Veber exige enlaces rotables<=10 y TPSA<=140."))]
    if len(xs) >= 2:
        blocks.append(R.plot(L("logP versus molecular weight", "logP frente a peso molecular"),
                             [R.series(L("Molecules", "Moléculas"), xs, ys, kind="scatter")],
                             x_label=L("Molecular weight", "Peso molecular"), y_label="logP"))
    warnings = [_cut_warning(done, len(smis))] if done < len(smis) else []
    return R.finish(blocks, {"n_valid": len(xs), "n_invalid": bad}, warnings)


# ----------------------------------------------------------------------------- fingerprint_similarity

def _fp_gen(radius: int, n_bits: int) -> Any:
    from rdkit.Chem import rdFingerprintGenerator

    return rdFingerprintGenerator.GetMorganGenerator(radius=radius, fpSize=n_bits)


def _similarity(p: dict[str, Any]) -> dict[str, Any]:
    q = prm.text(p, "query", required=True, max_len=MAX_SMILES_LEN) or ""
    lib = read_smiles(p, "library")
    radius = prm.integer(p, "radius", 2, lo=0, hi=4) or 0
    n_bits = prm.integer(p, "n_bits", 2048, lo=128, hi=4096) or 2048
    metric = prm.choice(p, "metric", ["tanimoto", "dice"], "tanimoto")
    top_n = prm.integer(p, "top_n", 20, lo=1, hi=500) or 20
    want_matrix = prm.boolean(p, "matrix", True)
    Chem = _rd()
    from rdkit import DataStructs

    gen = _fp_gen(radius, n_bits)
    qm, err = to_mol(Chem, q.strip().split()[0])
    if qm is None:
        raise bad_input(f"The query is not a valid SMILES: {err}", f"La consulta no es un SMILES válido: {err}")
    qfp = gen.GetFingerprint(qm)
    bulk = DataStructs.BulkTanimotoSimilarity if metric == "tanimoto" else DataStructs.BulkDiceSimilarity
    fps, keep, bad = [], [], 0
    for i, s in enumerate(lib):
        m, _ = to_mol(Chem, s)
        if m is None:
            bad += 1
            continue
        fps.append(gen.GetFingerprint(m))
        keep.append((i, s, Chem.MolToSmiles(m)))
    if not fps:
        raise bad_input("No valid molecule in the library.", "Ninguna molécula válida en la biblioteca.")
    sims = list(bulk(qfp, fps))
    order = sorted(range(len(fps)), key=lambda k: -sims[k])
    rows = [[r + 1, keep[k][0] + 1, keep[k][1], keep[k][2], sims[k]] for r, k in enumerate(order[:top_n])]
    blocks: list[dict[str, Any]] = [R.table(L("Ranked by similarity", "Ordenado por similitud"),
                                            [L("Rank", "Puesto"), "#", "SMILES", L("Canonical", "Canónico"),
                                             L("Tanimoto", "Tanimoto") if metric == "tanimoto" else "Dice"], rows)]
    if want_matrix and len(fps) + 1 <= 60:
        allf = [qfp] + fps
        z = [list(bulk(f, allf)) for f in allf]
        labels = ["query"] + [f"{k[0] + 1}" for k in keep]
        blocks.append(R.heatmap(L("Similarity matrix", "Matriz de similitud"), z, labels, labels))
    elif want_matrix:
        pass
    warnings = [L(f"{bad} library molecules were not valid and were skipped.", f"{bad} moléculas de la biblioteca no eran válidas y se omitieron.")] if bad else []
    return R.finish(blocks, {"best_similarity": sims[order[0]], "mean_similarity": sum(sims) / len(sims), "n_compared": len(fps)}, warnings)


# ----------------------------------------------------------------------------- substructure

def _substructure(p: dict[str, Any]) -> dict[str, Any]:
    smarts = prm.text(p, "smarts", required=True, max_len=MAX_SMILES_LEN) or ""
    smis = read_smiles(p)
    Chem = _rd()
    patt = Chem.MolFromSmarts(smarts.strip())
    if patt is None:
        raise bad_input("The SMARTS pattern is not valid.", "El patrón SMARTS no es válido.")
    rows: list[list[Any]] = []
    hits = 0
    bud = _Budget()
    done = 0
    for i, s in enumerate(smis):
        if bud.over():
            break
        done += 1
        m, err = to_mol(Chem, s)
        if m is None:
            rows.append([i + 1, s, None, None, "", err])
            continue
        mt = m.GetSubstructMatches(patt, maxMatches=1000)
        if mt:
            hits += 1
        rows.append([i + 1, s, bool(mt), len(mt), ",".join(str(a) for a in mt[0]) if mt else "", ""])
    warnings = [_cut_warning(done, len(smis))] if done < len(smis) else []
    return R.finish([R.table(L("Substructure search", "Búsqueda de subestructura"),
                             ["#", "SMILES", L("Match", "Coincide"), L("Matches", "Coincidencias"), L("Atoms of first match", "Átomos de la primera coincidencia"), "Error"], rows)],
                    {"n_hits": hits, "n_searched": done, "hit_fraction": hits / done if done else 0.0}, warnings)


# ----------------------------------------------------------------------------- depict

def _clean_svg(svg: str) -> str:
    svg = re.sub(r"<script\b.*?</script\s*>", "", svg, flags=re.S | re.I)
    svg = re.sub(r"<script\b[^>]*/>", "", svg, flags=re.I)
    svg = re.sub(r"<foreignObject\b.*?</foreignObject\s*>", "", svg, flags=re.S | re.I)
    return re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*')", "", svg, flags=re.I)


def _depict(p: dict[str, Any]) -> dict[str, Any]:
    smi = (prm.text(p, "smiles", required=True, max_len=MAX_SMILES_LEN) or "").strip().split()[0]
    smarts = prm.text(p, "highlight", max_len=MAX_SMILES_LEN)
    w = prm.integer(p, "width", 400, lo=120, hi=900) or 400
    h = prm.integer(p, "height", 300, lo=120, hi=900) or 300
    Chem = _rd()
    from rdkit.Chem import rdDepictor, rdMolDescriptors as rdm
    from rdkit.Chem.Draw import rdMolDraw2D

    m, err = to_mol(Chem, smi)
    if m is None:
        raise bad_input(f"Not a valid SMILES: {err}", f"No es un SMILES válido: {err}")
    atoms: list[int] = []
    bonds: list[int] = []
    if smarts:
        patt = Chem.MolFromSmarts(smarts.strip())
        if patt is None:
            raise bad_input("The SMARTS pattern is not valid.", "El patrón SMARTS no es válido.")
        for mt in m.GetSubstructMatches(patt, maxMatches=50):
            atoms.extend(mt)
            for b in patt.GetBonds():
                bd = m.GetBondBetweenAtoms(mt[b.GetBeginAtomIdx()], mt[b.GetEndAtomIdx()])
                if bd is not None:
                    bonds.append(bd.GetIdx())
        atoms = sorted(set(atoms))
        bonds = sorted(set(bonds))
    rdDepictor.Compute2DCoords(m)
    d = rdMolDraw2D.MolDraw2DSVG(w, h)
    if atoms:
        d.DrawMolecule(m, highlightAtoms=atoms, highlightBonds=bonds)
    else:
        d.DrawMolecule(m)
    d.FinishDrawing()
    svg = _clean_svg(d.GetDrawingText())
    from rdkit.Chem import Descriptors

    blocks = [R.molecule(Chem.MolToSmiles(m), svg, L("Structure", "Estructura")),
              R.scalars(L("Molecule", "Molécula"), [(L("Formula", "Fórmula"), rdm.CalcMolFormula(m)),
                                                    (L("Mol. weight", "Peso molecular"), Descriptors.MolWt(m), "g/mol"),
                                                    (L("Highlighted atoms", "Átomos resaltados"), len(atoms))])]
    return R.finish(blocks, {"mol_weight": Descriptors.MolWt(m), "n_highlighted": len(atoms)})


# ----------------------------------------------------------------------------- property_rules

def _property_rules(p: dict[str, Any]) -> dict[str, Any]:
    smis = read_smiles(p)
    Chem = _rd()
    bud = _Budget()
    rows: list[list[Any]] = []
    done = 0
    nv = 0
    for i, s in enumerate(smis):
        if bud.over():
            break
        done += 1
        m, err = to_mol(Chem, s)
        if m is None:
            rows.append([i + 1, s, None, None, None, None, None, None, None, "", "", "", err])
            continue
        nv += 1
        d = _desc(Chem, m)
        heavy = max(1, m.GetNumHeavyAtoms())
        ap = sum(1 for a in m.GetAtoms() if a.GetIsAromatic()) / heavy
        logs = 0.16 - 0.63 * d["logp"] - 0.0062 * d["mw"] + 0.066 * d["rb"] - 0.74 * ap
        g_l = (10 ** logs) * d["mw"]
        cls = L("soluble", "soluble") if logs > -2 else L("moderately soluble", "moderadamente soluble") if logs > -4 else L("poorly soluble", "poco soluble")
        v = _lipinski(d)
        rows.append([i + 1, s, d["mw"], d["logp"], d["mr"], d["rb"], ap, logs, g_l, cls,
                     L("pass", "cumple") if v <= 1 else L("fail", "no cumple"), L("pass", "cumple") if _veber(d) else L("fail", "no cumple"), ""])
    cols = ["#", "SMILES", "MolWt", "logP (Crippen)", "MR", L("Rot. bonds", "Enl. rotables"), L("Aromatic proportion", "Proporción aromática"),
            "logS (ESOL)", L("Solubility (g/L)", "Solubilidad (g/L)"), L("Class", "Clase"), L("Rule of five", "Regla de cinco"), "Veber", "Error"]
    blocks = [R.equation(L("ESOL estimate (Delaney)", "Estimación ESOL (Delaney)"),
                         r"\log S = 0.16 - 0.63\,\mathrm{cLogP} - 0.0062\,\mathrm{MW} + 0.066\,\mathrm{RB} - 0.74\,\mathrm{AP}"),
              R.table(L("Rule-based properties", "Propiedades por reglas"), cols, rows,
                      note=L("ESOL is a rough linear estimate of aqueous solubility (log mol/L); RB = rotatable bonds, AP = aromatic atoms / heavy atoms. Classes: logS>-2 soluble, -4 to -2 moderate, below -4 poor.",
                             "ESOL es una estimación lineal aproximada de la solubilidad en agua (log mol/L); RB = enlaces rotables, AP = átomos aromáticos / átomos pesados. Clases: logS>-2 soluble, -4 a -2 moderada, menos de -4 pobre."))]
    warnings = [_cut_warning(done, len(smis))] if done < len(smis) else []
    return R.finish(blocks, {"n_valid": nv, "n_invalid": done - nv}, warnings)


# ----------------------------------------------------------------------------- qsar_model

_DESC_NAMES = ["MolWt", "logP", "MR", "TPSA", "HBD", "HBA", "RotBonds", "Rings", "AromRings", "HeavyAtoms", "Fsp3", "Charge"]
_DESC_KEYS = ["mw", "logp", "mr", "tpsa", "hbd", "hba", "rb", "rings", "arom_rings", "heavy", "fsp3", "charge"]


def _qsar(p: dict[str, Any]) -> dict[str, Any]:
    cols = prm.table(p, "data", min_rows=10, max_rows=MAX_SMILES)
    scol = prm.text(p, "smiles_col", required=True, max_len=200)
    tcol = prm.text(p, "target_col", required=True, max_len=200)
    radius = prm.integer(p, "radius", 2, lo=0, hi=4) or 2
    n_bits = prm.integer(p, "n_bits", 1024, lo=128, hi=2048) or 1024
    folds = prm.integer(p, "folds", 5, lo=2, hi=10) or 5
    trees = prm.integer(p, "trees", 100, lo=10, hi=300) or 100
    alpha = prm.number(p, "ridge_alpha", 10.0, lo=1e-6, hi=1e6) or 10.0
    seed = prm.integer(p, "seed", 0, lo=0, hi=2**31 - 1) or 0
    new_smis = read_smiles(p, "new_smiles", required=False)
    Chem = _rd()
    try:
        import numpy as np
        from sklearn.ensemble import RandomForestRegressor
        from sklearn.linear_model import Ridge
        from sklearn.metrics import mean_absolute_error, r2_score
        from sklearn.model_selection import KFold, cross_val_predict
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler
    except ImportError:
        raise missing_dependency("scikit-learn") from None
    smi_raw = prm.column(cols, scol, label="SMILES column")
    y_raw = prm.column(cols, tcol, label="target column")
    gen = _fp_gen(radius, n_bits)
    bud = _Budget(35.0)

    def featurize(s: str) -> Any:
        m, _ = to_mol(Chem, s)
        if m is None:
            return None
        d = _desc(Chem, m)
        fp = gen.GetFingerprintAsNumPy(m).astype("float64")
        return np.concatenate([fp, np.array([d[k] for k in _DESC_KEYS], dtype="float64")])

    X, y, skipped = [], [], 0
    for s, t in zip(smi_raw, y_raw, strict=True):
        if bud.over():
            break
        try:
            tv = float(str(t).replace(",", ".")) if isinstance(t, str) else float(t)
        except (TypeError, ValueError):
            skipped += 1
            continue
        if not math.isfinite(tv) or s is None or len(str(s)) > MAX_SMILES_LEN:
            skipped += 1
            continue
        f = featurize(str(s).strip())
        if f is None:
            skipped += 1
            continue
        X.append(f)
        y.append(tv)
    if len(X) < 10:
        raise bad_input(f"Only {len(X)} usable molecules (at least 10 are needed).", f"Solo {len(X)} moléculas utilizables (se necesitan al menos 10).")
    Xa, ya = np.vstack(X), np.array(y)
    if float(np.std(ya)) == 0.0:
        raise bad_input("The target has no variation.", "El objetivo no tiene variación.")
    k = min(folds, len(ya))
    kf = KFold(n_splits=k, shuffle=True, random_state=seed)
    models = {
        "ridge": make_pipeline(StandardScaler(), Ridge(alpha=alpha, random_state=seed)),
        "random_forest": RandomForestRegressor(n_estimators=trees, random_state=seed, n_jobs=1),
    }
    mrows, preds, metrics = [], {}, {}
    for name, mdl in models.items():
        pr = cross_val_predict(mdl, Xa, ya, cv=kf)
        preds[name] = pr
        rmse = float(np.sqrt(np.mean((pr - ya) ** 2)))
        r2 = float(r2_score(ya, pr))
        mae = float(mean_absolute_error(ya, pr))
        metrics[f"{name}_rmse"], metrics[f"{name}_r2"], metrics[f"{name}_mae"] = rmse, r2, mae
        mrows.append([name, rmse, r2, mae])
    lo, hi = float(ya.min()), float(ya.max())
    blocks: list[dict[str, Any]] = [
        R.table(L(f"{k}-fold cross-validation", f"Validación cruzada de {k} pliegues"),
                [L("Model", "Modelo"), "RMSE", "R2", "MAE"], mrows,
                note=L(f"{len(ya)} molecules used, {skipped} skipped; features: Morgan bits (radius {radius}, {n_bits} bits) plus {len(_DESC_NAMES)} descriptors.",
                       f"{len(ya)} moléculas usadas, {skipped} omitidas; variables: bits de Morgan (radio {radius}, {n_bits} bits) más {len(_DESC_NAMES)} descriptores.")),
        R.plot(L("Predicted versus observed (cross-validated)", "Predicho frente a observado (validación cruzada)"),
               [R.series("ridge", ya, preds["ridge"], kind="scatter"), R.series("random forest", ya, preds["random_forest"], kind="scatter"),
                R.series("y = x", [lo, hi], [lo, hi], kind="line")],
               x_label=L("Observed", "Observado"), y_label=L("Predicted", "Predicho")),
    ]
    rf = models["random_forest"].fit(Xa, ya)
    names = [f"bit {i}" for i in range(n_bits)] + _DESC_NAMES
    imp = rf.feature_importances_
    top = np.argsort(-imp)[:20]
    blocks.append(R.table(L("Feature importance (random forest)", "Importancia de variables (bosque aleatorio)"),
                          [L("Feature", "Variable"), L("Importance", "Importancia")], [[names[i], float(imp[i])] for i in top]))
    warnings: list[Any] = []
    if len(ya) < 30:
        warnings.append(L("Fewer than 30 molecules: the cross-validated metrics are very uncertain.",
                          "Menos de 30 moléculas: las métricas de validación cruzada son muy inciertas."))
    if bud.over():
        warnings.append(L("Time box reached while reading molecules: the rest were skipped.", "Se alcanzó el límite de tiempo al leer moléculas: el resto se omitió."))
    if new_smis:
        ridge = models["ridge"].fit(Xa, ya)
        prow = []
        for s in new_smis:
            f = featurize(s)
            if f is None:
                prow.append([s, None, None, None, f"not a valid SMILES{BOTH}SMILES no válido"])
                continue
            a, b = float(ridge.predict(f[None, :])[0]), float(rf.predict(f[None, :])[0])
            prow.append([s, a, b, (a + b) / 2, ""])
        blocks.append(R.table(L("Predictions for new molecules", "Predicciones para moléculas nuevas"),
                              ["SMILES", "ridge", L("random forest", "bosque aleatorio"), L("mean", "media"), "Error"], prow))
    return R.finish(blocks, metrics | {"n_used": len(ya), "n_skipped": skipped}, warnings)


# ----------------------------------------------------------------------------- catalog

_ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
_EX_LIB = "\n".join(["CCO", "c1ccccc1", _ASPIRIN, "Cn1cnc2c1c(=O)n(C)c(=O)n2C", "CC(C)Cc1ccc(cc1)C(C)C(=O)O", "OC(=O)c1ccccc1O"])
_QSAR_SMILES = ["CO", "CCO", "CCCO", "CCCCO", "CCCCCO", "CCCCCCO", "CC", "CCC", "CCCC", "CCCCC", "CCCCCC", "CCCCCCC"]
_QSAR_BP = [64.7, 78.4, 97.0, 117.7, 138.0, 157.0, -88.6, -42.1, -0.5, 36.1, 68.7, 98.4]

TOOLS: list[Tool] = [
    Tool(
        "chem.formula_mass", "chem",
        L("Formula, molar mass and isotope pattern", "Fórmula, masa molar y patrón isotópico"),
        L("Parse a molecular formula (parentheses, hydrates, charges) into molar mass, monoisotopic mass, composition and isotope pattern.",
          "Lee una fórmula molecular (paréntesis, hidratos, cargas) y da masa molar, masa monoisotópica, composición y patrón isotópico."),
        (
            P("formula", "text", "Formula", "Fórmula",
              "For example C6H12O6, Ca(OH)2 or CuSO4.5H2O. Write a charge with a caret: SO4^2- or Fe^3+. Element symbols start with a capital (Co is cobalt, CO is carbon monoxide).",
              "Por ejemplo C6H12O6, Ca(OH)2 o CuSO4.5H2O. Escribe la carga con acento circunflejo: SO4^2- o Fe^3+. Los símbolos empiezan con mayúscula (Co es cobalto, CO es monóxido de carbono)."),
            P("isotope_peaks", "integer", "Isotope peaks", "Picos isotópicos",
              "How many peaks of the isotope pattern to list (0 turns it off). Natural abundances, unit resolution; elements without data count as one isotope.",
              "Cuántos picos del patrón isotópico listar (0 lo desactiva). Abundancias naturales, resolución unitaria; los elementos sin datos cuentan como un solo isótopo.",
              required=False, default=8, min=0, max=30),
        ),
        _formula_mass, example={"formula": "CuSO4.5H2O", "isotope_peaks": 6},
    ),
    Tool(
        "chem.stoichiometry", "chem",
        L("Balance an equation and find the limiting reagent", "Balancear una ecuación y hallar el reactivo limitante"),
        L("Balance a chemical equation with whole-number coefficients, then compute the limiting reagent and the theoretical yield from the amounts you have.",
          "Balancea una ecuación química con coeficientes enteros y calcula el reactivo limitante y el rendimiento teórico con las cantidades que tienes."),
        (
            P("equation", "text", "Equation", "Ecuación",
              "Reactants and products around an arrow, for example CH4 + O2 -> CO2 + H2O. Coefficients you type are ignored; charges use a caret (Fe^3+).",
              "Reactivos y productos a cada lado de una flecha, por ejemplo CH4 + O2 -> CO2 + H2O. Los coeficientes que escribas se ignoran; las cargas usan acento circunflejo (Fe^3+)."),
            P("amounts", "textarea", "Amounts you have", "Cantidades disponibles",
              "One reactant per line: 'CH4 = 16 g' or 'O2 = 2 mol' (units g, mg, kg, mol, mmol; grams by default). Reactants left out are taken to be in excess.",
              "Un reactivo por línea: 'CH4 = 16 g' u 'O2 = 2 mol' (unidades g, mg, kg, mol, mmol; gramos por defecto). Los reactivos omitidos se toman en exceso.",
              required=False),
            P("yield_product", "text", "Product for the yield", "Producto del rendimiento",
              "Product whose actual yield you measured (needed to compute the percent yield when the reaction has several products).",
              "Producto cuyo rendimiento real mediste (hace falta para el rendimiento porcentual si la reacción tiene varios productos).", required=False),
            P("actual_yield_g", "number", "Actual yield (g)", "Rendimiento real (g)",
              "Mass of that product you actually obtained. Gives the percent yield against the theoretical yield.",
              "Masa de ese producto que obtuviste realmente. Da el rendimiento porcentual frente al teórico.", required=False, min=0, unit="g"),
        ),
        _stoichiometry, example={"equation": "CH4 + O2 -> CO2 + H2O", "amounts": "CH4 = 16 g\nO2 = 48 g", "yield_product": "CO2", "actual_yield_g": 30},
    ),
    Tool(
        "chem.validate", "chem",
        L("Validate SMILES", "Validar SMILES"),
        L("Check a list of SMILES: valid flag, canonical form, formula and mass, with the reason for each failure.",
          "Revisa una lista de SMILES: validez, forma canónica, fórmula y masa, con el motivo de cada fallo."),
        (_smiles_param(),),
        _validate, example={"smiles": "CCO\nc1ccccc1\n" + _ASPIRIN + "\nC1CC(\nCC(C)(C)(C)(C)C"},
    ),
    Tool(
        "chem.descriptors", "chem",
        L("Molecular descriptors", "Descriptores moleculares"),
        L("Molecular weight, Crippen logP and MR, TPSA, donors and acceptors, rotatable bonds, rings, plus Lipinski and Veber flags.",
          "Peso molecular, logP y MR de Crippen, TPSA, donadores y aceptores, enlaces rotables, anillos y las banderas de Lipinski y Veber."),
        (
            _smiles_param(),
            P("qed", "bool", "Compute QED", "Calcular QED",
              "Adds the quantitative estimate of drug-likeness (0 to 1). A little slower on big lists.",
              "Agrega la estimación cuantitativa de similitud a fármaco (0 a 1). Algo más lento en listas grandes.", required=False, default=False),
        ),
        _descriptors, example={"smiles": _EX_LIB, "qed": True}, dependencies=("rdkit",),
    ),
    Tool(
        "chem.fingerprint_similarity", "chem",
        L("Fingerprint similarity search", "Búsqueda por similitud de huellas"),
        L("Rank a library of molecules by Morgan-fingerprint similarity to a query and draw the similarity matrix for small sets.",
          "Ordena una biblioteca de moléculas por similitud de huella de Morgan con una consulta y dibuja la matriz de similitud en conjuntos pequeños."),
        (
            P("query", "smiles", "Query molecule", "Molécula de consulta", "The SMILES everything is compared with.", "El SMILES con el que se compara todo."),
            P("library", "smiles", "Library", "Biblioteca", *_SMILES_HELP),
            P("radius", "integer", "Morgan radius", "Radio de Morgan",
              "Neighbourhood size of the circular fingerprint. 2 is the usual choice (ECFP4); 1 is more permissive, 3 more specific.",
              "Tamaño del vecindario de la huella circular. 2 es lo habitual (ECFP4); 1 es más permisivo, 3 más específico.",
              required=False, default=2, min=0, max=4),
            P("n_bits", "integer", "Bits", "Bits", "Length of the fingerprint bit vector. 2048 rarely collides; smaller is faster.",
              "Longitud del vector de bits de la huella. 2048 casi no tiene colisiones; menos es más rápido.", required=False, default=2048, min=128, max=4096),
            P("metric", "choice", "Similarity", "Similitud", "Tanimoto is the standard; Dice gives higher values for the same pair.",
              "Tanimoto es el estándar; Dice da valores más altos para el mismo par.", required=False, default="tanimoto",
              choices=opts(("tanimoto", "Tanimoto", "Tanimoto"), ("dice", "Dice", "Dice"))),
            P("top_n", "integer", "Rows to list", "Filas a listar", "How many of the most similar molecules to list.",
              "Cuántas de las moléculas más similares listar.", required=False, default=20, min=1, max=500),
            P("matrix", "bool", "Similarity matrix", "Matriz de similitud", "Draw the all-pairs heatmap (only when the query plus the library has 60 molecules or fewer).",
              "Dibuja el mapa de calor de todos los pares (solo si la consulta más la biblioteca tiene 60 moléculas o menos).", required=False, default=True),
        ),
        _similarity, example={"query": _ASPIRIN, "library": _EX_LIB, "radius": 2, "n_bits": 2048}, dependencies=("rdkit",),
    ),
    Tool(
        "chem.substructure", "chem",
        L("Substructure search (SMARTS)", "Búsqueda de subestructura (SMARTS)"),
        L("Search a list of molecules for a SMARTS pattern and count the matches in each.",
          "Busca un patrón SMARTS en una lista de moléculas y cuenta las coincidencias en cada una."),
        (
            P("smarts", "text", "SMARTS pattern", "Patrón SMARTS",
              "A SMARTS query, for example c1ccccc1 for a benzene ring, C(=O)[OH] for a carboxylic acid or [NX3;H2] for a primary amine.",
              "Una consulta SMARTS, por ejemplo c1ccccc1 para un anillo de benceno, C(=O)[OH] para un ácido carboxílico o [NX3;H2] para una amina primaria."),
            _smiles_param(),
        ),
        _substructure, example={"smarts": "C(=O)[OH]", "smiles": _EX_LIB}, dependencies=("rdkit",),
    ),
    Tool(
        "chem.depict", "chem",
        L("Draw a molecule", "Dibujar una molécula"),
        L("Draw a 2-D structure as an SVG, optionally highlighting a substructure.",
          "Dibuja una estructura en 2-D como SVG, con una subestructura resaltada si lo pides."),
        (
            P("smiles", "text", "SMILES", "SMILES", "The molecule to draw.", "La molécula a dibujar."),
            P("highlight", "text", "Highlight (SMARTS)", "Resaltar (SMARTS)", "Optional SMARTS pattern; every match is highlighted in the drawing.",
              "Patrón SMARTS opcional; cada coincidencia se resalta en el dibujo.", required=False),
            P("width", "integer", "Width", "Ancho", "Drawing width in pixels.", "Ancho del dibujo en píxeles.", required=False, default=400, min=120, max=900, unit="px"),
            P("height", "integer", "Height", "Alto", "Drawing height in pixels.", "Alto del dibujo en píxeles.", required=False, default=300, min=120, max=900, unit="px"),
        ),
        _depict, example={"smiles": _ASPIRIN, "highlight": "C(=O)O"}, dependencies=("rdkit",),
    ),
    Tool(
        "chem.property_rules", "chem",
        L("Rule-based property estimates", "Estimaciones de propiedades por reglas"),
        L("Quick estimates without training: Crippen logP and MR, ESOL solubility (Delaney) and drug-likeness flags.",
          "Estimaciones rápidas sin entrenar: logP y MR de Crippen, solubilidad ESOL (Delaney) y banderas de similitud a fármaco."),
        (_smiles_param(),),
        _property_rules, example={"smiles": _EX_LIB}, dependencies=("rdkit",),
    ),
    Tool(
        "chem.qsar_model", "chem",
        L("Property prediction (QSAR)", "Predicción de propiedades (QSAR)"),
        L("Learn a numeric property from structures: Morgan fingerprints plus descriptors into ridge and random forest, with cross-validated error and optional predictions.",
          "Aprende una propiedad numérica desde las estructuras: huellas de Morgan más descriptores con ridge y bosque aleatorio, con error por validación cruzada y predicciones opcionales."),
        (
            P("data", "table", "Training data", "Datos de entrenamiento", "A table with a SMILES column and a numeric target column (10 to 5000 molecules).",
              "Una tabla con una columna de SMILES y una columna numérica objetivo (10 a 5000 moléculas)."),
            P("smiles_col", "column", "SMILES column", "Columna de SMILES", "The column that holds the SMILES.", "La columna que contiene los SMILES.", table_param="data"),
            P("target_col", "column", "Target column", "Columna objetivo", "The numeric property to predict (solubility, activity, boiling point...).",
              "La propiedad numérica a predecir (solubilidad, actividad, punto de ebullición...).", table_param="data"),
            P("new_smiles", "smiles", "New molecules", "Moléculas nuevas", "Optional SMILES to predict with models trained on all the data.",
              "SMILES opcionales para predecir con modelos entrenados con todos los datos.", required=False),
            P("radius", "integer", "Morgan radius", "Radio de Morgan", "Neighbourhood size of the fingerprint (2 is usual).",
              "Tamaño del vecindario de la huella (2 es lo habitual).", required=False, default=2, min=0, max=4),
            P("n_bits", "integer", "Fingerprint bits", "Bits de la huella", "Length of the fingerprint (128 to 2048).", "Longitud de la huella (128 a 2048).",
              required=False, default=1024, min=128, max=2048),
            P("folds", "integer", "CV folds", "Pliegues de validación", "Number of cross-validation folds (2 to 10).", "Número de pliegues de la validación cruzada (2 a 10).",
              required=False, default=5, min=2, max=10),
            P("trees", "integer", "Trees", "Árboles", "Trees in the random forest (10 to 300).", "Árboles del bosque aleatorio (10 a 300).", required=False, default=100, min=10, max=300),
            P("ridge_alpha", "number", "Ridge strength", "Fuerza de ridge", "Regularisation of the ridge model; larger shrinks the coefficients more.",
              "Regularización del modelo ridge; más grande encoge más los coeficientes.", required=False, default=10.0, min=1e-6, max=1e6),
            P("seed", "integer", "Random seed", "Semilla aleatoria", "Fixes the fold split and the forest so results repeat.",
              "Fija la partición de pliegues y el bosque para que los resultados se repitan.", required=False, default=0, min=0),
        ),
        _qsar,
        example={"data": {"columns": {"smiles": _QSAR_SMILES, "bp_c": _QSAR_BP}}, "smiles_col": "smiles", "target_col": "bp_c",
                 "folds": 3, "trees": 50, "new_smiles": "CCCCCCCCO"},
        heavy=True, dependencies=("rdkit", "sklearn"),
    ),
]
