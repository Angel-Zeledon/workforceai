"""Tracking: runs logged from the user's own code (native API, caps, auth, files, models)."""

from __future__ import annotations

from collections.abc import Callable, Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker

API = "/api/v1"
T = f"{API}/tracking"
PW = "supersecret-pass"


def _make_client(tmp_path, monkeypatch, **env: str) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    base = {
        "PYCARET_DATABASE_URL": f"sqlite:///{db_file}",
        "PYCARET_JWT_SECRET": "test-secret-only-please",
        "PYCARET_ARTIFACT_DIR": str(tmp_path / "artifacts"),
        "PYCARET_ALLOW_PUBLIC_SIGNUP": "true",
        "PYCARET_DEMO_ENABLED": "true",
        "PYCARET_RATE_LIMIT_DEMO_IP": "0",
        "PYCARET_RATE_LIMIT_API_KEY": "0",
        "PYCARET_RATE_LIMIT_TRACKING_WRITES": "0",
        "PYCARET_RATE_LIMIT_TRACKING_RUNS": "0",
    }
    for k, v in {**base, **env}.items():
        monkeypatch.setenv(k, v)
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _record):  # noqa: ANN001
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    sess_mod.engine = engine
    sess_mod.session_factory = sessionmaker(
        bind=engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(engine)
    try:
        with TestClient(create_app()) as c:
            yield c
    finally:
        get_settings.cache_clear()


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    yield from _make_client(tmp_path, monkeypatch)


@pytest.fixture
def make(tmp_path, monkeypatch) -> Callable[..., TestClient]:
    """Build a client with extra settings: ``c = make(PYCARET_TRACKING_...=...)``."""
    gens: list[Generator[TestClient]] = []

    def build(**env: str) -> TestClient:
        gen = _make_client(tmp_path, monkeypatch, **env)
        gens.append(gen)
        return next(gen)

    yield build
    for g in gens:
        g.close()


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class World:
    def __init__(self, client: TestClient) -> None:
        self.c = client
        r = client.post(
            f"{API}/setup/bootstrap",
            json={"email": "admin@example.com", "password": PW, "workspace_name": "ws"},
        )
        assert r.status_code == 201, r.text
        self.admin = _h(r.json()["access_token"])
        self.ws = client.get(f"{API}/workspaces", headers=self.admin).json()[0]["id"]
        r = client.post(
            f"{API}/workspaces/{self.ws}/projects", json={"name": "proj"}, headers=self.admin
        )
        assert r.status_code == 201, r.text
        self.project = r.json()["id"]

    def key(self, scopes: list[str], *, workspace: bool = False, headers=None) -> dict[str, str]:
        body: dict = {"name": "k", "scopes": scopes}
        if workspace:
            body["workspace_id"] = self.ws
        r = self.c.post(f"{API}/auth/api-keys", json=body, headers=headers or self.admin)
        assert r.status_code == 201, r.text
        return {"X-API-Key": r.json()["token"]}

    def experiment(self, h=None, name="exp") -> str:
        r = self.c.post(
            f"{T}/experiments", json={"project_id": self.project, "name": name}, headers=h or self.admin
        )
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def run(self, h=None, **body) -> dict:
        exp = body.pop("experiment_id", None) or self.experiment(h)
        r = self.c.post(f"{T}/runs", json={"experiment_id": exp, **body}, headers=h or self.admin)
        assert r.status_code == 201, r.text
        return r.json()

    def user(self, email: str, role: str = "member") -> dict[str, str]:
        r = self.c.post(
            f"{API}/auth/signup", json={"email": email, "password": PW, "accept_terms": True}
        )
        assert r.status_code in (200, 201), r.text
        h = _h(r.json()["access_token"])
        uid = self.c.get(f"{API}/auth/me", headers=h).json()["id"]
        r = self.c.post(
            f"{API}/workspaces/{self.ws}/members",
            json={"user_id": uid, "email": email, "role": role},
            headers=self.admin,
        )
        assert r.status_code in (200, 201), r.text
        return h


@pytest.fixture
def w(client) -> World:
    return World(client)


def _code(r) -> str:
    return r.json()["code"]


# ---------------------------------------------------------------- the flow


def test_log_a_run_end_to_end(w: World) -> None:
    c = w.c
    run = w.run(name="baseline", params={"lr": 0.1, "layers": 3}, tags={"team": "ml"})
    rid = run["id"]
    assert run["status"] == "running" and run["source"] == "code" and run["name"] == "baseline"
    assert run["params"] == {"lr": "0.1", "layers": "3"}

    for step in range(5):
        r = c.post(
            f"{T}/runs/{rid}/metrics",
            json={"metrics": [{"key": "loss", "value": 1.0 / (step + 1), "step": step}]},
            headers=w.admin,
        )
        assert r.status_code == 200 and r.json()["metrics"] == 1
    r = c.post(
        f"{T}/runs/{rid}/log-batch",
        json={
            "params": {"optimizer": "adam"},
            "tags": {"stage": "dev"},
            "metrics": [
                {"key": "acc", "value": 0.9, "step": 4, "timestamp": 1_700_000_000_000},
                {"key": "acc", "value": 0.7, "step": 1, "timestamp": 1_700_000_001_000},
            ],
        },
        headers=w.admin,
    )
    assert r.status_code == 200, r.text

    got = c.get(f"{T}/runs/{rid}", headers=w.admin).json()
    assert got["metrics"]["loss"]["value"] == pytest.approx(0.2) and got["metrics"]["loss"]["step"] == 4
    assert got["metrics"]["acc"]["value"] == 0.9  # highest step wins, not the last request
    assert got["params"]["optimizer"] == "adam" and got["tags"] == {"stage": "dev", "team": "ml"}
    assert got["counts"]["metric_points"] == 7 and got["counts"]["metrics"] == 2

    hist = c.get(f"{T}/runs/{rid}/metrics", params={"key": "loss"}, headers=w.admin).json()
    assert [p["step"] for p in hist["metrics"]["loss"]] == [0, 1, 2, 3, 4]
    thin = c.get(f"{T}/runs/{rid}/metrics", params={"max_points": 2}, headers=w.admin).json()
    assert [p["step"] for p in thin["metrics"]["loss"]] == [0, 4]

    r = c.post(f"{T}/runs/{rid}/finish", json={"status": "succeeded"}, headers=w.admin)
    assert r.status_code == 200 and r.json()["status"] == "succeeded"
    assert r.json()["duration_ms"] is not None
    assert c.post(f"{T}/runs/{rid}/finish", json={"status": "nope"}, headers=w.admin).status_code == 422


def test_runs_show_in_the_project_list_with_the_code_badge(w: World) -> None:
    run = w.run(name="my run")
    w.c.post(
        f"{T}/runs/{run['id']}/metrics",
        json={"metrics": [{"key": "f1", "value": 0.8}]},
        headers=w.admin,
    )
    items = w.c.get(f"{API}/projects/{w.project}/runs", headers=w.admin).json()["items"]
    item = next(i for i in items if i["id"] == run["id"])
    assert item["source"] == "code" and item["tracking_name"] == "my run"
    assert item["primary_metric"] == "f1" and item["primary_metric_value"] == 0.8
    one = w.c.get(f"{API}/runs/{run['id']}", headers=w.admin).json()
    assert one["source"] == "code" and one["tracking_name"] == "my run"


def test_experiment_is_get_or_create_and_listed(w: World) -> None:
    a = w.c.post(f"{T}/experiments", json={"project_id": w.project, "name": "e1"}, headers=w.admin)
    b = w.c.post(f"{T}/experiments", json={"project_id": w.project, "name": "e1"}, headers=w.admin)
    assert a.json()["id"] == b.json()["id"]
    assert a.json()["created"] is True and b.json()["created"] is False
    w.run(experiment_id=a.json()["id"])
    rows = w.c.get(f"{T}/projects/{w.project}/experiments", headers=w.admin).json()
    assert [(e["name"], e["runs"]) for e in rows] == [("e1", 1)]


def test_an_experiment_name_of_an_automl_experiment_is_a_conflict(w: World) -> None:
    r = w.c.post(
        f"{API}/projects/{w.project}/experiments",
        json={"name": "auto", "task": "classification", "target": "y"},
        headers=w.admin,
    )
    assert r.status_code == 201, r.text
    r = w.c.post(f"{T}/experiments", json={"project_id": w.project, "name": "auto"}, headers=w.admin)
    assert r.status_code == 409 and _code(r) == "tracking_experiment_name_taken"


def test_params_cannot_change_but_tags_can(w: World) -> None:
    rid = w.run()["id"]
    p = f"{T}/runs/{rid}/params"
    assert w.c.post(p, json={"params": {"a": 1}}, headers=w.admin).status_code == 200
    assert w.c.post(p, json={"params": {"a": "1"}}, headers=w.admin).status_code == 200  # same value
    r = w.c.post(p, json={"params": {"a": 2}}, headers=w.admin)
    assert r.status_code == 409 and _code(r) == "tracking_param_conflict"
    t = f"{T}/runs/{rid}/tags"
    w.c.post(t, json={"tags": {"x": "1"}}, headers=w.admin)
    w.c.post(t, json={"tags": {"x": "2"}}, headers=w.admin)
    assert w.c.get(f"{T}/runs/{rid}", headers=w.admin).json()["tags"] == {"x": "2"}


@pytest.mark.parametrize(
    "metric",
    [
        {"key": "m", "value": None},
        {"key": "m", "value": "abc"},
        {"key": "m", "value": True},
        {"key": "", "value": 1},
        {"key": "m", "value": 1, "step": 1.5},
        {"key": "m", "value": 1, "timestamp": -5},
    ],
)
def test_bad_metrics_are_refused_and_nothing_is_stored(w: World, metric) -> None:
    rid = w.run()["id"]
    r = w.c.post(
        f"{T}/runs/{rid}/metrics",
        json={"metrics": [{"key": "ok", "value": 1}, metric]},
        headers=w.admin,
    )
    assert r.status_code == 422 and _code(r) in ("tracking_metric_invalid", "tracking_key_invalid")
    assert w.c.get(f"{T}/runs/{rid}", headers=w.admin).json()["counts"]["metric_points"] == 0


# -------------------------------------------------------------------- caps


def test_caps_on_params_tags_metrics_and_batches(make) -> None:
    c = make(
        PYCARET_TRACKING_MAX_PARAMS_PER_RUN="3",
        PYCARET_TRACKING_MAX_TAGS_PER_RUN="2",
        PYCARET_TRACKING_MAX_METRIC_KEYS_PER_RUN="2",
        PYCARET_TRACKING_MAX_METRIC_POINTS_PER_RUN="5",
        PYCARET_TRACKING_MAX_BATCH_METRICS="4",
        PYCARET_TRACKING_MAX_PARAM_VALUE_LENGTH="5",
    )
    w = World(c)
    rid = w.run()["id"]
    base = f"{T}/runs/{rid}"

    r = c.post(f"{base}/params", json={"params": {"a": 1, "b": 2, "c": 3, "d": 4}}, headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_too_many_params"
    assert c.post(f"{base}/params", json={"params": {"a": 1, "b": 2, "c": 3}}, headers=w.admin).status_code == 200
    assert _code(c.post(f"{base}/params", json={"params": {"e": 1}}, headers=w.admin)) == "tracking_too_many_params"
    r = c.post(f"{base}/params", json={"params": {"e": "toolongvalue"}}, headers=w.admin)
    assert _code(r) in ("tracking_value_too_long", "tracking_too_many_params")

    assert _code(c.post(f"{base}/tags", json={"tags": {"1": 1, "2": 2, "3": 3}}, headers=w.admin)) == "tracking_too_many_tags"

    r = c.post(
        f"{base}/metrics",
        json={"metrics": [{"key": f"m{i}", "value": 1} for i in range(3)]},
        headers=w.admin,
    )
    assert _code(r) == "tracking_too_many_metric_keys"
    r = c.post(
        f"{base}/metrics",
        json={"metrics": [{"key": "m", "value": 1, "step": i} for i in range(5)]},
        headers=w.admin,
    )
    assert _code(r) == "tracking_batch_too_large"
    assert c.post(f"{base}/metrics", json={"metrics": [{"key": "m", "value": 1, "step": i} for i in range(4)]}, headers=w.admin).status_code == 200
    assert c.post(f"{base}/metrics", json={"metrics": [{"key": "m", "value": 1, "step": 9}]}, headers=w.admin).status_code == 200
    r = c.post(f"{base}/metrics", json={"metrics": [{"key": "m", "value": 1, "step": 10}]}, headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_too_many_metric_points"
    assert c.get(f"{base}", headers=w.admin).json()["counts"]["metric_points"] == 5


def test_value_and_key_length_limits(w: World) -> None:
    rid = w.run()["id"]
    r = w.c.post(f"{T}/runs/{rid}/params", json={"params": {"k": "x" * 6001}}, headers=w.admin)
    assert _code(r) == "tracking_value_too_long"
    r = w.c.post(f"{T}/runs/{rid}/params", json={"params": {"k" * 251: 1}}, headers=w.admin)
    assert _code(r) == "tracking_key_invalid"
    r = w.c.post(f"{T}/runs/{rid}/tags", json={"tags": {"bad\x01": 1}}, headers=w.admin)
    assert _code(r) == "tracking_key_invalid"


def test_run_creation_rate_limit(make) -> None:
    c = make(PYCARET_RATE_LIMIT_TRACKING_RUNS="2")
    w = World(c)
    exp = w.experiment()
    for _ in range(2):
        assert c.post(f"{T}/runs", json={"experiment_id": exp}, headers=w.admin).status_code == 201
    r = c.post(f"{T}/runs", json={"experiment_id": exp}, headers=w.admin)
    assert r.status_code == 429 and "Retry-After" in r.headers


def test_write_rate_limit(make) -> None:
    c = make(PYCARET_RATE_LIMIT_TRACKING_WRITES="4")
    w = World(c)
    rid = w.run()["id"]  # experiment + run = 2 writes
    codes = [
        c.post(f"{T}/runs/{rid}/metrics", json={"metrics": [{"key": "m", "value": 1}]}, headers=w.admin).status_code
        for _ in range(4)
    ]
    assert codes == [200, 200, 429, 429]


# ------------------------------------------------------------------- files


def test_file_upload_download_list_and_replace(w: World) -> None:
    rid = w.run()["id"]
    url = f"{T}/runs/{rid}/files/plots/curve.png"
    r = w.c.put(url, content=b"\x89PNG-bytes", headers=w.admin)
    assert r.status_code == 201 and r.json()["size_bytes"] == 10 and r.json()["name"] == "plots/curve.png"
    d = w.c.get(url, headers=w.admin)
    assert d.content == b"\x89PNG-bytes"
    assert d.headers["content-type"] == "application/octet-stream"
    assert d.headers["x-content-type-options"] == "nosniff"
    assert d.headers["content-disposition"].startswith("attachment")
    w.c.put(url, content=b"v2", headers=w.admin)
    assert w.c.get(url, headers=w.admin).content == b"v2"
    files = w.c.get(f"{T}/runs/{rid}/files", headers=w.admin).json()
    assert [(f["name"], f["size_bytes"]) for f in files] == [("plots/curve.png", 2)]
    got = w.c.get(f"{T}/runs/{rid}", headers=w.admin).json()
    assert got["counts"]["files"] == 1 and got["counts"]["file_bytes"] == 2
    assert w.c.get(f"{T}/runs/{rid}/files/nope.txt", headers=w.admin).status_code == 404


@pytest.mark.parametrize("path", ["a%5Cb", "x/%2e%2e/y", "a//b"])
def test_unsafe_file_paths_are_refused(w: World, path) -> None:
    rid = w.run()["id"]
    r = w.c.put(f"{T}/runs/{rid}/files/{path}", content=b"x", headers=w.admin)
    assert r.status_code in (404, 422, 400, 307, 308) or _code(r) == "tracking_file_path_invalid"
    if r.status_code == 422:
        assert _code(r) == "tracking_file_path_invalid"
    assert w.c.get(f"{T}/runs/{rid}/files", headers=w.admin).json() == []


def test_empty_body_is_refused(w: World) -> None:
    rid = w.run()["id"]
    r = w.c.put(f"{T}/runs/{rid}/files/a.txt", content=b"", headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_file_empty"


def test_file_caps(make) -> None:
    c = make(
        PYCARET_TRACKING_MAX_FILE_BYTES="2048",
        PYCARET_TRACKING_MAX_FILES_PER_RUN="2",
        PYCARET_TRACKING_MAX_FILE_BYTES_PER_RUN="3000",
    )
    w = World(c)
    rid = w.run()["id"]
    f = f"{T}/runs/{rid}/files"
    r = c.put(f"{f}/big.bin", content=b"x" * 3000, headers=w.admin)
    # refused from Content-Length, before the body is read (by the gate or by the route)
    assert r.status_code == 413
    assert _code(r) in ("tracking_file_too_large", "upload_exceeds_value_mb_cap")
    assert c.put(f"{f}/a", content=b"x" * 2000, headers=w.admin).status_code == 201
    r = c.put(f"{f}/b", content=b"x" * 1500, headers=w.admin)
    assert r.status_code == 413 and _code(r) == "tracking_run_files_too_large"
    assert c.put(f"{f}/b", content=b"x" * 900, headers=w.admin).status_code == 201
    r = c.put(f"{f}/c", content=b"x", headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_too_many_files"
    # replacing an existing path is not "one more file"
    assert c.put(f"{f}/a", content=b"y" * 1000, headers=w.admin).status_code == 201


def test_files_count_against_the_workspace_storage(w: World) -> None:
    from pycaret_server.billing.plans import _artifact_bytes
    from pycaret_server.db import session as sess_mod

    rid = w.run()["id"]
    w.c.put(f"{T}/runs/{rid}/files/a.bin", content=b"x" * 500, headers=w.admin)
    with sess_mod.session_factory() as db:
        assert _artifact_bytes(db, w.ws) == 500


def test_plan_storage_limit_refuses_uploads(w: World, monkeypatch) -> None:
    from pycaret_server.billing.plans import PlanLimitExceeded

    def full(db, workspace_id, adding=0):  # noqa: ANN001
        raise PlanLimitExceeded(limit="storage", current=100, max_=100, plan="free")

    monkeypatch.setattr("pycaret_server.api.tracking.check_storage_left", full)
    rid = w.run()["id"]
    r = w.c.put(f"{T}/runs/{rid}/files/a.bin", content=b"x" * 500, headers=w.admin)
    assert r.status_code == 402 and _code(r) == "plan_limit"
    assert w.c.get(f"{T}/runs/{rid}/files", headers=w.admin).json() == []


# ------------------------------------------------------------------ models


def test_pickles_are_downloadable_but_never_registered(w: World) -> None:
    import pickle

    rid = w.run()["id"]
    blob = pickle.dumps({"not": "a model"})
    for name in ("model.pkl", "m.joblib", "m.pickle"):
        assert w.c.put(f"{T}/runs/{rid}/files/{name}", content=blob, headers=w.admin).status_code == 201
        r = w.c.post(f"{T}/runs/{rid}/models", json={"file": name, "name": "m"}, headers=w.admin)
        assert r.status_code == 422 and _code(r) == "tracking_pickle_not_deployable"
        assert w.c.get(f"{T}/runs/{rid}/files/{name}", headers=w.admin).content == blob
    # A pickle renamed to .onnx is caught by its first byte, never loaded.
    w.c.put(f"{T}/runs/{rid}/files/sneaky.onnx", content=blob, headers=w.admin)
    r = w.c.post(f"{T}/runs/{rid}/models", json={"file": "sneaky.onnx", "name": "m"}, headers=w.admin)
    assert _code(r) == "tracking_pickle_not_deployable"
    w.c.put(f"{T}/runs/{rid}/files/data.bin", content=b"abc", headers=w.admin)
    r = w.c.post(f"{T}/runs/{rid}/models", json={"file": "data.bin", "name": "m"}, headers=w.admin)
    assert _code(r) == "tracking_model_format_unsupported"
    r = w.c.post(f"{T}/runs/{rid}/models", json={"file": "missing.onnx", "name": "m"}, headers=w.admin)
    assert r.status_code == 404 and _code(r) == "tracking_file_not_found"
    from pycaret_server.db import Pipeline
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Pipeline)) == 0


def test_garbage_onnx_is_rejected(w: World) -> None:
    pytest.importorskip("onnxruntime")
    pytest.importorskip("onnx")
    rid = w.run()["id"]
    w.c.put(f"{T}/runs/{rid}/files/bad.onnx", content=b"definitely not onnx", headers=w.admin)
    r = w.c.post(f"{T}/runs/{rid}/models", json={"file": "bad.onnx", "name": "m"}, headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_model_invalid"


def _fit_onnx(per_column: bool):
    skl2onnx = pytest.importorskip("skl2onnx")
    pytest.importorskip("onnxruntime")
    pytest.importorskip("sklearn")
    import numpy as np
    from skl2onnx.common.data_types import FloatTensorType
    from sklearn.linear_model import LogisticRegression

    rng = np.random.default_rng(0)
    X = rng.normal(size=(200, 2)).astype(np.float32)
    y = (X[:, 0] + X[:, 1] > 0).astype(int)
    model = LogisticRegression().fit(X, y)
    if per_column:
        types = [("f1", FloatTensorType([None, 1])), ("f2", FloatTensorType([None, 1]))]
    else:
        types = [("input", FloatTensorType([None, 2]))]
    try:
        target = model
        if per_column:
            import pandas as pd
            from sklearn.compose import ColumnTransformer
            from sklearn.pipeline import Pipeline

            frame = pd.DataFrame(X, columns=["f1", "f2"])
            target = Pipeline(
                [
                    ("cols", ColumnTransformer([("p", "passthrough", ["f1", "f2"])])),
                    ("clf", LogisticRegression()),
                ]
            ).fit(frame, y)
        clf = target.steps[-1][1] if per_column else target
        onx = skl2onnx.convert_sklearn(
            target, initial_types=types, options={id(clf): {"zipmap": False}}
        )
    except Exception as exc:  # noqa: BLE001 - converter limits are not what this test is about
        pytest.skip(f"skl2onnx cannot convert this model here: {exc}")
    return onx.SerializeToString(), model


@pytest.mark.parametrize("per_column", [True, False])
def test_onnx_model_is_registered_deployed_and_predicts(w: World, per_column) -> None:
    data, model = _fit_onnx(per_column)
    rid = w.run()["id"]
    assert w.c.put(f"{T}/runs/{rid}/files/model.onnx", content=data, headers=w.admin).status_code == 201
    body = {"file": "model.onnx", "name": "from-code-model"}
    if not per_column:
        r = w.c.post(f"{T}/runs/{rid}/models", json=body, headers=w.admin)
        assert r.status_code == 422 and _code(r) == "tracking_model_columns_required"
        body["input_columns"] = ["f1", "f2"]
    r = w.c.post(f"{T}/runs/{rid}/models", json=body, headers=w.admin)
    assert r.status_code == 201, r.text
    pipe = r.json()
    assert pipe["name"] == "from-code-model" and pipe["origin_run_id"] == rid and pipe["version"] == 1
    # the same model again is the same version (no new blob)
    again = w.c.post(f"{T}/runs/{rid}/models", json=body, headers=w.admin).json()
    assert again["id"] == pipe["id"] and again["version"] == 1
    counts = w.c.get(f"{T}/runs/{rid}", headers=w.admin).json()["counts"]
    assert counts["file_bytes"] >= 2 * len(data)  # the registered blob is counted too
    # a different model of the same name is the next version
    newer = w.c.post(f"{T}/runs/{rid}/models", json={**body, "classes": [0, 1]}, headers=w.admin)
    assert newer.status_code == 201 and newer.json()["version"] == 2
    assert newer.json()["family_id"] == pipe["family_id"]

    d = w.c.post(
        f"{API}/pipelines/{pipe['id']}/deployments",
        json={"endpoint_slug": "code-model", "auth_mode": "workspace"},
        headers=w.admin,
    )
    assert d.status_code == 201, d.text
    rows = [{"f1": 2.0, "f2": 1.0}, {"f1": -2.0, "f2": -1.0}]
    p = w.c.post(f"{API}/deployments/code-model/predict", json={"rows": rows}, headers=w.admin)
    assert p.status_code == 200, p.text
    preds = p.json()["predictions"]
    assert [int(x["prediction"]) for x in preds] == [1, 0]
    assert preds[0]["probabilities"]["1"] > 0.5


def test_a_model_of_one_run_cannot_be_registered_by_a_viewer(w: World) -> None:
    rid = w.run()["id"]
    w.c.put(f"{T}/runs/{rid}/files/m.onnx", content=b"x", headers=w.admin)
    viewer = w.user("viewer@example.com", role="viewer")
    r = w.c.post(f"{T}/runs/{rid}/models", json={"file": "m.onnx", "name": "m"}, headers=viewer)
    assert r.status_code == 403


# -------------------------------------------------------------------- auth


def test_scopes() -> None:
    from pycaret_server.auth.scopes import granted_scopes, required_scopes

    assert required_scopes("POST", "/api/v1/tracking/runs") == {"track"}
    assert required_scopes("PUT", "/api/v1/tracking/runs/{run_id}/files/{path}") == {"track"}
    assert required_scopes("GET", "/api/v1/tracking/runs/{run_id}") == {"read", "track"}
    assert required_scopes("POST", "/api/2.0/mlflow/runs/create") == {"track"}
    assert granted_scopes(["track"]) == {"track"}
    assert "track" in granted_scopes(["write"])
    assert "track" not in granted_scopes(["read"]) and "track" not in granted_scopes(["predict"])


def test_a_track_key_logs_but_does_nothing_else(w: World) -> None:
    key = w.key(["track"])
    rid = w.run(h=key)["id"]
    assert w.c.post(f"{T}/runs/{rid}/metrics", json={"metrics": [{"key": "m", "value": 1}]}, headers=key).status_code == 200
    assert w.c.get(f"{T}/runs/{rid}", headers=key).status_code == 200
    # nothing outside tracking
    r = w.c.get(f"{API}/workspaces", headers=key)
    assert r.status_code == 403 and _code(r) == "this_api_key_lacks_the_required_scope"
    r = w.c.post(f"{API}/workspaces/{w.ws}/projects", json={"name": "x"}, headers=key)
    assert r.status_code == 403
    assert w.c.get(f"{API}/projects/{w.project}/runs", headers=key).status_code == 403


def test_a_read_key_reads_but_cannot_log(w: World) -> None:
    rid = w.run()["id"]
    key = w.key(["read"])
    assert w.c.get(f"{T}/runs/{rid}", headers=key).status_code == 200
    for method, path, body in (
        ("POST", f"{T}/experiments", {"project_id": w.project, "name": "n"}),
        ("POST", f"{T}/runs", {"experiment_id": "x"}),
        ("POST", f"{T}/runs/{rid}/metrics", {"metrics": []}),
        ("POST", f"{T}/runs/{rid}/finish", {}),
    ):
        r = w.c.request(method, path, json=body, headers=key)
        assert r.status_code == 403 and _code(r) == "this_api_key_lacks_the_required_scope", path
    r = w.c.put(f"{T}/runs/{rid}/files/a", content=b"x", headers=key)
    assert r.status_code == 403
    assert w.c.post(f"{T}/runs/{rid}/log-batch", json={}, headers=w.key(["predict"])).status_code == 403


def test_a_write_key_can_log(w: World) -> None:
    key = w.key(["read", "write"])
    assert w.run(h=key)["status"] == "running"


def test_unauthenticated_and_foreign_access(w: World) -> None:
    rid = w.run()["id"]
    assert w.c.get(f"{T}/runs/{rid}").status_code == 401
    assert w.c.post(f"{T}/runs", json={"experiment_id": "x"}).status_code == 401
    outsider = w.c.post(
        f"{API}/auth/signup", json={"email": "out@example.com", "password": PW, "accept_terms": True}
    ).json()["access_token"]
    assert w.c.get(f"{T}/runs/{rid}", headers=_h(outsider)).status_code == 404
    assert w.c.post(f"{T}/runs/{rid}/metrics", json={"metrics": []}, headers=_h(outsider)).status_code == 404
    assert w.c.get(f"{T}/runs/nope", headers=w.admin).status_code == 404
    other = w.c.post(
        f"{T}/experiments", json={"project_id": w.project, "name": "x"}, headers=_h(outsider)
    )
    assert other.status_code == 404


def test_project_roles_apply_to_keys(w: World) -> None:
    rid = w.run()["id"]
    viewer = w.user("v@example.com", role="viewer")
    vkey = w.key(["track", "read"], headers=viewer)
    assert w.c.get(f"{T}/runs/{rid}", headers=vkey).status_code == 200
    r = w.c.post(f"{T}/runs/{rid}/metrics", json={"metrics": [{"key": "m", "value": 1}]}, headers=vkey)
    assert r.status_code == 403
    r = w.c.post(f"{T}/experiments", json={"project_id": w.project, "name": "n"}, headers=vkey)
    assert r.status_code == 403


def test_workspace_bound_key_works(w: World) -> None:
    key = w.key(["track"], workspace=True)
    assert w.run(h=key)["workspace_id"] == w.ws


def test_a_run_of_another_kind_is_not_a_code_run(w: World) -> None:
    r = w.c.post(
        f"{API}/projects/{w.project}/experiments",
        json={"name": "auto2", "task": "classification", "target": "y"},
        headers=w.admin,
    )
    eid = r.json()["id"]
    from pycaret_server.db import Run
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        user_id = db.scalar(select(Run.created_by).limit(1)) or ""
        from pycaret_server.db import User

        user_id = db.scalar(select(User.id).limit(1))
        run = Run(experiment_id=eid, status="succeeded", created_by=user_id)
        db.add(run)
        db.commit()
        rid = run.id
    assert w.c.get(f"{T}/runs/{rid}", headers=w.admin).status_code == 404
    assert w.c.post(f"{T}/runs/{rid}/metrics", json={"metrics": []}, headers=w.admin).status_code == 404
    assert (
        w.c.post(f"{T}/runs", json={"experiment_id": eid}, headers=w.admin).status_code == 404
    )


def test_demo_accounts_cannot_log(client) -> None:
    r = client.post(f"{API}/auth/demo", json={"accept_terms": True})
    assert r.status_code == 201, r.text
    h = _h(r.json()["access_token"])
    ws = client.get(f"{API}/workspaces", headers=h).json()[0]["id"]
    project = client.get(f"{API}/workspaces/{ws}/projects", headers=h).json()[0]["id"]
    r = client.post(f"{T}/experiments", json={"project_id": project, "name": "e"}, headers=h)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "demo_restricted"
    r = client.post("/api/2.0/mlflow/experiments/create", json={"name": "e"}, headers=h)
    assert r.status_code == 403
    # reading stays possible
    assert client.get(f"{T}/projects/{project}/experiments", headers=h).status_code == 200


# ---------------------------------------------------------------- compare


def test_compare_shows_param_differences_and_final_metrics(w: World) -> None:
    exp = w.experiment()
    a = w.run(experiment_id=exp, name="a", params={"lr": 0.1, "same": "x"})["id"]
    b = w.run(experiment_id=exp, name="b", params={"lr": 0.2, "same": "x", "only_b": 1})["id"]
    for rid, v in ((a, 0.5), (b, 0.8)):
        w.c.post(
            f"{T}/runs/{rid}/metrics",
            json={"metrics": [{"key": "acc", "value": v - 0.1, "step": 0}, {"key": "acc", "value": v, "step": 1}]},
            headers=w.admin,
        )
    r = w.c.get(f"{T}/compare", params=[("run_id", a), ("run_id", b)], headers=w.admin)
    assert r.status_code == 200, r.text
    body = r.json()
    params = {p["key"]: p for p in body["params"]}
    assert params["lr"]["differs"] is True and params["lr"]["values"] == ["0.1", "0.2"]
    assert params["same"]["differs"] is False
    assert params["only_b"]["values"] == [None, "1"] and params["only_b"]["differs"] is True
    assert body["metrics"] == [{"key": "acc", "values": [0.5, 0.8]}]
    assert [len(s) for s in body["series"]["acc"]] == [2, 2]
    assert [x["name"] for x in body["runs"]] == ["a", "b"]
    one = w.c.get(f"{T}/compare", params=[("run_id", a)], headers=w.admin)
    assert one.status_code == 422 and _code(one) == "tracking_compare_needs_runs"
    too_many = w.c.get(f"{T}/compare", params=[("run_id", str(i)) for i in range(21)], headers=w.admin)
    assert _code(too_many) == "tracking_compare_needs_runs"


# ------------------------------------------------------------------ cleanup


def test_deleting_an_experiment_removes_its_tracking_data_and_files(w: World, tmp_path) -> None:
    from pycaret_server.db import TrackingFile, TrackingKV, TrackingMetric, TrackingRun
    from pycaret_server.db import session as sess_mod

    exp = w.experiment()
    rid = w.run(experiment_id=exp, params={"a": 1})["id"]
    w.c.post(f"{T}/runs/{rid}/metrics", json={"metrics": [{"key": "m", "value": 1}]}, headers=w.admin)
    w.c.put(f"{T}/runs/{rid}/files/a.txt", content=b"hello", headers=w.admin)
    stored = [p for p in (tmp_path / "artifacts").rglob("*") if p.is_file() and p.read_bytes() == b"hello"]
    assert stored
    r = w.c.delete(f"{API}/projects/{w.project}/experiments/{exp}", headers=w.admin)
    assert r.status_code == 204, r.text
    with sess_mod.session_factory() as db:
        for model in (TrackingFile, TrackingKV, TrackingMetric, TrackingRun):
            assert db.scalar(select(func.count()).select_from(model)) == 0, model
    assert not [p for p in (tmp_path / "artifacts").rglob("*") if p.is_file() and p.read_bytes() == b"hello"]


def test_deleting_a_project_removes_tracking_data(w: World) -> None:
    from pycaret_server.db import TrackingRun
    from pycaret_server.db import session as sess_mod

    w.run()
    r = w.c.delete(f"{API}/workspaces/{w.ws}/projects/{w.project}", headers=w.admin)
    assert r.status_code == 204, r.text
    with sess_mod.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(TrackingRun)) == 0


def test_nginx_routes_tracking_and_the_protocol_prefix_to_the_api() -> None:
    import re
    from pathlib import Path

    conf = (Path(__file__).resolve().parents[3] / "infra" / "docker" / "nginx.ui.conf").read_text(
        encoding="utf8"
    )
    blocks = {
        m.group(1).strip(): m.group(2)
        for m in re.finditer(r"location\s+([^{]+)\{(.*?)\n  \}", conf, re.S)
    }
    # /api/2.0/mlflow/... is served by the generic /api/ proxy (no SPA fallback in the way).
    assert "proxy_pass http://pycaret_api;" in blocks["/api/"]
    assert "/api/2.0/".startswith("/api/")
    # File uploads may exceed the 8 MB default body size.
    files = blocks[r"~ ^/api/(v1/tracking/runs/[^/]+/files/|2\.0/mlflow-artifacts/artifacts/)"]
    assert "client_max_body_size 55m;" in files and "proxy_pass http://pycaret_api;" in files
    assert "client_body_timeout 30s;" in files and "limit_conn tracking_uploads" in files
    assert "limit_conn_zone $binary_remote_addr zone=tracking_uploads" in conf
    assert re.search(r"^\s*client_max_body_size 8m;", conf, re.M)


def test_nan_and_infinite_metrics_are_kept_and_shown_as_text(w: World) -> None:
    rid = w.run()["id"]
    r = w.c.post(
        f"{T}/runs/{rid}/metrics",
        content='{"metrics": [{"key": "loss", "value": 1.5, "step": 0}, {"key": "loss", "value": NaN, "step": 1}, '
        '{"key": "big", "value": "Infinity", "step": 0}, {"key": "small", "value": -Infinity, "step": 0}]}',
        headers={**w.admin, "content-type": "application/json"},
    )
    assert r.status_code == 200, r.text
    run = w.c.get(f"{T}/runs/{rid}", headers=w.admin).json()
    assert run["metrics"]["loss"]["value"] == "NaN"  # the last point of loss
    assert run["metrics"]["big"]["value"] == "Infinity" and run["metrics"]["small"]["value"] == "-Infinity"
    hist = w.c.get(f"{T}/runs/{rid}/metrics", params={"key": "loss"}, headers=w.admin)
    assert hist.status_code == 200, hist.text
    pts = hist.json()["metrics"]["loss"]
    assert [p["value"] for p in pts] == [1.5, "NaN"]
