"""The tool catalog: what exists, its typed parameters and bilingual help.

A tool module ``tools/<area>.py`` exposes ``TOOLS: list[Tool]``. Importing a tool module must
stay cheap (no NumPy / SciPy / SymPy / RDKit at import time: import them inside ``run``) because
the API process imports the whole catalog to describe the tools.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

#: Parameter kinds the web form renders.
KINDS = (
    "number", "integer", "text", "textarea", "choice", "bool",
    "expression",  # a formula read by science.expr (never evaluated by Python)
    "numbers",  # a list of numbers (one per line, or separated by commas/spaces)
    "table",  # columns of data: {"columns": {...}} pasted, or {"dataset_id": ..., "select": [...]}
    "column",  # the name of a column of the table parameter named in ``table_param``
    "smiles",  # a SMILES string or a list of them (one per line)
    "file",  # {"filename": str, "content_b64": str} (instrument file)
    "json",
)

AREAS = ("stats", "cas", "numeric", "units", "doe", "chem", "signal", "fitting", "labio")
AREA_TITLES: dict[str, dict[str, str]] = {
    "stats": {"en": "Statistics", "es": "Estadística"},
    "cas": {"en": "Symbolic math", "es": "Matemática simbólica"},
    "numeric": {"en": "Numerical solvers", "es": "Solvers numéricos"},
    "units": {"en": "Units and uncertainty", "es": "Unidades e incertidumbre"},
    "doe": {"en": "Design of experiments", "es": "Diseño de experimentos"},
    "chem": {"en": "Molecules", "es": "Moléculas"},
    "signal": {"en": "Spectra and signals", "es": "Espectros y señales"},
    "fitting": {"en": "Curve fitting", "es": "Ajuste de curvas"},
    "labio": {"en": "Instrument files", "es": "Archivos de instrumentos"},
}
AREA_HELP: dict[str, dict[str, str]] = {
    "stats": {"en": "Hypothesis tests, regression and GLM, mixed models, power and Bayesian estimates on your data.",
              "es": "Pruebas de hipótesis, regresión y GLM, modelos mixtos, potencia y estimaciones bayesianas sobre tus datos."},
    "cas": {"en": "Simplify, differentiate, integrate, solve and typeset formulas exactly.",
            "es": "Simplifica, deriva, integra, resuelve y compone fórmulas de forma exacta."},
    "numeric": {"en": "Solve differential equations, optimise, find roots and integrate numerically.",
                "es": "Resuelve ecuaciones diferenciales, optimiza, halla raíces e integra numéricamente."},
    "units": {"en": "Convert units, check dimensions and propagate measurement uncertainty.",
              "es": "Convierte unidades, revisa dimensiones y propaga la incertidumbre de medida."},
    "doe": {"en": "Build experiment plans (factorial, response surface, space filling) and read their effects.",
            "es": "Arma planes de experimentos (factoriales, superficie de respuesta, llenado de espacio) y lee sus efectos."},
    "chem": {"en": "Check molecules, compute descriptors, compare structures and predict properties.",
             "es": "Revisa moléculas, calcula descriptores, compara estructuras y predice propiedades."},
    "signal": {"en": "Filter, find peaks, correct baselines and transform spectra and time signals.",
               "es": "Filtra, encuentra picos, corrige líneas base y transforma espectros y señales."},
    "fitting": {"en": "Fit models to measurements with confidence intervals and compare them.",
                "es": "Ajusta modelos a mediciones con intervalos de confianza y compáralos."},
    "labio": {"en": "Read instrument files (JCAMP-DX, mzML, delimited exports, plate readers) into tables.",
              "es": "Lee archivos de instrumentos (JCAMP-DX, mzML, exportaciones delimitadas, lectores de placas) como tablas."},
}


@dataclass(frozen=True)
class Param:
    name: str
    kind: str
    label: dict[str, str]
    help: dict[str, str]  # the "(?)" text, at most 320 characters per language
    required: bool = True
    default: Any = None
    choices: tuple[tuple[str, dict[str, str]], ...] = ()
    min: float | None = None
    max: float | None = None
    table_param: str | None = None  # for kind "column": which table parameter it reads
    multi: bool = False  # for kind "column": several columns
    unit: str | None = None


@dataclass(frozen=True)
class Tool:
    id: str  # "<area>.<name>"
    area: str
    title: dict[str, str]
    summary: dict[str, str]
    params: tuple[Param, ...]
    run: Callable[[dict[str, Any]], dict[str, Any]]
    example: dict[str, Any] = field(default_factory=dict)  # a valid params dict
    heavy: bool = False  # may take long: gets the full time budget and its own slot
    dependencies: tuple[str, ...] = ()  # importable optional packages the tool needs

    @property
    def module(self) -> str:
        return f"pycaret_server.science.tools.{self.area}"


def P(name: str, kind: str, en: str, es: str, help_en: str, help_es: str, **kw: Any) -> Param:
    """Shorthand: ``P("alpha", "number", "Significance", "Significancia", "help...", "ayuda...", default=0.05)``."""
    return Param(name, kind, {"en": en, "es": es}, {"en": help_en, "es": help_es}, **kw)


def opts(*pairs: tuple[str, str, str]) -> tuple[tuple[str, dict[str, str]], ...]:
    """Choices: ``opts(("two-sided", "Two-sided", "Dos colas"), ...)``."""
    return tuple((v, {"en": en, "es": es}) for v, en, es in pairs)


_TOOLS: dict[str, Tool] | None = None


def _load() -> dict[str, Tool]:
    global _TOOLS  # noqa: PLW0603
    if _TOOLS is None:
        out: dict[str, Tool] = {}
        for area in AREAS:
            mod = importlib.import_module(f"pycaret_server.science.tools.{area}")
            for t in getattr(mod, "TOOLS", []):
                if t.id in out:
                    raise RuntimeError(f"duplicate science tool {t.id}")
                out[t.id] = t
        _TOOLS = out
    return _TOOLS


def all_tools() -> list[Tool]:
    return list(_load().values())


def get(tool_id: str) -> Tool | None:
    return _load().get(tool_id)


def describe_param(p: Param) -> dict[str, Any]:
    return {
        "name": p.name, "kind": p.kind, "label": p.label, "help": p.help, "required": p.required,
        "default": p.default, "choices": [{"value": v, "label": lb} for v, lb in p.choices],
        "min": p.min, "max": p.max, "table_param": p.table_param, "multi": p.multi, "unit": p.unit,
    }


def describe(t: Tool) -> dict[str, Any]:
    return {
        "id": t.id, "area": t.area, "title": t.title, "summary": t.summary,
        "params": [describe_param(p) for p in t.params], "example": t.example, "heavy": t.heavy,
        "dependencies": list(t.dependencies),
    }


def describe_all() -> dict[str, Any]:
    return {
        "areas": [{"id": a, "title": AREA_TITLES[a], "help": AREA_HELP[a]} for a in AREAS],
        "tools": [describe(t) for t in all_tools()],
    }
