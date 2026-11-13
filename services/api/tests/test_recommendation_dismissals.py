"""Persisted Pipeline Studio recommendation dismissals (Studio v2 P8)."""

from __future__ import annotations

import pytest
from _project_world import World, client, make_world  # noqa: F401


def _attach_dataset(w: World, name: str = "ds") -> str:
    """Point the world's spec at a fresh data source; returns its id."""
    from pycaret_server.db import Dataset, DataSource, PipelineSpec
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        ds = DataSource(
            workspace_id=w.ws, name=name, kind="csv_upload", config={}, created_by=w.ids["admin"]
        )
        db.add(ds)
        db.flush()
        dataset = Dataset(workspace_id=w.ws, data_source_id=ds.id, created_by=w.ids["admin"])
        db.add(dataset)
        db.flush()
        db.get(PipelineSpec, w.spec).dataset_id = dataset.id
        db.commit()
        return ds.id


@pytest.fixture
def world(client) -> World:  # noqa: F811
    w = make_world(client)
    w.ids["ds"] = _attach_dataset(w)
    return w


def _url(w: World, spec: str | None = None) -> str:
    return f"/api/v1/pipeline-specs/{spec or w.spec}/recommendation-dismissals"


def _dismiss(w: World, who: str, rule: str, spec: str | None = None):
    return w.client.post(_url(w, spec), json={"rule": rule}, headers=w.h(who))


def _rules(w: World, who: str, spec: str | None = None) -> list[str]:
    r = w.client.get(_url(w, spec), headers=w.h(who))
    assert r.status_code == 200, r.text
    return r.json()["rules"]


def test_dismiss_list_and_restore(world: World) -> None:
    assert _rules(world, "editor") == []
    r = _dismiss(world, "editor", "impute_numeric")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rules"] == ["impute_numeric"]
    assert body["data_source_id"] == world.ids["ds"]
    # Idempotent.
    assert _dismiss(world, "editor", "impute_numeric").json()["rules"] == ["impute_numeric"]
    _dismiss(world, "editor", "pca_many_variables")
    assert _rules(world, "editor") == ["impute_numeric", "pca_many_variables"]

    one = world.client.delete(
        _url(world), params={"rule": "impute_numeric"}, headers=world.h("editor")
    )
    assert one.status_code == 200 and one.json()["rules"] == ["pca_many_variables"]
    _dismiss(world, "editor", "impute_numeric")
    every = world.client.delete(_url(world), headers=world.h("editor"))
    assert every.status_code == 200 and every.json()["rules"] == []


def test_dismissals_are_per_user(world: World) -> None:
    _dismiss(world, "editor", "impute_numeric")
    assert _rules(world, "owner") == []
    world.client.delete(_url(world), headers=world.h("owner"))
    assert _rules(world, "editor") == ["impute_numeric"]


def test_project_roles(world: World) -> None:
    # A dismissal is a personal view preference: every reader may dismiss.
    for who in ("admin", "wsadmin", "owner", "editor", "viewer", "wsviewer"):
        assert _dismiss(world, who, "impute_numeric").status_code == 200, who
        assert _rules(world, who) == ["impute_numeric"], who
    # No access to the project: 404, like every spec route.
    assert world.client.get(_url(world), headers=world.h("outsider")).status_code == 404
    assert _dismiss(world, "outsider", "impute_numeric").status_code == 404
    assert world.client.delete(_url(world), headers=world.h("outsider")).status_code == 404
    assert _dismiss(world, "editor", "x", spec="missing").status_code == 404


def test_private_project_hides_dismissals(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_PROJECT_DEFAULT_ROLE", "none")
    get_settings.cache_clear()
    try:
        # ``editor`` has no explicit grant, so the project is now private to them.
        assert world.client.get(_url(world), headers=world.h("editor")).status_code == 404
        assert _dismiss(world, "viewer", "impute_numeric").status_code == 200
    finally:
        get_settings.cache_clear()


def test_rule_validation(world: World) -> None:
    for bad in ("", "Impute Numeric", "x" * 65, "drop;--"):
        assert _dismiss(world, "editor", bad).status_code == 422, bad
    r = world.client.delete(_url(world), params={"rule": "NOPE"}, headers=world.h("editor"))
    assert r.status_code == 422


def test_scope_follows_family_and_data_source(world: World) -> None:
    _dismiss(world, "admin", "impute_numeric")
    # A new version of the same family keeps the dismissal.
    r = world.client.patch(
        f"/api/v1/pipeline-specs/{world.spec}",
        json={"steps": []},
        headers=world.h("admin"),
    )
    assert r.status_code == 201, r.text
    new_version = r.json()["id"]
    assert new_version != world.spec
    assert _rules(world, "admin", spec=new_version) == ["impute_numeric"]

    # Pointing the family at a different dataset brings the recommendations back.
    world.spec = new_version
    other = _attach_dataset(world, name="other")
    body = world.client.get(_url(world), headers=world.h("admin")).json()
    assert body["data_source_id"] == other and body["rules"] == []


def test_spec_without_dataset(world: World) -> None:
    from pycaret_server.db import PipelineSpec
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.get(PipelineSpec, world.spec).dataset_id = None
        db.commit()
    body = world.client.get(_url(world), headers=world.h("editor")).json()
    assert body == {
        "spec_family_id": body["spec_family_id"],
        "data_source_id": None,
        "rules": [],
    }
    assert _dismiss(world, "editor", "impute_numeric").status_code == 409
    assert world.client.delete(_url(world), headers=world.h("editor")).status_code == 200


def test_experiment_delete_removes_dismissals(world: World) -> None:
    from pycaret_server.db import PipelineSpec, RecommendationDismissal
    from pycaret_server.db import session as sess_mod

    _dismiss(world, "editor", "impute_numeric")
    with sess_mod.session_factory() as db:
        experiment_id = db.get(PipelineSpec, world.spec).experiment_id
    r = world.client.delete(
        f"/api/v1/projects/{world.project}/experiments/{experiment_id}",
        headers=world.h("admin"),
    )
    assert r.status_code == 204, r.text
    with sess_mod.session_factory() as db:
        assert db.query(RecommendationDismissal).count() == 0


def test_account_delete_removes_dismissals(world: World) -> None:
    from pycaret_server.db import RecommendationDismissal
    from pycaret_server.db import session as sess_mod

    _dismiss(world, "editor", "impute_numeric")
    _dismiss(world, "owner", "impute_numeric")
    r = world.client.request(
        "DELETE",
        "/api/v1/auth/me",
        json={"confirm_email": "editor@example.com"},
        headers=world.h("editor"),
    )
    assert r.status_code in (200, 204), r.text
    with sess_mod.session_factory() as db:
        left = db.query(RecommendationDismissal).all()
        assert [d.user_id for d in left] == [world.ids["owner"]]


def test_migration_is_the_single_head(tmp_path, monkeypatch) -> None:
    """The new revision chains after the previous head and round-trips."""
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, inspect

    import pycaret_server
    from pycaret_server.db.bootstrap import _run_alembic

    server_root = Path(pycaret_server.__file__).resolve().parents[1]
    cfg = Config(str(server_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(server_root / "pycaret_server" / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1  # single head; this revision chains after T28
    assert script.get_revision("492abec9d229").down_revision == "5b8e2f4a9c13"

    url = f"sqlite:///{tmp_path / 'mig.db'}"
    monkeypatch.setenv("ALEMBIC_URL", url)
    _run_alembic("upgrade", "head", url=url)
    engine = create_engine(url, future=True)
    insp = inspect(engine)
    cols = {c["name"] for c in insp.get_columns("recommendation_dismissals")}
    assert {"user_id", "experiment_id", "spec_family_id", "data_source_id", "rule"} <= cols
    uniques = {u["name"] for u in insp.get_unique_constraints("recommendation_dismissals")}
    assert "uq_recommendation_dismissal" in uniques
    engine.dispose()

    _run_alembic("downgrade", "5b8e2f4a9c13", url=url)
    engine = create_engine(url, future=True)
    assert "recommendation_dismissals" not in inspect(engine).get_table_names()
    engine.dispose()
