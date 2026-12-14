"""Strict validation of a semantic model spec and the relationship graph helpers.

``normalise_spec`` returns the canonical dict stored in ``semantic_model_versions.spec`` or
raises :class:`SemanticError`. Nothing in a spec is evaluated: row formulas go through
``metrics.expr``, filters through the Ask-your-data filter grammar, measure formulas through
``semantic.formula``; everything else is a fixed vocabulary.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pycaret_server.ask_data import dsl
from pycaret_server.ask_data.dsl import Column
from pycaret_server.llm.prompt_safety import clean_text
from pycaret_server.metrics import expr
from pycaret_server.semantic import formula

MAX_ENTITIES = 12
MAX_COLUMNS = 80
MAX_RELATIONSHIPS = 24
MAX_MEASURES = 60
MAX_HIERARCHIES = 12
MAX_LABEL = 120
ROLES = ("dimension", "measure", "date", "key")
AGGS = ("sum", "count", "count_distinct", "avg", "min", "max")
CARDINALITIES = ("many_to_one", "one_to_many", "one_to_one")
UNITS = ("money", "count", "percent", "other")
LEVELS = ("year", "quarter", "month", "day")
MEASURE_KINDS = ("aggregate", "formula", "metric")
_KEY = re.compile(r"[a-z][a-z0-9_]{0,31}")
_TOP = {"entities", "relationships", "measures", "hierarchies"}
_ENTITY = {"key", "label", "data_source_id", "columns"}
_COLUMN = {"name", "role", "label", "hidden"}
_REL = {"id", "from_entity", "from_column", "to_entity", "to_column", "cardinality", "active", "label"}
_MEASURE = {
    "key", "label", "description", "unit", "currency", "decimals", "kind",
    "entity", "agg", "expression", "column", "filters", "metric", "formula",
}
_HIER = {"key", "label", "entity", "kind", "column", "levels"}


class SemanticError(ValueError):
    """``kind`` names the coded API error; ``params`` feed its translated message."""

    def __init__(self, kind: str, message: str = "", **params: Any) -> None:
        super().__init__(message or kind)
        self.kind = kind
        self.params = params


def invalid(field: str, why: str = "") -> SemanticError:
    return SemanticError("invalid", f"{field}: {why}".strip(": "), field=str(field)[:80])


def _text(v: Any, field: str, limit: int, required: bool = False) -> str | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise invalid(field, "required")
        return None
    if not isinstance(v, str):
        raise invalid(field, "must be text")
    out = clean_text(v, limit)
    if required and not out:
        raise invalid(field, "required")
    return out or None


def _key(v: Any, field: str) -> str:
    if not isinstance(v, str) or not _KEY.fullmatch(v):
        raise invalid(field, "lower-case letters, digits and _, starting with a letter")
    return v


def _obj(v: Any, field: str, allowed: set[str]) -> dict:
    if not isinstance(v, dict):
        raise invalid(field, "must be an object")
    extra = sorted(str(k) for k in v if k not in allowed)
    if extra:
        raise invalid(f"{field}.{extra[0][:40]}", "unknown field")
    return v


def _list(v: Any, field: str, maximum: int) -> list:
    if v is None:
        return []
    if not isinstance(v, list):
        raise invalid(field, "must be a list")
    if len(v) > maximum:
        raise invalid(field, f"at most {maximum}")
    return v


# ------------------------------------------------------------------ graph


@dataclass(frozen=True)
class Edge:
    """A join step: the ``src`` rows carry a key that points at one ``dst`` row."""

    rel: str
    src: str
    src_col: str
    dst: str
    dst_col: str


def edges(spec: dict[str, Any], extra_active: tuple[str, ...] | list[str] = ()) -> list[Edge]:
    out: list[Edge] = []
    for r in spec.get("relationships", []):
        if not r.get("active", True) and r["id"] not in extra_active:
            continue
        a, ac, b, bc = r["from_entity"], r["from_column"], r["to_entity"], r["to_column"]
        card = r["cardinality"]
        if card == "many_to_one":
            out.append(Edge(r["id"], a, ac, b, bc))
        elif card == "one_to_many":
            out.append(Edge(r["id"], b, bc, a, ac))
        else:
            out.append(Edge(r["id"], a, ac, b, bc))
            out.append(Edge(r["id"], b, bc, a, ac))
    return out


def find_paths(es: list[Edge], start: str, goal: str, limit: int = 2) -> list[list[Edge]]:
    """Simple paths ``start`` -> ``goal`` over the edges (at most ``limit`` returned)."""
    found: list[list[Edge]] = []

    def walk(node: str, seen: set[str], path: list[Edge]) -> None:
        if len(found) >= limit:
            return
        if node == goal:
            found.append(list(path))
            return
        for e in es:
            if e.src == node and e.dst not in seen:
                walk(e.dst, seen | {e.dst}, path + [e])

    walk(start, {start}, [])
    return found


def _check_graph(spec: dict[str, Any]) -> None:
    rels = [r for r in spec["relationships"] if r["active"]]
    pairs: set[frozenset[str]] = set()
    for r in rels:
        pair = frozenset((r["from_entity"], r["to_entity"]))
        if pair in pairs:
            raise SemanticError(
                "ambiguous_path", "two active relationships between the same entities",
                source=r["from_entity"], target=r["to_entity"],
            )
        pairs.add(pair)
    # A directed cycle (a -> b -> c -> a) among the many-to-one direction.
    nxt: dict[str, list[str]] = {}
    for r in rels:
        a, b = r["from_entity"], r["to_entity"]
        if r["cardinality"] == "one_to_many":
            a, b = b, a
        nxt.setdefault(a, []).append(b)
    state: dict[str, int] = {}

    def dfs(n: str, chain: list[str]) -> None:
        state[n] = 1
        for m in nxt.get(n, []):
            if state.get(m) == 1:
                raise SemanticError("cycle", "the relationships form a cycle", chain=" > ".join(chain + [m])[:200])
            if state.get(m) is None:
                dfs(m, chain + [m])
        state[n] = 2

    for n in list(nxt):
        if state.get(n) is None:
            dfs(n, [n])
    es = edges(spec)
    names = [e["key"] for e in spec["entities"]]
    for a in names:
        for b in names:
            if a != b and len(find_paths(es, a, b, 2)) > 1:
                raise SemanticError("ambiguous_path", "two different paths", source=a, target=b)


# ---------------------------------------------------------------- normalise


def _kinds_of(cols: list[Column]) -> dict[str, str]:
    return {c.name: c.kind for c in cols}


def _role_ok(role: str, kind: str) -> bool:
    return not ((role == "measure" and kind != "numeric") or (role == "date" and kind != "datetime"))


def _default_role(kind: str) -> str:
    return {"numeric": "measure", "datetime": "date"}.get(kind, "dimension")


def _entity(raw: Any, i: int, schemas: dict[str, list[Column]]) -> dict[str, Any]:
    f = f"entities[{i}]"
    e = _obj(raw, f, _ENTITY)
    key = _key(e.get("key"), f"{f}.key")
    ds = e.get("data_source_id")
    if not isinstance(ds, str) or ds not in schemas:
        raise SemanticError("data_source_unknown", "unknown data source", entity=key)
    cols_by = {c.name: c for c in schemas[ds]}
    raw_cols = _list(e.get("columns"), f"{f}.columns", MAX_COLUMNS)
    if not raw_cols:
        raw_cols = [{"name": c.name, "role": _default_role(c.kind)} for c in schemas[ds][:MAX_COLUMNS]]
    cols: list[dict[str, Any]] = []
    seen: set[str] = set()
    for j, rc in enumerate(raw_cols):
        c = _obj(rc, f"{f}.columns[{j}]", _COLUMN)
        name = c.get("name")
        if not isinstance(name, str) or name not in cols_by:
            raise SemanticError("column_unknown", "unknown column", entity=key, column=str(name)[:60])
        if name in seen:
            raise invalid(f"{f}.columns[{j}].name", "listed twice")
        seen.add(name)
        role = c.get("role") or _default_role(cols_by[name].kind)
        if role not in ROLES:
            raise invalid(f"{f}.columns[{j}].role", "dimension, measure, date or key")
        if not _role_ok(role, cols_by[name].kind):
            raise SemanticError("role_mismatch", "the role does not fit the column", entity=key, column=name[:60], role=role)
        cols.append({
            "name": name, "role": role,
            "label": _text(c.get("label"), f"{f}.columns[{j}].label", MAX_LABEL),
            "hidden": bool(c.get("hidden", False)),
        })
    return {
        "key": key,
        "label": _text(e.get("label"), f"{f}.label", MAX_LABEL) or key,
        "data_source_id": ds,
        "columns": cols,
    }


def _rel(raw: Any, i: int, ents: dict[str, dict], kinds: dict[str, dict[str, str]]) -> dict[str, Any]:
    f = f"relationships[{i}]"
    r = _obj(raw, f, _REL)
    rid = _key(r.get("id"), f"{f}.id")
    out: dict[str, Any] = {"id": rid}
    for side in ("from", "to"):
        ent, col = r.get(f"{side}_entity"), r.get(f"{side}_column")
        if not isinstance(ent, str) or ent not in ents:
            raise SemanticError("relationship_invalid", "unknown entity", id=rid)
        if not isinstance(col, str) or col not in kinds[ent]:
            raise SemanticError("column_unknown", "unknown column", entity=ent, column=str(col)[:60])
        out[f"{side}_entity"], out[f"{side}_column"] = ent, col
    if out["from_entity"] == out["to_entity"]:
        raise SemanticError("relationship_invalid", "an entity cannot relate to itself", id=rid)
    card = r.get("cardinality")
    if card not in CARDINALITIES:
        raise invalid(f"{f}.cardinality", "many_to_one, one_to_many or one_to_one")
    ka, kb = kinds[out["from_entity"]][out["from_column"]], kinds[out["to_entity"]][out["to_column"]]
    if ka != kb or ka in ("datetime", "boolean"):
        raise SemanticError("relationship_invalid", "the key columns are not the same kind", id=rid)
    out["cardinality"] = card
    out["active"] = bool(r.get("active", True))
    out["label"] = _text(r.get("label"), f"{f}.label", MAX_LABEL)
    return out


def _filters(raw: Any, f: str, cols: dict[str, Column]) -> list[dict]:
    items = _list(raw, f, dsl.MAX_FILTERS)
    out = []
    for i, it in enumerate(items):
        try:
            out.append(dsl._filter(it, f"{f}[{i}]", cols))
        except dsl.PlanError as exc:
            if exc.kind == "unknown_column":
                raise SemanticError("column_unknown", "unknown column", entity="", column=str(exc.params.get("column", ""))[:60]) from exc
            raise invalid(str(exc.params.get("path", f))) from exc
    return out


def _measure(
    raw: Any, i: int, ents: dict[str, dict], schemas: dict[str, list[Column]], catalogs: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    f = f"measures[{i}]"
    m = _obj(raw, f, _MEASURE)
    key = _key(m.get("key"), f"{f}.key")
    kind = m.get("kind")
    if kind not in MEASURE_KINDS:
        raise invalid(f"{f}.kind", "aggregate, formula or metric")
    unit = m.get("unit") or "other"
    if unit not in UNITS:
        raise invalid(f"{f}.unit", "money, count, percent or other")
    cur = m.get("currency")
    if cur not in (None, ""):
        if not isinstance(cur, str) or not re.fullmatch(r"[A-Za-z]{3}", cur.strip()) or unit != "money":
            raise invalid(f"{f}.currency", "a 3-letter code, only for money")
        cur = cur.strip().upper()
    dec = m.get("decimals")
    if dec is not None and (not isinstance(dec, int) or isinstance(dec, bool) or not 0 <= dec <= 6):
        raise invalid(f"{f}.decimals", "0 to 6")
    out: dict[str, Any] = {
        "key": key, "label": _text(m.get("label"), f"{f}.label", MAX_LABEL) or key,
        "description": _text(m.get("description"), f"{f}.description", 400),
        "unit": unit, "currency": cur or None, "decimals": dec, "kind": kind,
        "entity": None, "agg": None, "expression": None, "column": None,
        "filters": [], "metric": None, "formula": None,
    }
    if kind == "formula":
        text = m.get("formula")
        try:
            formula.parse(text)  # type: ignore[arg-type]
        except formula.MeasureFormulaError as exc:
            raise SemanticError("formula_invalid", str(exc), measure=key, reason=exc.kind) from exc
        out["formula"] = text.strip()  # type: ignore[union-attr]
        return out
    ent = m.get("entity")
    if not isinstance(ent, str) or ent not in ents:
        raise invalid(f"{f}.entity", "choose an entity")
    out["entity"] = ent
    cols = {c.name: c for c in schemas[ents[ent]["data_source_id"]]}
    kinds = _kinds_of(list(cols.values()))
    if kind == "metric":
        slug = m.get("metric")
        cat = catalogs.get(ents[ent]["data_source_id"], {})
        if not isinstance(slug, str) or slug not in cat:
            raise SemanticError("metric_not_approved", "not an approved metric of this data source", slug=str(slug)[:48])
        out["metric"] = slug
        return out
    agg = m.get("agg")
    if agg not in AGGS:
        raise invalid(f"{f}.agg", "sum, count, count_distinct, avg, min or max")
    out["agg"] = agg
    if agg in ("sum", "avg", "min", "max"):
        try:
            tree = expr.check(m.get("expression"), kinds)  # type: ignore[arg-type]
        except expr.ExprError as exc:
            if exc.kind == "unknown_column":
                raise SemanticError("column_unknown", "unknown column", entity=ent, column=str(exc.params.get("column", ""))[:60]) from exc
            raise SemanticError("formula_invalid", str(exc), measure=key, reason=exc.kind) from exc
        out["expression"] = expr.to_text(tree)
    elif agg == "count_distinct":
        c = m.get("column")
        if not isinstance(c, str) or c not in cols:
            raise SemanticError("column_unknown", "unknown column", entity=ent, column=str(c)[:60])
        out["column"] = c
    out["filters"] = _filters(m.get("filters"), f"{f}.filters", cols)
    return out


def _hier(raw: Any, i: int, ents: dict[str, dict], kinds: dict[str, dict[str, str]]) -> dict[str, Any]:
    f = f"hierarchies[{i}]"
    h = _obj(raw, f, _HIER)
    key = _key(h.get("key"), f"{f}.key")
    ent = h.get("entity")
    if not isinstance(ent, str) or ent not in ents:
        raise invalid(f"{f}.entity", "choose an entity")
    hk = h.get("kind")
    out: dict[str, Any] = {
        "key": key, "label": _text(h.get("label"), f"{f}.label", MAX_LABEL) or key,
        "entity": ent, "kind": hk, "column": None, "levels": [],
    }
    lv = _list(h.get("levels"), f"{f}.levels", 8)
    if hk == "date":
        col = h.get("column")
        if not isinstance(col, str) or kinds[ent].get(col) != "datetime":
            raise invalid(f"{f}.column", "a date column of the entity")
        if not lv or any(x not in LEVELS for x in lv) or lv != [x for x in LEVELS if x in lv]:
            raise invalid(f"{f}.levels", "year, quarter, month, day in that order")
        out["column"], out["levels"] = col, lv
    elif hk == "columns":
        if len(lv) < 2 or len(set(lv)) != len(lv):
            raise invalid(f"{f}.levels", "at least two different columns")
        for c in lv:
            if not isinstance(c, str) or c not in kinds[ent]:
                raise SemanticError("column_unknown", "unknown column", entity=ent, column=str(c)[:60])
        out["levels"] = lv
    else:
        raise invalid(f"{f}.kind", "date or columns")
    return out


def _check_formulas(measures: list[dict[str, Any]]) -> None:
    by = {m["key"]: m for m in measures}
    state: dict[str, int] = {}

    def visit(k: str, chain: list[str]) -> None:
        state[k] = 1
        m = by[k]
        if m["kind"] == "formula":
            for r in formula.refs_of(formula.parse(m["formula"])):
                if r not in by:
                    raise SemanticError("formula_invalid", "unknown measure", measure=k, reason="unknown_measure")
                if state.get(r) == 1:
                    raise SemanticError("measure_cycle", "a measure refers to itself", chain=" > ".join(chain + [r])[:200])
                if state.get(r) is None:
                    visit(r, chain + [r])
        state[k] = 2

    for k in by:
        if state.get(k) is None:
            visit(k, [k])


def normalise_spec(
    raw: Any, schemas: dict[str, list[Column]], catalogs: dict[str, dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Canonical spec. ``schemas``: data source id -> columns; ``catalogs``: data source id -> approved metrics."""
    top = _obj(raw, "spec", _TOP)
    ents_raw = _list(top.get("entities"), "entities", MAX_ENTITIES)
    if not ents_raw:
        raise invalid("entities", "add at least one entity")
    ents_list = [_entity(e, i, schemas) for i, e in enumerate(ents_raw)]
    keys = [e["key"] for e in ents_list]
    if len(set(keys)) != len(keys):
        raise invalid("entities", "two entities share a key")
    ents = {e["key"]: e for e in ents_list}
    kinds = {e["key"]: {c.name: c.kind for c in schemas[e["data_source_id"]]} for e in ents_list}
    rels = [_rel(r, i, ents, kinds) for i, r in enumerate(_list(top.get("relationships"), "relationships", MAX_RELATIONSHIPS))]
    if len({r["id"] for r in rels}) != len(rels):
        raise invalid("relationships", "two relationships share an id")
    measures = [
        _measure(m, i, ents, schemas, catalogs or {})
        for i, m in enumerate(_list(top.get("measures"), "measures", MAX_MEASURES))
    ]
    if len({m["key"] for m in measures}) != len(measures):
        raise invalid("measures", "two measures share a key")
    hiers = [_hier(h, i, ents, kinds) for i, h in enumerate(_list(top.get("hierarchies"), "hierarchies", MAX_HIERARCHIES))]
    if len({h["key"] for h in hiers}) != len(hiers):
        raise invalid("hierarchies", "two hierarchies share a key")
    out = {"entities": ents_list, "relationships": rels, "measures": measures, "hierarchies": hiers}
    _check_graph(out)
    _check_formulas(measures)
    return out


def static_schema() -> dict[str, Any]:
    """Vocabulary the editor offers (no data needed)."""
    return {
        "roles": list(ROLES),
        "aggregations": list(AGGS),
        "cardinalities": list(CARDINALITIES),
        "units": list(UNITS),
        "levels": list(LEVELS),
        "measure_kinds": list(MEASURE_KINDS),
        "functions": {"plain": sorted(formula.PLAIN_FUNCS), "time": sorted(formula.TIME_FUNCS)},
        "caps": {
            "entities": MAX_ENTITIES, "columns": MAX_COLUMNS, "relationships": MAX_RELATIONSHIPS,
            "measures": MAX_MEASURES, "hierarchies": MAX_HIERARCHIES,
            "formula_chars": formula.MAX_CHARS,
        },
    }
