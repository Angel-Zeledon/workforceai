"""Models trained elsewhere: upload, check in the sandbox, register, deploy, predict.

The security tests prove two things about a hostile pickle: the API process never
unpickles it (loaders patched to explode, an audit hook watching ``pickle.find_class``),
and the sandbox child contains it (the marker file it tries to create never appears).
"""

from __future__ import annotations

import io
import os
import pickle
import sys
from collections.abc import Callable, Generator
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

API = "/api/v1"
PW = "supersecret-pass"

# --------------------------------------------------------------- watching the API process
_SEEN: list[tuple[str, str]] = []
_WATCH = {"on": False}


def _watch(event_name: str, args: tuple) -> None:
    if _WATCH["on"] and event_name == "pickle.find_class":
        _SEEN.append((str(args[0]), str(args[1])))


sys.addaudithook(_watch)  # cannot be removed; records only while a test switches it on


def _make_client(tmp_path, monkeypatch, **env: str) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    base = {
        "PYCARET_DATABASE_URL": f"sqlite:///{db_file}",
        "PYCARET_JWT_SECRET": "test-secret-only-please",
        "PYCARET_ARTIFACT_DIR": str(tmp_path / "artifacts"),
        "PYCARET_ALLOW_PUBLIC_SIGNUP": "true",
        "PYCARET_RATE_LIMIT_API_KEY": "0",
    }
    for k, v in {**base, **env}.items():
        monkeypatch.setenv(k, v)
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _record):  # noqa: ANN001
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    sess_mod.engine = engine
    sess_mod.session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(engine)
    try:
        with TestClient(create_app()) as c:
            yield c
    finally:
        from pycaret_server.model_upload import sandbox

        sandbox.stop_all()
        get_settings.cache_clear()


@pytest.fixture
def make(tmp_path, monkeypatch) -> Callable[..., TestClient]:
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

    def user(self, email: str, role: str = "member") -> dict[str, str]:
        r = self.c.post(f"{API}/auth/signup", json={"email": email, "password": PW, "accept_terms": True})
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

    def upload(self, name: str, data: bytes, h=None, sample: bytes | None = None, sample_name="sample.csv", **form):  # noqa: ANN001, ANN201
        files = {"file": (name, data, "application/octet-stream")}
        if sample is not None:
            files["sample"] = (sample_name, sample, "text/csv")
        return self.c.post(
            f"{API}/workspaces/{self.ws}/model-uploads", files=files, data=form, headers=h or self.admin
        )

    def register(self, upload_id: str, name: str, h=None, **body):  # noqa: ANN001, ANN201
        return self.c.post(
            f"{API}/model-uploads/{upload_id}/register", json={"name": name, **body}, headers=h or self.admin
        )

    def deploy_version(self, reg: dict, slug: str):  # noqa: ANN201
        return self.c.post(
            f"{API}/registered-models/{reg['registered_model_id']}/versions/{reg['registered_model_version_id']}/deployments",
            json={"endpoint_slug": slug, "auth_mode": "workspace"},
            headers=self.admin,
        )

    def predict(self, slug: str, rows: list[dict]):  # noqa: ANN201
        return self.c.post(f"{API}/deployments/{slug}/predict", json={"rows": rows}, headers=self.admin)


@pytest.fixture
def w(make) -> World:
    return World(make())


def _code(r) -> str:  # noqa: ANN001
    body = r.json()
    return body.get("code") or (body.get("detail") or {}).get("code", "")


def _frame(n: int = 120) -> tuple[pd.DataFrame, np.ndarray]:
    rng = np.random.default_rng(0)
    X = pd.DataFrame({"a": rng.normal(size=n), "b": rng.normal(size=n), "c": rng.normal(size=n)})
    y = np.where(X["a"] + X["b"] > 0, "yes", "no")
    return X, y


def _csv(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode()


def _joblib_pipeline() -> bytes:
    import joblib
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    X, y = _frame()
    buf = io.BytesIO()
    joblib.dump(make_pipeline(StandardScaler(), LogisticRegression()).fit(X, y), buf)
    return buf.getvalue()


def _pickle_forest() -> bytes:
    from sklearn.ensemble import RandomForestClassifier

    X, y = _frame()
    return pickle.dumps(RandomForestClassifier(n_estimators=8, random_state=0).fit(X, y))


class _Evil:
    def __init__(self, marker: str) -> None:
        self.marker = marker

    def __reduce__(self):  # noqa: ANN204
        return (os.system, (f"touch {self.marker}",))


class _Spawn:
    def __init__(self, marker: str) -> None:
        self.marker = marker

    def __reduce__(self):  # noqa: ANN204
        import subprocess

        return (subprocess.check_call, (["touch", self.marker],))


# ------------------------------------------------------------------ the happy paths
def test_sklearn_joblib_pipeline_is_checked_registered_deployed_and_served_as_onnx(w: World) -> None:
    X, _y = _frame()
    r = w.upload("churn.joblib", _joblib_pipeline(), sample=_csv(X.head(20)))
    assert r.status_code == 201, r.text
    up = r.json()
    rep = up["report"]
    assert up["status"] == "validated" and up["format"] == "pickle" and up["executable"] is True
    assert rep["framework"] == "sklearn" and rep["task"] == "classification"
    assert rep["columns"] == ["a", "b", "c"] and rep["classes"] == ["no", "yes"]
    assert rep["sample"]["from_user"] is True and len(rep["sample"]["proba"][0]) == 2
    assert rep["versions"]["installed"]["sklearn"]
    assert rep["warnings"][0]["code"] == "pickle_runs_code"
    # a convertible pipeline that answers the same is served as ONNX (the original is kept)
    assert rep["onnx"]["status"] == "converted" and rep["served_format"] == "onnx"

    reg = w.register(up["id"], "churn-external")
    assert reg.status_code == 201, reg.text
    reg = reg.json()
    assert reg["version"] == 1 and reg["upload"]["status"] == "registered"
    versions = w.c.get(f"{API}/registered-models/{reg['registered_model_id']}/versions", headers=w.admin).json()
    assert versions[0]["source"] == "upload" and versions[0]["deployable"] is True
    assert versions[0]["kv_tags"]["format"] == "pickle"

    d = w.deploy_version(reg, "churn-ext")
    assert d.status_code == 201, d.text
    p = w.predict("churn-ext", [{"a": 2.0, "b": 1.0, "c": 0.0}, {"a": -2.0, "b": -1.0, "c": 0.0}])
    assert p.status_code == 200, p.text
    preds = p.json()["predictions"]
    assert [x["prediction"] for x in preds] == ["yes", "no"]
    assert preds[0]["probabilities"]["yes"] > 0.5
    # monitoring: the call is logged like any deployment's
    logs = w.c.get(f"{API}/deployments/{d.json()['id']}/prediction-logs", headers=w.admin)
    assert logs.status_code == 200 and len(logs.json()["items"]) >= 1
    # the test panel's schema comes from the upload
    schema = w.c.get(f"{API}/pipelines/{reg['pipeline_id']}/input-schema", headers=w.admin).json()
    assert [c["name"] for c in schema["columns"]] == ["a", "b", "c"]
    # registered uploads cannot be deleted from under the version
    assert w.c.delete(f"{API}/model-uploads/{up['id']}", headers=w.admin).status_code == 409


def test_pickle_classifier_with_predict_proba_is_served_from_the_sandbox(make) -> None:
    # ONNX switched off: the original pickle is what serves, through its sandbox child
    w = World(make(PYCARET_TRACKING_ONNX_ENABLED="false"))
    r = w.upload("forest.pkl", _pickle_forest())
    assert r.status_code == 201, r.text
    up = r.json()
    rep = up["report"]
    assert rep["served_format"] == "original" and rep["task"] == "classification"
    assert {x["code"] for x in rep["warnings"]} >= {"pickle_runs_code", "sample_zeros"}
    reg = w.register(up["id"], "forest").json()
    d = w.deploy_version(reg, "forest-1")
    assert d.status_code == 201, d.text
    p = w.predict("forest-1", [{"a": 2.0, "b": 2.0, "c": 0.0}, {"a": -2.0, "b": -2.0, "c": 1.0}])
    assert p.status_code == 200, p.text
    preds = p.json()["predictions"]
    assert [x["prediction"] for x in preds] == ["yes", "no"]
    assert set(preds[0]["probabilities"]) == {"no", "yes"}
    # a missing column is the caller's error, as with native models
    bad = w.predict("forest-1", [{"a": 1.0}])
    assert bad.status_code == 422
    # the server-written stand-in holds no user object, only a URI, a hash and the schema
    from pycaret_server.model_upload.wrapper import UploadedClassifier
    from pycaret_server.serving import load_pipeline

    pipe = w.c.get(f"{API}/pipelines/{reg['pipeline_id']}", headers=w.admin).json()
    obj = load_pipeline(pipe["stored_path"])
    assert isinstance(obj, UploadedClassifier) and "byo-quarantine" in obj.artifact_uri


def test_native_xgboost_json_is_imported_by_a_member(w: World, tmp_path: Path) -> None:
    xgboost = pytest.importorskip("xgboost")
    X, y = _frame()
    model = xgboost.XGBClassifier(n_estimators=10).fit(X, (y == "yes").astype(int))
    path = tmp_path / "m.json"
    model.save_model(path)
    member = w.user("m@example.com")
    r = w.upload("booster.json", path.read_bytes(), h=member, classes='["no", "yes"]')
    assert r.status_code == 201, r.text
    rep = r.json()["report"]
    assert rep["framework"] == "xgboost" and rep["classes"] == ["no", "yes"] and r.json()["executable"] is False
    reg = w.register(r.json()["id"], "xgb", h=member).json()
    assert w.deploy_version(reg, "xgb-1").status_code == 201
    p = w.predict("xgb-1", [{"a": 2.0, "b": 2.0, "c": 0.0}])
    assert p.status_code == 200, p.text
    assert p.json()["predictions"][0]["prediction"] == "yes"


def test_onnx_upload_reuses_the_onnx_path(w: World) -> None:
    skl2onnx = pytest.importorskip("skl2onnx")
    from skl2onnx.common.data_types import FloatTensorType
    from sklearn.linear_model import LogisticRegression

    X, y = _frame()
    model = LogisticRegression().fit(X.to_numpy(np.float32), (y == "yes").astype(int))
    onx = skl2onnx.convert_sklearn(
        model, initial_types=[("input", FloatTensorType([None, 3]))], options={id(model): {"zipmap": False}}
    ).SerializeToString()
    member = w.user("m2@example.com")
    r = w.upload("lr.onnx", onx, h=member, columns='["a", "b", "c"]')
    assert r.status_code == 201, r.text
    rep = r.json()["report"]
    assert rep["framework"] == "onnx" and rep["columns"] == ["a", "b", "c"] and r.json()["executable"] is False
    reg = w.register(r.json()["id"], "lr-onnx", h=member).json()
    assert w.deploy_version(reg, "lr-onnx").status_code == 201
    p = w.predict("lr-onnx", [{"a": 2.0, "b": 2.0, "c": 0.0}, {"a": -2.0, "b": -2.0, "c": 0.0}])
    assert p.status_code == 200, p.text
    assert [int(x["prediction"]) for x in p.json()["predictions"]] == [1, 0]


# ------------------------------------------------------------------ security
def test_malicious_pickle_never_runs_in_the_api_and_is_contained(w: World, tmp_path: Path, monkeypatch) -> None:
    import joblib

    marker = tmp_path / "pwned"
    data = pickle.dumps(_Evil(str(marker)))

    def boom(*_a, **_k):  # noqa: ANN202
        raise AssertionError("the API process tried to unpickle an upload")

    monkeypatch.setattr(pickle, "load", boom)
    monkeypatch.setattr(pickle, "loads", boom)
    monkeypatch.setattr(joblib, "load", boom)
    _SEEN.clear()
    _WATCH["on"] = True
    try:
        r = w.upload("model.pkl", data)
    finally:
        _WATCH["on"] = False
    assert r.status_code == 422, r.text
    assert _code(r) == "model_upload_code_not_allowed"
    assert "system" in r.json()["params"]["name"]
    assert not marker.exists()
    assert not [s for s in _SEEN if s[1] == "system"], "the API process looked up os.system"
    # the refusal is recorded
    rows = w.c.get(f"{API}/workspaces/{w.ws}/model-uploads", headers=w.admin).json()
    assert rows[0]["status"] == "failed" and rows[0]["error_code"] == "model_upload_code_not_allowed"


def test_the_audit_hook_stops_code_even_when_the_allowlist_is_widened(make, tmp_path: Path) -> None:
    # An operator who allowlists ``subprocess`` still does not let a pickle start programs:
    # the name passes the allowlist, the sandbox's audit hook stops the process start.
    w = World(make(PYCARET_MODEL_UPLOAD_EXTRA_MODULES="subprocess"))
    marker = tmp_path / "pwned2"
    r = w.upload("model.pkl", pickle.dumps(_Spawn(str(marker))))
    assert r.status_code == 422, r.text
    assert _code(r) == "model_upload_blocked" and r.json()["params"]["operation"] == "subprocess.Popen"
    assert not marker.exists()


def test_missing_module_is_a_coded_error_naming_it(w: World) -> None:
    # protocol-4 pickle of ``not_a_real_mod.Foo()``; nothing is ever installed
    data = (
        b"\x80\x04\x95\x1c\x00\x00\x00\x00\x00\x00\x00\x8c\x0enot_a_real_mod\x94"
        b"\x8c\x03Foo\x94\x93\x94)\x81\x94."
    )
    r = w.upload("custom.pkl", data)
    assert r.status_code == 422 and _code(r) == "model_upload_missing_module"
    assert r.json()["params"]["module"] == "not_a_real_mod"


def test_members_cannot_upload_pickles_unless_the_operator_allows_it(make) -> None:
    w = World(make())
    member = w.user("m@example.com")
    viewer = w.user("v@example.com", role="viewer")
    r = w.upload("forest.pkl", _pickle_forest(), h=member)
    assert r.status_code == 403 and _code(r) == "model_upload_executable_forbidden"
    opts = w.c.get(f"{API}/workspaces/{w.ws}/model-uploads/options", headers=member).json()
    assert opts["can_upload_executable"] is False
    assert next(f for f in opts["formats"] if f["key"] == "pickle")["allowed"] is False
    assert next(f for f in opts["formats"] if f["key"] == "onnx")["allowed"] is True
    # viewers read, never write
    assert w.c.get(f"{API}/workspaces/{w.ws}/model-uploads", headers=viewer).status_code == 200
    assert w.upload("lr.onnx", b"\x08\x01", h=viewer).status_code == 403

    w2 = World.__new__(World)  # same app, operator setting changed
    w2.__dict__.update(w.__dict__)
    from pycaret_server.config import get_settings

    get_settings().model_upload_executable_roles = "member"
    try:
        assert w2.upload("forest.pkl", _pickle_forest(), h=member).status_code == 201
    finally:
        get_settings().model_upload_executable_roles = ""


def test_operators_can_switch_pickles_off(make) -> None:
    w = World(make(PYCARET_MODEL_UPLOAD_PICKLE="off"))
    r = w.upload("forest.pkl", _pickle_forest())
    assert r.status_code == 409 and _code(r) == "model_upload_pickle_off"
    opts = w.c.get(f"{API}/workspaces/{w.ws}/model-uploads/options", headers=w.admin).json()
    assert opts["pickle_mode"] == "off" and opts["can_upload_executable"] is False


def test_unknown_files_are_refused(w: World) -> None:
    r = w.upload("notes.txt", b"hello")
    assert r.status_code == 422 and _code(r) == "model_upload_format_unsupported"
    r = w.upload("model.pkl", b"plain text, not a pickle")
    assert r.status_code == 422 and _code(r) == "model_upload_format_unsupported"


# ------------------------------------------------------------------ caps
def test_evaluation_caps_size_and_uploads_per_day(make, monkeypatch) -> None:
    from pycaret_server.billing import plans
    from pycaret_server.config import DEFAULT_PLAN_LIMITS, PlanLimits

    assert DEFAULT_PLAN_LIMITS["evaluation"]["max_model_uploads_per_day"] == 5
    assert DEFAULT_PLAN_LIMITS["evaluation"]["max_model_upload_bytes"] == 200 * 1024 * 1024
    w = World(make(PYCARET_EVALUATION_MODE="true"))
    limits = PlanLimits(max_model_uploads_per_day=2, max_model_upload_bytes=50_000)
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, ws: ("evaluation", limits))
    big = w.upload("big.pkl", b"\x80\x04" + b"x" * 60_000)
    assert big.status_code == 413 and _code(big) == "model_upload_too_large"
    data = _joblib_pipeline()
    assert len(data) < 50_000
    assert w.upload("a.joblib", data).status_code == 201
    assert w.upload("b.joblib", data).status_code == 201
    r = w.upload("c.joblib", data)
    assert r.status_code == 429 and _code(r) == "model_upload_limit_per_day" and r.json()["params"]["max"] == 2
    opts = w.c.get(f"{API}/workspaces/{w.ws}/model-uploads/options", headers=w.admin).json()
    assert opts["per_day"] == 2 and opts["used_today"] == 2 and opts["max_bytes"] == 50_000


# ------------------------------------------------------------------ the allowlist itself
@pytest.mark.parametrize(
    ("module", "name", "ok"),
    [
        ("sklearn.linear_model._logistic", "LogisticRegression", True),
        ("numpy._core.multiarray", "_reconstruct", True),
        ("builtins", "set", True),
        ("builtins", "eval", False),
        ("builtins", "getattr", False),
        ("os", "system", False),
        ("numpy", "load", False),
        ("pandas", "read_pickle", False),
        ("numpy.testing", "assert_equal", False),
        ("collections", "namedtuple", False),
        ("subprocess", "Popen", False),
    ],
)
def test_pickle_global_allowlist(module: str, name: str, ok: bool) -> None:
    from pycaret_server.model_upload.child import BASE_MODULES, global_allowed

    assert global_allowed(module, name, BASE_MODULES) is ok
