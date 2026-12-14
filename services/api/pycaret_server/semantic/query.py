"""Run a query on a semantic model with pandas (pure: no database, no HTTP).

``resolve_query(spec, request, loader, ...)``: ``loader(entity_key)`` returns
``(frame, kinds, truncated)`` for an entity. Every number is an aggregate over one entity's
rows (its "fact"); dimensions and filters of other entities travel along the single
many-to-one path to it. A dimension that would need the opposite direction is refused (it
would repeat the fact's numbers), and so is a duplicated key on the one side.
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable

import numpy as np
import pandas as pd

from pycaret_server.ask_data import dsl
from pycaret_server.ask_data.dsl import Column
from pycaret_server.ask_data.executor import _filter_mask
from pycaret_server.metrics import expr
from pycaret_server.semantic import formula, timewin
from pycaret_server.semantic.spec import Edge, SemanticError, edges, find_paths, invalid

MAX_GROUPS = 200_000
MAX_PERIODS = 1500
MAX_RESULT_ROWS = 1000
MAX_REQ_MEASURES = 12
MAX_REQ_DIMS = 4
MAX_REQ_FILTERS = 10
ADDITIVE = ("sum", "count", "count_distinct")
_PANDAS_AGG = {"sum": "sum", "count": "count", "avg": "mean", "min": "min", "max": "max", "count_distinct": "nunique"}
_TIME_OPS = {"prev_period": ("shift", 1), "yoy": ("yoy",), "ytd": ("ytd",), "qtd": ("qtd",), "mtd": ("mtd",)}


Loader = Callable[[str], "tuple[pd.DataFrame, dict[str, str], bool]"]


def _leaf_key(leaf: dict[str, Any]) -> str:
    return json.dumps(leaf, sort_keys=True, default=str)


def _metric_node(m: Any, entity: str, leaves: dict[str, dict], chain: tuple) -> tuple:
    """A governed metric as leaves (a ratio is the safe division of two of them)."""

    def leaf(r: Any) -> tuple:
        s = r.spec
        spec = {
            "entity": entity, "agg": s["aggregation"], "expression": s.get("expression"),
            "column": s.get("column"), "filters": s.get("filters") or [], "chain": [list(c) for c in chain],
        }
        k = _leaf_key(spec)
        leaves.setdefault(k, spec)
        return ("leaf", k)

    if m.spec["aggregation"] == "ratio":
        return ("fn", "safe_div", [leaf(m.components[m.spec["numerator"]]), leaf(m.components[m.spec["denominator"]])])
    return leaf(m)


def _expand(
    node: tuple, by: dict[str, dict], catalogs: dict[str, dict], ents: dict[str, dict],
    leaves: dict[str, dict], chain: tuple, used_metrics: dict[str, Any], stack: tuple = (),
) -> tuple:
    kind = node[0]
    if kind == "num":
        return node
    if kind == "neg":
        return ("neg", _expand(node[1], by, catalogs, ents, leaves, chain, used_metrics, stack))
    if kind == "bin":
        return (
            "bin", node[1],
            _expand(node[2], by, catalogs, ents, leaves, chain, used_metrics, stack),
            _expand(node[3], by, catalogs, ents, leaves, chain, used_metrics, stack),
        )
    if kind == "ref":
        key = node[1]
        m = by[key]
        if m["kind"] == "formula":
            return _expand(formula.parse(m["formula"]), by, catalogs, ents, leaves, chain, used_metrics, stack + (key,))
        if m["kind"] == "metric":
            ds = ents[m["entity"]]["data_source_id"]
            r = catalogs.get(ds, {}).get(m["metric"])
            if r is None:
                raise SemanticError("metric_unavailable", "the governed metric is no longer approved", slug=m["metric"][:48])
            used_metrics[r.slug] = r.info()
            return _metric_node(r, m["entity"], leaves, chain)
        spec = {
            "entity": m["entity"], "agg": m["agg"], "expression": m["expression"], "column": m["column"],
            "filters": m["filters"], "chain": [list(c) for c in chain],
        }
        k = _leaf_key(spec)
        leaves.setdefault(k, spec)
        return ("leaf", k)
    # fn
    name, args = node[1], node[2]
    rec = lambda a, c=chain: _expand(a, by, catalogs, ents, leaves, c, used_metrics, stack)  # noqa: E731
    if name in _TIME_OPS:
        return rec(args[0], chain + (_TIME_OPS[name],))
    if name == "rolling":
        return rec(args[0], chain + (("roll", int(args[1][1])),))
    if name == "rolling_avg":
        return ("rollavg", rec(args[0]), int(args[1][1]))
    if name in ("growth", "yoy_growth"):
        op = _TIME_OPS["prev_period" if name == "growth" else "yoy"]
        return ("bin", "-", ("fn", "safe_div", [rec(args[0]), rec(args[0], chain + (op,))]), ("num", 1.0))
    return ("fn", name, [rec(a) for a in args])


def _has_time(node: tuple) -> bool:
    if node[0] == "leaf":
        return False
    if node[0] == "rollavg":
        return True
    if node[0] == "neg":
        return _has_time(node[1])
    if node[0] == "bin":
        return _has_time(node[2]) or _has_time(node[3])
    if node[0] == "fn":
        return any(_has_time(a) for a in node[2])
    return False


def _leaf_ids(node: tuple, out: list[str]) -> None:
    if node[0] == "leaf":
        if node[1] not in out:
            out.append(node[1])
    elif node[0] == "rollavg":
        _leaf_ids(node[1], out)
    elif node[0] == "neg":
        _leaf_ids(node[1], out)
    elif node[0] == "bin":
        _leaf_ids(node[2], out)
        _leaf_ids(node[3], out)
    elif node[0] == "fn":
        for a in node[2]:
            _leaf_ids(a, out)


# --------------------------------------------------------------- request


def _request(spec: dict[str, Any], raw: Any, kinds: dict[str, dict[str, str]]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise invalid("request", "must be an object")
    extra = sorted(k for k in raw if k not in {"measures", "dimensions", "filters", "order", "limit", "use_relationships"})
    if extra:
        raise invalid(f"request.{extra[0][:40]}", "unknown field")
    by = {m["key"]: m for m in spec["measures"]}
    ms = raw.get("measures")
    if not isinstance(ms, list) or not ms or len(ms) > MAX_REQ_MEASURES or len(set(ms)) != len(ms):
        raise invalid("measures", f"1 to {MAX_REQ_MEASURES} different measures")
    for k in ms:
        if k not in by:
            raise invalid("measures", f"unknown measure {str(k)[:40]!r}")
    hier = {h["key"]: h for h in spec["hierarchies"]}
    dims: list[dict[str, Any]] = []
    rd = raw.get("dimensions") or []
    if not isinstance(rd, list) or len(rd) > MAX_REQ_DIMS:
        raise invalid("dimensions", f"at most {MAX_REQ_DIMS}")
    for i, d in enumerate(rd):
        if not isinstance(d, dict):
            raise invalid(f"dimensions[{i}]", "must be an object")
        if "hierarchy" in d:
            h = hier.get(d.get("hierarchy"))
            lv = d.get("level")
            if h is None or lv not in h["levels"]:
                raise invalid(f"dimensions[{i}]", "unknown hierarchy level")
            ent, col, level = h["entity"], (h["column"] if h["kind"] == "date" else lv), (lv if h["kind"] == "date" else None)
        else:
            ent, col, level = d.get("entity"), d.get("column"), d.get("level")
        if ent not in kinds or col not in kinds[ent]:
            raise SemanticError("column_unknown", "unknown column", entity=str(ent)[:40], column=str(col)[:60])
        is_date = kinds[ent][col] == "datetime"
        if is_date and level not in timewin_levels():
            raise invalid(f"dimensions[{i}].level", "a date column needs year, quarter, month or day")
        if not is_date and level is not None:
            raise invalid(f"dimensions[{i}].level", "only for date columns")
        key = f"{ent}.{col}" + (f"@{level}" if level else "")
        if any(x["key"] == key for x in dims):
            raise invalid(f"dimensions[{i}]", "listed twice")
        dims.append({"key": key, "entity": ent, "column": col, "level": level, "date": is_date})
    filters: list[dict[str, Any]] = []
    rf = raw.get("filters") or []
    if not isinstance(rf, list) or len(rf) > MAX_REQ_FILTERS:
        raise invalid("filters", f"at most {MAX_REQ_FILTERS}")
    for i, f in enumerate(rf):
        if not isinstance(f, dict) or f.get("entity") not in kinds:
            raise invalid(f"filters[{i}]", "choose an entity")
        cols = {n: Column(n, k) for n, k in kinds[f["entity"]].items()}
        try:
            nf = dsl._filter({k: v for k, v in f.items() if k != "entity"}, f"filters[{i}]", cols)
        except dsl.PlanError as exc:
            if exc.kind == "unknown_column":
                raise SemanticError("column_unknown", "unknown column", entity=f["entity"], column=str(exc.params.get("column", ""))[:60]) from exc
            raise invalid(str(exc.params.get("path", f"filters[{i}]"))) from exc
        filters.append({**nf, "entity": f["entity"]})
    limit = raw.get("limit", 500)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_RESULT_ROWS:
        raise invalid("limit", f"1 to {MAX_RESULT_ROWS}")
    order = raw.get("order") or []
    if not isinstance(order, list) or len(order) > 3:
        raise invalid("order", "at most 3")
    valid_by = set(ms) | {d["key"] for d in dims}
    ordn = []
    for i, o in enumerate(order):
        if not isinstance(o, dict) or o.get("by") not in valid_by or o.get("direction", "asc") not in ("asc", "desc"):
            raise invalid(f"order[{i}]", "by a requested measure or dimension, asc or desc")
        ordn.append({"by": o["by"], "direction": o.get("direction", "asc")})
    use = raw.get("use_relationships") or []
    rel_ids = {r["id"] for r in spec["relationships"]}
    if not isinstance(use, list) or any(u not in rel_ids for u in use):
        raise invalid("use_relationships", "unknown relationship")
    return {"measures": ms, "dimensions": dims, "filters": filters, "order": ordn, "limit": limit, "use": tuple(use)}


def timewin_levels() -> tuple[str, ...]:
    return ("year", "quarter", "month", "day")


# ------------------------------------------------------------------ run


class _Run:
    def __init__(self, spec: dict[str, Any], loader: Loader, catalogs: dict, max_touched: int, time_limit_s: float):
        self.spec, self.loader, self.catalogs = spec, loader, catalogs
        self.max_touched, self.time_limit = max_touched, time_limit_s
        self.t0 = time.monotonic()
        self.touched = 0
        self.frames: dict[str, tuple[pd.DataFrame, dict[str, str], bool]] = {}
        self.warnings: list[dict[str, Any]] = []

    def check(self) -> None:
        if time.monotonic() - self.t0 > self.time_limit:
            raise SemanticError("time", "the query took too long", seconds=int(self.time_limit))

    def touch(self, n: int) -> None:
        self.touched += int(n)
        if self.touched > self.max_touched:
            raise SemanticError("too_large", "the query touches too many rows", max=self.max_touched)
        self.check()

    def frame(self, ent: str) -> tuple[pd.DataFrame, dict[str, str]]:
        if ent not in self.frames:
            df, kinds, trunc = self.loader(ent)
            for c in next(e for e in self.spec["entities"] if e["key"] == ent)["columns"]:
                if c["name"] not in df.columns:
                    raise SemanticError("data_changed", "the data no longer has this column", entity=ent, column=c["name"][:60])
            self.frames[ent] = (df.reset_index(drop=True), kinds, trunc)
            if trunc:
                self.warnings.append({"code": "entity_truncated", "params": {"entity": ent}})
        df, kinds, _ = self.frames[ent]
        return df, kinds


def _values(df: pd.DataFrame, kinds: dict[str, str], leaf: dict[str, Any]) -> pd.Series:
    mask = pd.Series(True, index=df.index)
    for f in leaf["filters"]:
        mask &= _filter_mask(df, f, kinds)
    if leaf["agg"] == "count":
        return pd.Series(np.where(mask, 1.0, np.nan), index=df.index)
    if leaf["agg"] == "count_distinct":
        return df[leaf["column"]].where(mask)
    return expr.evaluate(expr.parse(leaf["expression"]), df).where(mask)


def _dim_series(work: pd.DataFrame, d: dict[str, Any], kinds: dict[str, dict[str, str]]) -> pd.Series:
    s = work[f"{d['entity']}.{d['column']}"]
    if d["date"]:
        return timewin.ordinals(s, d["level"])
    if kinds[d["entity"]][d["column"]] == "numeric":
        return s
    return s.astype(object).where(s.notna(), "(blank)").astype(str)


def _joined(
    run: _Run, ent: str, attrs: dict[str, set[str]], es: list[Edge]
) -> tuple[pd.DataFrame, dict[str, list[str]]]:
    """The entity's rows with the attribute columns of the others along their paths."""
    paths: dict[str, list[Edge]] = {}
    for t in attrs:
        if t == ent:
            continue
        found = find_paths(es, ent, t, 2)
        if len(found) > 1:
            raise SemanticError("ambiguous_path", "two different paths", source=ent, target=t)
        if not found:
            if find_paths(es, t, ent, 1):
                raise SemanticError("fanout_refused", "this would repeat the numbers", entity=ent, target=t)
            raise SemanticError("dimension_unreachable", "no relationship path", entity=ent, target=t)
        paths[t] = found[0]
    need: dict[str, set[str]] = {k: set(v) for k, v in attrs.items()}
    need.setdefault(ent, set())
    for p in paths.values():
        for e in p:
            need.setdefault(e.src, set()).add(e.src_col)
            need.setdefault(e.dst, set()).add(e.dst_col)
    base, _ = run.frame(ent)
    cols = sorted(need[ent])
    work = base[cols].rename(columns={c: f"{ent}.{c}" for c in cols}) if cols else pd.DataFrame(index=base.index)
    joined = {ent}
    for p in sorted(paths.values(), key=len):
        for e in p:
            if e.dst in joined:
                continue
            rdf, _ = run.frame(e.dst)
            rc = sorted(need[e.dst])
            right = rdf[rc].rename(columns={c: f"{e.dst}.{c}" for c in rc})
            rk = f"{e.dst}.{e.dst_col}"
            right = right[right[rk].notna()]
            dup = int(right[rk].duplicated().sum())
            if dup:
                raise SemanticError("key_not_unique", "the key repeats on the one side", entity=e.dst, column=e.dst_col[:60], duplicates=dup)
            run.touch(len(work) + len(right))
            try:
                work = work.merge(right, how="left", left_on=f"{e.src}.{e.src_col}", right_on=rk)
            except (ValueError, TypeError) as exc:
                raise SemanticError("relationship_invalid", "the key columns do not match", id=e.rel) from exc
            joined.add(e.dst)
    return work, {t: [e.rel for e in p] for t, p in paths.items()}


def _agg_table(g: pd.DataFrame, keys: list[str], agg: str) -> pd.DataFrame:
    out = g.groupby(keys, sort=False, dropna=True)["__v"].agg(_PANDAS_AGG[agg]).reset_index()
    return out.rename(columns={"__v": "v"})


def _dense_window(
    run: _Run, g: pd.DataFrame, others: list[str], axis: str, level: str, leaf: dict, grid: np.ndarray
) -> pd.DataFrame:
    lo, hi = timewin.windows(level, tuple(tuple(c) for c in leaf["chain"]), grid)
    n = len(grid)
    gmin = int(grid[0])
    outside = (hi < gmin) | (lo > gmin + n - 1)
    loc = np.clip(lo - gmin, 0, n - 1)
    hic = np.clip(hi - gmin, 0, n - 1)
    agg = leaf["agg"]
    run.touch(len(g))
    if agg == "count_distinct":
        d = g[others + [axis, "__v"]].dropna(subset=["__v", axis]).drop_duplicates().sort_values(axis)
        ax = d[axis].to_numpy()
        parts = []
        for j, p in enumerate(grid):
            a, b = np.searchsorted(ax, lo[j], "left"), np.searchsorted(ax, hi[j], "right")
            sl = d.iloc[a:b]
            run.touch(len(sl))
            if len(sl):
                t = sl.groupby(others, sort=False)["__v"].nunique().reset_index().rename(columns={"__v": "v"})
                t[axis] = int(p)
                parts.append(t)
        if not parts:
            return pd.DataFrame({**{c: [] for c in others}, axis: [], "v": []})
        return pd.concat(parts, ignore_index=True)
    comps = ["sum", "count"] if agg == "avg" else [_PANDAS_AGG[agg]]
    base = g.groupby(others + [axis], sort=False)["__v"].agg(comps).reset_index()
    base["__g"] = base.groupby(others, sort=False).ngroup()
    ng = int(base["__g"].max()) + 1 if len(base) else 0
    if ng * n > MAX_GROUPS * 5:
        raise SemanticError("too_large", "too many groups and periods", max=MAX_GROUPS)
    keyframe = base.drop_duplicates("__g").sort_values("__g")[others].reset_index(drop=True)
    pos = (base[axis].to_numpy() - gmin).astype(int)
    gid = base["__g"].to_numpy()

    def cube(col: str, fill: float) -> np.ndarray:
        arr = np.full((ng, n), fill)
        arr[gid, pos] = base[col].to_numpy(dtype=float)
        return arr

    def window_sum(arr: np.ndarray) -> np.ndarray:
        cs = np.concatenate([np.zeros((ng, 1)), np.cumsum(arr, axis=1)], axis=1)
        return cs[:, hic + 1] - cs[:, loc]

    if agg in ("sum", "count"):
        res = window_sum(cube(comps[0], 0.0))
    elif agg == "avg":
        s, c = window_sum(cube("sum", 0.0)), window_sum(cube("count", 0.0))
        with np.errstate(divide="ignore", invalid="ignore"):
            res = np.where(c > 0, s / np.where(c > 0, c, 1), np.nan)
    else:
        arr = cube(comps[0], np.nan)
        fn = np.fmin if agg == "min" else np.fmax
        res = np.full((ng, n), np.nan)
        for j in range(n):
            res[:, j] = fn.reduce(arr[:, loc[j] : hic[j] + 1], axis=1)
    res[:, outside] = np.nan
    out = keyframe.loc[keyframe.index.repeat(n)].reset_index(drop=True)
    out[axis] = np.tile(grid, ng)
    out["v"] = res.ravel()
    return out


def _num(v: Any) -> Any:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return int(f) if f.is_integer() and abs(f) < 1e15 else f


def _evaluate(node: tuple, m: pd.DataFrame, cols: dict[str, str], others: list[str]) -> Any:
    k = node[0]
    S = lambda x: x if isinstance(x, pd.Series) else pd.Series(x, index=m.index, dtype="float64")  # noqa: E731
    if k == "num":
        return node[1]
    if k == "leaf":
        return m[cols[node[1]]]
    if k == "neg":
        return -_evaluate(node[1], m, cols, others)
    if k == "rollavg":
        x = S(_evaluate(node[1], m, cols, others))
        return x.groupby([m[c] for c in others], sort=False).transform(
            lambda s: s.rolling(node[2], min_periods=1).mean()
        )
    if k == "bin":
        a, b = _evaluate(node[2], m, cols, others), _evaluate(node[3], m, cols, others)
        if node[1] == "+":
            return a + b
        if node[1] == "-":
            return a - b
        if node[1] == "*":
            return a * b
        return S(a) / S(b).where(S(b) != 0)
    name, args = node[1], [_evaluate(a, m, cols, others) for a in node[2]]
    if name == "abs":
        return S(args[0]).abs()
    if name == "round":
        return S(args[0]).round(int(args[1]) if len(args) > 1 else 0)
    if name == "coalesce":
        return S(args[0]).fillna(S(args[1]))
    if name == "min":
        return pd.Series(np.fmin(S(args[0]), S(args[1])), index=m.index)
    if name == "max":
        return pd.Series(np.fmax(S(args[0]), S(args[1])), index=m.index)
    return S(args[0]) / S(args[1]).where(S(args[1]) != 0)  # safe_div


def resolve_query(
    spec: dict[str, Any],
    request: Any,
    loader: Loader,
    *,
    catalogs: dict[str, dict[str, Any]] | None = None,
    max_touched: int = 20_000_000,
    time_limit_s: float = 20.0,
) -> dict[str, Any]:
    catalogs = catalogs or {}
    ents = {e["key"]: e for e in spec["entities"]}
    kinds: dict[str, dict[str, str]] = {}
    run = _Run(spec, loader, catalogs, max_touched, time_limit_s)
    for ek in ents:
        _, k = run.frame(ek)
        kinds[ek] = {c["name"]: k[c["name"]] for c in ents[ek]["columns"]}
    req = _request(spec, request, kinds)
    by = {m["key"]: m for m in spec["measures"]}
    leaves: dict[str, dict] = {}
    used_metrics: dict[str, Any] = {}
    trees = {k: _expand(("ref", k), by, catalogs, ents, leaves, (), used_metrics) for k in req["measures"]}
    dims = req["dimensions"]
    ti = any(_has_time(t) for t in trees.values()) or any(l["chain"] for l in leaves.values())
    date_dims = [d for d in dims if d["date"]]
    axis_dim = None
    if ti:
        if len(date_dims) != 1:
            raise SemanticError("time_axis_required", "choose exactly one date dimension with a period")
        axis_dim = date_dims[0]
    keys = {d["key"]: f"k{i}" for i, d in enumerate(dims)}
    axis = keys[axis_dim["key"]] if axis_dim else None
    others = [keys[d["key"]] for d in dims if d is not axis_dim]
    # Filters on a date column that is also a period dimension select whole periods after the calculation.
    post, pre = [], []
    for f in req["filters"]:
        match = next((d for d in date_dims if d["entity"] == f["entity"] and d["column"] == f["column"]), None)
        if match is not None and (axis_dim is None or match is axis_dim):
            post.append((f, match))
        else:
            pre.append(f)
    es = edges(spec, req["use"])
    # Per leaf entity: attribute columns, joined once.
    attrs_by: dict[str, dict[str, set[str]]] = {}
    for lf in leaves.values():
        a = attrs_by.setdefault(lf["entity"], {})
        for d in dims:
            a.setdefault(d["entity"], set()).add(d["column"])
        for f in pre:
            a.setdefault(f["entity"], set()).add(f["column"])
    explain_paths: dict[str, Any] = {}
    work_by: dict[str, pd.DataFrame] = {}
    for ent, a in attrs_by.items():
        work_by[ent], explain_paths[ent] = _joined(run, ent, a, es)
        run.check()
    # Pass 1: grouped frames per leaf and the period axis.
    prepared: dict[str, pd.DataFrame] = {}
    gmin = gmax = None
    kind_map = {f"{e}.{c}": k for e, ks in kinds.items() for c, k in ks.items()}
    for lid, lf in leaves.items():
        base, bk = run.frame(lf["entity"])
        v = _values(base, bk, lf)
        w = work_by[lf["entity"]]
        g = pd.DataFrame({"__v": v.to_numpy()})
        for d in dims:
            g[keys[d["key"]]] = _dim_series(w, d, kinds).to_numpy()
        mask = pd.Series(True, index=g.index)
        for f in pre:
            col = f"{f['entity']}.{f['column']}"
            mask &= _filter_mask(w, {**f, "column": col}, kind_map)
        g = g[mask.to_numpy()].copy()
        if not dims:
            g["__o"] = 0
        elif ti and not others:
            g["__o"] = 0
        prepared[lid] = g
        if axis and len(g):
            lo_, hi_ = g[axis].min(), g[axis].max()
            if pd.notna(lo_):
                gmin = lo_ if gmin is None else min(gmin, lo_)
                gmax = hi_ if gmax is None else max(gmax, hi_)
        run.check()
    dk = [keys[d["key"]] for d in dims]
    okeys = others or ["__o"]
    all_keys = okeys + [axis] if ti else (dk or ["__o"])
    grid = None
    if ti:
        if gmin is None:
            grid = np.array([], dtype="int64")
        else:
            grid = np.arange(int(gmin), int(gmax) + 1, dtype="int64")
        if len(grid) > MAX_PERIODS:
            raise SemanticError("too_large", "too many periods", max=MAX_PERIODS)
    # Pass 2: leaf tables.
    tables: dict[str, pd.DataFrame] = {}
    for i, (lid, lf) in enumerate(leaves.items()):
        g = prepared[lid]
        if ti:
            if len(grid) == 0:
                t = pd.DataFrame({**{c: [] for c in all_keys}, "v": []})
            else:
                t = _dense_window(run, g, okeys, axis, axis_dim["level"], lf, grid)
        else:
            t = _agg_table(g, all_keys, lf["agg"]) if len(g) else pd.DataFrame({**{c: [] for c in all_keys}, "v": []})
        if len(t) > MAX_GROUPS * 5:
            raise SemanticError("too_large", "too many groups", max=MAX_GROUPS)
        t = t.rename(columns={"v": f"L{i}"})
        t[f"_p{i}"] = True
        tables[lid] = t
        run.check()
    lid_col = {lid: f"L{i}" for i, lid in enumerate(leaves)}
    if tables:
        m = pd.concat([t[all_keys] for t in tables.values()], ignore_index=True).drop_duplicates()
        for i, (lid, t) in enumerate(tables.items()):
            m = m.merge(t, how="left", on=all_keys)
            if leaves[lid]["agg"] in ADDITIVE:
                miss = m[f"_p{i}"].isna()
                m.loc[miss, f"L{i}"] = 0.0
    else:
        m = pd.DataFrame(columns=all_keys)
    if len(m) > MAX_GROUPS:
        raise SemanticError("too_large", "too many groups", max=MAX_GROUPS)
    if ti and len(m):
        m = m.sort_values(okeys + [axis], kind="stable").reset_index(drop=True)
    for k in req["measures"]:
        val = _evaluate(trees[k], m, lid_col, okeys if ti else [])
        m[f"M_{k}"] = val if isinstance(val, pd.Series) else float(val)
    # Whole-period filters on the date dimension.
    for f, d in post:
        kcol = keys[d["key"]]
        uniq = {int(o): timewin.period_start(d["level"], int(o)) for o in m[kcol].dropna().unique()}
        starts = m[kcol].map(lambda o: uniq.get(int(o)) if pd.notna(o) else pd.NaT)
        tmp = pd.DataFrame({f["column"]: pd.to_datetime(starts)})
        m = m[_filter_mask(tmp, {k: v for k, v in f.items() if k != "entity"}, {f["column"]: "datetime"}).to_numpy()]
    # Order, limit.
    sort_cols, asc = [], []
    if req["order"]:
        for o in req["order"]:
            sort_cols.append(f"M_{o['by']}" if o["by"] in by else keys[o["by"]])
            asc.append(o["direction"] == "asc")
    elif ti and len(m):
        sort_cols, asc = okeys + [axis], [True] * (len(okeys) + 1)
    elif len(m):
        sort_cols = [f"M_{req['measures'][0]}"] + [keys[d["key"]] for d in dims]
        asc = [False] + [True] * len(dims)
    if sort_cols and len(m):
        m = m.sort_values(sort_cols, ascending=asc, kind="stable", na_position="last")
    total = len(m)
    m = m.head(req["limit"])
    columns = []
    for d in dims:
        columns.append({
            "key": d["key"], "label": f"{ents[d['entity']]['label']} / {d['column']}" + (f" ({d['level']})" if d["level"] else ""),
            "role": "date" if d["date"] else "dimension", "entity": d["entity"],
        })
    for k in req["measures"]:
        mm = by[k]
        columns.append({
            "key": k, "label": mm["label"], "role": "measure", "unit": mm["unit"],
            "currency": mm["currency"], "decimals": mm["decimals"], "entity": mm["entity"],
        })
    rows: list[list[Any]] = []
    for _, r in m.iterrows():
        row: list[Any] = []
        for d in dims:
            v = r[keys[d["key"]]]
            if d["date"]:
                row.append(timewin.label(d["level"], int(v)) if pd.notna(v) else None)
            elif isinstance(v, (np.integer, np.floating)):
                row.append(_num(v))
            else:
                row.append(None if v is None or (isinstance(v, float) and v != v) else str(v))
        for k in req["measures"]:
            row.append(_num(r[f"M_{k}"]))
        rows.append(row)
    return {
        "columns": columns,
        "rows": rows,
        "row_count": total,
        "truncated": total > req["limit"],
        "warnings": run.warnings,
        "explain": {
            "paths": explain_paths,
            "leaves": len(leaves),
            "time_axis": axis_dim["key"] if axis_dim else None,
            "windows": sorted({json.dumps(l["chain"]) for l in leaves.values() if l["chain"]}),
            "metrics": list(used_metrics.values()),
            "rows_touched": run.touched,
        },
    }
