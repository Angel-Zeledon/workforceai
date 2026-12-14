"""Guided first run per persona: steps from real data, own state, sample packs, roles."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from test_security_datasources import _admin, _other_tenant, _user, _ws
from test_security_datasources import client as _client_fixture

client = _client_fixture

BASE = "/api/v1/workspaces/{ws}/onboarding"
PERSONAS = ("de", "ds", "da", "mle", "ae")


@pytest.fixture
def bundled(tmp_path, monkeypatch) -> Path:
    """A tiny bundled catalog: titanic-shaped data plus two supervised samples."""
    from pycaret_server.api import sample_data

    root = tmp_path / "datasets"
    root.mkdir()
    (root / "index.csv").write_text(
        "Dataset,Data Types,Default Task,Target Variable 1,Target Variable 2,"
        "# Instances,# Attributes,Missing Values\n"
        "titanic,Multivariate,Classification (Binary),Survived,None,60,5,N\n"
        "diabetes,Multivariate,Classification (Binary),Class variable,None,40,3,N\n"
        "juice,Multivariate,Classification (Binary),Purchase,None,40,3,N\n",
        encoding="utf-8",
    )
    n = 60
    pd.DataFrame(
        {
            "PassengerId": np.arange(1, n + 1),
            "Survived": np.arange(n) % 2,
            "Sex": np.array(["male", "female"])[np.arange(n) % 2],
            "Embarked": np.array(["S", "C", "Q"])[np.arange(n) % 3],
            "Fare": np.arange(n) * 1.5 + 5,
        }
    ).to_csv(root / "titanic.csv", index=False)
    for name, target in (("diabetes", "Class variable"), ("juice", "Purchase")):
        pd.DataFrame({"a": range(40), "b": range(40, 80), target: np.arange(40) % 2}).to_csv(
            root / f"{name}.csv", index=False
        )
    monkeypatch.setenv("PYCARET_SAMPLE_DATASETS_DIR", str(root))
    sample_data._read_catalog.cache_clear()
    yield root
    sample_data._read_catalog.cache_clear()


def _get(client, h, ws, persona):
    r = client.get(BASE.format(ws=ws) + f"/{persona}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _by_key(doc):
    return {s["key"]: s for s in doc["steps"]}


def _pack(client, h, ws, persona, **body):
    return client.post(BASE.format(ws=ws) + f"/{persona}/sample-pack", headers=h, json=body)


def test_an_empty_workspace_has_nothing_done_for_every_persona(client):
    h = _admin(client)
    ws = _ws(client, h)
    for p in PERSONAS:
        doc = _get(client, h, ws, p)
        assert doc["persona"] == p and doc["done"] == 0 and doc["total"] == len(doc["steps"]) >= 5
        assert not any(s["done"] or s["skipped"] for s in doc["steps"])
        assert doc["next_step"] == doc["steps"][0]["key"]
        assert doc["complete"] is False and doc["dismissed"] is False
        assert doc["tours"] == {} and doc["sample_pack"] is None


def test_step_keys_are_the_ones_the_web_app_lists(client):
    """The web config (`onboarding/personaConfig.ts`) and the detectors share one list of keys."""
    from pycaret_server.onboarding import steps

    web = Path(__file__).resolve().parents[3] / "apps" / "web" / "src" / "onboarding" / "personaConfig.ts"
    text = web.read_text(encoding="utf8")
    for persona in PERSONAS:
        block = re.search(rf"\b{persona}:\s*\{{.*?steps:\s*\[(.*?)\]\s*,\s*learn", text, re.S)
        assert block, persona
        assert re.findall(r"key:\s*'([a-z]+)'", block.group(1)) == steps.step_keys(persona), persona
    tours = re.findall(r"'([a-z]+)'", re.search(r"TOUR_IDS\s*=\s*\[(.*?)\]", (web.parent / "tours.ts").read_text(encoding="utf8"), re.S).group(1))
    assert tuple(tours) == steps.TOUR_IDS


def test_steps_tick_from_real_data(client, bundled):
    h = _admin(client)
    ws = _ws(client, h)
    r = client.post(f"/api/v1/workspaces/{ws}/quickstart/sample", headers=h, json={"sample_name": "diabetes"})
    assert r.status_code == 201, r.text
    ds = _get(client, h, ws, "ds")
    got = _by_key(ds)
    assert got["dataset"]["done"] and got["pipeline"]["done"]
    assert not got["train"]["done"] and not got["review"]["done"] and not got["register"]["done"]
    assert ds["next_step"] == "train" and ds["done"] == 2
    assert ds["refs"]["first_project_id"] and ds["refs"]["first_pipeline_spec_id"]
    # the same data source also ticks the first steps of the data engineer and the analyst
    assert _by_key(_get(client, h, ws, "de"))["source"]["done"]
    assert _by_key(_get(client, h, ws, "da"))["source"]["done"]
    assert not _by_key(_get(client, h, ws, "ae"))["prompt"]["done"]


def test_own_choices_skip_dismiss_and_tours(client):
    h = _admin(client)
    ws = _ws(client, h)
    url = BASE.format(ws=ws) + "/ae"
    r = client.patch(url, headers=h, json={"skip": ["evaluate", "trace"], "tours": {"prompts": "done"}, "dismissed": True})
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["dismissed"] is True and doc["tours"] == {"prompts": "done"}
    assert [s["key"] for s in doc["steps"] if s["skipped"]] == ["evaluate", "trace"]
    assert doc["done"] == 0 and doc["next_step"] == "endpoint"
    # skipping every step finishes the card without any of them being done
    allkeys = [s["key"] for s in doc["steps"]]
    doc = client.patch(url, headers=h, json={"skip": allkeys}).json()
    assert doc["complete"] is True and doc["done"] == 0 and doc["next_step"] is None
    doc = client.patch(url, headers=h, json={"unskip": ["endpoint"], "dismissed": False}).json()
    assert doc["dismissed"] is False and doc["next_step"] == "endpoint"
    # another person, and another persona, have their own state
    _uid, other = _user("other@example.com", ws, "member")
    assert _get(client, other, ws, "ae")["tours"] == {} and _get(client, h, ws, "de")["tours"] == {}


def test_a_skipped_step_that_gets_done_shows_as_done(client, bundled):
    h = _admin(client)
    ws = _ws(client, h)
    client.patch(BASE.format(ws=ws) + "/ae", headers=h, json={"skip": ["prompt"]})
    assert _pack(client, h, ws, "ae").status_code == 201
    step = _by_key(_get(client, h, ws, "ae"))["prompt"]
    assert step["done"] is True and step["skipped"] is False


def test_unknown_persona_step_and_tour_are_coded_errors(client):
    h = _admin(client)
    ws = _ws(client, h)
    r = client.get(BASE.format(ws=ws) + "/ceo", headers=h)
    assert r.status_code == 404 and r.json()["code"] == "onboarding_persona_unknown"
    r = client.patch(BASE.format(ws=ws) + "/de", headers=h, json={"skip": ["nope"]})
    assert r.status_code == 422 and r.json()["code"] == "onboarding_step_unknown"
    r = client.patch(BASE.format(ws=ws) + "/de", headers=h, json={"tours": {"nope": "done"}})
    assert r.status_code == 422 and r.json()["code"] == "onboarding_tour_unknown"
    assert client.patch(BASE.format(ws=ws) + "/de", headers=h, json={"tours": {"datasets": "maybe"}}).status_code == 422
    assert _pack(client, h, ws, "ceo").json()["code"] == "onboarding_persona_unknown"
    assert client.get(BASE.format(ws="nope") + "/de", headers=h).status_code == 404


def test_de_pack_makes_a_source_and_a_check_suite_once(client, bundled):
    h = _admin(client)
    ws = _ws(client, h)
    r = _pack(client, h, ws, "de", language="es")
    assert r.status_code == 201, r.text
    items = {i["key"]: i for i in r.json()["items"]}
    assert items["source"]["status"] == "created" and items["check"]["status"] == "created"
    assert items["check"]["extra"]["data_source_id"] == items["source"]["id"]
    suites = client.get(f"/api/v1/data-sources/{items['source']['id']}/validation/suites", headers=h).json()["suites"]
    assert [s["name"] for s in suites] == ["Titanic basics"] and len(suites[0]["rules"]) == 3
    assert "únicos" in suites[0]["description"]
    prog = r.json()["progress"]
    assert _by_key(prog)["source"]["done"] and _by_key(prog)["check"]["done"]
    assert prog["sample_pack"]["items"] == r.json()["items"]
    # repeating changes nothing
    again = {i["key"]: i for i in _pack(client, h, ws, "de").json()["items"]}
    assert again["source"]["status"] == "existing" and again["check"]["status"] == "existing"
    assert again["check"]["id"] == items["check"]["id"]


def test_ds_and_mle_packs_make_a_project_with_a_pipeline_once(client, bundled):
    h = _admin(client)
    ws = _ws(client, h)
    ds = {i["key"]: i for i in _pack(client, h, ws, "ds").json()["items"]}
    mle = {i["key"]: i for i in _pack(client, h, ws, "mle").json()["items"]}
    assert ds["project"]["name"] == "Sample - diabetes" and mle["project"]["name"] == "Sample - juice"
    assert ds["pipeline"]["extra"]["project_id"] == ds["project"]["id"]
    assert all(i["status"] == "created" for i in (*ds.values(), *mle.values()))
    again = {i["key"]: i for i in _pack(client, h, ws, "ds").json()["items"]}
    assert {i["status"] for i in again.values()} == {"existing"}
    assert again["pipeline"]["id"] == ds["pipeline"]["id"]
    projects = client.get(f"/api/v1/workspaces/{ws}/projects", headers=h).json()
    assert sorted(p["name"] for p in projects) == ["Sample - diabetes", "Sample - juice"]
    assert _by_key(_get(client, h, ws, "ds"))["pipeline"]["done"]


def test_da_pack_saves_a_pivot_that_runs(client, bundled):
    h = _admin(client)
    ws = _ws(client, h)
    r = _pack(client, h, ws, "da")
    assert r.status_code == 201, r.text
    items = {i["key"]: i for i in r.json()["items"]}
    assert items["pivot"]["status"] == "created", items
    run = client.post(f"/api/v1/workspaces/{ws}/pivots/{items['pivot']['id']}/run", headers=h)
    assert run.status_code == 200, run.text
    assert _by_key(r.json()["progress"])["pivot"]["done"]
    assert _pack(client, h, ws, "da").json()["items"][1]["status"] == "existing"


def test_ae_pack_makes_a_prompt_with_its_variable(client, bundled):
    h = _admin(client)
    ws = _ws(client, h)
    r = _pack(client, h, ws, "ae", language="es")
    assert r.status_code == 201, r.text
    [item] = r.json()["items"]
    assert item["key"] == "prompt" and item["status"] == "created"
    p = client.get(f"/api/v1/genai/prompts/{item['id']}", headers=h)
    assert p.status_code == 200, p.text
    assert "ticket" in str(p.json())
    assert _pack(client, h, ws, "ae").json()["items"][0]["status"] == "existing"
    assert _by_key(r.json()["progress"])["prompt"]["done"]


def test_a_refused_item_is_reported_and_the_rest_still_goes_ahead(client, bundled):
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod

    h = _admin(client)
    ws = _ws(client, h)
    # the person already has their own data source called "titanic"
    with sess_mod.session_factory() as db:
        uid = _user_id(db)
        db.add(DataSource(workspace_id=ws, name="titanic", kind="csv_upload", config={"path": "/x"}, created_by=uid))
        db.commit()
    r = _pack(client, h, ws, "de")
    assert r.status_code == 201, r.text
    [item] = r.json()["items"]
    assert item["status"] == "failed" and item["code"] == "data_source_name_already_exists_in_this"


def _user_id(db):
    from sqlalchemy import select

    from pycaret_server.db import User

    return db.scalar(select(User.id).where(User.email == "admin@example.com"))


def test_a_missing_sample_catalog_is_a_coded_error(client, tmp_path, monkeypatch):
    from pycaret_server.api import sample_data

    root = tmp_path / "empty"
    root.mkdir()
    (root / "index.csv").write_text(
        "Dataset,Data Types,Default Task,Target Variable 1,Target Variable 2,# Instances,# Attributes,Missing Values\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PYCARET_SAMPLE_DATASETS_DIR", str(root))
    sample_data._read_catalog.cache_clear()
    try:
        h = _admin(client)
        ws = _ws(client, h)
        r = _pack(client, h, ws, "ds")
        assert r.status_code == 404 and r.json()["code"] == "onboarding_sample_unavailable"
    finally:
        sample_data._read_catalog.cache_clear()


def test_roles_viewers_read_and_choose_but_cannot_load_a_pack(client, bundled):
    h = _admin(client)
    ws = _ws(client, h)
    _vid, viewer = _user("viewer@example.com", ws, "viewer")
    _mid, member = _user("member@example.com", ws, "member")
    assert _get(client, viewer, ws, "ds")["total"] >= 5
    assert client.patch(BASE.format(ws=ws) + "/ds", headers=viewer, json={"tours": {"studio": "done"}}).status_code == 200
    assert _pack(client, viewer, ws, "ds").status_code == 403
    assert _pack(client, member, ws, "ds").status_code == 201


def test_another_workspace_is_off_limits(client, bundled):
    h = _admin(client)
    ws = _ws(client, h)
    _tid, other = _other_tenant(client)
    assert client.get(BASE.format(ws=ws) + "/ds", headers=other).status_code == 403
    assert client.patch(BASE.format(ws=ws) + "/ds", headers=other, json={"dismissed": True}).status_code == 403
    assert _pack(client, other, ws, "ds").status_code == 403
