"""Package the MLflow-format model folder of a tracked run (our own MLmodel reader)."""

from __future__ import annotations

from test_mlflow_model_import import REQS, SKLEARN
from test_tracking import T, World, client  # noqa: F401


def test_package_a_run_that_logged_a_model(client) -> None:  # noqa: F811
    w = World(client)
    rid = w.run(name="fit")["id"]
    for path, data in (
        ("model/MLmodel", SKLEARN.encode()),
        ("model/model.pkl", b"\x80\x04fake"),
        ("model/requirements.txt", REQS.encode()),
        ("other/readme.txt", b"hi"),
    ):
        assert w.c.put(f"{T}/runs/{rid}/files/{path}", content=data, headers=w.admin).status_code in (200, 201)
    r = w.c.post(f"{T}/runs/{rid}/model-package", json={"name": "from-run", "path": "model"}, headers=w.admin)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["flavor"] == "sklearn" and p["name"] == "from-run" and p["files"][0]["path"] == "model.pkl"
    r = w.c.post(f"{T}/runs/{rid}/model-package", json={"name": "nope", "path": "other"}, headers=w.admin)
    assert r.status_code == 422 and r.json()["code"] == "mlflow_model_not_found"
    viewer = w.user("viewer@example.com", role="viewer")
    r = w.c.post(f"{T}/runs/{rid}/model-package", json={"name": "v", "path": "model"}, headers=viewer)
    assert r.status_code in (403, 404)


def test_importer_packages_models_whose_files_came_along(client) -> None:  # noqa: F811
    from types import SimpleNamespace

    from sqlalchemy import select

    from pycaret_server.db import ModelPackage, RegisteredModel, RegisteredModelVersion, TrackingRun, User
    from pycaret_server.db import session as sess_mod
    from pycaret_server.tracking import importer

    assert importer._model_folder("runs:/abc/model/sub") == "model/sub"
    assert importer._model_folder("mlflow-artifacts:/1/abc/artifacts/m") == "m"
    assert importer._model_folder(None) == "model" and importer._model_folder("models:/x/1") == "model"

    w = World(client)
    rid = w.run(name="src")["id"]
    for path, data in (("model/MLmodel", SKLEARN.encode()), ("model/model.pkl", b"\x80\x04fake")):
        assert w.c.put(f"{T}/runs/{rid}/files/{path}", content=data, headers=w.admin).status_code in (200, 201)
    with sess_mod.session_factory() as db:
        user = db.scalars(select(User)).first()
        tr = db.get(TrackingRun, rid)
        rm = RegisteredModel(workspace_id=tr.workspace_id, name="churn", created_by=user.id)
        db.add(rm)
        db.flush()
        v = RegisteredModelVersion(
            registered_model_id=rm.id, version=1, run_id=rid, stored_path="tracking-model:x", status="staging",
            deployable=False, source="s",
        )
        db.add(v)
        db.commit()
        j = SimpleNamespace(db=db, user=user, workspace_id=tr.workspace_id, counts={})
        importer._make_servable(j, rid, f"runs:/{rid}/model", v, "churn")
        pkg = db.scalars(select(ModelPackage)).one()
        assert pkg.flavor == "sklearn" and pkg.registered_model_version_id == v.id and j.counts["servable"] == 1
        # a run without an MLmodel file is left alone
        j2 = SimpleNamespace(db=db, user=user, workspace_id=tr.workspace_id, counts={})
        importer._make_servable(j2, rid, f"runs:/{rid}/nothing", v, "churn")
        assert j2.counts == {} and len(list(db.scalars(select(ModelPackage)))) == 1
