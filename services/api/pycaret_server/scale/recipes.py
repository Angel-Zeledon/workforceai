"""Data-prep recipes on large data: the same recipe, run by DuckDB out of core.

A recipe whose inputs are large datasets (partitioned Parquet) is translated
step by step into DuckDB views over ``read_parquet`` of the parts, then
streamed (Arrow record batches) into a new partitioned dataset. DuckDB spills
to disk under its ``memory_limit`` (``scale_duckdb_memory_bytes``), so joins,
group-bys and sorts larger than memory finish instead of crashing.

The SQL is generated here from the *validated* recipe
(:func:`dataprep.recipe.validate_recipe`): identifiers are quoted, values are
literals, formulas go through the recipe's own parser and are translated node
by node. No user text reaches DuckDB as SQL.

Differences from the in-memory engine, stated where a user sees them:
``dedupe`` keeps one row per key, chosen deterministically: by the order of a
``sort`` step just before it, otherwise the row that sorts first (``keep="first"``)
or last (``"last"``) by all its columns, since a partitioned table has no row
order to follow; ``keep="none"`` is exact. As-of joins support ``backward``,
``forward`` and ``nearest`` with an optional ``tolerance_days``; a match farther
away than the tolerance counts as no match. ``pivot`` needs DuckDB's own pivot
(the column values become columns, capped at 200).
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from pycaret_server.scale.errors import ScaleError

_log = logging.getLogger("pycaret.scale")

_AGG = {
    "count": "COUNT",
    "sum": "SUM",
    "mean": "AVG",
    "min": "MIN",
    "max": "MAX",
    "median": "MEDIAN",
    "first": "FIRST",
    "last": "LAST",
}
_CMP = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
_DATE_PART = {
    "year": "year",
    "month": "month",
    "day": "day",
    "dayofyear": "doy",
    "quarter": "quarter",
    "hour": "hour",
}
MAX_PIVOT_COLUMNS = 200


def _settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


def _unsupported(op: str, reason: str) -> ScaleError:
    return ScaleError(
        "scale_recipe_op_unsupported",
        f"This step cannot run on large data: {reason}.",
        op=op,
        reason=reason,
    )


def q(name: str) -> str:
    if '"' in name or any(ord(c) < 32 for c in name):
        raise ScaleError(
            "scale_pushdown_invalid",
            "The filter or aggregation is not valid: a column name with a double quote cannot be "
            "used here.",
            reason="a column name with a double quote cannot be used here",
        )
    return f'"{name}"'


def lit(v: Any) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return repr(v) if isinstance(v, float) else str(int(v))
    text = str(v)
    if any(ord(c) < 32 for c in text):
        raise ScaleError(
            "scale_pushdown_value_unsupported",
            "A filter value with a backslash or a control character cannot be sent to the "
            "database.",
        )
    return "'" + text.replace("'", "''") + "'"


# ------------------------------------------------------------------ formulas


def expr_sql(node: Any) -> str:
    """A recipe formula AST (``dataprep.expr``) as DuckDB SQL."""
    from pycaret_server.dataprep import expr as E

    if isinstance(node, E.Num):
        return repr(float(node.value))
    if isinstance(node, E.Str):
        return lit(node.value)
    if isinstance(node, E.Bool):
        return "TRUE" if node.value else "FALSE"
    if isinstance(node, E.Null):
        return "NULL"
    if isinstance(node, E.Col):
        return q(node.name)
    if isinstance(node, E.Unary):
        x = expr_sql(node.x)
        return f"(NOT {x})" if node.op == "not" else f"(-{x})"
    if isinstance(node, E.Binary):
        a, b = expr_sql(node.left), expr_sql(node.right)
        op = node.op
        if op in ("and", "or"):
            return f"({a} {op.upper()} {b})"
        if op == "==":
            return f"({a} = {b})"
        if op in ("!=", "<>"):
            return f"({a} <> {b})"
        if op == "^":
            return f"power(CAST({a} AS DOUBLE), {b})"
        if op == "/":
            return f"(CAST({a} AS DOUBLE) / {b})"
        if op == "%":
            return f"fmod(CAST({a} AS DOUBLE), {b})"
        return f"({a} {op} {b})"
    if isinstance(node, E.Call):
        return _call(node.name, [expr_sql(x) for x in node.args])
    raise _unsupported("compute", "this formula")


def _ts(x: str) -> str:
    return f"TRY_CAST({x} AS TIMESTAMP)"


def _txt(x: str) -> str:
    return f"CAST({x} AS VARCHAR)"


def _call(fn: str, a: list[str]) -> str:
    if fn == "if":
        return f"(CASE WHEN {a[0]} THEN {a[1]} ELSE {a[2]} END)"
    if fn in ("coalesce", "least", "greatest"):
        return f"{fn.upper()}({', '.join(a)})"
    if fn == "isnull":
        return f"({a[0]} IS NULL)"
    if fn == "notnull":
        return f"({a[0]} IS NOT NULL)"
    if fn == "isin":
        return f"({a[0]} IN ({', '.join(a[1:])}))"
    if fn in ("abs", "floor", "ceil", "sqrt"):
        return f"{fn}(CAST({a[0]} AS DOUBLE))"
    if fn == "log":
        return f"ln(CAST({a[0]} AS DOUBLE))"
    if fn == "round":
        return f"round(CAST({a[0]} AS DOUBLE), {a[1] if len(a) > 1 else '0'})"
    if fn in _DATE_PART:
        return f"CAST(date_part('{_DATE_PART[fn]}', {_ts(a[0])}) AS DOUBLE)"
    if fn == "dayofweek":  # Monday = 0, as pandas
        return f"CAST(date_part('isodow', {_ts(a[0])}) - 1 AS DOUBLE)"
    if fn == "days_between":
        return f"(epoch({_ts(a[1])}) - epoch({_ts(a[0])})) / 86400.0"
    if fn in ("lower", "upper", "trim"):
        return f"{fn}({_txt(a[0])})"
    if fn == "len":
        return f"CAST(length({_txt(a[0])}) AS DOUBLE)"
    if fn == "contains":
        return f"contains({_txt(a[0])}, {_txt(a[1])})"
    if fn == "startswith":
        return f"starts_with({_txt(a[0])}, {_txt(a[1])})"
    if fn == "endswith":
        return f"ends_with({_txt(a[0])}, {_txt(a[1])})"
    if fn == "concat":
        return "concat(" + ", ".join(_txt(x) for x in a) + ")"
    if fn == "replace":
        return f"replace({_txt(a[0])}, {_txt(a[1])}, {_txt(a[2])})"
    if fn == "to_number":
        return f"TRY_CAST({a[0]} AS DOUBLE)"
    if fn == "to_text":
        return _txt(a[0])
    if fn == "to_date":
        return _ts(a[0])
    raise _unsupported("compute", f"the function {fn}")


# ------------------------------------------------------------------ steps


def _condition(c: dict[str, Any]) -> str:
    col, op = q(c["column"]), c["operator"]
    if op == "is_null":
        return f"{col} IS NULL"
    if op == "not_null":
        return f"{col} IS NOT NULL"
    if op in ("in", "not_in"):
        vals = ", ".join(lit(v) for v in c["value"])
        return f"{col} {'NOT IN' if op == 'not_in' else 'IN'} ({vals})"
    v = c["value"]
    if op in _CMP:
        return f"{col} {_CMP[op]} {lit(v)}"
    text = _txt(col)
    if op == "contains":
        return f"contains({text}, {lit(str(v))})"
    if op == "not_contains":
        return f"NOT contains({text}, {lit(str(v))})"
    if op == "startswith":
        return f"starts_with({text}, {lit(str(v))})"
    if op == "endswith":
        return f"ends_with({text}, {lit(str(v))})"
    raise _unsupported("filter", f"the operator {op}")


def _order_sql(items: list[tuple[str, bool]]) -> str:
    return ", ".join(f"{q(c)} {'ASC' if asc else 'DESC'} NULLS LAST" for c, asc in items)


class _Builder:
    """Creates one temporary view per step and tracks each view's columns."""

    def __init__(self, con: Any) -> None:
        self.con = con
        self.cols: dict[str, list[str]] = {}
        #: view -> ORDER BY of the last ``sort`` it inherits (what ``dedupe`` follows).
        self.order: dict[str, list[tuple[str, bool]]] = {}

    def view(self, name: str, sql: str) -> None:
        self.con.execute(f"CREATE OR REPLACE TEMP VIEW {q(name)} AS {sql}")
        self.cols[name] = [str(r[0]) for r in self.con.execute(f"DESCRIBE {q(name)}").fetchall()]

    def _inherit(self, sid: str, src: str) -> None:
        """A view that keeps the rows of ``src`` (filter, compute, dedupe) keeps its sort order."""
        if src in self.order:
            self.order[sid] = self.order[src]

    def step(self, s: dict[str, Any]) -> None:
        op, src, sid = s["op"], s["source"], s["id"]
        S = q(src)
        cols = self.cols[src]
        if op == "filter":
            joiner = " AND " if s["mode"] == "all" else " OR "
            where = joiner.join(f"({_condition(c)})" for c in s["conditions"])
            self.view(sid, f"SELECT * FROM {S} WHERE {where}")
            self._inherit(sid, src)
        elif op == "select":
            if s["mode"] == "keep":
                self.view(sid, "SELECT " + ", ".join(q(c) for c in s["columns"]) + f" FROM {S}")
            else:
                keep = [c for c in cols if c not in set(s["columns"])]
                self.view(sid, "SELECT " + ", ".join(q(c) for c in keep) + f" FROM {S}")
        elif op == "rename":
            m = {r["from"]: r["to"] for r in s["renames"]}
            self.view(
                sid,
                "SELECT " + ", ".join(f"{q(c)} AS {q(m.get(c, c))}" for c in cols) + f" FROM {S}",
            )
        elif op == "group_by":
            parts = [q(k) for k in s["keys"]]
            for a in s["aggregations"]:
                name = a["as"] or ("row_count" if a["column"] == "*" else f"{a['fn']}_{a['column']}")
                inner = "*" if a["column"] == "*" else q(a["column"])
                if a["fn"] == "nunique":
                    expr = f"COUNT(DISTINCT {inner})"
                else:
                    expr = f"{_AGG[a['fn']]}({inner})"
                parts.append(f"{expr} AS {q(name)}")
            group = (" GROUP BY " + ", ".join(q(k) for k in s["keys"])) if s["keys"] else ""
            self.view(sid, "SELECT " + ", ".join(parts) + f" FROM {S}{group}")
        elif op == "compute":
            from pycaret_server.dataprep import expr as E

            sql = expr_sql(E.parse(s["expression"]))
            name = s["name"]
            if name in cols:
                if not s.get("overwrite"):
                    raise ScaleError(
                        "scale_recipe_op_unsupported",
                        f"This step cannot run on large data: the column {name} already exists.",
                        op="compute",
                        reason=f"the column {name} already exists",
                    )
                sel = ", ".join(f"{sql} AS {q(c)}" if c == name else q(c) for c in cols)
            else:
                sel = ", ".join([*(q(c) for c in cols), f"{sql} AS {q(name)}"])
            self.view(sid, f"SELECT {sel} FROM {S}")
            if name not in cols:  # overwriting a column may change a sort key
                self._inherit(sid, src)
        elif op == "sort":
            items = [(b["column"], bool(b["ascending"])) for b in s["by"]]
            self.view(sid, f"SELECT * FROM {S} ORDER BY {_order_sql(items)}")
            self.order[sid] = items
        elif op == "dedupe":
            keys = s["columns"] or cols
            part = ", ".join(q(c) for c in keys)
            if s["keep"] == "none":
                self.view(sid, f"SELECT * FROM {S} QUALIFY count(*) OVER (PARTITION BY {part}) = 1")
            else:
                # Deterministic: follow the sort just before, else all columns.
                inherited = self.order.get(src)
                if inherited:
                    flip = s["keep"] == "last"
                    items = [(c, asc != flip) for c, asc in inherited]
                else:
                    items = [(c, s["keep"] == "first") for c in cols]
                order = _order_sql(items)
                self.view(
                    sid,
                    f"SELECT * FROM {S} QUALIFY row_number() OVER "
                    f"(PARTITION BY {part} ORDER BY {order}) = 1",
                )
                self._inherit(sid, src)
        elif op == "sample":
            seed = int(s.get("seed") or 0)
            if "n" in s:
                spec = f"reservoir({int(s['n'])} ROWS) REPEATABLE ({seed})"
            else:
                spec = f"bernoulli({float(s['fraction']) * 100.0} PERCENT) REPEATABLE ({seed})"
            self.view(sid, f"SELECT * FROM {S} USING SAMPLE {spec}")
        elif op == "union":
            W = q(s["with"])
            origin = s.get("origin_column")
            if origin:
                a = f"SELECT *, {lit(src)} AS {q(origin)} FROM {S}"
                b = f"SELECT *, {lit(s['with'])} AS {q(origin)} FROM {W}"
            else:
                a, b = f"SELECT * FROM {S}", f"SELECT * FROM {W}"
            self.view(sid, f"{a} UNION ALL BY NAME {b}")
        elif op == "unpivot":
            ids = s["id_columns"]
            vals = s["value_columns"]
            base = f"(SELECT {', '.join(q(c) for c in [*ids, *vals])} FROM {S})" if ids else S
            self.view(
                sid,
                f"UNPIVOT {base} ON {', '.join(q(c) for c in vals)} "
                f"INTO NAME {q(s['name_column'])} VALUE {q(s['value_column'])}",
            )
        elif op == "pivot":
            n = self.con.execute(f"SELECT COUNT(DISTINCT {q(s['columns'])}) FROM {S}").fetchone()[0]
            if int(n or 0) > MAX_PIVOT_COLUMNS:
                raise _unsupported("pivot", f"more than {MAX_PIVOT_COLUMNS} new columns")
            fn = "COUNT" if s["agg"] == "count" else _AGG.get(s["agg"], "SUM")
            if s["agg"] == "nunique":
                raise _unsupported("pivot", "nunique in a pivot")
            self.view(
                sid,
                f"PIVOT {S} ON {q(s['columns'])} USING {fn}({q(s['values'])}) "
                f"GROUP BY {', '.join(q(c) for c in s['index'])}",
            )
        elif op == "join":
            self._join(s)
        else:
            raise _unsupported(op, f"the operation {op}")

    def _join(self, s: dict[str, Any]) -> None:
        L, R = s["source"], s["with"]
        lcols, rcols = self.cols[L], self.cols[R]
        how = s["how"]
        keys = s["keys"]
        cast = (lambda x: f"CAST({x} AS VARCHAR)") if s.get("coerce_keys") else (lambda x: x)
        on = [f"{cast('l.' + q(k['left']))} = {cast('r.' + q(k['right']))}" for k in keys]
        as_of = s.get("as_of")
        join_kw = {"inner": "INNER JOIN", "left": "LEFT JOIN", "right": "RIGHT JOIN",
                   "outer": "FULL OUTER JOIN"}[how]
        where = ""
        within = None
        if as_of:
            if as_of["direction"] == "nearest":
                self._asof_nearest(s)
                return
            backward = as_of["direction"] == "backward"
            on.append(f"l.{q(as_of['left'])} {'>=' if backward else '<='} r.{q(as_of['right'])}")
            join_kw = "ASOF LEFT JOIN" if how == "left" else "ASOF JOIN"
            if as_of.get("tolerance_days") is not None:
                within = self._within(as_of, backward)
                if how != "left":
                    where = f" WHERE {within}"
        right_keys = {k["right"] for k in keys}
        left_key_for = {k["left"]: k["right"] for k in keys}
        sel = []
        for c in lcols:
            if c in left_key_for and how in ("right", "outer") and not as_of:
                sel.append(f"COALESCE(l.{q(c)}, r.{q(left_key_for[c])}) AS {q(c)}")
            else:
                sel.append(f"l.{q(c)}")
        taken = set(lcols)
        for c in rcols:
            if c in right_keys:
                continue  # the key lives on under the left name
            name = f"{c}{s['suffix']}" if c in taken else c
            taken.add(name)
            value = f"r.{q(c)}"
            if within is not None and how == "left":
                value = f"CASE WHEN {within} THEN {value} END"  # too far away: no match
            sel.append(f"{value} AS {q(name)}")
        self.view(
            s["id"],
            f"SELECT {', '.join(sel)} FROM {q(L)} AS l {join_kw} {q(R)} AS r "
            f"ON {' AND '.join(on)}{where}",
        )

    @staticmethod
    def _within(as_of: dict[str, Any], backward: bool) -> str:
        """The match is no farther than ``tolerance_days`` from the left row's date."""
        lt = f"CAST(l.{q(as_of['left'])} AS TIMESTAMP)"
        rt = f"CAST(r.{q(as_of['right'])} AS TIMESTAMP)"
        gap = f"({lt} - {rt})" if backward else f"({rt} - {lt})"
        return f"{gap} <= to_seconds({float(as_of['tolerance_days']) * 86400.0})"

    def _asof_nearest(self, s: dict[str, Any]) -> None:
        """Nearest match: the backward and the forward match, then the closer one."""
        L, R, sid, as_of = s["source"], s["with"], s["id"], s["as_of"]
        lcols, rcols = self.cols[L], self.cols[R]
        right_keys = {k["right"] for k in s["keys"]}
        idc = f"_pc_{sid}_id"
        lid = f"{sid}__lid"
        self.view(lid, f"SELECT *, row_number() OVER () AS {q(idc)} FROM {q(L)}")
        parts = {}
        for direction in ("backward", "forward"):
            vid = f"{sid}__{direction}"
            self._join(
                {
                    **s,
                    "id": vid,
                    "source": lid,
                    "how": "left",
                    "as_of": {**as_of, "direction": direction},
                }
            )
            parts[direction] = vid
        taken = set(lcols)
        names: list[tuple[str, str]] = []
        for c in rcols:
            if c in right_keys:
                continue
            name = f"{c}{s['suffix']}" if c in taken else c
            taken.add(name)
            names.append((c, name))
        rt_out = dict(names)[as_of["right"]]
        b, f = parts["backward"], parts["forward"]
        lt = f"CAST(b.{q(as_of['left'])} AS TIMESTAMP)"
        take_b = (
            f"(f.{q(rt_out)} IS NULL OR (b.{q(rt_out)} IS NOT NULL AND "
            f"({lt} - CAST(b.{q(rt_out)} AS TIMESTAMP)) <= "
            f"(CAST(f.{q(rt_out)} AS TIMESTAMP) - {lt})))"
        )
        sel = [f"b.{q(c)}" for c in lcols]
        sel += [f"CASE WHEN {take_b} THEN b.{q(n)} ELSE f.{q(n)} END AS {q(n)}" for _c, n in names]
        where = ""
        if s["how"] != "left":
            where = f" WHERE b.{q(rt_out)} IS NOT NULL OR f.{q(rt_out)} IS NOT NULL"
        self.view(
            sid,
            f"SELECT {', '.join(sel)} FROM {q(b)} AS b JOIN {q(f)} AS f "
            f"ON b.{q(idc)} = f.{q(idc)}{where}",
        )


# ------------------------------------------------------------------ run


def connect() -> Any:
    """A DuckDB connection bounded by the scale settings (spills to the scratch dir)."""
    try:
        import duckdb
    except ImportError as exc:
        raise ScaleError(
            "scale_backend_unavailable",
            "The out-of-core engine is not installed on this server (duckdb).",
            status=501,
            backend="duckdb",
        ) from exc
    from pycaret_server.scale import memory
    from pycaret_server.scale.store import _scratch_dir

    s = _settings()
    mem = int(s.scale_duckdb_memory_bytes or 0) or max(256 << 20, memory.budget_bytes() // 2)
    cfg: dict[str, Any] = {
        "memory_limit": f"{mem // (1 << 20)}MB",
        "temp_directory": _scratch_dir() + "/duckdb",
        "threads": int(s.scale_duckdb_threads or 0) or 2,
    }
    con = duckdb.connect(":memory:", config=cfg)
    return con


def inputs_for(db: Any, recipe: dict[str, Any], workspace_id: str) -> dict[str, Any]:
    """alias -> PartitionedDataset of each large input (all must be large)."""
    from pycaret_server.db import DataSource
    from pycaret_server.scale import service
    from pycaret_server.scale.training import training_copy

    out = {}
    for i in recipe["inputs"]:
        ds = db.get(DataSource, i["data_source_id"])
        if ds is None or ds.workspace_id != workspace_id:
            raise ScaleError(
                "scale_recipe_input_not_large",
                "Every input of a large-data recipe must be prepared for large data.",
                alias=i["alias"],
            )
        row = training_copy(db, ds, None)
        if row is None:
            raise ScaleError(
                "scale_recipe_input_not_large",
                "Every input of a large-data recipe must be prepared for large data.",
                alias=i["alias"],
            )
        out[i["alias"]] = service.partitioned(row)
    return out


def run_recipe(recipe: dict[str, Any], inputs: dict[str, Any], writer: Any) -> Any:
    """Run a validated recipe over ``inputs`` and stream the output into ``writer``."""
    from pycaret_server.dataprep.recipe import used_steps
    from pycaret_server.scale.store import local_paths

    con = connect()
    try:
        b = _Builder(con)
        for alias, pds in inputs.items():
            paths = [str(p).replace("\\", "/") for p in local_paths(pds)]
            if not paths:
                cols = ", ".join(f"NULL AS {q(c)}" for c in pds.column_names) or "NULL AS x"
                b.view(alias, f"SELECT {cols} WHERE FALSE")
                continue
            files = "[" + ", ".join(lit(p) for p in paths) + "]"
            b.view(alias, f"SELECT * FROM read_parquet({files}, union_by_name = true)")
        for s in used_steps(recipe):
            b.step(s)
        out = q(recipe["output"])
        reader = con.execute(f"SELECT * FROM {out}").fetch_record_batch(
            int(_settings().scale_extract_chunk_rows)
        )
        import pyarrow as pa

        for batch in reader:
            writer.write(pa.Table.from_batches([batch]))
            if writer.full:
                break
        return writer.close()
    finally:
        con.close()


def start_prepare(
    db: Any, workspace_id: str, recipe_raw: dict[str, Any], *, user_id: str | None, name: str | None
) -> Any:
    """Validate, queue the run; returns the (queued) output ``ScaleDataset`` row."""
    from pycaret_server.dataprep.errors import DataPrepError
    from pycaret_server.dataprep.recipe import validate_recipe
    from pycaret_server.db import Job, ScaleDataset
    from pycaret_server.scale import service

    try:
        recipe = validate_recipe(recipe_raw)
    except DataPrepError as exc:
        code = exc.code  # forwarded as is (the scan skips a pass-through name)
        raise ScaleError(code, exc.message, status=exc.status, **exc.params) from exc
    inputs_for(db, recipe, workspace_id)  # every input must be large and of this workspace
    service.check_active_jobs(db, workspace_id)
    row = ScaleDataset(
        id=str(uuid.uuid4()),
        workspace_id=workspace_id,
        origin="recipe",
        status="queued",
        spec_json={"recipe": recipe, "name": (name or "")[:120]},
        progress={"rows": 0, "partitions": 0},
        created_by=user_id,
    )
    db.add(row)
    db.flush()
    job = Job(
        kind=service.JOB_PREPARE,
        status="queued",
        queue="cpu-heavy",
        payload={"scale_dataset_id": row.id},
        max_attempts=1,
    )
    db.add(job)
    db.flush()
    row.job_id = job.id
    db.commit()
    service.submit(service.JOB_PREPARE, row.id, job.id)
    return row


def run_prepare(dataset_id: str) -> str:
    """Execute one queued recipe run; never raises (the row records failures)."""
    from pycaret_server.db import get_session
    from pycaret_server.scale import service
    from pycaret_server.scale.errors import as_dict
    from pycaret_server.scale.store import PartitionWriter

    session = get_session()
    writer = None
    try:
        row = service.get_dataset(session, dataset_id)
        if row.status not in service.ACTIVE:
            return row.status
        row.status = "running"
        row.started_at = service._now()  # noqa: SLF001
        session.commit()
        recipe = (row.spec_json or {}).get("recipe") or {}
        inputs = inputs_for(session, recipe, row.workspace_id)
        cap = service.rows_cap(session, row.workspace_id)
        writer = PartitionWriter(row.workspace_id, row.id, max_rows=cap, on_cap="fail")
        result = run_recipe(recipe, inputs, writer)
        service._check_storage(session, row.workspace_id, result.bytes)  # noqa: SLF001
        service._finish_ready(session, row, result)  # noqa: SLF001
        return "ready"
    except ScaleError as exc:
        return service._fail(session, dataset_id, writer, as_dict(exc))  # noqa: SLF001
    except Exception as exc:  # noqa: BLE001
        _log.warning("large-data recipe %s failed", dataset_id, exc_info=True)
        code = getattr(exc, "code", None)
        err = {
            "code": code if isinstance(code, str) and code else "scale_recipe_failed",
            "message": f"{type(exc).__name__}: {str(exc)[:300]}",
            "params": dict(getattr(exc, "params", {}) or {}),
        }
        return service._fail(session, dataset_id, writer, err)  # noqa: SLF001
    finally:
        session.close()
