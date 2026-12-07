"""Image predictions: multipart and base64, caps, hostile files, access modes, results."""

from __future__ import annotations

import base64
import io
import time

import pytest
from _images_kit import colour_zip, fake_model, image_bytes
from _project_world import World, client, make_world  # noqa: F401
from _timeouts import scaled, scaled_s
from fastapi.testclient import TestClient

API = "/api/v1"
RED, GREEN, BLUE = (210, 40, 40), (40, 200, 60), (40, 60, 220)


@pytest.fixture
def images_env(tmp_path, monkeypatch):
    monkeypatch.setenv("PYCARET_IMAGES_MODEL_PATH", str(tmp_path / "model" / "m.onnx"))
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "false")
    monkeypatch.setenv("PYCARET_IMAGES_MAX_PIXELS", "1000000")
    monkeypatch.setenv("PYCARET_IMAGES_PREDICT_MAX_PIXELS", "1000000")
    monkeypatch.setenv("PYCARET_IMAGES_PREDICT_MAX_BODY_BYTES", "400000")
    fake_model(tmp_path / "model" / "m.onnx")
    from pycaret_server.images.deployment import reset_cache
    from pycaret_server.images.embedder import reset_embedder
    from pycaret_server.images.predict import reset_pool

    for f in (reset_embedder, reset_pool, reset_cache):
        f()
    yield tmp_path
    for f in (reset_embedder, reset_pool, reset_cache):
        f()


@pytest.fixture
def world(images_env, client) -> World:  # noqa: F811
    return make_world(client)


def wait_features(w: World, source_id: str) -> dict:
    end = time.time() + scaled(90)
    while time.time() < end:
        d = w.client.get(f"{API}/image-sources/{source_id}", headers=w.h("editor")).json()
        if (d.get("features") or {}).get("status") in ("ready", "failed"):
            return d["features"]
        time.sleep(0.25)
    raise AssertionError("features job did not finish")


def make_image_deployment(w: World, slug: str, auth_mode: str = "workspace") -> dict:
    """Upload colour photos, prepare features, fit a small classifier, deploy it."""
    import cloudpickle
    import pandas as pd
    from sklearn.compose import ColumnTransformer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline as SkPipeline

    from pycaret_server.datasources.uploads import read_upload_bytes
    from pycaret_server.db import DataSource, Deployment, Run, get_session
    from pycaret_server.db import Pipeline as PipelineRow
    from pycaret_server.storage import get_object_store

    r = w.client.post(
        f"{API}/workspaces/{w.ws}/image-sources",
        files={"file": ("p.zip", colour_zip(14), "application/zip")},
        data={"name": f"Photos {slug}"},
        headers=w.h("editor"),
    )
    assert r.status_code == 201, r.text
    src = r.json()["id"]
    assert (
        w.client.post(f"{API}/image-sources/{src}/features", headers=w.h("editor")).status_code
        == 202
    )
    feats = wait_features(w, src)
    assert feats["status"] == "ready", feats
    with get_session() as db:
        feat = db.get(DataSource, feats["data_source_id"])
        df = pd.read_csv(io.BytesIO(read_upload_bytes(feat.config, workspace_id=w.ws)))
        info = dict(feat.config["image_features"])
        emb_cols = [c for c in df.columns if c.startswith("emb_")]
        model = SkPipeline(
            [
                ("keep", ColumnTransformer([("k", "passthrough", emb_cols)], remainder="drop")),
                ("clf", LogisticRegression(max_iter=500, C=50)),
            ]
        ).fit(df.drop(columns=["label"]), df["label"])
        uri = get_object_store().put_bytes(f"pipelines/{slug}.pkl", cloudpickle.dumps(model))
        run = Run(
            experiment_id=w.experiment,
            status="succeeded",
            created_by=w.ids["admin"],
            snapshot={"data_source_id": feat.id, "target": "label", "image_features": info},
        )
        db.add(run)
        db.flush()
        pipe = PipelineRow(
            workspace_id=w.ws,
            name=slug,
            model_id="lr",
            origin_run_id=run.id,
            stored_path=uri,
            sha256="b" * 64,
            created_by=w.ids["admin"],
        )
        db.add(pipe)
        db.flush()
        d = Deployment(
            workspace_id=w.ws,
            pipeline_id=pipe.id,
            run_id=run.id,
            endpoint_slug=slug,
            status="active",
            auth_mode=auth_mode,
            created_by=w.ids["admin"],
        )
        db.add(d)
        db.commit()
        return {"id": d.id, "slug": slug, "source": src, "features": feats}


def post_files(c: TestClient, slug: str, files: list[tuple[str, bytes]], headers=None, key="file"):
    return c.post(
        f"{API}/deployments/{slug}/predict-image",
        files=[(key, (name, data, "application/octet-stream")) for name, data in files],
        headers=headers or {},
    )


def anon(w: World) -> TestClient:
    return TestClient(w.client.app)


# ------------------------------------------------------------------- happy path


def test_multipart_and_base64_return_label_probabilities_and_model_block(world: World) -> None:
    dep = make_image_deployment(world, "colours")
    h = world.h("editor")
    r = post_files(
        world.client,
        "colours",
        [("r.jpg", image_bytes(RED, seed=900)), ("b.png", image_bytes(BLUE, fmt="PNG", seed=901))],
        h,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert [p["prediction"] for p in body["predictions"]] == ["red", "blue"]
    assert [p["name"] for p in body["predictions"]] == ["r.jpg", "b.png"]
    probs = body["predictions"][0]["probabilities"]
    assert set(probs) == {"red", "green", "blue"} and abs(sum(probs.values()) - 1) < 1e-6
    assert body["model"]["algorithm"]["id"] == "lr" or body["model"] is not None
    assert body["input_kind"] == "image" and body["latency_ms"] is not None
    # JSON with base64, a data URL and a bare string
    b64 = base64.b64encode(image_bytes(GREEN, fmt="WEBP", seed=902)).decode()
    r = world.client.post(
        f"{API}/deployments/colours/predict-image",
        json={
            "images": [
                {"name": "g.webp", "base64": b64},
                "data:image/jpeg;base64," + base64.b64encode(image_bytes(RED, seed=903)).decode(),
            ]
        },
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert [p["prediction"] for p in r.json()["predictions"]] == ["green", "red"]
    # the call was logged and counted like any prediction
    d = world.client.get(f"{API}/deployments/{dep['id']}", headers=h).json()
    assert d["inference_count"] == 4


def test_endpoint_info_describes_the_image_route(world: World) -> None:
    dep = make_image_deployment(world, "info-dep")
    info = world.client.get(
        f"{API}/deployments/{dep['id']}/endpoint", headers=world.h("editor")
    ).json()
    assert info["input_kind"] == "image"
    assert info["url"].endswith("/deployments/info-dep/predict-image")
    assert info["classes"] == ["blue", "green", "red"]
    assert info["image_limits"]["max_images"] == 8
    assert "images" in info["example_request"]
    assert info["columns"] == []


def test_alias_route_serves_images_too(world: World) -> None:
    from pycaret_server.db import Deployment, RegisteredModel, RegisteredModelVersion, get_session

    dep = make_image_deployment(world, "alias-dep", "public")
    with get_session() as db:
        d = db.get(Deployment, dep["id"])
        rm = RegisteredModel(workspace_id=world.ws, name="photos", created_by=world.ids["admin"])
        db.add(rm)
        db.flush()
        v = RegisteredModelVersion(
            registered_model_id=rm.id, version=1, stored_path="file:///x", status="production"
        )
        db.add(v)
        db.flush()
        rm.current_version_id = v.id
        d.registered_model_id, d.registered_model_version_id = rm.id, v.id
        db.commit()
    r = anon(world).post(
        f"{API}/inference/{world.ws}/photos/predict-image",
        files=[("file", ("r.jpg", image_bytes(RED, seed=5), "image/jpeg"))],
    )
    assert r.status_code == 200, r.text
    assert r.json()["predictions"][0]["prediction"] == "red"


# ------------------------------------------------------------------- access


def test_access_modes(world: World) -> None:
    make_image_deployment(world, "ws-mode", "workspace")
    make_image_deployment(world, "pub-mode", "public")
    img = [("a.jpg", image_bytes(RED, seed=7))]
    assert post_files(anon(world), "ws-mode", img).status_code == 401
    assert post_files(anon(world), "nope", img).status_code == 401
    assert post_files(world.client, "ws-mode", img, world.h("outsider")).status_code == 404
    assert post_files(world.client, "ws-mode", img, world.h("wsviewer")).status_code == 200
    r = post_files(anon(world), "pub-mode", img)
    assert r.status_code == 200, r.text
    # strangers learn what answered, not internal ids, and leave no log
    assert (r.json()["model"] or {}).get("run_id") is None
    # a broken credential on a public route is not silently anonymous
    assert post_files(anon(world), "pub-mode", img, {"X-API-Key": "pck_bogus"}).status_code == 401


def test_public_image_route_has_cors_and_workspace_mode_does_not(world: World) -> None:
    make_image_deployment(world, "cors-pub", "public")
    make_image_deployment(world, "cors-ws", "workspace")
    pre = {"Origin": "https://example.org", "Access-Control-Request-Method": "POST"}
    r = anon(world).options(f"{API}/deployments/cors-pub/predict-image", headers=pre)
    assert r.headers["access-control-allow-origin"] == "*"
    r = anon(world).options(f"{API}/deployments/cors-ws/predict-image", headers=pre)
    assert r.headers.get("access-control-allow-origin") != "*"


def test_tabular_and_image_routes_are_not_interchangeable(world: World) -> None:
    make_image_deployment(world, "img-only")
    r = world.client.post(
        f"{API}/deployments/img-only/predict",
        json={"rows": [{"emb_0": 1}]},
        headers=world.h("editor"),
    )
    assert (r.status_code, r.json()["code"]) == (422, "image_deployment_use_predict_image")
    # a deployment that is not an image model refuses images
    from test_security_deploy_authz import _deployment

    _deployment(world, "plain", "workspace")
    r = post_files(world.client, "plain", [("a.jpg", image_bytes())], world.h("editor"))
    assert (r.status_code, r.json()["code"]) == (422, "deployment_not_image_model")


# ------------------------------------------------------------------- hostile input


def test_wrong_magic_bytes_and_not_images_are_422(world: World) -> None:
    make_image_deployment(world, "hostile")
    h = world.h("editor")
    for name, data in (
        ("x.jpg", b"<html><script>alert(1)</script></html>"),
        ("x.jpg", b"GIF89a" + b"\x00" * 64),
        ("x.png", b"%PDF-1.7 " + b"0" * 64),
        ("x.jpg", b""),
        ("x.jpg", image_bytes()[:100]),
    ):
        r = post_files(world.client, "hostile", [(name, data)], h)
        assert (r.status_code, r.json()["code"]) == (422, "image_invalid"), (data[:8], r.text)


def test_pixel_bomb_is_refused(world: World) -> None:
    from PIL import Image

    make_image_deployment(world, "bomb")
    big = Image.new("RGB", (3000, 3000), (1, 2, 3))  # 9 MP > the 1 MP test cap, tiny as PNG
    buf = io.BytesIO()
    big.save(buf, "PNG")
    assert len(buf.getvalue()) < 100_000
    r = post_files(world.client, "bomb", [("b.png", buf.getvalue())], world.h("editor"))
    assert (r.status_code, r.json()["code"]) == (422, "image_invalid")
    assert r.json()["params"]["reason"] == "too_many_pixels"


def test_caps_on_count_size_and_body(world: World) -> None:
    make_image_deployment(world, "caps")
    h = world.h("editor")
    nine = [(f"{i}.jpg", image_bytes(RED, seed=i, size=(16, 16))) for i in range(9)]
    r = post_files(world.client, "caps", nine, h)
    assert (r.status_code, r.json()["code"]) == (413, "image_predict_over_limit")
    r = world.client.post(
        f"{API}/deployments/caps/predict-image",
        json={"images": [base64.b64encode(image_bytes(size=(16, 16))).decode()] * 9},
        headers=h,
    )
    assert (r.status_code, r.json()["code"]) == (413, "image_predict_over_limit")
    # over the 400 kB test body cap
    r = post_files(world.client, "caps", [("big.jpg", b"\xff\xd8\xff" + b"0" * 500_000)], h)
    assert (r.status_code, r.json()["code"]) == (413, "image_predict_body_too_large")
    r = world.client.post(
        f"{API}/deployments/caps/predict-image",
        content=b"{" + b" " * 500_000 + b"}",
        headers={**h, "Content-Type": "application/json"},
    )
    assert (r.status_code, r.json()["code"]) == (413, "image_predict_body_too_large")
    assert post_files(world.client, "caps", [], h).status_code in (411, 422)


def test_bad_json_and_bad_base64(world: World) -> None:
    make_image_deployment(world, "badjson")
    h = world.h("editor")
    for body in (
        {"images": ["!!!not base64!!!"]},
        {"images": []},
        {"nothing": 1},
        {"images": [{"name": "a"}]},
        [1, 2],
    ):
        r = world.client.post(f"{API}/deployments/badjson/predict-image", json=body, headers=h)
        assert r.status_code == 422, (body, r.text)
    r = world.client.post(
        f"{API}/deployments/badjson/predict-image",
        content=b"{not json",
        headers={**h, "Content-Type": "application/json"},
    )
    assert (r.status_code, r.json()["code"]) == (422, "image_payload_invalid")


def test_a_busy_pool_answers_429(world: World, monkeypatch) -> None:
    monkeypatch.setenv("PYCARET_IMAGES_PREDICT_THREADS", "1")
    monkeypatch.setenv("PYCARET_IMAGES_PREDICT_QUEUE", "1")
    from pycaret_server.config import get_settings
    from pycaret_server.images.predict import _get_pool, reset_pool

    get_settings.cache_clear()
    reset_pool()
    make_image_deployment(world, "busy")
    pool, slots = _get_pool()
    assert slots.acquire(blocking=False) and slots.acquire(blocking=False)  # both taken
    try:
        r = post_files(world.client, "busy", [("a.jpg", image_bytes())], world.h("editor"))
        assert (r.status_code, r.json()["code"]) == (429, "image_predict_busy")
    finally:
        slots.release()
        slots.release()
    assert (
        post_files(world.client, "busy", [("a.jpg", image_bytes())], world.h("editor")).status_code
        == 200
    )


def test_a_model_swapped_after_training_is_a_409(world: World, images_env) -> None:
    make_image_deployment(world, "swapped")
    from pycaret_server.images.embedder import reset_embedder

    path = images_env / "model" / "m.onnx"
    raw = path.read_bytes()
    # a different valid model file: same graph, different bytes (extra doc string)
    import onnx

    m = onnx.load_from_string(raw)
    m.doc_string = "another build"
    path.write_bytes(m.SerializeToString())
    import hashlib
    import json

    (path.parent / "manifest.json").write_text(
        json.dumps({"id": "fake-colour", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    )
    reset_embedder()
    r = post_files(world.client, "swapped", [("a.jpg", image_bytes())], world.h("editor"))
    assert (r.status_code, r.json()["code"]) == (409, "image_model_mismatch")


def test_missing_model_is_a_coded_503(world: World, images_env) -> None:
    make_image_deployment(world, "nomodel")
    from pycaret_server.images.embedder import reset_embedder

    (images_env / "model" / "m.onnx").unlink()
    reset_embedder()
    r = post_files(world.client, "nomodel", [("a.jpg", image_bytes())], world.h("editor"))
    assert (r.status_code, r.json()["code"]) == (503, "image_model_unavailable")


# ------------------------------------------------------------------- end to end


def test_train_through_the_normal_flow_then_results_and_predict(world: World) -> None:
    """Upload, prepare, train with the real engine, see results, deploy, classify."""
    h = world.h("editor")
    src = world.client.post(
        f"{API}/workspaces/{world.ws}/image-sources",
        files={"file": ("p.zip", colour_zip(16), "application/zip")},
        data={"name": "E2E"},
        headers=h,
    ).json()["id"]
    world.client.post(f"{API}/image-sources/{src}/features", headers=h)
    assert wait_features(world, src)["status"] == "ready"
    t = world.client.post(f"{API}/image-sources/{src}/train", headers=h)
    assert t.status_code == 201, t.text
    ids = t.json()
    run = world.client.post(f"{API}/runs/{ids['run_id']}/wait?timeout_s={scaled_s(240)}", headers=h)
    assert run.status_code == 200, run.text
    assert run.json()["status"] == "succeeded", run.text
    snap = world.client.get(f"{API}/runs/{ids['run_id']}", headers=h).json()
    assert snap["snapshot"]["image_features"]["source_id"] == src
    trials = world.client.get(f"{API}/runs/{ids['run_id']}/trials", headers=h).json()
    trials = trials["items"] if isinstance(trials, dict) else trials
    good = [x for x in trials if x["status"] == "succeeded"]
    assert len(good) >= 3, [(x["model_id"], x["status"], x.get("error")) for x in trials]
    best = good[0]

    # results: confusion matrix and mistakes, with photo references of this source
    res = world.client.get(
        f"{API}/runs/{ids['run_id']}/trials/{best['id']}/image-results", headers=h
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["classes"] == ["blue", "green", "red"] and body["source_id"] == src
    assert sum(map(sum, body["matrix"])) == body["rows"] and body["rows"] > 0
    for cell in body["cells"]:
        assert cell["actual"] != cell["predicted"] and cell["count"] >= len(cell["examples"])
    # ONNX download says plainly that it is not available for image classifiers
    sup = world.client.get(
        f"{API}/runs/{ids['run_id']}/trials/{best['id']}/export/onnx/support", headers=h
    ).json()
    assert sup["supported"] is False and sup["code"] == "onnx_images_not_supported"
    # a stranger gets nothing
    out = world.client.get(
        f"{API}/runs/{ids['run_id']}/trials/{best['id']}/image-results", headers=world.h("outsider")
    )
    assert out.status_code in (403, 404)

    # deploy through the normal promote + deploy calls and classify
    pipe = world.client.post(
        f"{API}/runs/{ids['run_id']}/promote",
        json={"name": "colours", "trial_id": best["id"]},
        headers=h,
    )
    assert pipe.status_code in (200, 201), pipe.text
    dep = world.client.post(
        f"{API}/pipelines/{pipe.json()['id']}/deployments",
        json={"endpoint_slug": "e2e-colours", "auth_mode": "workspace"},
        headers=h,
    )
    assert dep.status_code in (200, 201), dep.text
    r = post_files(
        world.client,
        "e2e-colours",
        [("r.jpg", image_bytes(RED, seed=1234)), ("g.jpg", image_bytes(GREEN, seed=1235))],
        h,
    )
    assert r.status_code == 200, r.text
    assert [p["prediction"] for p in r.json()["predictions"]] == ["red", "green"]
    assert r.json()["model"]["algorithm"]["id"] == best["model_id"]


def test_results_of_a_tabular_run_are_a_404(world: World) -> None:
    r = world.client.get(
        f"{API}/runs/{world.run}/trials/{world.trial}/image-results", headers=world.h("admin")
    )
    assert (r.status_code, r.json()["code"]) == (404, "run_is_not_an_image_run")


def test_members_and_keys_are_rate_limited_on_the_image_route(world: World, monkeypatch) -> None:
    make_image_deployment(world, "rl-dep")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_IMAGE_PREDICT_USER", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    img = [("a.jpg", image_bytes(RED, seed=3))]
    codes = [
        post_files(world.client, "rl-dep", img, world.h("editor")).status_code for _ in range(3)
    ]
    assert codes == [200, 200, 429]
    # another person is not affected by that person's limit
    assert post_files(world.client, "rl-dep", img, world.h("wsviewer")).status_code == 200
