"""Models in the open MLflow format become servable packages (our own MLmodel reader; no ``mlflow`` package)."""

from __future__ import annotations

import io
import json
import tarfile
import zipfile

import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_dltrain import API

from pycaret_server.dltrain import mlmodel
from pycaret_server.errors import ApiError

SKLEARN = """\
artifact_path: model
flavors:
  python_function:
    env:
      conda: conda.yaml
      virtualenv: python_env.yaml
    loader_module: mlflow.sklearn
    model_path: model.pkl
    predict_fn: predict
    python_version: 3.11.9
  sklearn:
    code: null
    pickled_model: model.pkl
    serialization_format: cloudpickle
    sklearn_version: 1.5.1
mlflow_version: 2.17.0
model_size_bytes: 1234
model_uuid: 0e0c4c1b0b7f4a2c9d3c1c3b8a5f1e11
signature:
  inputs: '[{"type": "double", "name": "age", "required": true}, {"type": "string", "name": "plan", "required": true}]'
  outputs: '[{"type": "long", "required": true}]'
utc_time_created: '2026-12-01 10:00:00.000000'
"""
REQS = "mlflow==2.17.0\nscikit-learn==1.5.1\n# comment\nMLflow-skinny>=2\nnumpy\n-r other.txt\n"
XGB = """\
flavors:
  python_function:
    loader_module: mlflow.xgboost
    data: model.xgb
  xgboost:
    code: null
    data: model.xgb
    model_class: xgboost.sklearn.XGBClassifier
    model_format: xgb
    xgb_version: 2.1.0
"""
CUSTOM = """\
flavors:
  python_function:
    loader_module: mlflow.pyfunc.model
    python_model: python_model.pkl
    cloudpickle_version: 3.0.0
"""


def _zip(files: dict[str, str | bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _tar(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data in files.items():
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


# ------------------------------------------------------------------ the reader


def test_reader_picks_the_native_flavor_and_cleans_requirements() -> None:
    members = {"MLmodel", "model.pkl", "requirements.txt"}
    m = mlmodel.manifest_from_mlmodel(mlmodel.parse(SKLEARN), members, "", REQS)
    assert m["flavor"] == "sklearn" and m["files"] == ["model.pkl"] and m["framework_version"] == "1.5.1"
    assert m["options"]["model_file"] == "model.pkl" and m["options"]["serialization"] == "pickle"
    assert m["options"]["source"] == "mlflow-model"
    assert m["requirements"] == ["scikit-learn==1.5.1", "numpy", "cloudpickle"]  # the mlflow package never comes along
    assert m["signature"] == {"inputs": [{"name": "age", "type": "double"}, {"name": "plan", "type": "string"}], "outputs": []}


def test_reader_xgboost_inside_a_folder_and_tensor_signature_dropped() -> None:
    doc = mlmodel.parse(XGB + "signature:\n  inputs: '[{\"type\": \"tensor\", \"tensor-spec\": {\"dtype\": \"float32\", \"shape\": [-1, 4]}}]'\n")
    m = mlmodel.manifest_from_mlmodel(doc, {"model/MLmodel", "model/model.xgb"}, "model")
    assert m["flavor"] == "xgboost" and m["options"]["model_file"] == "model/model.xgb" and m["signature"] is None


def test_reader_refuses_what_it_cannot_load() -> None:
    with pytest.raises(ApiError) as err:
        mlmodel.manifest_from_mlmodel(mlmodel.parse(CUSTOM), {"MLmodel", "python_model.pkl"}, "")
    assert err.value.code == "mlflow_model_unsupported"
    with pytest.raises(ApiError):
        mlmodel.manifest_from_mlmodel(mlmodel.parse(SKLEARN), {"MLmodel"}, "")  # the model file is missing
    for bad in ("flavors: [", "- a\n- b\n", "other: 1\n", "x" * (300 * 1024)):
        with pytest.raises(ApiError):
            mlmodel.parse(bad)


def test_requirements_cleaning() -> None:
    out = mlmodel.clean_requirements("mlflow\nmlflow[extras]==3\nmlflow-skinny\n  pandas>=2  \n--hash\n\n#x\nmlflowish==1\n")
    assert out == ["pandas>=2", "mlflowish==1"]


# ------------------------------------------------------------------ the import route


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _import(world: World, body: bytes, filename: str, extra: str = ""):
    url = f"{API}/workspaces/{world.ws}/model-packages/import?name=mlf&filename={filename}{extra}"
    return world.client.post(url, content=body, headers=world.h("admin"))


def test_import_an_mlflow_model_folder(world: World) -> None:
    body = _zip({"model/MLmodel": SKLEARN, "model/model.pkl": b"\x80\x04fake", "model/requirements.txt": REQS})
    r = _import(world, body, "model.zip")
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["flavor"] == "sklearn" and p["origin"] == "import" and p["source_format"] == "mlflow-model"
    assert p["requirements"] == ["scikit-learn==1.5.1", "numpy", "cloudpickle"]
    assert p["files"][0]["path"] == "model/model.pkl" and p["registered_model_version"] == 1
    assert p["signature"]["inputs"][0]["name"] == "age"
    # a tar.gz of the folder root works the same way
    r = _import(world, _tar({"MLmodel": XGB.encode(), "model.xgb": b"{}"}), "m.tar.gz")
    assert r.status_code == 201 and r.json()["flavor"] == "xgboost"


def test_import_refuses_custom_models_and_keeps_explicit_flavor(world: World) -> None:
    r = _import(world, _zip({"MLmodel": CUSTOM, "python_model.pkl": b"x"}), "m.zip")
    assert r.status_code == 422 and r.json()["code"] == "mlflow_model_unsupported"
    # naming a library takes the old path: the folder is not read as an MLflow model
    r = _import(world, _zip({"MLmodel": SKLEARN, "model.pkl": b"x"}), "m.zip", "&flavor=sklearn")
    assert r.status_code == 201 and r.json()["source_format"] is None
