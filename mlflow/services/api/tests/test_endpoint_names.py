"""Two recipes of one algorithm never share a name, slug, artifact or model block."""

from __future__ import annotations

from test_recipes_api import (  # noqa: F401
    _entry,
    _iris_rows,
    _project,
    _spec,
    _wait_run,
    client,
)


def _train(client, headers, pid, models, variants=None) -> dict:
    spec = _spec(client, headers, pid, {"models": models}, variants=variants)
    run_id = client.post(
        f"/api/v1/pipeline-specs/{spec['id']}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    ).json()["id"]
    _wait_run(client, headers, run_id)
    items = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
    return {"run_id": run_id, **{t["name"]: t for t in items}}


def _promote_and_deploy(client, headers, run_id, trial) -> tuple[dict, dict, dict]:
    base = f"/api/v1/runs/{run_id}/trials/{trial['id']}"
    sug = client.get(f"{base}/promote-suggestion", headers=headers)
    assert sug.status_code == 200, sug.text
    promoted = client.post(f"{base}/promote", json={"name": sug.json()["name"]}, headers=headers)
    assert promoted.status_code == 201, promoted.text
    pipe = promoted.json()
    dsug = client.get(f"/api/v1/pipelines/{pipe['id']}/deploy-suggestion", headers=headers).json()
    dep = client.post(
        f"/api/v1/pipelines/{pipe['id']}/deployments",
        json={"endpoint_slug": dsug["endpoint_slug"], "auth_mode": "workspace"},
        headers=headers,
    )
    assert dep.status_code == 201, dep.text
    return sug.json(), pipe, dep.json()


def test_lr_and_lr_auto_get_their_own_names_artifacts_and_answers(client) -> None:
    headers, pid = _project(client)
    t = _train(
        client, headers, pid, [_entry("lr", {"mode": "base"}), _entry("lr", {"mode": "auto"})]
    )
    run_id = t["run_id"]

    s_base, p_base, d_base = _promote_and_deploy(client, headers, run_id, t["lr"])
    s_auto, p_auto, d_auto = _promote_and_deploy(client, headers, run_id, t["lr@auto"])

    # Names and slugs say which model and recipe they are.
    assert s_base["name"] == "p-lr" and s_auto["name"] == "p-lr-auto"
    assert d_base["endpoint_slug"] == "p-lr" and d_auto["endpoint_slug"] == "p-lr-auto"
    # Nothing is shared: registry entry, pipeline family, artifact.
    assert p_base["registered_model_id"] != p_auto["registered_model_id"]
    assert p_base["family_id"] != p_auto["family_id"]
    assert p_base["stored_path"] != p_auto["stored_path"]
    assert p_base["sha256"] != p_auto["sha256"]

    rows = {"rows": _iris_rows(3)}
    for slug, trial, recipe in (
        (d_base["endpoint_slug"], t["lr"], "base"),
        (d_auto["endpoint_slug"], t["lr@auto"], "auto"),
    ):
        r = client.post(f"/api/v1/deployments/{slug}/predict", json=rows, headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["predictions"]) == 3
        m = body["model"]
        assert m["algorithm"]["id"] == "lr" and m["algorithm"]["name"]
        assert m["recipe"]["mode"] == recipe
        assert m["trial_id"] == trial["id"] and m["run_id"] == run_id
        assert m["version"] == 1 and m["name"] == slug
        assert set(m) == {
            "name",
            "version",
            "algorithm",
            "recipe",
            "trial_id",
            "run_id",
            "role",
            "challenger_id",
        }
        assert m["role"] == "champion" and m["challenger_id"] is None

    # The same blocks come with the deployment and its endpoint card.
    assert d_auto["model"]["recipe"]["mode"] == "auto"
    ep = client.get(f"/api/v1/deployments/{d_base['id']}/endpoint", headers=headers).json()
    assert ep["model"]["trial_id"] == t["lr"]["id"]

    # Promoting again keeps the name (a new version); a taken slug steps to -2.
    again = client.post(
        f"/api/v1/runs/{run_id}/trials/{t['lr@auto']['id']}/promote",
        json={"name": "p-lr-auto"},
        headers=headers,
    ).json()
    assert again["version"] == 2 and again["family_id"] == p_auto["family_id"]
    sug = client.get(f"/api/v1/pipelines/{again['id']}/deploy-suggestion", headers=headers).json()
    assert sug["endpoint_slug"] == "p-lr-auto-2"
    # A name held by another recipe is stepped, so models never become versions of each other.
    clash = client.get(
        f"/api/v1/runs/{run_id}/trials/{t['lr']['id']}/promote-suggestion", headers=headers
    ).json()
    assert clash["name"] == "p-lr"  # same algorithm and recipe: a new version of itself


def test_anonymous_callers_of_a_public_route_do_not_see_trial_or_run_ids(client) -> None:
    from fastapi.testclient import TestClient

    headers, pid = _project(client)
    t = _train(client, headers, pid, [_entry("lr", {"mode": "auto"})])
    run_id, trial = t["run_id"], t["lr@auto"]
    base = f"/api/v1/runs/{run_id}/trials/{trial['id']}"
    pipe = client.post(f"{base}/promote", json={"name": "pub-lr-auto"}, headers=headers).json()
    dep = client.post(
        f"/api/v1/pipelines/{pipe['id']}/deployments",
        json={"endpoint_slug": "pub-lr-auto", "auth_mode": "public"},
        headers=headers,
    )
    assert dep.status_code == 201, dep.text
    url = "/api/v1/deployments/pub-lr-auto/predict"
    rows = {"rows": _iris_rows(2)}

    anon = TestClient(client.app).post(url, json=rows)
    assert anon.status_code == 200, anon.text
    m = anon.json()["model"]
    assert m["algorithm"]["id"] == "lr" and m["recipe"]["mode"] == "auto" and m["version"] == 1
    assert m["trial_id"] is None and m["run_id"] is None

    member = client.post(url, json=rows, headers=headers).json()["model"]
    assert member["trial_id"] == trial["id"] and member["run_id"] == run_id


def test_slugify_drops_accents_instead_of_cutting_words() -> None:
    from pycaret_server.model_identity import slugify

    assert slugify("Estimación de precios") == "estimacion-de-precios"
    assert slugify("Ñandú · año 2026") == "nandu-ano-2026"
    assert slugify("Ünïcödé") == "unicode"
