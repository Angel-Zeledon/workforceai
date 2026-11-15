"""Data migration c4e7a2d9b1f3 (security fix FL-1, saved specs).

``sentence_embeddings`` steps saved with ``revision`` ``""``, ``main`` or
``master`` become empty (the allowlist's pinned commit); any other branch
or tag name is left for validation to reject.
"""

from __future__ import annotations

import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa

import pycaret_server

_SERVER_ROOT = Path(pycaret_server.__file__).resolve().parents[1]
_VERSIONS = _SERVER_ROOT / "pycaret_server" / "migrations" / "versions"
_SHA = "0123456789abcdef0123456789abcdef01234567"


def _migration_module():
    (path,) = _VERSIONS.glob("*_c4e7a2d9b1f3_*.py")
    spec = importlib.util.spec_from_file_location("mig_c4e7a2d9b1f3", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _step(revision, step_type="sentence_embeddings"):
    return {"id": "s", "type": step_type, "columns": ["t"], "params": {"revision": revision}}


def test_migration_is_the_single_head_after_dismissals():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(_SERVER_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_SERVER_ROOT / "pycaret_server" / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert script.get_heads() == ["c4e7a2d9b1f3"]
    assert script.get_revision("c4e7a2d9b1f3").down_revision == "492abec9d229"


def test_only_default_branch_revisions_are_blanked():
    blank = _migration_module().blank_default_branch_revisions
    steps = [
        _step(""),
        _step("main"),
        _step(" Master "),
        _step("dev"),
        _step("v1.0"),
        _step(_SHA),
        _step(None),
        _step("main", step_type="tfidf"),
        {"id": "x", "type": "sentence_embeddings"},
    ]
    out, changed = blank(steps)
    assert changed
    assert [s.get("params", {}).get("revision") for s in out] == [
        None,
        None,
        None,
        "dev",
        "v1.0",
        _SHA,
        None,
        "main",
        None,
    ]
    assert blank([_step(_SHA)]) == ([_step(_SHA)], False)
    assert blank(None) == (None, False)


def _dummy(col: sa.Column):
    t = col.type
    if isinstance(t, sa.Boolean):
        return False
    if isinstance(t, sa.Integer):
        return 1
    if isinstance(t, sa.Float | sa.Numeric):
        return 0.0
    if isinstance(t, sa.DateTime):
        return datetime.now(UTC)
    if isinstance(t, sa.JSON):
        return {}
    return "x"


def _insert(engine, table: str, values: dict) -> None:
    t = sa.Table(table, sa.MetaData(), autoload_with=engine)
    row = {
        c.name: _dummy(c)
        for c in t.columns
        if not c.nullable and c.server_default is None and c.name not in values
    }
    row.update(values)
    with engine.begin() as conn:
        conn.execute(t.insert().values(row))


def _read(engine, table: str, column: str, row_id: str):
    t = sa.Table(table, sa.MetaData(), autoload_with=engine)
    with engine.connect() as conn:
        value = conn.execute(sa.select(t.c[column]).where(t.c.id == row_id)).scalar_one()
    return json.loads(value) if isinstance(value, str) else value


def test_upgrade_rewrites_specs_templates_and_unstarted_runs(tmp_path, monkeypatch):
    from pycaret_server.db.bootstrap import _run_alembic

    url = f"sqlite:///{tmp_path / 'm.db'}"
    monkeypatch.setenv("ALEMBIC_URL", url)  # env.py prefers it over the ini URL
    _run_alembic("upgrade", "492abec9d229", url=url)
    engine = sa.create_engine(url, future=True)
    mixed = [_step("main"), _step("dev"), _step(_SHA)]
    _insert(engine, "pipeline_specs", {"id": "spec1", "steps_json": mixed})
    _insert(engine, "pipeline_templates", {"id": "tpl1", "steps_json": [_step("")]})
    snap = {"pipeline_spec_steps": [_step("master")], "target": "y"}
    _insert(engine, "runs", {"id": "run-queued", "status": "queued", "snapshot": snap})
    _insert(engine, "runs", {"id": "run-done", "status": "succeeded", "snapshot": snap})
    _insert(engine, "jobs", {"id": "job1", "status": "queued", "payload": snap})
    engine.dispose()

    _run_alembic("upgrade", "head", url=url)
    engine = sa.create_engine(url, future=True)
    spec = _read(engine, "pipeline_specs", "steps_json", "spec1")
    assert [s["params"]["revision"] for s in spec] == [None, "dev", _SHA]
    assert (
        _read(engine, "pipeline_templates", "steps_json", "tpl1")[0]["params"]["revision"] is None
    )
    queued = _read(engine, "runs", "snapshot", "run-queued")
    assert queued["pipeline_spec_steps"][0]["params"]["revision"] is None
    assert queued["target"] == "y"
    # A finished run is history: its snapshot is not rewritten.
    done = _read(engine, "runs", "snapshot", "run-done")
    assert done["pipeline_spec_steps"][0]["params"]["revision"] == "master"
    job = _read(engine, "jobs", "payload", "job1")
    assert job["pipeline_spec_steps"][0]["params"]["revision"] is None
    engine.dispose()

    _run_alembic("downgrade", "492abec9d229", url=url)  # no-op, must not fail


def test_blanked_revision_compiles_and_other_branches_ask_for_a_sha(monkeypatch):
    """After the migration a blanked step validates; 'dev' gets a clear message."""
    from pycaret.steps import _sentence_embeddings as se
    from pycaret.steps.base import get_step

    monkeypatch.delenv(se.ALLOWLIST_ENV_VAR, raising=False)
    step = get_step("sentence_embeddings")
    assert step.validate_params({"revision": None}) is None
    error = step.validate_params({"revision": "dev"})
    assert "branch or tag" in error and "commit sha" in error
