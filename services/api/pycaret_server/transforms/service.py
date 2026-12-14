"""Models: definitions, versions, the DAG, runs, backfills and generated docs."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import Connection, DataSource
from pycaret_server.transforms import backfill as bf_mod
from pycaret_server.transforms import compiler, jobs, limits, model_tests, refs, runner
from pycaret_server.transforms.errors import TransformError
from pycaret_server.transforms.models import (
    TransformBackfill,
    TransformModel,
    TransformModelRun,
    TransformModelVersion,
    TransformRun,
)

MATERIALIZE = ("view", "table", "incremental")
ENGINES = ("auto", "duckdb", "source")
TABLE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*(\.[A-Za-z_][A-Za-z0-9_$]*){0,2}$")
COLUMN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
CONFIG_KEYS = (
    "materialize", "unique_key", "incremental_column", "engine", "connection_id", "write_to", "tests",
)


def _now() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


# ------------------------------------------------------------------ definitions


def normalize(db: Session, workspace_id: str, raw: dict[str, Any], *, existing: TransformModel | None = None) -> dict[str, Any]:
    """Validate a definition (full for create, merged over ``existing`` for update)."""
    base: dict[str, Any] = {}
    if existing is not None:
        base = {
            "name": existing.name, "description": existing.description, "sql": existing.sql,
            "materialize": existing.materialize, "unique_key": existing.unique_key,
            "incremental_column": existing.incremental_column, "engine": existing.engine,
            "connection_id": existing.connection_id, "write_to": existing.write_to,
            "column_docs": existing.column_docs, "tests": existing.tests, "tags": existing.tags,
            "freshness_sla_hours": existing.freshness_sla_hours,
        }
    d = {**base, **{k: v for k, v in raw.items() if v is not None or k in ("incremental_column", "connection_id", "write_to", "freshness_sla_hours")}}
    name = d.get("name")
    if not isinstance(name, str) or not refs.NAME.fullmatch(name):
        raise TransformError("transform_model_name_invalid", "a model name uses lowercase letters, digits and _, starting with a letter", name=str(name)[:70])
    sql = d.get("sql")
    try:
        refs.check_syntax(sql if isinstance(sql, str) else "")
    except refs.RefError as exc:
        raise TransformError(exc.code, str(exc), **exc.params) from exc
    mat = d.get("materialize", "table")
    if mat not in MATERIALIZE:
        raise TransformError("transform_materialize_invalid", "materialize is view, table or incremental", value=str(mat)[:20])
    eng = d.get("engine") or "auto"
    if eng not in ENGINES:
        raise TransformError("transform_engine_invalid", "engine is auto, duckdb or source", value=str(eng)[:20])
    key = d.get("unique_key") or []
    if isinstance(key, str):
        key = [key]
    if not isinstance(key, list) or len(key) > 5 or not all(isinstance(k, str) and COLUMN.fullmatch(k) for k in key):
        raise TransformError("transform_key_invalid", "unique_key lists up to 5 column names", reason="unique_key")
    inc = d.get("incremental_column") or None
    if inc is not None and (not isinstance(inc, str) or not COLUMN.fullmatch(inc)):
        raise TransformError("transform_key_invalid", "incremental_column is a plain column name", reason="incremental_column")
    if mat == "incremental" and not key and not inc:
        raise TransformError("transform_incremental_invalid", "an incremental model needs a unique_key, an incremental_column or both", column="")
    conn_id = d.get("connection_id") or None
    if conn_id is not None:
        c = db.get(Connection, str(conn_id))
        if c is None or c.workspace_id != workspace_id:
            raise TransformError("transform_connection_not_found", "a connection named in the SQL does not exist", name=str(conn_id)[:40])
    wt = d.get("write_to") or None
    if wt is not None:
        if not isinstance(wt, dict):
            raise TransformError("transform_write_invalid", "write_to is an object", mode="")
        c = db.get(Connection, str(wt.get("connection_id") or ""))
        if c is None or c.workspace_id != workspace_id:
            raise TransformError("transform_connection_not_found", "a connection named in the SQL does not exist", name=str(wt.get("connection_id"))[:40])
        if not isinstance(wt.get("table"), str) or not TABLE.fullmatch(wt["table"]):
            raise TransformError("transform_write_invalid", "write_to.table looks like schema.table", mode=str(wt.get("table"))[:40])
        mode = wt.get("mode")
        if mode not in (None, "append", "merge"):
            raise TransformError("transform_write_invalid", "the write mode is append or merge", mode=str(mode)[:20])
        if mode == "merge" and not (wt.get("keys") or key):
            raise TransformError("transform_write_invalid", "merge needs keys", mode="merge")
        wt = {"connection_id": c.id, "table": wt["table"], "mode": mode, "keys": list(wt.get("keys") or [])}
        if mat == "view":
            raise TransformError("transform_write_invalid", "a view is never stored, so it cannot be written out", mode="view")
    tests = model_tests.normalize(d.get("tests"))
    tags = d.get("tags") or []
    if not isinstance(tags, list) or len(tags) > 20 or not all(isinstance(t, str) and 0 < len(t) <= 32 for t in tags):
        raise TransformError("transform_tags_invalid", "tags are up to 20 short texts", reason="tags")
    docs = d.get("column_docs") or {}
    if not isinstance(docs, dict) or len(docs) > 300 or not all(isinstance(k, str) and isinstance(v, str) and len(v) <= 500 for k, v in docs.items()):
        raise TransformError("transform_docs_invalid", "column_docs maps column names to short texts", reason="column_docs")
    sla = d.get("freshness_sla_hours")
    if sla is not None:
        try:
            sla = float(sla)
        except (TypeError, ValueError):
            sla = -1.0
        if not 0 < sla <= 24 * 365:
            raise TransformError("transform_sla_invalid", "the freshness limit is a number of hours above 0", value="")
    desc = d.get("description")
    if desc is not None and (not isinstance(desc, str) or len(desc) > 1000):
        raise TransformError("transform_docs_invalid", "the description is at most 1000 characters", reason="description")
    return {
        "name": name, "description": desc, "sql": sql, "materialize": mat, "unique_key": key,
        "incremental_column": inc, "engine": eng, "connection_id": conn_id, "write_to": wt, "tests": tests,
        "tags": tags, "column_docs": docs, "freshness_sla_hours": sla,
    }


def _deps(sql: str) -> dict[str, list[str]]:
    return refs.dependencies(sql)


def _check_graph(db: Session, workspace_id: str, name: str, sql: str, *, replacing: str | None) -> None:
    """The refs exist and the graph stays acyclic once ``name`` reads ``sql``."""
    models = runner.models_by_name(db, workspace_id)
    graph = {n: list((m.deps or {}).get("models", [])) for n, m in models.items() if n != replacing}
    mine = _deps(sql)["models"]
    for dep in mine:
        if dep not in models and dep != name:
            raise TransformError("transform_model_not_found", "a model named in the SQL does not exist", name=dep)
    graph[name] = mine
    try:
        refs.build_dag(graph)
    except refs.RefError as exc:
        raise TransformError(exc.code, str(exc), **exc.params) from exc


def get_model(db: Session, workspace_id: str, ident: str) -> TransformModel | None:
    m = db.get(TransformModel, ident)
    if m is not None and m.workspace_id == workspace_id:
        return m
    return db.scalar(select(TransformModel).where(TransformModel.workspace_id == workspace_id, TransformModel.name == ident))


def create_model(db: Session, workspace_id: str, user_id: str | None, raw: dict[str, Any]) -> TransformModel:
    limits.check_model_quota(db, workspace_id)
    d = normalize(db, workspace_id, raw)
    if get_model(db, workspace_id, d["name"]) is not None:
        raise TransformError("transform_name_taken", "a model with this name already exists", name=d["name"])
    _check_graph(db, workspace_id, d["name"], d["sql"], replacing=None)
    m = TransformModel(workspace_id=workspace_id, created_by=user_id, deps=_deps(d["sql"]), latest_version=1, **d)
    db.add(m)
    db.flush()
    _add_version(db, m, user_id, raw.get("note"))
    db.commit()
    db.refresh(m)
    return m


def _config_of(m: TransformModel) -> dict[str, Any]:
    return {k: getattr(m, k) for k in CONFIG_KEYS}


def _add_version(db: Session, m: TransformModel, user_id: str | None, note: Any) -> None:
    db.add(
        TransformModelVersion(
            model_id=m.id, version=m.latest_version, sql=m.sql, sql_hash=hashlib.sha256(m.sql.encode()).hexdigest(),
            config=_config_of(m), note=str(note)[:300] if note else None, created_by=user_id,
        )
    )


def update_model(db: Session, m: TransformModel, user_id: str | None, raw: dict[str, Any]) -> TransformModel:
    raw = {k: v for k, v in raw.items() if k != "name"}
    d = normalize(db, m.workspace_id, {**raw, "name": m.name}, existing=m)
    if d["sql"] != m.sql:
        _check_graph(db, m.workspace_id, m.name, d["sql"], replacing=m.name)
    before = (m.sql, _config_of(m))
    for k, v in d.items():
        if k != "name":
            setattr(m, k, v)
    m.deps = _deps(m.sql)
    if raw.get("enabled") is not None:
        m.enabled = bool(raw["enabled"])
    if (m.sql, _config_of(m)) != before:
        m.latest_version += 1
        _add_version(db, m, user_id, raw.get("note"))
    db.commit()
    db.refresh(m)
    return m


def delete_model(db: Session, m: TransformModel) -> None:
    readers = [n for n, o in runner.models_by_name(db, m.workspace_id).items() if m.name in (o.deps or {}).get("models", [])]
    if readers:
        raise TransformError("transform_model_in_use", "other models read this one", models=", ".join(readers[:5]))
    db.delete(m)
    db.commit()


# ------------------------------------------------------------------ views of the graph


def model_json(db: Session, m: TransformModel, *, full: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": m.id, "name": m.name, "description": m.description, "materialize": m.materialize,
        "engine": m.engine, "unique_key": m.unique_key or [], "incremental_column": m.incremental_column,
        "connection_id": m.connection_id, "write_to": m.write_to, "tags": m.tags or [],
        "freshness_sla_hours": m.freshness_sla_hours, "enabled": m.enabled, "latest_version": m.latest_version,
        "data_source_id": m.data_source_id, "deps": m.deps or {}, "tests_count": len(m.tests or []),
        "last_run_at": iso(m.last_run_at), "last_status": m.last_status, "last_rows": m.last_rows,
        "last_dataset_version": m.last_dataset_version, "last_success_at": iso(m.last_success_at),
        "freshness": runner.freshness(m), "created_at": iso(m.created_at), "updated_at": iso(m.updated_at),
    }
    if full:
        out.update(sql=m.sql, tests=m.tests or [], column_docs=m.column_docs or {})
    return out


def version_json(v: TransformModelVersion, *, full: bool = False) -> dict[str, Any]:
    out = {
        "id": v.id, "version": v.version, "sql_hash": v.sql_hash, "note": v.note, "created_by": v.created_by,
        "created_at": iso(v.created_at), "config": v.config,
    }
    if full:
        out["sql"] = v.sql
    return out


def dag(db: Session, workspace_id: str) -> dict[str, Any]:
    """Nodes (models and the datasets / tables they read) and edges, plus the run order."""
    models = runner.models_by_name(db, workspace_id)
    graph = {n: list((m.deps or {}).get("models", [])) for n, m in models.items()}
    try:
        info = refs.build_dag(graph)
        problem = None
    except refs.RefError as exc:
        info, problem = {"order": sorted(graph), "layers": [sorted(graph)], "edges": [], "missing": []}, exc.code
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, str]] = []
    seen: set[str] = set()
    layer_of = {n: i for i, layer in enumerate(info["layers"]) for n in layer}
    for n in info["order"]:
        m = models[n]
        mj = model_json(db, m)
        nodes.append({
            "id": f"model:{n}", "model_id": m.id, "kind": "model", "name": n, "layer": layer_of.get(n, 0),
            **{k: mj[k] for k in ("materialize", "last_status", "freshness", "tests_count")},
        })
        deps = m.deps or {}
        for kind, bucket in (("data", deps.get("data", [])), ("table", deps.get("tables", []))):
            for t in bucket:
                nid = f"{kind}:{t}"
                if nid not in seen:
                    seen.add(nid)
                    nodes.append({"id": nid, "kind": kind, "name": t, "layer": -1})
                edges.append({"from": nid, "to": f"model:{n}"})
        for up in deps.get("models", []):
            edges.append({"from": f"model:{up}", "to": f"model:{n}"})
    return {"nodes": nodes, "edges": edges, "order": info["order"], "layers": info["layers"], "missing": info["missing"], "problem": problem}


# ------------------------------------------------------------------ runs


def plan(db: Session, workspace_id: str, selection: dict[str, Any]) -> list[str]:
    models = runner.models_by_name(db, workspace_id)
    graph = {n: list((m.deps or {}).get("models", [])) for n, m in models.items() if m.enabled}
    names = [str(n) for n in (selection.get("models") or [])]
    for n in names:
        if n not in models:
            raise TransformError("transform_model_not_found", "a model named in the SQL does not exist", name=n)
    tags = {str(t) for t in (selection.get("tags") or [])}
    if tags:
        names += [n for n, m in models.items() if tags & set(m.tags or [])]
    if names:
        keep = refs.closure(graph, names, upstream=bool(selection.get("upstream")), downstream=bool(selection.get("downstream")))
    else:
        keep = sorted(graph)
    sub = {n: [d for d in graph[n] if d in keep] for n in keep}
    try:
        return refs.build_dag(sub)["order"]
    except refs.RefError as exc:
        raise TransformError(exc.code, str(exc), **exc.params) from exc


def create_run(
    db: Session,
    workspace_id: str,
    user_id: str | None,
    selection: dict[str, Any],
    *,
    variables: dict[str, Any] | None = None,
    trigger: str = "manual",
    trigger_ref: str | None = None,
    backfill_id: str | None = None,
    partition_key: str | None = None,
    pipeline_run_id: str | None = None,
    enforce_quota: bool = True,
) -> TransformRun:
    if not get_settings().transforms_enabled:
        raise TransformError("transform_disabled", "the transform layer is switched off on this server")
    order = plan(db, workspace_id, selection)
    if not order:
        raise TransformError("transform_nothing_to_run", "no model to run")
    if enforce_quota:
        limits.check_run_quota(db, workspace_id, len(order))
    clean_vars: dict[str, Any] = {}
    for k, v in (variables or {}).items():
        if not isinstance(k, str) or not refs.VAR_NAME.fullmatch(k):
            raise TransformError("transform_var_invalid", "a variable name uses lowercase letters, digits and _", value=str(k)[:40])
        try:
            refs.literal(v)  # validates the value
        except refs.RefError as exc:
            raise TransformError(exc.code, str(exc), **exc.params) from exc
        clean_vars[k] = v
    models = runner.models_by_name(db, workspace_id)
    run = TransformRun(
        workspace_id=workspace_id, status="queued", trigger=trigger, trigger_ref=(trigger_ref or None) and str(trigger_ref)[:64],
        selection={k: selection.get(k) for k in ("models", "tags", "upstream", "downstream", "full_refresh", "tests") if k in selection},
        vars=clean_vars or None, backfill_id=backfill_id, partition_key=partition_key, pipeline_run_id=pipeline_run_id,
        plan=order, created_by=user_id,
    )
    db.add(run)
    db.flush()
    for n in order:
        db.add(TransformModelRun(run_id=run.id, model_id=models[n].id, model_name=n, status="pending", materialize=models[n].materialize))
    db.commit()
    db.refresh(run)
    return run


def start(run_id: str) -> None:
    jobs.submit(run_id)


def model_run_json(r: TransformModelRun, *, full: bool = False) -> dict[str, Any]:
    out = {
        "id": r.id, "model_id": r.model_id, "model_name": r.model_name, "model_version": r.model_version,
        "status": r.status, "materialize": r.materialize, "engine": r.engine, "rows_in": r.rows_in,
        "rows_out": r.rows_out, "rows_added": r.rows_added, "dataset_id": r.dataset_id,
        "dataset_version": r.dataset_version, "duration_ms": r.duration_ms, "tests_status": r.tests_status,
        "error_code": r.error_code, "error": r.error, "error_params": r.error_params, "attempts": r.attempts,
        "started_at": iso(r.started_at), "finished_at": iso(r.finished_at),
    }
    if full:
        out.update(tests=r.tests or [], compiled_sql=r.compiled_sql)
    return out


def run_json(db: Session, run: TransformRun, *, with_models: bool = False) -> dict[str, Any]:
    out = {
        "id": run.id, "status": run.status, "trigger": run.trigger, "trigger_ref": run.trigger_ref,
        "selection": run.selection, "vars": run.vars, "backfill_id": run.backfill_id,
        "partition_key": run.partition_key, "pipeline_run_id": run.pipeline_run_id, "plan": run.plan or [],
        "summary": run.summary, "error_code": run.error_code, "error": run.error,
        "started_at": iso(run.started_at), "finished_at": iso(run.finished_at), "created_at": iso(run.created_at),
        "created_by": run.created_by,
    }
    if with_models:
        rows = list(db.scalars(select(TransformModelRun).where(TransformModelRun.run_id == run.id).order_by(TransformModelRun.created_at)))
        order = {n: i for i, n in enumerate(run.plan or [])}
        rows.sort(key=lambda r: order.get(r.model_name, 999))
        out["models"] = [model_run_json(r, full=True) for r in rows]
    return out


def test_model(db: Session, m: TransformModel) -> dict[str, Any]:
    """Run the tests of a model on its stored output now (nothing is rebuilt)."""
    from pycaret_server.transforms import materialize

    frame = materialize.active_frame(db, m)
    if frame is None:
        raise TransformError("transform_upstream_not_built", "this model has no stored output yet", name=m.name)
    ctx = compiler.Context(db, m.workspace_id, runner.models_by_name(db, m.workspace_id), max_input_rows=get_settings().transform_max_input_rows)
    status, results = model_tests.run(frame, list(m.tests or []), load_other=lambda t: runner._load_other(ctx, t))  # noqa: SLF001
    return {"status": status, "results": results, "rows": int(len(frame))}


def preview(db: Session, workspace_id: str, sql: str, materialize_kind: str = "view", variables: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compile (and run on a few rows) an unsaved SQL. Used by the editor's Run button."""
    probe = TransformModel(workspace_id=workspace_id, name="preview", sql=sql, materialize="view", engine="auto", latest_version=1)
    models = runner.models_by_name(db, workspace_id)
    s = get_settings()
    ctx = compiler.Context(db, workspace_id, models, variables or {}, max_input_rows=s.transform_max_input_rows)
    refs.check_syntax(sql)
    kind = compiler.pick_engine(ctx, probe)
    comp = compiler.compile_local(ctx, probe) if kind == "local" else compiler.compile_source(ctx, probe)
    out: dict[str, Any] = {"engine": "local" if kind == "local" else "source", "compiled_sql": comp.sql, "rows": [], "columns": []}
    from pycaret_server.datasources import sql_guard
    from pycaret_server.datasources.sql_guard import QueryRejectedError

    dialect = "postgres" if kind == "local" else str(comp.dialect)
    try:
        sql_guard.validate_readonly_query(comp.sql, dialect=dialect)
    except QueryRejectedError as exc:
        raise TransformError("transform_sql_rejected", "the SQL is not an allowed read-only SELECT", reason=str(exc)[:200]) from exc
    from pycaret_server.transforms import localsql

    if kind == "local":
        frame, eng = localsql.run(f"SELECT * FROM ({comp.sql}) AS _p LIMIT 100", comp.frames, timeout_seconds=min(30, s.transform_timeout_seconds), max_rows=100)
        out["engine"] = eng
    else:
        frame = runner._run_source(ctx, comp, sql_guard.limited_select(dialect, comp.sql, 100))  # noqa: SLF001
    out["columns"] = [{"name": str(c), "dtype": str(t)} for c, t in frame.dtypes.items()]
    out["rows"] = frame.head(100).astype(object).where(frame.head(100).notna(), None).to_dict(orient="records")
    return out


# ------------------------------------------------------------------ backfill


def create_backfill(db: Session, workspace_id: str, user_id: str | None, body: dict[str, Any]) -> TransformBackfill:
    s = get_settings()
    cap = limits.backfill_partition_cap(db, workspace_id)
    parts = bf_mod.partitions(str(body.get("start")), str(body.get("end")), str(body.get("granularity") or "day"), cap=cap)
    kind = "pipeline" if body.get("pipeline_id") else "transforms"
    selection = None
    if kind == "transforms":
        given = body.get("selection") or {}
        selection = {k: given.get(k) for k in ("models", "tags", "upstream", "downstream", "full_refresh", "tests") if k in given}
        plan(db, workspace_id, selection)  # validates names and cycles
    else:
        from pycaret_server.pipedag.models import PipedagPipeline

        p = db.get(PipedagPipeline, str(body["pipeline_id"]))
        if p is None or p.workspace_id != workspace_id:
            raise TransformError("backfill_pipeline_missing", "the pipeline was deleted")
    conc = max(1, min(int(body.get("concurrency") or 2), s.transform_backfill_max_concurrency))
    retries = max(0, min(int(body.get("max_retries") if body.get("max_retries") is not None else 1), 5))
    row = TransformBackfill(
        workspace_id=workspace_id, target_kind=kind, pipeline_id=body.get("pipeline_id"), selection=selection,
        range_start=str(body["start"])[:32], range_end=str(body["end"])[:32], granularity=str(body.get("granularity") or "day"),
        param_names=bf_mod.clean_param_names(body.get("param_names")), extra_params=body.get("params") or None,
        concurrency=conc, max_retries=retries, status="running", started_at=_now(), created_by=user_id,
        partitions=[{**p, "status": "pending", "attempts": 0, "run_id": None} for p in parts],
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    bf_mod.advance(db, row.id)
    db.refresh(row)
    return row


def backfill_json(b: TransformBackfill) -> dict[str, Any]:
    parts = b.partitions or []
    counts = {k: sum(1 for p in parts if p.get("status") == k) for k in ("pending", "running", "succeeded", "failed", "cancelled")}
    return {
        "id": b.id, "target_kind": b.target_kind, "pipeline_id": b.pipeline_id, "selection": b.selection,
        "start": b.range_start, "end": b.range_end, "granularity": b.granularity, "param_names": b.param_names,
        "concurrency": b.concurrency, "max_retries": b.max_retries, "status": b.status, "partitions": parts,
        "counts": counts, "total": len(parts), "started_at": iso(b.started_at), "finished_at": iso(b.finished_at),
        "created_at": iso(b.created_at),
    }


# ------------------------------------------------------------------ docs


def docs(db: Session, workspace_id: str) -> list[dict[str, Any]]:
    """Every model with its description, columns, tests and neighbours (the generated reference)."""
    models = runner.models_by_name(db, workspace_id)
    readers: dict[str, list[str]] = {n: [] for n in models}
    for n, m in models.items():
        for up in (m.deps or {}).get("models", []):
            readers.setdefault(up, []).append(n)
    out = []
    for n in sorted(models):
        m = models[n]
        cols: list[dict[str, Any]] = []
        ds = db.get(DataSource, m.data_source_id) if m.data_source_id else None
        described = m.column_docs or {}
        names: list[str] = []
        if ds is not None:
            from pycaret_server import data_refresh as dr

            snap = dr.active_snapshot(db, ds)
            names = [c["name"] for c in ((snap.schema_json or {}).get("columns") or [])] if snap else []
            types = {c["name"]: c.get("dtype") for c in ((snap.schema_json or {}).get("columns") or [])} if snap else {}
        else:
            types = {}
        for c in dict.fromkeys([*names, *described]):
            cols.append({"name": c, "dtype": types.get(c), "description": described.get(c)})
        out.append({
            **{k: model_json(db, m)[k] for k in ("id", "name", "description", "materialize", "tags", "latest_version", "freshness", "last_status", "last_rows", "data_source_id")},
            "sql": m.sql, "columns": cols, "tests": m.tests or [], "reads": m.deps or {}, "read_by": sorted(readers.get(n, [])),
            "documented": bool(m.description) and (not cols or all(c["description"] for c in cols)),
        })
    return out


def docs_markdown(items: list[dict[str, Any]]) -> str:
    lines = ["# Models", ""]
    for it in items:
        lines += [f"## {it['name']}", "", it["description"] or "_No description._", ""]
        lines += [f"- Kept as: {it['materialize']} (version {it['latest_version']})"]
        reads = it["reads"]
        for label, key in (("Models", "models"), ("Datasets", "data"), ("Tables", "tables")):
            if reads.get(key):
                lines.append(f"- Reads {label.lower()}: " + ", ".join(reads[key]))
        if it["read_by"]:
            lines.append("- Read by: " + ", ".join(it["read_by"]))
        lines.append("")
        if it["columns"]:
            lines += ["| Column | Type | Description |", "|---|---|---|"]
            lines += [f"| {c['name']} | {c['dtype'] or ''} | {(c['description'] or '').replace('|', '/')} |" for c in it["columns"]]
            lines.append("")
        if it["tests"]:
            lines.append("Tests: " + ", ".join(str(t.get("id")) for t in it["tests"]))
            lines.append("")
    return "\n".join(lines)
