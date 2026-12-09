"""The registry calls of the MLflow-protocol layer, exercised over HTTP (no mlflow install).

Request bodies and the expected key sets live in ``fixtures/mlflow_protocol/registry_*.json``
(hand written for this project).
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import pytest
from test_tracking import API, T, World, _h, client, make  # noqa: F401
from test_tracking_compat import _bearer_key

M = "/api/2.0/mlflow"
FIX = Path(__file__).parent / "fixtures" / "mlflow_protocol"
_counter = itertools.count(1)


def _load(name: str) -> Any:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


REQ = _load("registry_requests.json")
SHAPE = _load("registry_shapes.json")
MODEL_KEYS = set(SHAPE["registered_model_keys"])
VERSION_KEYS = set(SHAPE["model_version_keys"])


def _fill(obj: Any, **values: str) -> Any:
    text = json.dumps(obj)
    for key, value in values.items():
        text = text.replace(f"<{key}>", value)
    return json.loads(text)


@pytest.fixture
def w(client) -> World:  # noqa: F811
    return World(client)


class Reg:
    """A credential plus short verbs for the registry calls."""

    def __init__(self, w: World, headers: dict[str, str] | None = None) -> None:
        self.w = w
        self.c = w.c
        self.h = headers or _bearer_key(w, ("write",))

    def post(self, path: str, body: Any = None, h: dict[str, str] | None = None):
        return self.c.post(f"{M}/{path}", json={} if body is None else body, headers=h or self.h)

    def patch(self, path: str, body: Any = None, h: dict[str, str] | None = None):
        return self.c.patch(f"{M}/{path}", json={} if body is None else body, headers=h or self.h)

    def get(self, path: str, h: dict[str, str] | None = None, **params: Any):
        return self.c.get(f"{M}/{path}", params=params, headers=h or self.h)

    def delete(self, path: str, body: Any = None, h: dict[str, str] | None = None, **params: Any):
        return self.c.request("DELETE", f"{M}/{path}", json=body, params=params, headers=h or self.h)

    def model(self, name: str = "churn", **extra: Any) -> dict[str, Any]:
        r = self.post("registered-models/create", {"name": name, **extra})
        assert r.status_code == 200, r.text
        return r.json()["registered_model"]

    def version(self, name: str, run_id: str, **extra: Any) -> dict[str, Any]:
        r = self.post("model-versions/create", {"name": name, "source": f"runs:/{run_id}/model", **extra})
        assert r.status_code == 200, r.text
        return r.json()["model_version"]

    def stage(self, name: str, version: str, stage: str, **extra: Any):
        return self.post("model-versions/transition-stage", {"name": name, "version": version, "stage": stage, **extra})


def _err(r, kind: str) -> None:
    want = SHAPE["errors"][kind]
    assert r.status_code == want["status"], r.text
    body = r.json()
    assert set(body) == set(SHAPE["error_keys"]), body
    assert body["error_code"] == want["error_code"], body


def _run(w: World) -> tuple[str, str]:
    """``(experiment_id, run_id)`` of a tracked run with one param and one metric."""
    exp = w.experiment(name=f"e{next(_counter)}")
    rid = w.run(experiment_id=exp, params={"lr": 0.1})["id"]
    r = w.c.post(
        f"{T}/runs/{rid}/metrics", json={"metrics": [{"key": "acc", "value": 0.9, "step": 0}]}, headers=w.admin
    )
    assert r.status_code == 200, r.text
    return exp, rid


def _logged(w: World, rid: str, *, finalize: bool = True) -> str:
    """A logged model of a run: one uploaded file, finalized unless told not to."""
    r = w.c.post(f"{T}/models", json={"run_id": rid, "name": "clf", "flavor": "sklearn"}, headers=w.admin)
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    r = w.c.put(f"{T}/models/{mid}/files/model.bin", content=b"abc", headers=w.admin)
    assert r.status_code == 201, r.text
    if finalize:
        r = w.c.post(f"{T}/models/{mid}/finalize", json={"status": "ready"}, headers=w.admin)
        assert r.status_code == 200, r.text
    return mid


def _native(w: World, name: str) -> dict[str, Any]:
    rows = w.c.get(f"{API}/workspaces/{w.ws}/registered-models", headers=w.admin).json()
    return next(r for r in rows if r["name"] == name)


def _native_versions(w: World, name: str) -> list[dict[str, Any]]:
    r = w.c.get(f"{API}/registered-models/{_native(w, name)['id']}/versions", headers=w.admin)
    assert r.status_code == 200, r.text
    return sorted(r.json(), key=lambda v: v["version"])


def _vid(w: World, name: str, number: int) -> str:
    return next(v["id"] for v in _native_versions(w, name) if v["version"] == number)


# ------------------------------------------------------------ registering


def test_register_a_logged_model_end_to_end(w: World) -> None:
    reg = Reg(w)
    _exp, rid = _run(w)
    mid = _logged(w, rid)

    rm = reg.model(**{k: v for k, v in REQ["create_model"].items() if k != "name"})
    assert set(rm) == MODEL_KEYS
    assert rm["name"] == "churn" and rm["description"] == "Churn classifier"
    assert rm["tags"] == [{"key": "team", "value": "growth"}]
    assert rm["latest_versions"] == [] and rm["aliases"] == []
    assert isinstance(rm["creation_timestamp"], int) and rm["creation_timestamp"] > 0
    assert rm["last_updated_timestamp"] >= rm["creation_timestamp"]

    r = reg.post("model-versions/create", _fill(REQ["create_version_from_logged_model"], model_id=mid))
    assert r.status_code == 200, r.text
    v = r.json()["model_version"]
    assert set(v) == VERSION_KEYS
    assert (v["name"], v["version"], v["current_stage"], v["status"]) == ("churn", "1", "Staging", "READY")
    assert v["source"] == f"models:/{mid}" and v["run_id"] == rid
    assert v["description"] == "first cut" and v["status_message"] == "" and v["run_link"] == ""
    assert v["tags"] == [{"key": "note", "value": "from code"}] and v["aliases"] == []

    # what the registry pages of the app hold: files of code, lineage, params and metrics
    nv = _native_versions(w, "churn")
    assert [(x["version"], x["status"], x["stored_path"]) for x in nv] == [(1, "staging", f"tracking-model:{mid}")]
    assert nv[0]["params"] == {"lr": "0.1"} and nv[0]["metrics"] == {"acc": 0.9}
    assert nv[0]["run_id"] == rid

    exp_of_model = w.c.get(f"{T}/models/{mid}", headers=w.admin).json()["experiment_id"]
    uri = reg.get("model-versions/get-download-uri", name="churn", version="1")
    assert uri.json() == {"artifact_uri": f"mlflow-artifacts:/{exp_of_model}/models/{mid}/artifacts"}

    # the same model given by its id instead of a source
    r = reg.post("model-versions/create", _fill(REQ["create_version_from_logged_model_id"], model_id=mid))
    assert r.status_code == 200 and r.json()["model_version"]["version"] == "2"
    got = reg.get("registered-models/get", name="churn").json()["registered_model"]
    assert [x["version"] for x in got["latest_versions"]] == ["2"]

    # files logged from code are never loaded by the server: no deployment from this version
    nid = _native(w, "churn")["id"]
    r = w.c.post(
        f"{API}/registered-models/{nid}/versions/{nv[0]['id']}/deployments",
        json={"endpoint_slug": "churn-live"},
        headers=w.admin,
    )
    assert r.status_code == 409 and r.json()["code"] == "registry_version_not_deployable"


def test_register_from_run_files(w: World) -> None:
    reg = Reg(w)
    exp, rid = _run(w)
    reg.model()
    a = reg.post("model-versions/create", _fill(REQ["create_version_from_run"], run_id=rid)).json()["model_version"]
    b = reg.post(
        "model-versions/create", _fill(REQ["create_version_from_artifact_uri"], run_id=rid, experiment_id=exp)
    ).json()["model_version"]
    assert (a["version"], b["version"]) == ("1", "2")
    assert a["source"] == f"runs:/{rid}/model" and a["run_id"] == rid and a["current_stage"] == "Staging"
    nv = _native_versions(w, "churn")
    assert [x["stored_path"] for x in nv] == [f"tracking-run:{rid}/model"] * 2
    assert all(not x["stored_path"].startswith(("s3:", "file:", "/")) for x in nv)
    assert nv[0]["params"] == {"lr": "0.1"} and nv[0]["metrics"] == {"acc": 0.9}
    uri = reg.get("model-versions/get-download-uri", name="churn", version="2").json()
    assert uri == {"artifact_uri": f"mlflow-artifacts:/{exp}/{rid}/artifacts/model"}
    # no run files path: the base of the run's artifacts
    bare = reg.post("model-versions/create", {"name": "churn", "source": f"runs:/{rid}"}).json()["model_version"]
    uri = reg.get("model-versions/get-download-uri", name="churn", version=bare["version"]).json()
    assert uri == {"artifact_uri": f"mlflow-artifacts:/{exp}/{rid}/artifacts"}


def test_a_version_needs_a_known_source_and_a_visible_run(w: World) -> None:
    reg = Reg(w)
    _exp, rid = _run(w)
    _exp2, other = _run(w)
    reg.model()
    for source in REQ["create_version_bad_sources"]:
        _err(reg.post("model-versions/create", {"name": "churn", "source": source}), "bad_argument")
    _err(reg.post("model-versions/create", {"name": "churn"}), "bad_argument")
    # the run and the source must agree
    body = {"name": "churn", "source": f"runs:/{rid}/model", "run_id": other}
    _err(reg.post("model-versions/create", body), "bad_argument")
    body = {"name": "churn", "source": f"mlflow-artifacts:/not-the-experiment/{rid}/artifacts/model"}
    _err(reg.post("model-versions/create", body), "bad_argument")
    # unknown run, unknown model, unknown registered model
    _err(reg.post("model-versions/create", {"name": "churn", "source": "runs:/nope/model"}), "missing_model")
    _err(reg.post("model-versions/create", {"name": "churn", "source": "models:/nope"}), "missing_model")
    _err(reg.post("model-versions/create", {"name": "ghost", "source": f"runs:/{rid}/m"}), "missing_model")
    # a logged model whose files are not complete is a state error, not a bad argument
    pending = _logged(w, rid, finalize=False)
    _err(reg.post("model-versions/create", {"name": "churn", "source": f"models:/{pending}"}), "refused_state")
    assert _native_versions(w, "churn") == []


def test_versions_per_model_are_capped(make) -> None:
    c = make(PYCARET_TRACKING_MAX_MODEL_VERSIONS="2")
    w = World(c)
    reg = Reg(w)
    _exp, rid = _run(w)
    reg.model()
    reg.version("churn", rid)
    reg.version("churn", rid)
    r = reg.post("model-versions/create", {"name": "churn", "source": f"runs:/{rid}/model"})
    _err(r, "bad_argument")
    assert len(_native_versions(w, "churn")) == 2


# --------------------------------------------------------------- stages


def test_stages_and_archive_existing(w: World) -> None:
    reg = Reg(w)
    _exp, rid = _run(w)
    reg.model()
    for _ in range(3):
        reg.version("churn", rid)

    mv = reg.stage("churn", "1", "Production").json()["model_version"]
    assert mv["current_stage"] == "Production"
    assert _native(w, "churn")["current_version_id"] == _vid(w, "churn", 1)

    # one production version: the next one archives the previous
    assert reg.stage("churn", "2", "Production").json()["model_version"]["current_stage"] == "Production"
    one = reg.get("model-versions/get", name="churn", version="1").json()["model_version"]
    assert one["current_stage"] == "Archived"
    assert _native(w, "churn")["current_version_id"] == _vid(w, "churn", 2)

    # the current version cannot be archived under the model's feet
    _err(reg.stage("churn", "2", "Archived"), "refused_state")

    latest = reg.post("registered-models/get-latest-versions", {"name": "churn"}).json()["model_versions"]
    assert {x["current_stage"]: x["version"] for x in latest} == {
        "Production": "2",
        "Staging": "3",
        "Archived": "1",
    }
    only = reg.post("registered-models/get-latest-versions", {"name": "churn", "stages": ["Production"]})
    assert [x["version"] for x in only.json()["model_versions"]] == ["2"]
    none = reg.get("registered-models/get-latest-versions", name="churn", stages=["None"])
    assert [x["version"] for x in none.json()["model_versions"]] == ["3"]
    _err(reg.post("registered-models/get-latest-versions", {"name": "churn", "stages": ["Canary"]}), "bad_argument")

    # archive_existing_versions moves the others of the target stage to Archived
    reg.version("churn", rid)
    reg.version("churn", rid)  # staging now: 3, 4, 5
    mv = reg.stage("churn", "4", "Staging", archive_existing_versions=True).json()["model_version"]
    assert mv["current_stage"] == "Staging"
    stages = {
        v["version"]: v["current_stage"]
        for v in reg.get("model-versions/search", filter="name = 'churn'").json()["model_versions"]
    }
    assert stages == {"1": "Archived", "2": "Production", "3": "Archived", "4": "Staging", "5": "Archived"}

    # "None" is a spelling of Staging and is never shown back
    for spelled in ("None", "none", "STAGING"):
        assert reg.stage("churn", "1", spelled).json()["model_version"]["current_stage"] == "Staging"
        assert reg.stage("churn", "1", "Archived").json()["model_version"]["current_stage"] == "Archived"
    _err(reg.stage("churn", "1", "Canary"), "bad_argument")
    assert set(SHAPE["stages_shown"]) == {"Staging", "Production", "Archived"}


def test_production_needs_a_workspace_admin(w: World) -> None:
    admin = Reg(w)
    _exp, rid = _run(w)
    admin.model()
    member = Reg(w, w.key(["write"], workspace=True, headers=w.user("member@example.com", "member")))
    v = member.version("churn", rid)
    assert v["current_stage"] == "Staging"
    _err(member.stage("churn", "1", "Production"), "not_admin")
    assert member.stage("churn", "1", "Staging").status_code == 200
    assert admin.get("model-versions/get", name="churn", version="1").json()["model_version"]["current_stage"] == "Staging"
    assert admin.stage("churn", "1", "Production").status_code == 200
    assert _native_versions(w, "churn")[0]["status"] == "production"


# -------------------------------------------------------- aliases and tags


def test_aliases(w: World) -> None:
    reg = Reg(w)
    _exp, rid = _run(w)
    reg.model()
    reg.version("churn", rid)
    reg.version("churn", rid)

    assert reg.post("registered-models/alias", REQ["alias"]).json() == {}
    got = reg.get("registered-models/alias", name="churn", alias="champion").json()["model_version"]
    assert set(got) == VERSION_KEYS and got["version"] == "1" and got["aliases"] == ["champion"]
    rm = reg.get("registered-models/get", name="churn").json()["registered_model"]
    assert rm["aliases"] == [{"alias": "champion", "version": "1"}]
    assert set(rm["aliases"][0]) == set(SHAPE["alias_entry_keys"])

    # moving an alias, and one version with two aliases
    assert reg.post("registered-models/alias", {**REQ["alias"], "version": "2"}).status_code == 200
    assert reg.post("registered-models/alias", {**REQ["alias"], "alias": "candidate", "version": "2"}).status_code == 200
    two = reg.get("model-versions/get", name="churn", version="2").json()["model_version"]
    assert sorted(two["aliases"]) == ["candidate", "champion"]
    assert reg.get("model-versions/get", name="churn", version="1").json()["model_version"]["aliases"] == []

    assert reg.delete("registered-models/alias", {"name": "churn", "alias": "champion"}).json() == {}
    _err(reg.get("registered-models/alias", name="churn", alias="champion"), "missing_model")
    _err(reg.delete("registered-models/alias", name="churn", alias="champion"), "missing_model")
    assert reg.delete("registered-models/alias", name="churn", alias="candidate").status_code == 200

    for bad in REQ["bad_aliases"]:
        _err(reg.post("registered-models/alias", {**REQ["alias"], "alias": bad}), "bad_argument")
    _err(reg.post("registered-models/alias", {**REQ["alias"], "version": "9"}), "missing_model")
    _err(reg.post("registered-models/alias", {**REQ["alias"], "version": "x"}), "bad_argument")


def test_tags(w: World) -> None:
    reg = Reg(w)
    _exp, rid = _run(w)
    reg.model(**{"tags": REQ["create_model"]["tags"]})
    reg.version("churn", rid)

    assert reg.post("registered-models/set-tag", REQ["model_tag"]).json() == {}
    assert reg.post("registered-models/set-tag", {**REQ["model_tag"], "value": "bea"}).status_code == 200
    rm = reg.get("registered-models/get", name="churn").json()["registered_model"]
    assert {t["key"]: t["value"] for t in rm["tags"]} == {"team": "growth", "owner": "bea"}
    assert all(set(t) == set(SHAPE["tag_entry_keys"]) for t in rm["tags"])
    assert reg.delete("registered-models/delete-tag", {"name": "churn", "key": "owner"}).json() == {}
    assert reg.delete("registered-models/delete-tag", name="churn", key="team").status_code == 200
    assert reg.delete("registered-models/delete-tag", name="churn", key="never-set").status_code == 200
    assert reg.get("registered-models/get", name="churn").json()["registered_model"]["tags"] == []

    assert reg.post("model-versions/set-tag", REQ["version_tag"]).json() == {}
    v = reg.get("model-versions/get", name="churn", version="1").json()["model_version"]
    assert v["tags"] == [{"key": "reviewed", "value": "yes"}]
    assert reg.delete("model-versions/delete-tag", {"name": "churn", "version": "1", "key": "reviewed"}).json() == {}
    assert reg.get("model-versions/get", name="churn", version="1").json()["model_version"]["tags"] == []
    _err(reg.post("model-versions/set-tag", {**REQ["version_tag"], "key": ""}), "bad_argument")
    _err(reg.post("model-versions/set-tag", {**REQ["version_tag"], "version": "7"}), "missing_model")


# ------------------------------------------------------------------ search


def test_search_registered_models(w: World) -> None:
    reg = Reg(w)
    for name in ("alpha-one", "alpha-two", "beta"):
        reg.model(name)
    reg.post("registered-models/set-tag", {"name": "alpha-one", "key": "owner", "value": "ana"})

    def search(**params: Any) -> tuple[list[str], dict[str, Any]]:
        r = reg.get("registered-models/search", **params)
        assert r.status_code == 200, r.text
        body = r.json()
        assert all(set(m) == MODEL_KEYS for m in body["registered_models"])
        return [m["name"] for m in body["registered_models"]], body

    assert search()[0] == ["alpha-one", "alpha-two", "beta"]
    assert search(filter=REQ["filters"]["models_by_name"])[0] == ["beta"]
    assert search(filter=REQ["filters"]["models_like"])[0] == ["alpha-one", "alpha-two"]
    assert search(filter=REQ["filters"]["models_ilike"])[0] == ["alpha-one", "alpha-two"]
    assert search(filter="tags.owner = 'ana'")[0] == ["alpha-one"]
    assert search(filter="name LIKE 'alpha%' AND name != 'alpha-one'")[0] == ["alpha-two"]
    assert search(order_by="name DESC")[0] == ["beta", "alpha-two", "alpha-one"]
    assert search(order_by="last_updated_timestamp DESC")[0][0] == "alpha-one"  # the one just tagged

    first, body = search(max_results=2)
    assert first == ["alpha-one", "alpha-two"] and body["next_page_token"]
    second, body2 = search(max_results=2, page_token=body["next_page_token"])
    assert second == ["beta"] and "next_page_token" not in body2
    # a token belongs to the search that made it
    _err(reg.get("registered-models/search", max_results=2, page_token=body["next_page_token"], filter="name = 'beta'"), "bad_argument")

    for bad in REQ["filters"]["models_bad"]:
        _err(reg.get("registered-models/search", filter=bad), "bad_argument")
    _err(reg.get("registered-models/search", order_by="owner"), "bad_argument")
    _err(reg.get("registered-models/search", max_results=0), "bad_argument")
    _err(reg.get("registered-models/search", max_results=1001), "bad_argument")


def test_search_model_versions(w: World) -> None:
    reg = Reg(w)
    _e1, run1 = _run(w)
    _e2, run2 = _run(w)
    reg.model("alpha-one")
    reg.model("beta")
    reg.version("alpha-one", run1)
    reg.version("alpha-one", run2)
    reg.version("beta", run1)
    reg.post("model-versions/set-tag", {"name": "alpha-one", "version": "1", "key": "reviewed", "value": "yes"})

    def found(**params: Any) -> list[tuple[str, str]]:
        r = reg.get("model-versions/search", **params)
        assert r.status_code == 200, r.text
        rows = r.json()["model_versions"]
        assert all(set(v) == VERSION_KEYS for v in rows)
        return [(v["name"], v["version"]) for v in rows]

    assert found() == [("alpha-one", "2"), ("alpha-one", "1"), ("beta", "1")]
    assert found(filter=REQ["filters"]["versions_by_name"]) == [("alpha-one", "2"), ("alpha-one", "1")]
    assert found(filter=_fill(REQ["filters"]["versions_by_run"], run_id=run1)) == [("alpha-one", "1"), ("beta", "1")]
    assert found(filter=REQ["filters"]["versions_by_tag"]) == [("alpha-one", "1")]
    assert found(filter=f"name = 'alpha-one' AND run_id = '{run2}'") == [("alpha-one", "2")]
    assert found(filter="name = 'ghost'") == []
    assert found(order_by=["name DESC", "version_number DESC"]) == [("beta", "1"), ("alpha-one", "2"), ("alpha-one", "1")]

    r = reg.get("model-versions/search", order_by="version_number ASC", max_results=2)
    page = r.json()
    assert [(v["name"], v["version"]) for v in page["model_versions"]] == [("alpha-one", "1"), ("beta", "1")]
    r = reg.get("model-versions/search", order_by="version_number ASC", max_results=2, page_token=page["next_page_token"])
    assert [(v["name"], v["version"]) for v in r.json()["model_versions"]] == [("alpha-one", "2")]
    assert "next_page_token" not in r.json()
    r = reg.get("model-versions/search", order_by="version_number ASC", max_results=2, page_token=page["next_page_token"], filter="name = 'beta'")
    _err(r, "bad_argument")
    _err(reg.get("model-versions/search", filter="owner = 'x'"), "bad_argument")


# ------------------------------------------------------ rename and delete


def test_rename_and_update(w: World) -> None:
    reg = Reg(w)
    _exp, rid = _run(w)
    reg.model("churn")
    reg.model("other")
    reg.version("churn", rid)

    rm = reg.post("registered-models/rename", {"name": "churn", "new_name": "renamed"}).json()["registered_model"]
    assert rm["name"] == "renamed" and [v["name"] for v in rm["latest_versions"]] == ["renamed"]
    _err(reg.get("registered-models/get", name="churn"), "missing_model")
    assert reg.get("model-versions/get", name="renamed", version="1").status_code == 200
    _err(reg.post("registered-models/rename", {"name": "renamed", "new_name": "other"}), "name_taken")
    _err(reg.post("registered-models/rename", {"name": "ghost", "new_name": "x"}), "missing_model")
    _err(reg.post("registered-models/rename", {"name": "renamed", "new_name": " "}), "bad_argument")
    _err(reg.post("registered-models/create", {"name": "other"}), "name_taken")
    _err(reg.post("registered-models/create", {"name": "x" * 129}), "bad_argument")

    r = reg.patch("registered-models/update", {"name": "renamed", "description": "new words"})
    assert r.json()["registered_model"]["description"] == "new words"
    r = reg.patch("model-versions/update", {"name": "renamed", "version": "1", "description": "v words"})
    assert r.json()["model_version"]["description"] == "v words"
    got = reg.get("model-versions/get", name="renamed", version="1").json()["model_version"]
    assert got["description"] == "v words"
    _err(reg.get("model-versions/get", name="renamed", version="abc"), "bad_argument")
    _err(reg.get("model-versions/get", name="renamed", version="99"), "missing_model")
    _err(reg.get("model-versions/get", version="1"), "bad_argument")


def test_delete_rules(w: World) -> None:
    reg = Reg(w)
    _exp, rid = _run(w)
    reg.model()
    reg.version("churn", rid)
    reg.version("churn", rid)
    assert reg.stage("churn", "1", "Production").status_code == 200

    # a production version stays; so does a model that has one
    _err(reg.delete("model-versions/delete", {"name": "churn", "version": "1"}), "refused_state")
    _err(reg.delete("registered-models/delete", name="churn"), "refused_state")

    # a staging version goes (also with the arguments in the query string)
    assert reg.post("registered-models/alias", {"name": "churn", "alias": "next", "version": "2"}).status_code == 200
    assert reg.delete("model-versions/delete", name="churn", version="2").json() == {}
    _err(reg.get("model-versions/get", name="churn", version="2"), "missing_model")
    _err(reg.get("registered-models/alias", name="churn", alias="next"), "missing_model")
    assert [v["version"] for v in _native_versions(w, "churn")] == [1]

    # an admin takes the model out of production on purpose, then it can be deleted
    nid = _native(w, "churn")["id"]
    r = w.c.post(
        f"{API}/registered-models/{nid}/versions/{_vid(w, 'churn', 1)}/promote",
        json={"status": "archived", "no_current": True},
        headers=w.admin,
    )
    assert r.status_code == 200, r.text
    assert reg.delete("registered-models/delete", {"name": "churn"}).json() == {}
    _err(reg.get("registered-models/get", name="churn"), "missing_model")
    _err(reg.delete("registered-models/delete", name="churn"), "missing_model")


# ------------------------------------------------ scopes, demo, isolation


def test_a_logging_key_cannot_change_the_registry(w: World) -> None:
    admin = Reg(w)
    _exp, rid = _run(w)
    admin.model()
    admin.version("churn", rid)
    admin.post("registered-models/alias", REQ["alias"])

    writes = [
        ("POST", "registered-models/create", {"name": "x"}),
        ("POST", "registered-models/rename", {"name": "churn", "new_name": "x"}),
        ("PATCH", "registered-models/update", {"name": "churn", "description": "d"}),
        ("DELETE", "registered-models/delete", {"name": "churn"}),
        ("POST", "registered-models/set-tag", REQ["model_tag"]),
        ("DELETE", "registered-models/delete-tag", {"name": "churn", "key": "team"}),
        ("POST", "registered-models/alias", REQ["alias"]),
        ("DELETE", "registered-models/alias", {"name": "churn", "alias": "champion"}),
        ("POST", "model-versions/create", {"name": "churn", "source": f"runs:/{rid}/model"}),
        ("PATCH", "model-versions/update", {"name": "churn", "version": "1", "description": "d"}),
        ("DELETE", "model-versions/delete", {"name": "churn", "version": "1"}),
        ("POST", "model-versions/transition-stage", {"name": "churn", "version": "1", "stage": "Archived"}),
        ("POST", "model-versions/set-tag", REQ["version_tag"]),
        ("DELETE", "model-versions/delete-tag", {"name": "churn", "version": "1", "key": "k"}),
    ]
    for scope in ("track", "read"):
        h = _bearer_key(w, (scope,))
        # reading is open to a logging key and to a reading key
        assert Reg(w, h).get("registered-models/get", name="churn").status_code == 200
        assert Reg(w, h).get("registered-models/search").status_code == 200
        assert Reg(w, h).get("model-versions/get", name="churn", version="1").status_code == 200
        assert Reg(w, h).get("model-versions/search").status_code == 200
        assert Reg(w, h).get("registered-models/alias", name="churn", alias="champion").status_code == 200
        assert Reg(w, h).get("model-versions/get-download-uri", name="churn", version="1").status_code == 200
        assert Reg(w, h).post("registered-models/get-latest-versions", {"name": "churn"}).status_code == 200
        # changing it is not
        for method, path, body in writes:
            r = w.c.request(method, f"{M}/{path}", json=body, headers=h)
            _err(r, "not_admin")
    # nothing changed
    assert _native(w, "churn")["name"] == "churn"
    assert [v["status"] for v in _native_versions(w, "churn")] == ["staging"]


def test_demo_accounts_cannot_write_the_registry(client) -> None:  # noqa: F811
    r = client.post(f"{API}/auth/demo", json={"accept_terms": True})
    assert r.status_code == 201, r.text
    h = _h(r.json()["access_token"])
    assert client.post(f"{M}/registered-models/create", json={"name": "x"}, headers=h).status_code == 403
    r = client.get(f"{M}/registered-models/search", headers=h)
    assert r.status_code == 200 and r.json() == {"registered_models": []}


def test_workspaces_do_not_see_each_other(w: World) -> None:
    reg = Reg(w)
    _exp, rid = _run(w)
    mid = _logged(w, rid)
    reg.model()
    reg.version("churn", rid)

    # a second person, alone in their own workspace
    r = w.c.post(
        f"{API}/auth/signup",
        json={"email": "outsider@example.com", "password": "supersecret-pass", "accept_terms": True},
    )
    assert r.status_code in (200, 201), r.text
    out = Reg(w, _h(r.json()["access_token"]))

    _err(out.get("registered-models/get", name="churn"), "missing_model")
    _err(out.get("model-versions/get", name="churn", version="1"), "missing_model")
    assert out.get("registered-models/search").json() == {"registered_models": []}
    assert out.get("model-versions/search").json() == {"model_versions": []}
    _err(out.post("registered-models/get-latest-versions", {"name": "churn"}), "missing_model")
    _err(out.post("registered-models/set-tag", REQ["model_tag"]), "missing_model")
    _err(out.delete("registered-models/delete", name="churn"), "missing_model")

    # the same name is free in their workspace, and they cannot point it at our runs or models
    out.model("churn")
    _err(out.post("model-versions/create", {"name": "churn", "source": f"runs:/{rid}/model"}), "missing_model")
    _err(out.post("model-versions/create", {"name": "churn", "source": f"models:/{mid}"}), "missing_model")
    assert out.get("registered-models/get", name="churn").json()["registered_model"]["latest_versions"] == []
    assert [v["version"] for v in _native_versions(w, "churn")] == [1]


def test_error_body_and_json_shapes(w: World) -> None:
    reg = Reg(w)
    _err(reg.get("registered-models/get", name="ghost"), "missing_model")
    _err(reg.get("registered-models/get"), "bad_argument")
    _err(reg.post("registered-models/create", {}), "bad_argument")
    _err(reg.post("registered-models/create", {"name": "ok", "tags": "nope"}), "bad_argument")
    _err(reg.post("registered-models/create", {"name": "ok", "tags": [{"key": "", "value": "v"}]}), "bad_argument")
    for kind in SHAPE["errors"].values():
        assert kind["error_code"] and kind["status"] >= 400
    # without a credential the protocol's own body
    r = w.c.get(f"{M}/registered-models/search")
    assert r.status_code == 401 and set(r.json()) == set(SHAPE["error_keys"])
