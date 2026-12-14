"""The reference syntax of a SQL model, and the DAG built from it.

A model is a plain SELECT. Four double-bracket tokens say what it reads::

    [[model:orders_clean]]            another model of the workspace
    [[data:Shopify orders]]           a dataset (data source) by name or id
    [[table:Warehouse/public.orders]] a table of a connection, read where it lives
    [[var:start]]                     a value of the run (a backfill partition sets start / end)

Everything here is pure (no database, no engine): parsing, dependency extraction, ordering and
the literal rules for variables, so it is unit tested on its own.
"""

from __future__ import annotations

import re
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any

TOKEN = re.compile(r"\[\[\s*(model|data|table|var)\s*:\s*([^\]\[]{1,200}?)\s*\]\]")
NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
VAR_NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
MAX_SQL_CHARS = 20_000
KINDS = ("model", "data", "table", "var")

#: Words that end a table reference (the next word is then not an alias).
_NOT_ALIAS = frozenset(
    {
        "where", "join", "inner", "left", "right", "full", "cross", "natural", "on", "using", "group",
        "order", "limit", "offset", "union", "intersect", "except", "having", "window", "qualify",
        "fetch", "for", "select", "from", "lateral", "tablesample", "pivot", "unpivot",
    }
)
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?)?$")
_NUMBER = re.compile(r"^-?\d{1,18}(\.\d{1,12})?$")
_PLAIN = re.compile(r"^[A-Za-z0-9_\-:. ]{0,80}$")
_TABLE_PART = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*(\.[A-Za-z_][A-Za-z0-9_$]*){0,2}")


@dataclass(frozen=True)
class Ref:
    kind: str
    target: str
    start: int
    end: int


class RefError(ValueError):
    """A malformed or unknown reference; ``code`` is a stable error code."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.params = params


def parse_refs(sql: str) -> list[Ref]:
    return [Ref(m.group(1), m.group(2).strip(), m.start(), m.end()) for m in TOKEN.finditer(sql or "")]


def dependencies(sql: str) -> dict[str, list[str]]:
    """What the SQL reads, in order of first use: ``{models, data, tables, vars}``."""
    out: dict[str, list[str]] = {"models": [], "data": [], "tables": [], "vars": []}
    key = {"model": "models", "data": "data", "table": "tables", "var": "vars"}
    for r in parse_refs(sql):
        bucket = out[key[r.kind]]
        if r.target not in bucket:
            bucket.append(r.target)
    return out


def split_table(target: str) -> tuple[str, str]:
    """``"Warehouse/public.orders"`` -> ``("Warehouse", "public.orders")``."""
    msg = "a table reference looks like [[table:Connection/schema.table]]"
    if "/" not in target:
        raise RefError("transform_ref_invalid", msg, ref=target)
    conn, table = target.rsplit("/", 1)
    conn, table = conn.strip(), table.strip()
    if not conn or not _TABLE_PART.fullmatch(table):
        raise RefError("transform_ref_invalid", msg, ref=target)
    return conn, table


def check_syntax(sql: str) -> None:
    """Reject text the layer will not compile (size, bad references, unclosed brackets)."""
    if not isinstance(sql, str) or not sql.strip():
        raise RefError("transform_sql_empty", "the model has no SQL")
    if len(sql) > MAX_SQL_CHARS:
        raise RefError("transform_sql_too_long", "the SQL is too long", limit=MAX_SQL_CHARS)
    for r in parse_refs(sql):
        if r.kind == "model" and not NAME.fullmatch(r.target):
            raise RefError("transform_ref_invalid", "a model name uses lowercase letters, digits and _", ref=r.target)
        if r.kind == "var" and not VAR_NAME.fullmatch(r.target):
            raise RefError("transform_ref_invalid", "a variable name uses lowercase letters, digits and _", ref=r.target)
        if r.kind == "table":
            split_table(r.target)
    rest = TOKEN.sub("", sql)
    if re.search(r"\[\[\s*(model|data|table|var)\b", rest):
        raise RefError("transform_ref_invalid", "a reference is not closed with ]]", ref="[[")


def literal(value: Any) -> str:
    """A SQL literal for a run variable: a number, a date or a short plain string. Nothing else."""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return repr(value)
    text = str(value)
    if _NUMBER.fullmatch(text):
        return text
    if _DATE.fullmatch(text) or _PLAIN.fullmatch(text):
        return "'" + text.replace("'", "''") + "'"
    raise RefError("transform_var_invalid", "a variable may hold a number, a date or a short plain text", value=text[:40])


def sql_literal(value: Any) -> str:
    """A literal for a value read from data (the incremental watermark)."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return repr(value)
    text = str(value)
    if len(text) > 80 or any(ord(ch) < 32 for ch in text):
        raise RefError("transform_var_invalid", "the stored maximum is not a plain value", value=text[:40])
    return "'" + text.replace("'", "''") + "'"


def substitute(
    sql: str,
    mapping: dict[tuple[str, str], str],
    variables: dict[str, Any],
    *,
    quote: str = '"',
    as_kw: str = " AS ",
) -> str:
    """Replace every token: model / data / table by ``mapping[(kind, target)]``, vars by literals.

    A table token replaced by a subquery gets its own name as alias when the SQL gives none.
    """

    def one(m: re.Match[str]) -> str:
        kind, target = m.group(1), m.group(2).strip()
        if kind == "var":
            if target not in variables or variables[target] is None:
                raise RefError("transform_var_missing", "a variable has no value", var=target)
            return literal(variables[target])
        try:
            return mapping[(kind, target)]
        except KeyError as exc:
            raise RefError("transform_ref_unknown", "unknown reference", ref=target) from exc

    out: list[str] = []
    pos = 0
    for m in TOKEN.finditer(sql):
        out.append(sql[pos : m.start()])
        text = one(m)
        if m.group(1) in ("model", "data", "table") and text.startswith("("):
            word = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)", sql[m.end() :])
            if word is None or word.group(1).lower() in _NOT_ALIAS:
                text += as_kw + _alias(m.group(2).strip(), quote)
        out.append(text)
        pos = m.end()
    out.append(sql[pos:])
    return "".join(out)


def _alias(target: str, quote: str = '"') -> str:
    base = re.sub(r"[^a-z0-9_]+", "_", target.lower().rsplit("/", 1)[-1]).strip("_") or "t"
    close = "]" if quote == "[" else quote
    return f"{quote}t_{base[:40]}{close}"


# ------------------------------------------------------------------ the DAG


def build_dag(models: dict[str, list[str]]) -> dict[str, Any]:
    """Order models by their ``[[model:...]]`` references.

    ``models`` maps a name to the model names it reads. Returns ``{order, layers, edges,
    missing}`` or raises :class:`RefError` (``transform_cycle``) naming models in a cycle.
    """
    missing = sorted({d for deps in models.values() for d in deps if d not in models})
    indeg = {n: 0 for n in models}
    children: dict[str, list[str]] = defaultdict(list)
    edges: list[tuple[str, str]] = []
    for name, deps in models.items():
        for d in dict.fromkeys(deps):
            if d in models:
                indeg[name] += 1
                children[d].append(name)
                edges.append((d, name))
    queue = deque(sorted(n for n, k in indeg.items() if k == 0))
    order: list[str] = []
    layer_of: dict[str, int] = {}
    while queue:
        n = queue.popleft()
        order.append(n)
        layer_of.setdefault(n, 0)
        for c in sorted(children[n]):
            layer_of[c] = max(layer_of.get(c, 0), layer_of[n] + 1)
            indeg[c] -= 1
            if indeg[c] == 0:
                queue.append(c)
    if len(order) != len(models):
        stuck = sorted(n for n, k in indeg.items() if k > 0)
        raise RefError("transform_cycle", "the models read each other in a circle", models=", ".join(stuck[:6]))
    layers: list[list[str]] = []
    for n in order:
        while len(layers) <= layer_of[n]:
            layers.append([])
        layers[layer_of[n]].append(n)
    return {"order": order, "layers": layers, "edges": edges, "missing": missing}


def closure(models: dict[str, list[str]], names: list[str], *, upstream: bool, downstream: bool) -> list[str]:
    """``names`` plus what they read (``upstream``) and what reads them (``downstream``)."""
    keep = {n for n in names if n in models}
    parents = {n: [d for d in deps if d in models] for n, deps in models.items()}
    kids: dict[str, list[str]] = defaultdict(list)
    for n, ds in parents.items():
        for d in ds:
            kids[d].append(n)
    base = set(keep)
    for flag, graph in ((upstream, parents), (downstream, kids)):
        if not flag:
            continue
        stack = list(base)
        seen = set(base)
        while stack:
            cur = stack.pop()
            for nxt in graph.get(cur, []):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        keep |= seen
    return sorted(keep)
