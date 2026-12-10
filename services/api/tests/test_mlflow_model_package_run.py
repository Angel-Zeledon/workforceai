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
