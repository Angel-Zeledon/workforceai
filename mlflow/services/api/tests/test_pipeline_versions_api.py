"""Pipeline versions, git style: labels, diff, results, restore and fork."""

from __future__ import annotations

import pytest
from _project_world import World, client, make_world  # noqa: F401

SEL = {"mode": "single", "model_id": "lr"}


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _patch(w: World, spec_id: str, who: str = "admin", **body):
    return w.client.patch(f"/api/v1/pipeline-specs/{spec_id}", json=body, headers=w.h(who))


def _scaler(sid="s1", columns=("x",)):
    return {
        "id": sid,
        "type": "standard_scaler",
        "columns": list(columns),
        "params": {},
        "enabled": True,
    }


def _diff(w: World, a: str, b: str, who: str = "viewer"):
    return w.client.get(f"/api/v1/pipeline-specs/{a}/diff/{b}", headers=w.h(who))


def _scored_run(w: World, spec_id: str, version: int, value: float, ranked_by="Accuracy", **kw):
    from pycaret_server.db import Run
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        run = Run(
            experiment_id=w.experiment,
            status=kw.get("status", "succeeded"),
            created_by=w.ids["admin"],
            pipeline_spec_id=spec_id,
            pipeline_spec_version=version,
            metrics_summary={
                "rows": 1,
                "best": {"Model": "Logistic Regression", ranked_by: value},
                "ranked_by": ranked_by,
            },
        )
        db.add(run)
        db.commit()
        return run.id


# -------------------------------------------------------------------- labels


def test_label_is_saved_trimmed_and_listed(world: World) -> None:
    r = _patch(world, world.spec, steps=[_scaler()], label="  scale   x \n now ")
    assert r.status_code == 201, r.text
    assert r.json()["label"] == "scale x now"
    fam = r.json()["family_id"]
    versions = world.client.get(
        f"/api/v1/pipeline-specs/family/{fam}/versions", headers=world.h("viewer")
    ).json()
    assert [v["label"] for v in versions] == [None, "scale x now"]
    # A new version without a label does not inherit the previous one.
    r3 = _patch(world, r.json()["id"], steps=[])
    assert r3.json()["label"] is None


def test_label_over_the_limit_is_refused(world: World) -> None:
    assert _patch(world, world.spec, label="x" * 141).status_code == 422


# ---------------------------------------------------------------------- diff


def test_diff_between_versions(world: World) -> None:
    v2 = _patch(world, world.spec, steps=[_scaler()], label="scale x").json()
    d = _diff(world, world.spec, v2["id"])
    assert d.status_code == 200, d.text
    body = d.json()
    assert body["a"]["version"] == 1 and body["b"]["version"] == 2
    assert body["b"]["label"] == "scale x"
    assert [s["type"] for s in body["diff"]["steps"]["added"]] == ["standard_scaler"]
    assert body["diff"]["identical"] is False
    assert body["results"]["a"] is None and body["results"]["b"] is None
    assert body["results"]["runs_a"] == 0


def test_diff_models_and_validation(world: World) -> None:
    v2 = _patch(
        world,
        world.spec,
        model_selection={
            "mode": "compare",
            "models": [{"id": "lr", "mode": "auto", "params": {}}],
            "validation": {"fold": 5},
        },
    )
    assert v2.status_code == 201, v2.text
    d = _diff(world, world.spec, v2.json()["id"]).json()["diff"]
    assert d["validation"][0]["key"] == "fold"
    assert d["models"]["counts"] == {"added": 0, "removed": 0, "changed": 0}


def test_diff_with_itself_is_identical(world: World) -> None:
    d = _diff(world, world.spec, world.spec).json()
    assert d["diff"]["identical"] is True


def test_diff_results_show_stored_metrics_and_delta(world: World) -> None:
    v2 = _patch(world, world.spec, steps=[_scaler()]).json()
    ra = _scored_run(world, world.spec, 1, 0.71, "AUC")
    _scored_run(world, world.spec, 1, 0.65, "AUC")
    rb = _scored_run(world, v2["id"], 2, 0.74, "AUC")
    _scored_run(world, v2["id"], 2, 0.99, "AUC", status="failed")  # not counted
    res = _diff(world, world.spec, v2["id"]).json()["results"]
    assert res["metric"] == "AUC" and res["greater_is_better"] is True
    assert res["a"]["run_id"] == ra and res["a"]["value"] == 0.71
    assert res["b"]["run_id"] == rb and res["b"]["value"] == 0.74
    assert res["delta"] == pytest.approx(0.03)
    assert res["improved"] is True
    assert res["runs_a"] == 2 and res["runs_b"] == 1


def test_diff_results_lower_is_better_metric(world: World) -> None:
    v2 = _patch(world, world.spec, steps=[_scaler()]).json()
    _scored_run(world, world.spec, 1, 10.0, "MAE")
    _scored_run(world, v2["id"], 2, 12.0, "MAE")
    res = _diff(world, world.spec, v2["id"]).json()["results"]
    assert res["greater_is_better"] is False
    assert res["improved"] is False


def test_diff_results_when_one_version_has_no_run(world: World) -> None:
    v2 = _patch(world, world.spec, steps=[_scaler()]).json()
    _scored_run(world, v2["id"], 2, 0.8)
    res = _diff(world, world.spec, v2["id"]).json()["results"]
    assert res["a"] is None and res["b"]["value"] == 0.8
    assert res["delta"] is None and res["improved"] is None


def test_diff_ignores_runs_ranked_by_another_metric(world: World) -> None:
    v2 = _patch(world, world.spec, steps=[_scaler()]).json()
    _scored_run(world, world.spec, 1, 0.5, "F1")
    _scored_run(world, v2["id"], 2, 0.8, "Accuracy")
    res = _diff(world, world.spec, v2["id"]).json()["results"]
    assert res["metric"] == "Accuracy"
    assert res["a"] is None and res["delta"] is None


def test_diff_roles_and_isolation(world: World) -> None:
    v2 = _patch(world, world.spec, steps=[_scaler()]).json()
    for who in ("viewer", "wsviewer", "editor"):
        assert _diff(world, world.spec, v2["id"], who).status_code == 200, who
    assert _diff(world, world.spec, v2["id"], "outsider").status_code == 404
    assert _diff(world, world.spec, "nope").status_code == 404


def test_diff_other_pipeline_is_refused(world: World) -> None:
    other = world.client.post(
        f"/api/v1/projects/{world.project}/pipeline-specs",
        json={"name": "Other", "task": "classification", "target_column": "y", "model_selection": SEL},
        headers=world.h("admin"),
    ).json()
    r = _diff(world, world.spec, other["id"])
    assert r.status_code == 422
    assert r.json()["code"] == "pipeline_versions_different_family"


def test_diff_of_a_version_in_another_project_is_404_for_outsiders(world: World) -> None:
    other_project = world.client.post(
        f"/api/v1/workspaces/{world.ws}/projects", json={"name": "Hidden"}, headers=world.h("admin")
    ).json()["id"]
    hidden = world.client.post(
        f"/api/v1/projects/{other_project}/pipeline-specs",
        json={"name": "H", "task": "classification", "target_column": "y", "model_selection": SEL},
        headers=world.h("admin"),
    ).json()["id"]
    assert _diff(world, world.spec, hidden, "outsider").status_code == 404
    assert _diff(world, hidden, world.spec, "outsider").status_code == 404


def test_diff_works_on_soft_deleted_versions(world: World) -> None:
    v2 = _patch(world, world.spec, steps=[_scaler()]).json()
    assert (
        world.client.delete(f"/api/v1/pipeline-specs/{v2['id']}", headers=world.h("admin")).status_code
        == 204
    )
    r = _diff(world, world.spec, v2["id"])
    assert r.status_code == 200
    assert r.json()["a"]["deleted"] is True and r.json()["b"]["deleted"] is True


def test_diff_dataset_change_names_the_sources(world: World) -> None:
    from pycaret_server.db import Dataset, DataSource, PipelineSpec
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        src = DataSource(
            workspace_id=world.ws,
            name="orders.csv",
            kind="csv_upload",
            config={},
            created_by=world.ids["admin"],
        )
        db.add(src)
        db.flush()
        ds = Dataset(
            workspace_id=world.ws, data_source_id=src.id, version=1, created_by=world.ids["admin"]
        )
        db.add(ds)
        db.flush()
        spec = db.get(PipelineSpec, world.spec)
        v2 = PipelineSpec(
            experiment_id=spec.experiment_id,
            dataset_id=ds.id,
            name=spec.name,
            family_id=spec.family_id,
            version=2,
            steps_json=[],
            model_selection_json=dict(spec.model_selection_json),
            created_by=world.ids["admin"],
        )
        db.add(v2)
        db.commit()
        v2_id = v2.id
    d = _diff(world, world.spec, v2_id).json()["diff"]
    assert d["dataset"]["from"] is None
    assert d["dataset"]["to"]["name"] == "orders.csv"


# ------------------------------------------------------------------- restore


def test_restore_makes_a_new_latest_version(world: World) -> None:
    v2 = _patch(world, world.spec, steps=[_scaler()], label="add scaler").json()
    r = world.client.post(
        f"/api/v1/pipeline-specs/{world.spec}/restore", json={}, headers=world.h("editor")
    )
    assert r.status_code == 201, r.text
    v3 = r.json()
    assert v3["version"] == 3 and v3["family_id"] == v2["family_id"]
    assert v3["steps"] == [] and v3["restored_from_version"] == 1
    # History is untouched.
    old = world.client.get(f"/api/v1/pipeline-specs/{v2['id']}", headers=world.h("viewer")).json()
    assert old["version"] == 2 and len(old["steps"]) == 1
    assert _diff(world, v2["id"], v3["id"]).json()["diff"]["steps"]["counts"]["removed"] == 1


def test_restore_with_a_label(world: World) -> None:
    _patch(world, world.spec, steps=[_scaler()])
    r = world.client.post(
        f"/api/v1/pipeline-specs/{world.spec}/restore",
        json={"label": "back to basics"},
        headers=world.h("admin"),
    )
    assert r.json()["label"] == "back to basics"


def test_restore_of_the_latest_is_refused_and_viewers_cannot_restore(world: World) -> None:
    r = world.client.post(
        f"/api/v1/pipeline-specs/{world.spec}/restore", json={}, headers=world.h("admin")
    )
    assert r.status_code == 409 and r.json()["code"] == "pipeline_version_is_latest"
    v2 = _patch(world, world.spec, steps=[_scaler()]).json()
    r = world.client.post(
        f"/api/v1/pipeline-specs/{world.spec}/restore", json={}, headers=world.h("viewer")
    )
    assert r.status_code == 403
    assert v2["version"] == 2


# ---------------------------------------------------------------------- fork


def test_clone_records_where_it_came_from(world: World) -> None:
    v2 = _patch(world, world.spec, steps=[_scaler()]).json()
    r = world.client.post(
        f"/api/v1/pipeline-specs/{world.spec}/clone", json={"name": "Fork"}, headers=world.h("editor")
    )
    assert r.status_code == 201, r.text
    fork = r.json()
    assert fork["family_id"] != v2["family_id"] and fork["version"] == 1
    assert fork["forked_from"] == {
        "spec_id": world.spec,
        "version": 1,
        "name": "S",
        "deleted": False,
    }
    # Later versions of the fork keep the origin.
    f2 = _patch(world, fork["id"], steps=[_scaler()]).json()
    assert f2["forked_from"]["version"] == 1
    # And so does the version list.
    versions = world.client.get(
        f"/api/v1/pipeline-specs/family/{fork['family_id']}/versions", headers=world.h("viewer")
    ).json()
    assert all(v["forked_from"]["spec_id"] == world.spec for v in versions)


def test_fork_of_a_later_version_copies_that_version(world: World) -> None:
    v2 = _patch(world, world.spec, steps=[_scaler()]).json()
    fork = world.client.post(
        f"/api/v1/pipeline-specs/{v2['id']}/clone", json={}, headers=world.h("admin")
    ).json()
    assert len(fork["steps"]) == 1
    assert fork["forked_from"]["version"] == 2


def test_fork_origin_survives_deletion_of_the_source(world: World) -> None:
    fork = world.client.post(
        f"/api/v1/pipeline-specs/{world.spec}/clone", json={}, headers=world.h("admin")
    ).json()
    world.client.delete(f"/api/v1/pipeline-specs/{world.spec}", headers=world.h("admin"))
    got = world.client.get(f"/api/v1/pipeline-specs/{fork['id']}", headers=world.h("viewer")).json()
    assert got["forked_from"]["deleted"] is True
    assert got["forked_from"]["spec_id"] == world.spec


def test_plain_pipelines_have_no_origin(world: World) -> None:
    got = world.client.get(f"/api/v1/pipeline-specs/{world.spec}", headers=world.h("viewer")).json()
    assert got["forked_from"] is None and got["label"] is None
    assert got["restored_from_version"] is None



def test_diff_is_rate_limited_per_user(world: World, monkeypatch) -> None:
    """The version diff reads runs: a scripted caller gets 429, not unbounded work."""
    from pycaret_server.config import get_settings

    monkeypatch.setattr(get_settings(), "rate_limit_pipeline_diff", 2)
    codes = [_diff(world, world.spec, world.spec).status_code for _ in range(4)]
    assert codes[:2] == [200, 200], codes
    assert 429 in codes[2:], codes
