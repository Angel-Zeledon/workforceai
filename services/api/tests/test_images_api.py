"""Image sources over HTTP: upload, preview, thumbnails and who may see them."""

from __future__ import annotations

import io
import time

import pytest
from _images_kit import colour_entries, colour_zip, fake_model, image_bytes, make_zip
from _project_world import World, add_user, client, make_world  # noqa: F401
from _timeouts import scaled
from fastapi.testclient import TestClient

API = "/api/v1"


@pytest.fixture
def images_env(tmp_path, monkeypatch):
    monkeypatch.setenv("PYCARET_IMAGES_MODEL_PATH", str(tmp_path / "model" / "m.onnx"))
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "false")
    fake_model(tmp_path / "model" / "m.onnx")
    from pycaret_server.images.deployment import reset_cache
    from pycaret_server.images.embedder import reset_embedder
    from pycaret_server.images.predict import reset_pool

    reset_embedder()
    reset_pool()
    reset_cache()
    yield tmp_path
    reset_embedder()
    reset_pool()
    reset_cache()


@pytest.fixture
def world(images_env, client) -> World:  # noqa: F811
    return make_world(client)


def upload(
    w: World, who: str = "editor", *, name: str = "Colours", blob: bytes | None = None, **kw
):
    return w.client.post(
        f"{API}/workspaces/{w.ws}/image-sources",
        files={
            "file": ("photos.zip", blob if blob is not None else colour_zip(12), "application/zip")
        },
        data={"name": name, **kw},
        headers=w.h(who),
    )


def wait_features(w: World, source_id: str, who: str = "editor") -> dict:
    deadline = time.time() + scaled(90)
    while time.time() < deadline:
        d = w.client.get(f"{API}/image-sources/{source_id}", headers=w.h(who)).json()
        if (d.get("features") or {}).get("status") in ("ready", "failed"):
            return d
        time.sleep(0.25)
    raise AssertionError("features job did not finish")


# --------------------------------------------------------------------- upload


def test_capabilities(world: World) -> None:
    r = world.client.get(
        f"{API}/workspaces/{world.ws}/image-sources/capabilities", headers=world.h("editor")
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["enabled"] and body["model_available"]
    assert body["formats"] == ["jpg", "png", "webp"]
    assert body["model"]["dim"] == 3
    assert body["algorithms"] == ["lr", "svm", "knn", "mlp", "lightgbm"]
    assert body["max_images"] > 0 and body["max_zip_mb"] > 0


def test_upload_registers_an_image_source_with_counts(world: World) -> None:
    r = upload(world)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "images" and body["n_images"] == 36
    assert {c["label"]: c["count"] for c in body["classes"]} == {"blue": 12, "green": 12, "red": 12}
    assert all(len(c["preview"]) == 8 for c in body["classes"])
    assert body["features"] is None
    assert "manifest_uri" not in str(body)
    # The generic list shows it as a data source of kind images.
    kinds = {
        d["kind"]
        for d in world.client.get(
            f"{API}/workspaces/{world.ws}/data-sources", headers=world.h("editor")
        ).json()
    }
    assert "images" in kinds
    listed = world.client.get(
        f"{API}/workspaces/{world.ws}/image-sources", headers=world.h("editor")
    ).json()
    assert [s["id"] for s in listed] == [body["id"]]


def test_csv_plus_zip(world: World) -> None:
    entries = {
        f"{i}.jpg": image_bytes((200, 30, 30) if i % 2 else (30, 30, 200), seed=i)
        for i in range(10)
    }
    csv = "file,label\n" + "".join(f"{i}.jpg,{'odd' if i % 2 else 'even'}\n" for i in range(10))
    r = world.client.post(
        f"{API}/workspaces/{world.ws}/image-sources",
        files={
            "file": ("p.zip", make_zip(entries), "application/zip"),
            "labels": ("l.csv", csv.encode(), "text/csv"),
        },
        data={"name": "From csv"},
        headers=world.h("editor"),
    )
    assert r.status_code == 201, r.text
    assert {c["label"]: c["count"] for c in r.json()["classes"]} == {"even": 5, "odd": 5}


def test_warnings_reach_the_response(world: World) -> None:
    entries = colour_entries(12)
    entries["red/broken.jpg"] = b"nope"
    r = upload(world, blob=make_zip(entries))
    assert r.status_code == 201
    assert {w["code"] for w in r.json()["warnings"]} == {"unsupported_format"}


def test_refusals_are_coded(world: World) -> None:
    r = upload(world, blob=b"not a zip")
    assert (r.status_code, r.json()["code"]) == (422, "images_zip_invalid")
    one = {k: v for k, v in colour_entries(10).items() if k.startswith("red/")}
    r = upload(world, blob=make_zip(one))
    assert (r.status_code, r.json()["code"]) == (422, "images_need_two_classes")
    slip = colour_entries(10)
    slip["../../etc/x.jpg"] = image_bytes()
    r = upload(world, blob=make_zip(slip))
    assert (r.status_code, r.json()["code"]) == (422, "images_zip_unsafe_entry")
    # nothing was stored for any refusal
    assert (
        world.client.get(
            f"{API}/workspaces/{world.ws}/image-sources", headers=world.h("editor")
        ).json()
        == []
    )


def test_zip_size_cap_comes_from_the_settings(world: World, monkeypatch) -> None:
    monkeypatch.setenv("PYCARET_IMAGES_MAX_ZIP_BYTES", "20000")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = upload(world)
    assert (r.status_code, r.json()["code"]) == (413, "upload_exceeds_value_mb_cap")


def test_duplicate_name_and_blank_name(world: World) -> None:
    assert upload(world).status_code == 201
    assert upload(world).status_code == 409
    assert upload(world, name="  ").status_code in (400, 422)


def test_roles(world: World) -> None:
    assert upload(world, "wsviewer").status_code == 403
    assert upload(world, "outsider").status_code == 403
    anon = TestClient(world.client.app)
    assert (
        anon.post(
            f"{API}/workspaces/{world.ws}/image-sources",
            files={"file": ("a.zip", b"x")},
            data={"name": "n"},
        ).status_code
        == 401
    )
    src = upload(world).json()["id"]
    # a read-only member can look but not start work
    assert (
        world.client.get(f"{API}/image-sources/{src}", headers=world.h("wsviewer")).status_code
        == 200
    )
    assert (
        world.client.post(
            f"{API}/image-sources/{src}/features", headers=world.h("wsviewer")
        ).status_code
        == 403
    )
    assert (
        world.client.post(
            f"{API}/image-sources/{src}/train", headers=world.h("wsviewer")
        ).status_code
        == 403
    )
    assert (
        world.client.delete(f"{API}/data-sources/{src}", headers=world.h("wsviewer")).status_code
        == 403
    )


def test_a_busy_server_answers_429(world: World) -> None:
    from pycaret_server.images.limits import ingest_slot

    with ingest_slot(world.ws), ingest_slot(world.ws):
        r = upload(world)
    assert (r.status_code, r.json()["code"]) == (429, "image_ingest_busy")
    assert upload(world).status_code == 201  # slots were released


def test_images_cannot_be_registered_as_a_json_connector(world: World) -> None:
    r = world.client.post(
        f"{API}/workspaces/{world.ws}/data-sources",
        json={"name": "sneaky", "kind": "images", "config": {"manifest_uri": "file:///etc/passwd"}},
        headers=world.h("admin"),
    )
    assert r.status_code >= 400


# --------------------------------------------------------------- previews / authz


def test_images_page_thumbnails_and_full_image(world: World) -> None:
    src = upload(world).json()
    page = world.client.get(
        f"{API}/image-sources/{src['id']}/images?label=red&limit=5", headers=world.h("editor")
    ).json()
    assert page["total"] == 12 and len(page["items"]) == 5
    assert {i["label"] for i in page["items"]} == {"red"}
    sha = page["items"][0]["sha256"]
    from PIL import Image

    t = world.client.get(
        f"{API}/image-sources/{src['id']}/images/{sha}/thumb?size=96", headers=world.h("editor")
    )
    assert t.status_code == 200 and t.headers["content-type"] == "image/jpeg"
    assert (
        "private" in t.headers["cache-control"] and t.headers["x-content-type-options"] == "nosniff"
    )
    assert max(Image.open(io.BytesIO(t.content)).size) <= 96
    full = world.client.get(
        f"{API}/image-sources/{src['id']}/images/{sha}", headers=world.h("editor")
    )
    assert full.status_code == 200 and full.content[:3] == b"\xff\xd8\xff"
    bad = world.client.get(
        f"{API}/image-sources/{src['id']}/images/{sha}/thumb?size=7", headers=world.h("editor")
    )
    assert bad.status_code == 422 and bad.json()["code"] == "image_thumb_size_invalid"


def test_thumbnails_never_cross_workspaces(world: World) -> None:
    src = upload(world).json()
    sha = world.client.get(
        f"{API}/image-sources/{src['id']}/images", headers=world.h("editor")
    ).json()["items"][0]["sha256"]
    urls = [
        f"{API}/image-sources/{src['id']}",
        f"{API}/image-sources/{src['id']}/images",
        f"{API}/image-sources/{src['id']}/images/{sha}/thumb",
        f"{API}/image-sources/{src['id']}/images/{sha}",
    ]
    # a user of another workspace sees the same 404 as for a missing source
    _uid, other = add_user(None, "other@example.com", None)
    for u in urls:
        r = world.client.get(u, headers=other)
        assert r.status_code == 404, (u, r.status_code)
        assert r.json()["code"] == "image_source_not_found"
        assert TestClient(world.client.app).get(u).status_code == 401
    missing = world.client.get(
        f"{API}/image-sources/00000000-0000-0000-0000-000000000000", headers=other
    )
    assert missing.json() == r.json()
    # a member of workspace B holding a second source cannot read A's sha through B
    from pycaret_server.db import Workspace, WorkspaceMember, get_session

    with get_session() as db:
        ws_b = Workspace(name="B", created_by=world.ids["admin"])
        db.add(ws_b)
        db.flush()
        db.add(WorkspaceMember(workspace_id=ws_b.id, user_id=_uid, role="member"))
        db.commit()
        ws_b_id = ws_b.id
    rb = world.client.post(
        f"{API}/workspaces/{ws_b_id}/image-sources",
        files={"file": ("b.zip", colour_zip(10, prefix="b/"), "application/zip")},
        data={"name": "B set"},
        headers=other,
    )
    assert rb.status_code == 201, rb.text
    b_id = rb.json()["id"]
    # (identical bytes may exist in B's own set; that is B's own copy answering)
    assert world.client.get(f"{API}/image-sources/{b_id}", headers=other).status_code == 200
    r = world.client.get(f"{API}/image-sources/{src['id']}/images/{sha}/thumb", headers=other)
    assert r.status_code == 404
    # a sha that is not 64 hex chars or not in the manifest is a 404, never a path
    for bad in ("../../manifest.json", "g" * 64, "a" * 64, "..%2f..%2fmanifest.json"):
        r = world.client.get(
            f"{API}/image-sources/{src['id']}/images/{bad}/thumb", headers=world.h("editor")
        )
        assert r.status_code == 404, bad


def test_a_forged_manifest_location_is_never_followed(world: World) -> None:
    src = upload(world).json()
    other = upload(world, name="Other").json()
    from pycaret_server.db import DataSource, get_session

    with get_session() as db:
        a = db.get(DataSource, src["id"])
        b = db.get(DataSource, other["id"])
        cfg = dict(a.config)
        cfg["manifest_uri"] = b.config["manifest_uri"]  # points into another source's folder
        a.config = cfg
        db.commit()
    r = world.client.get(f"{API}/image-sources/{src['id']}/images", headers=world.h("editor"))
    assert r.status_code == 410 and r.json()["code"] == "image_source_files_missing"
    with get_session() as db:
        a = db.get(DataSource, src["id"])
        a.config = {**a.config, "manifest_uri": "file:///etc/passwd"}
        db.commit()
    r = world.client.get(f"{API}/image-sources/{src['id']}/images", headers=world.h("editor"))
    assert r.status_code == 410


# -------------------------------------------------------------- features / delete


def test_run_dispatch_refuses_a_raw_image_source(world: World) -> None:
    src = upload(world).json()
    r = world.client.post(
        f"{API}/experiments/{world.experiment}/runs",
        json={"plan": "compare", "data_source_id": src["id"]},
        headers=world.h("admin"),
    )
    assert (r.status_code, r.json()["code"]) == (409, "image_source_use_features")


def test_train_before_features_is_a_409(world: World) -> None:
    src = upload(world).json()
    r = world.client.post(f"{API}/image-sources/{src['id']}/train", headers=world.h("editor"))
    assert (r.status_code, r.json()["code"]) == (409, "image_features_not_ready")


def test_features_job_builds_a_csv_data_source(world: World) -> None:
    src = upload(world).json()
    r = world.client.post(f"{API}/image-sources/{src['id']}/features", headers=world.h("editor"))
    assert r.status_code == 202, r.text
    done = wait_features(world, src["id"])
    f = done["features"]
    assert f["status"] == "ready", f
    assert f["done"] == f["total"] == 36 and f["dim"] == 3
    feat = next(
        d
        for d in world.client.get(
            f"{API}/workspaces/{world.ws}/data-sources", headers=world.h("editor")
        ).json()
        if d["id"] == f["data_source_id"]
    )
    assert feat["kind"] == "csv_upload" and feat["name"] == "Colours (features)"
    assert feat["config"]["columns"] == ["label", "image_sha256", "emb_0", "emb_1", "emb_2"]
    assert feat["config"]["rows"] == 36
    assert feat["config"]["image_features"]["source_id"] == src["id"]
    # Running it again refreshes the same features source instead of adding another.
    assert (
        world.client.post(
            f"{API}/image-sources/{src['id']}/features", headers=world.h("editor")
        ).status_code
        == 202
    )
    again = wait_features(world, src["id"])
    assert again["features"]["data_source_id"] == f["data_source_id"]
    assert again["features"]["cached"] == 36


def test_delete_removes_the_files_but_not_the_features(world: World) -> None:
    from pycaret_server.api.image_sources import source_objects
    from pycaret_server.db import DataSource, get_session
    from pycaret_server.storage import get_object_store

    src = upload(world).json()
    world.client.post(f"{API}/image-sources/{src['id']}/features", headers=world.h("editor"))
    feat_id = wait_features(world, src["id"])["features"]["data_source_id"]
    with get_session() as db:
        uris = source_objects(db.get(DataSource, src["id"]))
    store = get_object_store()
    assert uris and store.exists(uris[0])
    assert (
        world.client.delete(
            f"{API}/data-sources/{src['id']}", headers=world.h("editor")
        ).status_code
        == 204
    )
    assert not any(store.exists(u) for u in uris)
    assert (
        world.client.get(f"{API}/image-sources/{src['id']}", headers=world.h("editor")).status_code
        == 404
    )
    ids = {
        d["id"]
        for d in world.client.get(
            f"{API}/workspaces/{world.ws}/data-sources", headers=world.h("editor")
        ).json()
    }
    assert feat_id in ids


def test_workspace_purge_collects_image_objects(world: World) -> None:
    from pycaret_server.db import get_session
    from pycaret_server.storage.purge import collect_workspace_objects

    upload(world)
    with get_session() as db:
        uris = collect_workspace_objects(db, [world.ws])
    assert any(u.endswith("/manifest.json") for u in uris)
    assert sum(u.endswith(".jpg") for u in uris) >= 36
