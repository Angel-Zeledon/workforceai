"""Tracking: the security-review fixes (gate, audit, uploads, caps, ONNX sandbox, oracles)."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest
from sqlalchemy import select
from test_tracking import API, T, World, _code, _fit_onnx, _h, client, make  # noqa: F401

M = "/api/2.0/mlflow"


@pytest.fixture
def w(client) -> World:  # noqa: F811
    return World(client)


# ------------------------------------------------- gate, audit, no rewriting (M1)


def test_the_gate_answers_before_any_body_is_read_for_every_content_type(w: World) -> None:
    rid = w.run()["id"]
    for ctype in ("application/json", "application/octet-stream", "text/plain"):
        r = w.c.put(
            f"{T}/runs/{rid}/files/a.json", content=b"x" * 100, headers={"Content-Type": ctype}
        )
        assert r.status_code == 401, ctype
        assert r.headers.get("connection") == "close"
    r = w.c.post(f"{T}/runs/{rid}/log-batch", content=b"{}", headers={"Content-Type": "text/plain"})
    assert r.status_code == 401
    r = w.c.post(f"{M}/runs/log-batch", content=b"{}", headers={"Content-Type": "application/json"})
    assert r.status_code == 401 and r.json()["error_code"] == "UNAUTHENTICATED"


def test_the_gate_accepts_a_bearer_api_key_for_the_protocol_routes(w: World) -> None:
    key = w.key(["track"], workspace=True)["X-API-Key"]
    r = w.c.post(
        f"{M}/experiments/create", json={"name": "e"}, headers={"Authorization": f"Bearer {key}"}
    )
    assert r.status_code == 200, r.text


def test_oversize_tracking_bodies_are_refused_by_content_length(make) -> None:
    c = make(PYCARET_TRACKING_MAX_FILE_BYTES="2048")
    w = World(c)
    rid = w.run()["id"]
    r = c.put(f"{T}/runs/{rid}/files/big.bin", content=b"x" * 5000, headers=w.admin)
    assert r.status_code == 413
    r = c.post(
        f"{T}/runs/{rid}/log-batch", content=b"{" + b" " * (3 * 1024 * 1024) + b"}",
        headers={**w.admin, "Content-Type": "application/json"},
    )
    assert r.status_code == 413


def test_a_user_file_is_stored_byte_for_byte_and_never_read_by_the_audit_log(w: World) -> None:
    from pycaret_server.db import AuditLog
    from pycaret_server.db import session as sess_mod

    rid = w.run()["id"]
    # NaN and a lone surrogate: the JSON hygiene would rewrite this, a file must not change
    payload = b'{"loss": NaN, "name": "\\ud800", "pad": "' + b"x" * 200_000 + b'"}'
    r = w.c.put(
        f"{T}/runs/{rid}/files/result.json",
        content=payload,
        headers={**w.admin, "Content-Type": "application/json"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["size_bytes"] == len(payload)
    assert w.c.get(f"{T}/runs/{rid}/files/result.json", headers=w.admin).content == payload
    import hashlib

    assert r.json()["sha256"] == hashlib.sha256(payload).hexdigest()
    with sess_mod.session_factory() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.path.like("%/files/result.json"))).all()
    assert rows and all(len(str(a.payload)) < 500 for a in rows)
    assert rows[0].payload["_body_bytes"] == len(payload)
    assert "NaN" not in str(rows[0].payload) and "xxxx" not in str(rows[0].payload)


def test_audit_rows_name_the_key_and_keep_no_metric_payloads(w: World) -> None:
    from pycaret_server.db import ApiKey, AuditLog
    from pycaret_server.db import session as sess_mod

    key = w.key(["track"])
    rid = w.run(h=key)["id"]
    w.c.post(
        f"{T}/runs/{rid}/log-batch",
        json={"params": {"password_like": "s3cr3t-value"}, "metrics": [{"key": "m", "value": 1}]},
        headers=key,
    )
    with sess_mod.session_factory() as db:
        key_id = db.scalar(select(ApiKey.id).where(ApiKey.revoked_at.is_(None)).limit(1))
        rows = db.scalars(select(AuditLog).where(AuditLog.path.like("%/log-batch"))).all()
    assert rows
    assert "s3cr3t-value" not in str(rows[0].payload)
    assert rows[0].payload["_api_key_id"] == key_id
    assert rows[0].action.startswith("log-batch") or "log-batch" in rows[0].action


# ------------------------------------------------ uploads: no connection, slots (M2, M3)


def test_uploads_in_flight_are_capped_per_user_and_in_total(w: World) -> None:
    from pycaret_server.api import tracking as api

    rid = w.run()["id"]
    uid = w.c.get(f"{API}/auth/me", headers=w.admin).json()["id"]
    with api._SLOTS.take(("upload", uid), 2, "uploads"), api._SLOTS.take(("upload", uid), 2, "uploads"):
        r = w.c.put(f"{T}/runs/{rid}/files/a.bin", content=b"x", headers=w.admin)
    assert r.status_code == 429 and _code(r) == "tracking_too_many_uploads"
    assert "retry-after" in r.headers
    assert w.c.put(f"{T}/runs/{rid}/files/a.bin", content=b"x", headers=w.admin).status_code == 201
    with pytest.raises(Exception) as err:  # noqa: PT011
        with api._SLOTS.take(("k",), 1, "uploads"), api._SLOTS.take(("k",), 1, "uploads"):
            pass
    assert getattr(err.value, "code", None) == "tracking_too_many_uploads"


def test_the_upload_gives_its_database_connection_back_before_the_body(w: World, monkeypatch) -> None:
    """After authorisation the request session holds no transaction while the body streams."""
    from pycaret_server.api import tracking as api

    seen: list[bool] = []
    real = api._spool

    def spy(tmp, sha, blocks):  # noqa: ANN001
        from pycaret_server.db import session as sess_mod

        seen.append(sess_mod.engine.pool.checkedout() == 0)
        return real(tmp, sha, blocks)

    monkeypatch.setattr(api, "_spool", spy)
    rid = w.run()["id"]
    r = w.c.put(f"{T}/runs/{rid}/files/a.bin", content=b"x" * 10, headers=w.admin)
    assert r.status_code == 201 and seen and all(seen)


def test_overwriting_a_file_removes_the_old_object_after_the_commit(w: World, tmp_path) -> None:
    rid = w.run()["id"]
    url = f"{T}/runs/{rid}/files/a.bin"
    w.c.put(url, content=b"first-version", headers=w.admin)
    w.c.put(url, content=b"second-version", headers=w.admin)
    blobs = [p.read_bytes() for p in (tmp_path / "artifacts").rglob("*") if p.is_file()]
    assert b"second-version" in blobs and b"first-version" not in blobs


def test_a_missing_blob_is_a_404_not_a_500(w: World, tmp_path) -> None:
    rid = w.run()["id"]
    w.c.put(f"{T}/runs/{rid}/files/a.bin", content=b"gone-soon", headers=w.admin)
    for p in (tmp_path / "artifacts").rglob("*"):
        if p.is_file() and p.read_bytes() == b"gone-soon":
            p.unlink()
    r = w.c.get(f"{T}/runs/{rid}/files/a.bin", headers=w.admin)
    assert r.status_code == 404 and _code(r) == "tracking_file_not_found"


# ----------------------------------------------------------- workspace caps (M4)


def test_workspace_caps_on_experiments_runs_and_metric_points(make) -> None:
    c = make(
        PYCARET_TRACKING_MAX_EXPERIMENTS_PER_WORKSPACE="2",
        PYCARET_TRACKING_MAX_RUNS_PER_WORKSPACE="3",
        PYCARET_TRACKING_MAX_METRIC_POINTS_PER_WORKSPACE="5",
    )
    w = World(c)
    w.experiment(name="e1")
    w.experiment(name="e2")
    r = c.post(f"{T}/experiments", json={"project_id": w.project, "name": "e3"}, headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_workspace_limit"
    exp = w.experiment(name="e1")
    ids = [w.run(experiment_id=exp)["id"] for _ in range(3)]
    r = c.post(f"{T}/runs", json={"experiment_id": exp}, headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_workspace_limit"
    pts = lambda n: {"metrics": [{"key": "m", "value": 1, "step": i} for i in range(n)]}  # noqa: E731
    assert c.post(f"{T}/runs/{ids[0]}/metrics", json=pts(3), headers=w.admin).status_code == 200
    assert c.post(f"{T}/runs/{ids[1]}/metrics", json=pts(2), headers=w.admin).status_code == 200
    r = c.post(f"{T}/runs/{ids[2]}/metrics", json=pts(1), headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_workspace_limit"


def test_the_hosted_free_plan_gets_a_tenth_of_the_caps(make, monkeypatch) -> None:
    from pycaret_server.config import Settings

    c = make(PYCARET_TRACKING_MAX_RUNS_PER_WORKSPACE="20")
    monkeypatch.setattr(Settings, "billing_enabled", property(lambda self: True))
    w = World(c)
    exp = w.experiment()
    assert w.run(experiment_id=exp)["status"] == "running"
    assert w.run(experiment_id=exp)["status"] == "running"  # 20 // 10
    r = c.post(f"{T}/runs", json={"experiment_id": exp}, headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_workspace_limit"


def test_workspace_bytes_ceiling_counts_even_without_billing(make) -> None:
    c = make(PYCARET_TRACKING_MAX_BYTES_PER_WORKSPACE="3000")
    w = World(c)
    rid = w.run()["id"]
    assert c.put(f"{T}/runs/{rid}/files/a", content=b"x" * 2000, headers=w.admin).status_code == 201
    other = w.run()["id"]
    r = c.put(f"{T}/runs/{other}/files/b", content=b"x" * 2000, headers=w.admin)
    assert r.status_code == 413 and _code(r) == "tracking_workspace_bytes_limit"
    # refused from Content-Length: nothing was spooled or stored
    assert c.get(f"{T}/runs/{other}/files", headers=w.admin).json() == []


def test_metric_points_are_rate_limited_by_the_point(make) -> None:
    c = make(PYCARET_RATE_LIMIT_TRACKING_POINTS="200")  # two blocks of 100 per minute
    w = World(c)
    rid = w.run()["id"]
    one = {"metrics": [{"key": "m", "value": 1, "step": i} for i in range(100)]}
    assert c.post(f"{T}/runs/{rid}/metrics", json=one, headers=w.admin).status_code == 200
    assert c.post(f"{T}/runs/{rid}/metrics", json=one, headers=w.admin).status_code == 200
    r = c.post(f"{T}/runs/{rid}/metrics", json=one, headers=w.admin)
    assert r.status_code == 429 and "retry-after" in r.headers
    # a single-point request costs one block, not 100 points of budget per request count
    big = {"metrics": [{"key": "m", "value": 1, "step": i} for i in range(300)]}
    assert make and c.post(f"{T}/runs/{rid}/metrics", json=big, headers=w.admin).status_code == 429


def test_the_points_budget_follows_the_api_key(make) -> None:
    c = make(PYCARET_RATE_LIMIT_TRACKING_POINTS="100")
    w = World(c)
    k1, k2 = w.key(["track"]), w.key(["track"])
    rid = w.run()["id"]
    pt = {"metrics": [{"key": "m", "value": 1}]}
    assert c.post(f"{T}/runs/{rid}/metrics", json=pt, headers=k1).status_code == 200
    assert c.post(f"{T}/runs/{rid}/metrics", json=pt, headers=k1).status_code == 429
    assert c.post(f"{T}/runs/{rid}/metrics", json=pt, headers=k2).status_code == 200


def test_history_is_thinned_in_sql_and_keeps_both_ends(w: World) -> None:
    rid = w.run()["id"]
    for start in range(0, 3000, 1000):
        body = {"metrics": [{"key": "m", "value": float(i), "step": i} for i in range(start, start + 1000)]}
        assert w.c.post(f"{T}/runs/{rid}/metrics", json=body, headers=w.admin).status_code == 200
    pts = w.c.get(f"{T}/runs/{rid}/metrics", params={"max_points": 100}, headers=w.admin).json()["metrics"]["m"]
    assert len(pts) <= 100 and pts[0]["step"] == 0 and pts[-1]["step"] == 2999
    assert [p["step"] for p in pts] == sorted(p["step"] for p in pts)
    full = w.c.get(f"{T}/runs/{rid}/metrics", params={"max_points": 5000}, headers=w.admin).json()
    assert len(full["metrics"]["m"]) == 3000


def test_reads_are_rate_limited(make) -> None:
    c = make(PYCARET_RATE_LIMIT_TRACKING_READS="2")
    w = World(c)
    rid = w.run()["id"]
    codes = [c.get(f"{T}/runs/{rid}/metrics", headers=w.admin).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


# ------------------------------------------------------------------- ONNX (M5, M6)


def _tiny_model(op: str = "Identity", domain: str = "", extra=None):
    onnx = pytest.importorskip("onnx")
    from onnx import TensorProto, helper

    x = helper.make_tensor_value_info("x", TensorProto.FLOAT, [None, 2])
    y = helper.make_tensor_value_info("y", TensorProto.FLOAT, [None, 2])
    node = helper.make_node(op, ["x"], ["y"], domain=domain)
    graph = helper.make_graph([node], "g", [x], [y])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    if extra:
        extra(model, onnx, helper, TensorProto)
    return model.SerializeToString()


@pytest.mark.parametrize(
    "op", ["Loop", "Scan", "If", "ConstantOfShape", "Expand", "Tile", "Range", "RandomNormal"]
)
def test_onnx_operators_outside_the_allowlist_are_rejected(op) -> None:
    from pycaret_server.tracking import onnx_check

    with pytest.raises(onnx_check.OnnxRejected):
        onnx_check.check(_tiny_model(op))


def test_onnx_custom_domains_functions_and_node_cap_are_rejected(monkeypatch) -> None:
    from pycaret_server.tracking import onnx_check

    onnx_check.check(_tiny_model("Identity"))  # the control case passes
    with pytest.raises(onnx_check.OnnxRejected):
        onnx_check.check(_tiny_model("Identity", domain="com.evil"))

    def add_function(model, onnx, helper, TP):  # noqa: ANN001, N803
        model.functions.append(onnx.FunctionProto(name="f", domain="local"))

    with pytest.raises(onnx_check.OnnxRejected):
        onnx_check.check(_tiny_model(extra=add_function))
    monkeypatch.setattr(onnx_check.get_settings(), "tracking_onnx_max_nodes", 0)
    with pytest.raises(onnx_check.OnnxRejected):
        onnx_check.check(_tiny_model())


def test_onnx_external_data_is_found_anywhere_in_the_graph() -> None:
    from pycaret_server.tracking import onnx_check

    def sparse_external(model, onnx, helper, TP):  # noqa: ANN001, N803
        sp = onnx.SparseTensorProto()
        sp.values.name = "v"
        sp.values.data_type = TP.FLOAT
        sp.values.dims.append(1)
        entry = sp.values.external_data.add()
        entry.key, entry.value = "location", "../../etc/passwd"
        sp.values.data_location = TP.EXTERNAL
        sp.indices.name = "i"
        sp.indices.data_type = TP.INT64
        model.graph.sparse_initializer.append(sp)

    def node_attr_external(model, onnx, helper, TP):  # noqa: ANN001, N803
        t = onnx.TensorProto(name="c", data_type=TP.FLOAT, dims=[1])
        e = t.external_data.add()
        e.key, e.value = "location", "/etc/passwd"
        t.data_location = TP.EXTERNAL
        model.graph.node.append(helper.make_node("Constant", [], ["c"], value=t))

    for extra in (sparse_external, node_attr_external):
        with pytest.raises(onnx_check.OnnxRejected):
            onnx_check.check(_tiny_model(extra=extra))


def test_onnx_huge_stored_tensors_and_dimensions_are_rejected() -> None:
    from pycaret_server.tracking import onnx_check

    def big_initializer(model, onnx, helper, TP):  # noqa: ANN001, N803
        t = onnx.TensorProto(name="w", data_type=TP.FLOAT, dims=[100000, 100000])
        model.graph.initializer.append(t)

    def big_dim(model, onnx, helper, TP):  # noqa: ANN001, N803
        model.graph.input[0].type.tensor_type.shape.dim[1].dim_value = 10**9

    for extra in (big_initializer, big_dim):
        with pytest.raises(onnx_check.OnnxRejected):
            onnx_check.check(_tiny_model(extra=extra))


def test_a_rejected_model_never_reaches_a_session(w: World, monkeypatch) -> None:
    pytest.importorskip("onnx")
    from pycaret_server.tracking import onnx_sandbox

    started: list[int] = []
    monkeypatch.setattr(onnx_sandbox.OnnxWorker, "load", lambda self: started.append(1))
    rid = w.run()["id"]
    w.c.put(f"{T}/runs/{rid}/files/loop.onnx", content=_tiny_model("Loop"), headers=w.admin)
    r = w.c.post(f"{T}/runs/{rid}/models", json={"file": "loop.onnx", "name": "m"}, headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_model_invalid"
    assert not started


@pytest.mark.skipif(os.name != "posix", reason="resource limits are POSIX")
def test_the_sandbox_child_runs_with_a_memory_limit_and_no_core_files() -> None:
    from pycaret_server.config import get_settings
    from pycaret_server.tracking import onnx_sandbox

    code = (
        "import resource;"
        "print(resource.getrlimit(resource.RLIMIT_AS)[0], resource.getrlimit(resource.RLIMIT_CORE)[0])"
    )
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-I", "-c", code],
        capture_output=True,
        text=True,
        preexec_fn=onnx_sandbox._limits,
        check=True,
    ).stdout.split()
    assert int(out[0]) == get_settings().tracking_onnx_worker_memory_mb * 1024 * 1024
    assert out[1] == "0"


def test_the_sandbox_kills_a_child_that_overruns_its_time(make, monkeypatch) -> None:
    c = make(PYCARET_TRACKING_ONNX_LOAD_TIMEOUT_SECONDS="1")
    del c
    from pycaret_server.tracking import onnx_sandbox

    monkeypatch.setattr(
        onnx_sandbox, "WORKER_COMMAND", [sys.executable, "-c", "import time; time.sleep(60)"]
    )
    worker = onnx_sandbox.OnnxWorker(b"not a model")
    with pytest.raises(onnx_sandbox.OnnxSandboxError):
        worker.load()
    assert worker._proc is None  # killed and forgotten


def test_registered_models_run_in_the_sandbox_never_in_the_api_process(w: World, monkeypatch) -> None:
    data, _model = _fit_onnx(False)
    import onnxruntime as ort

    rid = w.run()["id"]
    w.c.put(f"{T}/runs/{rid}/files/m.onnx", content=data, headers=w.admin)
    # An in-process session of a user model would be a bug: make it impossible.
    monkeypatch.setattr(ort, "InferenceSession", lambda *a, **k: (_ for _ in ()).throw(AssertionError("in-process")))
    r = w.c.post(
        f"{T}/runs/{rid}/models",
        json={"file": "m.onnx", "name": "sandboxed", "input_columns": ["f1", "f2"]},
        headers=w.admin,
    )
    assert r.status_code == 201, r.text
    from pycaret_server.serving import DeploymentRegistry

    out, _ms = DeploymentRegistry().predict(
        "s", r.json()["stored_path"], [{"f1": 2.0, "f2": 1.0}, {"f1": -2.0, "f2": -1.0}]
    )
    assert [int(o["prediction"]) for o in out] == [1, 0]


def test_model_registrations_are_rate_limited_and_versions_capped(make) -> None:
    c = make(PYCARET_RATE_LIMIT_TRACKING_MODELS="2", PYCARET_TRACKING_MAX_MODEL_VERSIONS="1")
    w = World(c)
    data, _model = _fit_onnx(False)
    rid = w.run()["id"]
    c.put(f"{T}/runs/{rid}/files/m.onnx", content=data, headers=w.admin)
    body = {"file": "m.onnx", "name": "capped", "input_columns": ["f1", "f2"]}
    assert c.post(f"{T}/runs/{rid}/models", json=body, headers=w.admin).status_code == 201
    r = c.post(f"{T}/runs/{rid}/models", json={**body, "classes": [0, 1]}, headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_workspace_limit"
    r = c.post(f"{T}/runs/{rid}/models", json={**body, "classes": [0, 1]}, headers=w.admin)
    assert r.status_code == 429


def test_registering_a_model_needs_the_write_scope(w: World) -> None:
    rid = w.run()["id"]
    track = w.key(["track"])
    r = w.c.post(f"{T}/runs/{rid}/models", json={"file": "m.onnx", "name": "m"}, headers=track)
    assert r.status_code == 403 and _code(r) == "this_api_key_lacks_the_required_scope"
    write = w.key(["read", "write"])
    r = w.c.post(f"{T}/runs/{rid}/models", json={"file": "m.onnx", "name": "m"}, headers=write)
    assert r.status_code == 404 and _code(r) == "tracking_file_not_found"  # past the scope check


# --------------------------------------------------- oracles and odd input (S3, S4)


def test_a_run_of_another_workspace_looks_like_a_run_that_does_not_exist(w: World) -> None:
    rid = w.run()["id"]
    outsider = _h(
        w.c.post(
            f"{API}/auth/signup",
            json={"email": "o@example.com", "password": "supersecret-pass", "accept_terms": True},
        ).json()["access_token"]
    )
    foreign = w.c.get(f"{T}/runs/{rid}", headers=outsider)
    missing = w.c.get(f"{T}/runs/00000000-0000-4000-8000-000000000000", headers=outsider)
    assert (foreign.status_code, foreign.json()) == (missing.status_code, missing.json())
    foreign = w.c.post(f"{T}/runs", json={"experiment_id": w.experiment()}, headers=outsider)
    missing = w.c.post(
        f"{T}/runs", json={"experiment_id": "00000000-0000-4000-8000-000000000000"}, headers=outsider
    )
    assert (foreign.status_code, foreign.json()) == (missing.status_code, missing.json())


def test_protocol_project_lookup_does_not_reveal_private_project_names(make) -> None:
    c = make(PYCARET_PROJECT_DEFAULT_ROLE="none")
    w = World(c)
    c.post(f"{API}/workspaces/{w.ws}/projects", json={"name": "secret"}, headers=w.admin)
    member = w.user("m@example.com")
    key = {"Authorization": "Bearer " + w.key(["track"], workspace=True, headers=member)["X-API-Key"]}
    hit = c.post(f"{M}/experiments/create", json={"name": "secret/e"}, headers=key)
    miss = c.post(f"{M}/experiments/create", json={"name": "ghost/e"}, headers=key)
    assert hit.status_code == miss.status_code == 404
    assert hit.json()["message"].replace("secret", "X") == miss.json()["message"].replace("ghost", "X")
    got = c.get(f"{M}/experiments/get-by-name", params={"experiment_name": "secret/e"}, headers=key)
    assert got.status_code == 404


@pytest.mark.parametrize(
    "value", [10**400, "9" * 500, "²", "١٢", float("inf")]
)
def test_huge_or_non_ascii_numbers_are_a_coded_422_not_a_500(w: World, value) -> None:
    rid = w.run()["id"]
    body = {"metrics": [{"key": "m", "value": value}]}
    try:
        r = w.c.post(f"{T}/runs/{rid}/metrics", json=body, headers=w.admin)
    except ValueError:  # the test client cannot even encode inf
        return
    assert r.status_code == 422 and _code(r) == "tracking_metric_invalid", r.text


def test_protocol_numbers_as_text_and_run_names(w: World) -> None:
    key = {"Authorization": "Bearer " + w.key(["track"], workspace=True)["X-API-Key"]}
    eid = w.c.post(f"{M}/experiments/create", json={"name": "e"}, headers=key).json()["experiment_id"]
    rid = w.c.post(f"{M}/runs/create", json={"experiment_id": eid}, headers=key).json()["run"]["info"]["run_id"]
    for step in ("²", "١", "9" * 40):
        r = w.c.post(
            f"{M}/runs/log-metric", json={"run_id": rid, "key": "m", "value": 1, "step": step}, headers=key
        )
        assert r.status_code == 400, (step, r.text)
    r = w.c.post(
        f"{M}/runs/log-metric", json={"run_id": rid, "key": "m", "value": 1, "step": "7"}, headers=key
    )
    assert r.status_code == 200
    r = w.c.post(f"{M}/runs/create", json={"experiment_id": eid, "run_name": "bad\x01name"}, headers=key)
    assert r.status_code == 400
    assert w.c.post(f"{T}/runs", json={"experiment_id": eid, "name": "x" * 300}, headers=w.admin).status_code == 422
    r = w.c.post(f"{T}/runs/{rid}/params", json={"params": {"k": "a\x00b"}}, headers=w.admin)
    assert r.status_code == 422
    assert _code(r) in ("tracking_text_invalid", "text_has_a_nul_character")


def test_the_sandbox_script_does_not_import_the_server() -> None:
    from pycaret_server.tracking import onnx_sandbox

    import re

    text = open(onnx_sandbox._WORKER, encoding="utf8").read()  # noqa: SIM115
    assert not re.search(r"^\s*(from|import)\s+pycaret_server", text, re.M)


# ------------------------------------------- user ONNX switched off (hosted service)


def _onnx_setting(monkeypatch, value: str | None, environment: str | None = None) -> None:
    from pycaret_server.config import get_settings

    for k, v in (("PYCARET_TRACKING_ONNX_ENABLED", value), ("PYCARET_ENVIRONMENT", environment)):
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)
    get_settings.cache_clear()


def test_the_onnx_switch_defaults_to_off_only_in_production(monkeypatch) -> None:
    from pycaret_server.config import Settings

    assert Settings.model_construct(environment="prod", tracking_onnx_enabled=None).tracking_onnx_allowed is False
    assert Settings.model_construct(environment="dev", tracking_onnx_enabled=None).tracking_onnx_allowed is True
    assert Settings.model_construct(environment="staging", tracking_onnx_enabled=None).tracking_onnx_allowed is True
    # In production the switch needs the sandbox service too: never the in-process path next to the secrets.
    assert Settings.model_construct(environment="prod", tracking_onnx_enabled=True).tracking_onnx_allowed is False
    on = Settings.model_construct(environment="prod", tracking_onnx_enabled=True, onnx_sandbox_url="http://onnx-sandbox:8030")
    assert on.tracking_onnx_allowed is True
    assert Settings.model_construct(environment="prod", tracking_onnx_enabled=None, onnx_sandbox_url="http://s").tracking_onnx_allowed is False
    assert Settings.model_construct(environment="dev", tracking_onnx_enabled=False).tracking_onnx_allowed is False


def test_registration_is_a_coded_409_when_onnx_is_off_and_the_rest_of_tracking_works(
    w: World, monkeypatch
) -> None:
    rid = w.run()["id"]
    _onnx_setting(monkeypatch, "false")
    r = w.c.put(f"{T}/runs/{rid}/files/model.onnx", content=b"x" * 50, headers=w.admin)
    assert r.status_code == 201  # files stay on
    r = w.c.post(f"{T}/runs/{rid}/models", json={"file": "model.onnx", "name": "m"}, headers=w.admin)
    assert r.status_code == 409 and _code(r) == "tracking_onnx_disabled", r.text
    assert "isn't available yet on the hosted service" in r.json()["detail"]
    # metrics and params are unaffected
    ok = w.c.post(
        f"{T}/runs/{rid}/log-batch",
        json={"metrics": [{"key": "loss", "value": 1.0, "step": 0, "timestamp": 1_700_000_000_000}], "params": {"a": "1"}},
        headers=w.admin,
    )
    assert ok.status_code == 200, ok.text
    # the public config tells the web to disable the button
    cfg = w.c.get(f"{API}/auth/config").json()
    assert cfg["tracking_onnx_enabled"] is False
    _onnx_setting(monkeypatch, None)
    assert w.c.get(f"{API}/auth/config").json()["tracking_onnx_enabled"] is True


def test_a_registered_onnx_model_is_not_deployed_or_served_once_onnx_is_off(w: World, monkeypatch) -> None:
    data, _model = _fit_onnx(True)
    rid = w.run()["id"]
    w.c.put(f"{T}/runs/{rid}/files/model.onnx", content=data, headers=w.admin)
    r = w.c.post(f"{T}/runs/{rid}/models", json={"file": "model.onnx", "name": "m"}, headers=w.admin)
    assert r.status_code == 201, r.text
    pipe = r.json()
    d = w.c.post(
        f"{API}/pipelines/{pipe['id']}/deployments",
        json={"endpoint_slug": "onnx-off", "auth_mode": "workspace"},
        headers=w.admin,
    )
    assert d.status_code == 201, d.text
    rows = [{"f1": 2.0, "f2": 1.0}]
    assert w.c.post(f"{API}/deployments/onnx-off/predict", json={"rows": rows}, headers=w.admin).status_code == 200
    _onnx_setting(monkeypatch, "false")
    from pycaret_server.serving import get_registry

    get_registry().evict("onnx-off")
    p = w.c.post(f"{API}/deployments/onnx-off/predict", json={"rows": rows}, headers=w.admin)
    assert p.status_code == 409 and _code(p) == "tracking_onnx_disabled", p.text
    d2 = w.c.post(
        f"{API}/pipelines/{pipe['id']}/deployments",
        json={"endpoint_slug": "onnx-off-2", "auth_mode": "workspace"},
        headers=w.admin,
    )
    assert d2.status_code == 409 and _code(d2) == "tracking_onnx_disabled"
