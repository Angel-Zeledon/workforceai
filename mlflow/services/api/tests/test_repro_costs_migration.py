"""Migration f7d2b4a6c8e1 (reproducibility + costs) creates exactly what the models declare.

The revision's ``upgrade()`` runs on a SQLite database that holds every other table, then tables,
columns (name, nullability), unique constraints and indexes are compared with ``Base.metadata``.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

import pycaret_server

_SERVER_ROOT = Path(pycaret_server.__file__).resolve().parents[1]
_VERSIONS = _SERVER_ROOT / "pycaret_server" / "migrations" / "versions"
REVISION = "f7d2b4a6c8e1"
TABLES = (
    "repro_environments",
    "repro_records",
    "run_reproductions",
    "cost_prices",
    "cost_usage",
    "cost_budgets",
    "cost_budget_alerts",
)


def _module():
    (path,) = _VERSIONS.glob(f"*_{REVISION}_*.py")
    spec = importlib.util.spec_from_file_location("mig_repro_costs", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def migrated():
    from pycaret_server.db import Base

    engine = sa.create_engine("sqlite://", future=True)
    others = [t for name, t in Base.metadata.tables.items() if name not in TABLES]
    Base.metadata.create_all(engine, tables=others)
    # The model already has the column this revision adds to notification_preferences.
    with engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE notification_preferences DROP COLUMN cost_alert")
    mod = _module()
    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            mod.upgrade()
    yield engine, mod, Base
    engine.dispose()


def test_single_alembic_head_and_chain():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(_SERVER_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_SERVER_ROOT / "pycaret_server" / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1, heads
    # On the linear chain: walking down from the single head reaches this revision.
    node, seen = heads[0], set()
    while node is not None and node != REVISION:
        assert node not in seen
        seen.add(node)
        down = script.get_revision(node).down_revision
        assert not isinstance(down, tuple), f"merge revision {node} on the chain"
        node = down
    assert node == REVISION


def test_tables_and_columns_match_the_models(migrated):
    engine, _mod, Base = migrated
    insp = sa.inspect(engine)
    assert set(TABLES) <= set(insp.get_table_names())
    for name in TABLES:
        model = Base.metadata.tables[name]
        got = {c["name"]: c for c in insp.get_columns(name)}
        assert set(got) == {c.name for c in model.columns}, name
        for col in model.columns:
            assert got[col.name]["nullable"] == (col.nullable and not col.primary_key), (name, col.name)


def test_unique_constraints_and_indexes_match_the_models(migrated):
    engine, _mod, Base = migrated
    insp = sa.inspect(engine)
    for name in TABLES:
        model = Base.metadata.tables[name]
        want_unique = {
            tuple(c.name for c in cons.columns)
            for cons in model.constraints
            if isinstance(cons, sa.UniqueConstraint)
        }
        want_unique |= {tuple(c.name for c in ix.columns) for ix in model.indexes if ix.unique}
        got_unique = {tuple(u["column_names"]) for u in insp.get_unique_constraints(name)}
        got_unique |= {tuple(i["column_names"]) for i in insp.get_indexes(name) if i["unique"]}
        assert want_unique <= got_unique, (name, want_unique - got_unique)
        want_idx = {tuple(c.name for c in ix.columns) for ix in model.indexes}
        got_idx = {tuple(i["column_names"]) for i in insp.get_indexes(name)} | got_unique
        assert want_idx <= got_idx, (name, want_idx - got_idx)


def test_cost_alert_preference_column_is_added_on(migrated):
    engine, _mod, _Base = migrated
    cols = {c["name"]: c for c in sa.inspect(engine).get_columns("notification_preferences")}
    assert "cost_alert" in cols and cols["cost_alert"]["nullable"] is False


def test_downgrade_removes_every_table(migrated):
    engine, mod, _Base = migrated
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            mod.downgrade()
    assert not set(TABLES) & set(sa.inspect(engine).get_table_names())
