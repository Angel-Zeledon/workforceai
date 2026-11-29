"""Integration tests for the additional trial export formats (sub-project E).

Exercises:
- GET /api/v1/runs/{run_id}/trials/{trial_id}/export/python_script
- GET /api/v1/runs/{run_id}/trials/{trial_id}/export/notebook
- GET /api/v1/runs/{run_id}/trials/{trial_id}/export/joblib
- GET /api/v1/runs/{run_id}/trials/{trial_id}/export/onnx
- GET /api/v1/runs/{run_id}/trials/{trial_id}/export/mlflow

All five are exercised against a *real* fitted LogisticRegression trial
(iris, via the existing "create" run flow) — no mocking of the conversion
/ serialization logic, per the task brief, so a real skl2onnx or joblib
incompatibility would show up as a real test failure.

Uses the same per-test SQLite fixture + bootstrap/experiment helpers as
``test_runs.py`` (duplicated locally rather than imported cross-file,
matching this test suite's existing convention of self-contained files).
"""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Generator

import pytest
from _timeouts import scaled_s
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    """Fresh DB + app + orchestrator per test."""
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.broker import event_broker
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    event_broker.clear()

    app = create_app()
    with TestClient(app) as c:
        yield c

    reset_orchestrator()
    event_broker.clear()


# ---------------------------------------------------------------- helpers


def _bootstrap(client: TestClient) -> dict:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _headers(tok: dict) -> dict:
    return {"Authorization": f"Bearer {tok['access_token']}"}


def _make_classification_experiment(client: TestClient, headers: dict) -> str:
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    p_id = client.post(
        f"/api/v1/workspaces/{ws_id}/projects",
        json={"name": "Iris"},
        headers=headers,
    ).json()["id"]
    r = client.post(
        f"/api/v1/projects/{p_id}/experiments",
        json={
            "name": "baseline",
            "task": "classification",
            "target": "target",
            "setup_params": {"session_id": 42, "fold": 2, "verbose": False},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _create_fitted_trial(
    client: TestClient, headers: dict, model_id: str = "lr"
) -> tuple[str, str]:
    """Submit + wait a 'create' run against iris. Returns (run_id, trial_id)."""
    exp_id = _make_classification_experiment(client, headers)
    r = client.post(
        f"/api/v1/experiments/{exp_id}/runs",
        json={
            "plan": "create",
            "model_id": model_id,
            "sklearn_dataset": "iris",
            "plan_params": {"verbose": False},
        },
        headers=headers,
    )
    assert r.status_code == 202, r.text
    run_id = r.json()["id"]

    r = client.post(f"/api/v1/runs/{run_id}/wait?timeout_s={scaled_s(120)}", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "succeeded", body.get("error")

    r = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers)
    assert r.status_code == 200, r.text
    trials = r.json()["items"]
    assert len(trials) == 1, trials
    return run_id, trials[0]["id"]


def _iris_feature_frame():
    """The full 150-row iris feature frame the trials above were fit on.

    Uses the same loader the run itself used
    (``pycaret_server.runs.plans.load_sklearn_dataset``), so the column
    names and dtypes are identical to what the pipeline saw at fit time
    rather than a hand-written approximation of them.
    """
    from pycaret_server.runs.plans import load_sklearn_dataset

    df, target = load_sklearn_dataset("iris")
    return df.drop(columns=[target])


def _onnx_feed(session, frame) -> dict:
    """Build an ``InferenceSession.run`` feed dict from a pandas frame.

    ``onnx_export.render`` emits one input tensor per feature column
    (shape ``[None, 1]``), so the feed is column-wise, not a single 2-D
    matrix.

    Columns are matched to graph inputs **positionally**, not by name:
    skl2onnx sanitises identifiers that ONNX won't accept, so iris'
    ``"sepal length (cm)"`` arrives as ``sepal_length__cm_``. Order is the
    binding contract (``initial_types`` order is preserved through
    conversion). Tensor element type is read back off the session rather
    than re-derived from the pandas dtype, so a disagreement in the caller
    is the model's fault and not the harness's.
    """
    import numpy as np

    inputs = session.get_inputs()
    assert len(inputs) == frame.shape[1], (
        f"graph takes {len(inputs)} inputs but the frame has {frame.shape[1]} columns"
    )
    feed: dict = {}
    for inp, col_name in zip(inputs, frame.columns, strict=True):
        col = frame[col_name]
        if "string" in inp.type:
            feed[inp.name] = col.astype(str).to_numpy().reshape(-1, 1)
        else:
            dtype = np.float64 if "double" in inp.type else np.float32
            feed[inp.name] = col.to_numpy().astype(dtype).reshape(-1, 1)
    return feed


# ---------------------------------------------------------------- tests


def test_export_unknown_format_is_400(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/carrier_pigeon",
        headers=headers,
    )
    assert r.status_code == 400
    assert "carrier_pigeon" in r.json()["detail"]


def test_export_unknown_trial_is_404(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, _trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/does-not-exist/export/joblib",
        headers=headers,
    )
    assert r.status_code == 404


def test_export_trial_without_stored_path_is_404(client: TestClient) -> None:
    """A Trial row that exists but never got an artifact (``stored_path`` is
    null -- e.g. a legacy row, or one whose artifact write failed) must 404
    like an unknown trial id, not 500.
    """
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, existing_trial_id = _create_fitted_trial(client, headers)

    from pycaret_server.db import session as sess_mod
    from pycaret_server.db.models import Trial

    with sess_mod.session_factory() as db:
        existing = db.get(Trial, existing_trial_id)
        assert existing is not None
        orphan = Trial(
            run_id=run_id,
            experiment_id=existing.experiment_id,
            workspace_id=existing.workspace_id,
            model_id="lr",
            kind="compare",
            status="succeeded",
            stored_path=None,
        )
        db.add(orphan)
        db.commit()
        db.refresh(orphan)
        orphan_id = orphan.id

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{orphan_id}/export/joblib",
        headers=headers,
    )
    assert r.status_code == 404


def test_export_python_script(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/python_script",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/x-python")
    assert "attachment" in r.headers["content-disposition"]
    assert r.headers["content-disposition"].endswith('_export.py"')

    source = r.text
    # Must be valid, compilable Python.
    compile(source, "<export>", "exec")
    assert "joblib.load" in source
    assert "lr" in source
    # Design decision: never re-fit — no constructor-based rebuild.
    assert ".fit(" not in source


def test_export_notebook(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/notebook",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/x-ipynb+json")
    assert r.headers["content-disposition"].endswith('_export.ipynb"')

    import nbformat

    nb = nbformat.reads(r.text, as_version=4)
    nbformat.validate(nb)
    cell_types = {c.cell_type for c in nb.cells}
    assert "markdown" in cell_types
    assert "code" in cell_types
    joined_code = "\n".join(c.source for c in nb.cells if c.cell_type == "code")
    assert "joblib.load" in joined_code
    assert ".fit(" not in joined_code


def test_export_python_script_actually_runs(client: TestClient, tmp_path) -> None:
    """Run the generated script for real and compare it to ``/predict``.

    ``test_export_python_script`` above proves the file parses. Parsing is
    not running: a script that imports a package the user doesn't have, or
    reads a column the pipeline never saw, compiles perfectly. The module
    docstring the generator emits claims the output is "genuinely runnable
    with no extra setup" — this is the assertion behind that claim, and it
    also pins the JSON output contract the bundle's README documents.
    """
    import subprocess
    import sys

    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    workdir = tmp_path / "script_export"
    workdir.mkdir()
    (workdir / "pipeline.joblib").write_bytes(
        client.get(
            f"/api/v1/runs/{run_id}/trials/{trial_id}/export/joblib", headers=headers
        ).content
    )
    script = workdir / "lr_export.py"
    script.write_text(
        client.get(
            f"/api/v1/runs/{run_id}/trials/{trial_id}/export/python_script", headers=headers
        ).text,
        encoding="utf-8",
    )

    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(workdir),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr

    lines = [ln for ln in proc.stdout.splitlines() if ln.strip().startswith("{")]
    payload = json.loads(lines[0])
    script_predictions = payload["predictions"]
    assert len(script_predictions) == 1

    detail = client.get(f"/api/v1/runs/{run_id}/trials/{trial_id}", headers=headers).json()
    sample_row = detail["input_schema"]["sample_row"]
    served = client.post(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/predict",
        json={"rows": [sample_row]},
        headers=headers,
    )
    assert served.status_code == 200, served.text
    api_predictions = served.json()["predictions"]

    assert [str(p) for p in script_predictions] == [str(p) for p in api_predictions]


def test_export_python_script_csv_input_matches_predict(client: TestClient, tmp_path) -> None:
    """The ``--input`` branch, on many rows, against the live endpoint.

    The no-argument run above predicts on the single embedded sample row,
    which agrees by construction. Ten distinct rows spanning all three iris
    classes is what distinguishes "the artifact was loaded and used" from
    "one lucky row".
    """
    import subprocess
    import sys

    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    workdir = tmp_path / "script_csv"
    workdir.mkdir()
    (workdir / "pipeline.joblib").write_bytes(
        client.get(
            f"/api/v1/runs/{run_id}/trials/{trial_id}/export/joblib", headers=headers
        ).content
    )
    script = workdir / "lr_export.py"
    script.write_text(
        client.get(
            f"/api/v1/runs/{run_id}/trials/{trial_id}/export/python_script", headers=headers
        ).text,
        encoding="utf-8",
    )

    frame = _iris_feature_frame().iloc[::15]  # 10 rows, all three classes
    csv_path = workdir / "rows.csv"
    frame.to_csv(csv_path, index=False)

    proc = subprocess.run(
        [sys.executable, str(script), "--input", str(csv_path)],
        cwd=str(workdir),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip().startswith("{")]
    script_predictions = json.loads(lines[0])["predictions"]

    rows = json.loads(frame.to_json(orient="records"))
    served = client.post(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/predict",
        json={"rows": rows},
        headers=headers,
    )
    assert served.status_code == 200, served.text
    api_predictions = served.json()["predictions"]

    assert [str(p) for p in script_predictions] == [str(p) for p in api_predictions]


def test_export_notebook_executes(client: TestClient, tmp_path) -> None:
    """Execute the generated notebook top to bottom with ``nbclient``.

    ``nbclient`` is not a new dependency: ``nbconvert`` (already in the
    ``notebook`` extra) depends on it, so any install that can *render* a
    notebook can also execute one. Previously the notebook export was
    proven by ``nbformat.validate`` plus substring matching, which cannot
    tell a runnable notebook from a well-formed one whose cells raise.
    """
    pytest.importorskip("nbformat")
    nbclient = pytest.importorskip("nbclient")
    # The `notebook` extra does not install a kernel; skip rather than fail
    # with NoSuchKernel on an install that has nbformat/nbclient only.
    pytest.importorskip("ipykernel")

    import nbformat

    # ``NoSuchKernel`` lives in jupyter_client (an nbclient dependency), not
    # in ``nbclient.exceptions``.
    from jupyter_client.kernelspec import NoSuchKernel

    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    workdir = tmp_path / "nb_export"
    workdir.mkdir()
    (workdir / "pipeline.joblib").write_bytes(
        client.get(
            f"/api/v1/runs/{run_id}/trials/{trial_id}/export/joblib", headers=headers
        ).content
    )
    nb = nbformat.reads(
        client.get(
            f"/api/v1/runs/{run_id}/trials/{trial_id}/export/notebook", headers=headers
        ).text,
        as_version=4,
    )

    try:
        executed = nbclient.NotebookClient(
            nb,
            timeout=scaled_s(300),
            # Kernel boot (default 60 s) is the first thing to time out on a
            # loaded machine; stretch it with PYCARET_TEST_TIMEOUT_FACTOR too.
            startup_timeout=scaled_s(60),
            kernel_name="python3",
            resources={"metadata": {"path": str(workdir)}},
            allow_errors=True,  # inspect the error ourselves for a useful message
        ).execute()
    except NoSuchKernel:  # pragma: no cover - env dependent
        pytest.skip("no `python3` Jupyter kernel is registered in this environment")

    errors = [
        f"cell {i}: {o.ename}: {o.evalue}"
        for i, cell in enumerate(executed.cells)
        for o in cell.get("outputs", [])
        if o.get("output_type") == "error"
    ]
    assert not errors, "\n".join(errors)

    detail = client.get(f"/api/v1/runs/{run_id}/trials/{trial_id}", headers=headers).json()
    sample_row = detail["input_schema"]["sample_row"]
    served = client.post(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/predict",
        json={"rows": [sample_row]},
        headers=headers,
    )
    assert served.status_code == 200, served.text
    expected = str(served.json()["predictions"][0])

    # Read the predict cell's own output, not any cell's: a substring search
    # over every output could match an unrelated digit.
    predict_cells = [
        c
        for c in executed.cells
        if c.cell_type == "code" and c.source.startswith("predictions = pipeline.predict(frame)")
    ]
    assert len(predict_cells) == 1, [c.source for c in executed.cells]
    results = [
        o["data"]["text/plain"]
        for o in predict_cells[0].get("outputs", [])
        if o.get("output_type") == "execute_result"
    ]
    assert len(results) == 1, predict_cells[0].get("outputs")
    # numpy repr: `array([<label>])` (string labels are quoted).
    assert results[0].replace("'", "").replace('"', "") == f"array([{expected}])", (
        results[0],
        expected,
    )


def test_export_joblib_roundtrips(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/joblib",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-disposition"].endswith('.joblib"')
    assert "_export" not in r.headers["content-disposition"]

    import joblib

    pipeline = joblib.load(io.BytesIO(r.content))

    # Round-trip: the reloaded pipeline predicts, matching a fresh predict
    # call against the trial via the existing /predict endpoint.
    detail = client.get(f"/api/v1/runs/{run_id}/trials/{trial_id}", headers=headers).json()
    sample_row = detail["input_schema"]["sample_row"]

    import pandas as pd

    frame = pd.DataFrame.from_records([sample_row])
    prediction = pipeline.predict(frame)
    assert len(prediction) == 1

    predict_resp = client.post(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/predict",
        json={"rows": [sample_row]},
        headers=headers,
    )
    assert predict_resp.status_code == 200, predict_resp.text
    assert str(prediction[0]) == str(predict_resp.json()["predictions"][0])


def test_export_onnx_real_logistic_regression(client: TestClient) -> None:
    """Real skl2onnx conversion (not mocked) against a real fitted LR.

    Needs the `export` extra (`pycaret-server[export]`) — ONNX is the one
    export format with an optional dependency, so this skips without it.
    ``notebook`` needs the `notebook` extra (``nbformat``); the remaining
    three formats (python_script / joblib / mlflow) run on a core-only
    install.

    This test only proves the graph is *well-formed*. Whether it computes
    the same numbers as the pipeline it came from is
    ``test_export_onnx_predictions_match_sklearn`` below — a well-formed
    graph that predicts differently would pass here.
    """
    pytest.importorskip("skl2onnx")
    pytest.importorskip("onnx")

    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/onnx",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-disposition"].endswith('.onnx"')
    assert "_export" not in r.headers["content-disposition"]

    import onnx

    onnx_model = onnx.load_model_from_string(r.content)
    onnx.checker.check_model(onnx_model)


def _holdout_frame():
    """Iris rows plus seeded out-of-sample rows the model never saw.

    The perturbed copies guard against a conversion that only reproduces the
    training rows; the seed keeps the check deterministic.
    """
    import numpy as np
    import pandas as pd

    base = _iris_feature_frame()
    rng = np.random.default_rng(12345)
    noise = rng.normal(0.0, 0.15, size=base.shape) * base.std(numeric_only=True).to_numpy()
    return pd.concat([base, base + noise], ignore_index=True)


def test_export_onnx_predictions_match_sklearn(client: TestClient) -> None:
    """The ONNX graph must compute what the sklearn pipeline computes.

    This is the test the format's whole purpose depends on. A conversion
    can be graph-valid (``onnx.checker.check_model`` passes) and still be
    numerically wrong — a wrong scaler constant, a dropped step, a
    mis-ordered ``initial_types`` — and every other assertion in this file
    would still be green. The user this export exists for runs the ``.onnx``
    in a runtime that has no sklearn in it, so they can never make this
    comparison themselves. It has to be made here.

    Compared over the whole iris frame (150 rows), not the one embedded
    sample row: a single row cannot distinguish "converted correctly" from
    "happens to agree on one point".
    """
    pytest.importorskip("skl2onnx")
    pytest.importorskip("onnx")
    ort = pytest.importorskip("onnxruntime")

    import joblib
    import numpy as np

    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    onnx_bytes = client.get(f"/api/v1/runs/{run_id}/trials/{trial_id}/export/onnx", headers=headers)
    assert onnx_bytes.status_code == 200, onnx_bytes.text
    joblib_bytes = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/joblib", headers=headers
    )
    assert joblib_bytes.status_code == 200, joblib_bytes.text

    pipeline = joblib.load(io.BytesIO(joblib_bytes.content))
    frame = _holdout_frame()

    sklearn_pred = np.asarray(pipeline.predict(frame))
    session = ort.InferenceSession(onnx_bytes.content, providers=["CPUExecutionProvider"])
    outputs = session.run(None, _onnx_feed(session, frame))
    onnx_pred = np.asarray(outputs[0]).ravel()

    assert onnx_pred.shape == sklearn_pred.shape
    # Labels are exact integers on both sides for a classifier; compare as
    # strings so an int64-vs-int32 dtype difference isn't read as a
    # numerical disagreement.
    assert np.array_equal(sklearn_pred.astype(str), onnx_pred.astype(str))

    if hasattr(pipeline, "predict_proba") and len(outputs) > 1:
        sklearn_proba = np.asarray(pipeline.predict_proba(frame), dtype=np.float64)
        onnx_proba = np.asarray(outputs[1], dtype=np.float64)
        max_abs_diff = float(np.max(np.abs(sklearn_proba - onnx_proba)))
        # 1e-5 rather than the numpy default 1e-8: the ONNX graph's inputs
        # are float32 tensors (skl2onnx's FloatTensorType) while sklearn
        # computes in float64, so single-precision rounding — not a wrong
        # conversion — sets the floor here.
        assert np.allclose(sklearn_proba, onnx_proba, atol=1e-5, rtol=1e-5), max_abs_diff


def test_export_mlflow(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/mlflow",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/zip")
    assert r.headers["content-disposition"].endswith('_mlflow_model.zip"')

    zf = zipfile.ZipFile(io.BytesIO(r.content))
    names = zf.namelist()
    assert "model/MLmodel" in names
    assert "model/model.pkl" in names
    assert "model/conda.yaml" in names
    assert "model/requirements.txt" in names

    import yaml

    mlmodel = yaml.safe_load(zf.read("model/MLmodel"))
    assert mlmodel["flavors"]["sklearn"]["pickled_model"] == "model.pkl"
    assert mlmodel["flavors"]["sklearn"]["serialization_format"] == "cloudpickle"
    assert mlmodel["flavors"]["python_function"]["loader_module"] == "mlflow.sklearn"
    assert mlmodel["flavors"]["python_function"]["model_path"] == "model.pkl"

    import cloudpickle

    pipeline = cloudpickle.loads(zf.read("model/model.pkl"))
    assert hasattr(pipeline, "predict")


def test_export_notebook_without_nbformat_is_422(client: TestClient, monkeypatch) -> None:
    """A core-only install must answer 422, not 500.

    ``nbformat`` lives in the ``notebook`` extra. Before this guard the
    route raised ``ModuleNotFoundError`` straight out of the generator, so
    an operator who never installed that extra saw a 500 and a stack trace
    — indistinguishable from a real server fault. Poisoning ``sys.modules``
    is how a core-only install is reproduced without uninstalling anything.
    """
    import sys

    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    monkeypatch.setitem(sys.modules, "nbformat", None)
    monkeypatch.setitem(sys.modules, "nbformat.v4", None)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/notebook",
        headers=headers,
    )
    assert r.status_code == 422, r.text
    assert "pycaret-server[notebook]" in r.json()["detail"]


# ------------------------------------------------- portable model bundle


def test_export_bundle_contents(client: TestClient) -> None:
    """One call returns everything needed to run the model elsewhere."""
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/bundle",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/zip")
    assert r.headers["content-disposition"].endswith('_bundle.zip"')

    zf = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(zf.namelist())
    assert {
        "README.md",
        "pipeline.joblib",
        "predict.py",
        "requirements.txt",
        "input_schema.json",
    } <= names

    # Requirements must be *pinned* — an unpinned bundle is a bundle that
    # will unpickle against some future sklearn and quietly misbehave.
    requirements = zf.read("requirements.txt").decode("utf-8")
    pins = {
        line.split("==")[0]: line.split("==")[1]
        for line in requirements.splitlines()
        if "==" in line and not line.startswith("#")
    }
    for dist in ("scikit-learn", "joblib", "pandas", "numpy"):
        assert dist in pins, pins
        assert pins[dist][0].isdigit(), pins[dist]

    # The schema is the one the platform already serves, not a recomputation.
    schema = json.loads(zf.read("input_schema.json"))
    detail = client.get(f"/api/v1/runs/{run_id}/trials/{trial_id}", headers=headers).json()
    assert schema["columns"] == detail["input_schema"]["columns"]
    assert schema["sample_row"] == detail["input_schema"]["sample_row"]
    assert schema["target"] == detail["input_schema"]["target"]

    readme = zf.read("README.md").decode("utf-8")
    assert "python predict.py" in readme
    assert "pip install -r requirements.txt" in readme
    for col in detail["input_schema"]["columns"]:
        assert col["name"] in readme


def test_export_bundle_predict_script_runs_from_the_zip(client: TestClient, tmp_path) -> None:
    """Unzip the bundle and run it exactly as the README tells the user to.

    This is the assertion the whole deliverable rests on. Everything else
    in this file checks a piece; this checks that the pieces work together
    with nothing added — no artifact fetched separately, no path fixed up,
    no dependency the zip didn't declare.
    """
    import subprocess
    import sys

    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/bundle",
        headers=headers,
    )
    assert r.status_code == 200, r.text

    workdir = tmp_path / "bundle"
    workdir.mkdir()
    zipfile.ZipFile(io.BytesIO(r.content)).extractall(workdir)

    proc = subprocess.run(
        [sys.executable, "predict.py"],
        cwd=str(workdir),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr

    lines = [ln for ln in proc.stdout.splitlines() if ln.strip().startswith("{")]
    bundle_predictions = json.loads(lines[0])["predictions"]

    schema = json.loads((workdir / "input_schema.json").read_text(encoding="utf-8"))
    served = client.post(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/predict",
        json={"rows": [schema["sample_row"]]},
        headers=headers,
    )
    assert served.status_code == 200, served.text

    assert [str(p) for p in bundle_predictions] == [str(p) for p in served.json()["predictions"]]


def test_export_bundle_onnx_matches_the_bundled_pipeline(client: TestClient) -> None:
    """The bundled ``model.onnx`` and the bundled ``pipeline.joblib`` agree.

    Same argument as ``test_export_onnx_predictions_match_sklearn``, but
    against the two files that actually ship together — a user comparing
    them has no third source of truth to fall back on.
    """
    pytest.importorskip("skl2onnx")
    ort = pytest.importorskip("onnxruntime")

    import joblib
    import numpy as np

    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/bundle",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    assert "model.onnx" in zf.namelist(), zf.namelist()
    assert "Present in this bundle" in zf.read("README.md").decode("utf-8")

    pipeline = joblib.load(io.BytesIO(zf.read("pipeline.joblib")))
    frame = _holdout_frame()
    session = ort.InferenceSession(zf.read("model.onnx"), providers=["CPUExecutionProvider"])

    sklearn_pred = np.asarray(pipeline.predict(frame))
    onnx_pred = np.asarray(session.run(None, _onnx_feed(session, frame))[0]).ravel()
    assert np.array_equal(sklearn_pred.astype(str), onnx_pred.astype(str))


def test_export_bundle_without_onnx_still_ships(client: TestClient, monkeypatch) -> None:
    """A model family with no ONNX converter must not fail the bundle.

    The bundle's value is the pipeline plus the runnable script; ONNX is a
    bonus. Dropping it silently would be the worse failure — the README
    has to say why it is missing, or the user will assume their model
    converted.
    """
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    from pycaret_server.exports import onnx_export

    def _boom(ctx):
        raise onnx_export.OnnxNotSupportedError("not convertible: pretend this is LightGBM")

    monkeypatch.setattr(onnx_export, "render", _boom)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/bundle",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    assert "model.onnx" not in zf.namelist()
    readme = zf.read("README.md").decode("utf-8")
    assert "pretend this is LightGBM" in readme
    assert "pipeline.joblib" in zf.namelist()


def test_onnx_known_incompatible_family_reports_422() -> None:
    """Unit test of the family-detection guard, independent of conversion.

    A fake object whose module path looks like an XGBoost estimator is rejected
    before skl2onnx is invoked, with the coded error the route turns into a 422.
    """
    from pycaret_server.exports.onnx_export import OnnxNotSupportedError, _check_estimator

    class _FakeXGBClassifier:
        pass

    _FakeXGBClassifier.__module__ = "xgboost.sklearn"

    with pytest.raises(OnnxNotSupportedError) as raised:
        _check_estimator(_FakeXGBClassifier())
    assert raised.value.code == "onnx_model_unsupported"
    assert raised.value.params["model"] == "_FakeXGBClassifier"
