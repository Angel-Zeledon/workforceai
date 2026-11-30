"""Security review round: central directory, killable ingest, auth before bytes, caps."""

from __future__ import annotations

import io
import os
import struct
import time
import zipfile
from dataclasses import replace

import pytest
from _images_kit import colour_entries, colour_zip, fake_model, image_bytes, make_zip
from _project_world import World, client, make_world  # noqa: F401
from fastapi.testclient import TestClient

from pycaret_server.images.errors import ImageError
from pycaret_server.images.ingest import (
    IngestLimits,
    guard_central_directory,
    ingest_zip,
    parse_labels_csv,
)

API = "/api/v1"
LIMITS = IngestLimits(500, 2_000_000, 1_000_000, 64 << 20, 1000, 200, 20)


def _patch_eocd(blob: bytes, *, count: int | None = None, cd_size: int | None = None) -> bytes:
    raw = bytearray(blob)
    at = raw.rfind(b"PK\x05\x06")
    if count is not None:
        struct.pack_into("<HH", raw, at + 8, count, count)
    if cd_size is not None:
        struct.pack_into("<I", raw, at + 12, cd_size)
    return bytes(raw)


def _many_records(n: int) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for i in range(n):
            zf.writestr(f"r/{i}.jpg", b"x")
    return buf.getvalue()


# ----------------------------------------------------------- central directory


def test_an_eocd_that_says_one_entry_but_has_thousands_is_refused_before_zipfile(
    tmp_path, monkeypatch
):
    blob = _patch_eocd(_many_records(3000), count=1)  # the lie the review describes
    z = tmp_path / "lie.zip"
    z.write_bytes(blob)
    opened: list[int] = []
    real = zipfile.ZipFile
    monkeypatch.setattr(zipfile, "ZipFile", lambda *a, **k: opened.append(1) or real(*a, **k))
    with pytest.raises(ImageError) as exc:
        ingest_zip(z, tmp_path / "o", replace(LIMITS, max_entries=100))
    assert exc.value.code == "images_zip_too_many_entries" and exc.value.status == 413
    assert opened == []  # nothing was allocated by ZipFile


def test_a_huge_declared_central_directory_is_refused_without_reading_it(tmp_path):
    blob = _patch_eocd(_many_records(50), cd_size=3_000_000_000)
    z = tmp_path / "big-cd.zip"
    z.write_bytes(blob)
    with pytest.raises(ImageError) as exc:
        guard_central_directory(z, 1000)
    assert exc.value.code == "images_zip_too_many_entries"


def test_zip64_markers_and_garbage_directories_are_refused(tmp_path):
    z = tmp_path / "a.zip"
    z.write_bytes(_patch_eocd(_many_records(5), count=0xFFFF))
    with pytest.raises(ImageError) as exc:
        guard_central_directory(z, 1000)
    assert exc.value.code == "images_zip_invalid"
    raw = bytearray(_many_records(5))
    at = raw.rfind(b"PK\x01\x02")
    raw[at : at + 4] = b"XXXX"  # a record that is not a record
    z.write_bytes(bytes(raw))
    with pytest.raises(ImageError) as exc:
        guard_central_directory(z, 1000)
    assert exc.value.code == "images_zip_invalid"
    z.write_bytes(b"PK\x05\x06" + b"\x00" * 3)  # truncated end record
    with pytest.raises(ImageError):
        guard_central_directory(z, 1000)


def test_an_honest_archive_passes_the_guard(tmp_path):
    z = tmp_path / "ok.zip"
    z.write_bytes(colour_zip(12))
    guard_central_directory(z, 1000)


# ----------------------------------------------------------- work budgets


def test_ingest_stops_at_its_wall_clock_and_pixel_budget(tmp_path):
    z = tmp_path / "a.zip"
    z.write_bytes(colour_zip(12))
    with pytest.raises(ImageError) as exc:
        ingest_zip(z, tmp_path / "o1", replace(LIMITS, max_seconds=-1.0))
    assert (exc.value.code, exc.value.status) == ("image_ingest_time_budget", 408)
    with pytest.raises(ImageError) as exc:
        ingest_zip(z, tmp_path / "o2", replace(LIMITS, max_total_pixels=5_000))
    assert exc.value.code == "image_ingest_too_heavy"


def test_the_child_process_gives_the_same_answer_and_the_same_errors(tmp_path):
    from pycaret_server.images.ingest_child import run_ingest

    z = tmp_path / "a.zip"
    z.write_bytes(colour_zip(12))
    res = run_ingest(z, tmp_path / "f", LIMITS, None, hard_seconds=60)
    assert res.classes == {"blue": 12, "green": 12, "red": 12}
    assert {p.name for p in (tmp_path / "f").iterdir()} == {f"{i.sha256}.jpg" for i in res.images}
    slip = colour_entries(10)
    slip["../x.jpg"] = image_bytes()
    z.write_bytes(make_zip(slip))
    with pytest.raises(ImageError) as exc:
        run_ingest(z, tmp_path / "g", LIMITS, None, hard_seconds=60)
    assert exc.value.code == "images_zip_unsafe_entry"


def test_a_runaway_child_is_killed_at_the_deadline(tmp_path):
    import multiprocessing as mp

    from pycaret_server.images.ingest_child import run_ingest

    z = tmp_path / "a.zip"
    z.write_bytes(colour_zip(12))
    t = time.monotonic()
    with pytest.raises(ImageError) as exc:
        run_ingest(z, tmp_path / "f", LIMITS, None, hard_seconds=0.05)
    assert (exc.value.code, exc.value.status) == ("image_ingest_time_budget", 408)
    assert time.monotonic() - t < 30
    time.sleep(0.2)
    assert not [c for c in mp.active_children() if c.is_alive()]  # nothing left running


def test_the_pixel_limit_of_other_pillow_users_is_left_alone():
    from PIL import Image

    from pycaret_server.images.sniff import BadImage, normalize_image

    before = Image.MAX_IMAGE_PIXELS
    with pytest.raises(BadImage):  # over the tiny cap on purpose
        normalize_image(image_bytes(size=(64, 64)), max_pixels=100, max_bytes=100_000)
    normalize_image(image_bytes(size=(16, 16)), max_pixels=10_000, max_bytes=100_000)
    assert Image.MAX_IMAGE_PIXELS == before


def test_a_huge_labels_field_is_a_coded_422_not_a_500():
    with pytest.raises(ImageError) as exc:
        parse_labels_csv(b"file,label\n" + b"a," + b"x" * 200_000 + b"\n")
    assert exc.value.code == "images_csv_invalid"


def test_slots_are_files_so_other_processes_count_them(tmp_path, monkeypatch):
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path))
    monkeypatch.setenv("PYCARET_IMAGES_INGEST_PER_WORKSPACE", "1")
    from pycaret_server.config import get_settings
    from pycaret_server.images.limits import ingest_slot

    get_settings.cache_clear()
    slots = tmp_path / ".image-slots"
    with ingest_slot("w1"):
        assert len(list(slots.glob("w1__*.slot"))) == 1
        with pytest.raises(ImageError) as exc, ingest_slot("w1"):
            pass
        assert exc.value.status == 429
        with ingest_slot("w2"):  # another workspace is not affected
            pass
    assert not list(slots.glob("*.slot"))
    # a slot left by another (crashed) process counts until it goes stale
    other = slots / "w1__deadbeef.slot"
    other.write_bytes(b"")
    with pytest.raises(ImageError), ingest_slot("w1"):
        pass
    old = time.time() - 10_000
    os.utime(other, (old, old))
    with ingest_slot("w1"):
        pass
    assert not other.exists()
    get_settings.cache_clear()


def test_labels_that_look_like_formulas_are_quoted_in_the_features_csv(tmp_path):
    import numpy as np
    import pandas as pd

    from pycaret_server.images.features import csv_safe, write_feature_csv

    assert [csv_safe(x) for x in ("=1+1", "+x", "-x", "@x", "cat")] == [
        "'=1+1",
        "'+x",
        "'-x",
        "'@x",
        "cat",
    ]
    manifest = {"images": [{"sha256": "a" * 64, "label": "=HYPERLINK(1)"}]}
    p = tmp_path / "f.csv"
    write_feature_csv(p, manifest, {"a" * 64: np.zeros(2, dtype=np.float32)}, 2)
    assert pd.read_csv(p)["label"].tolist() == ["'=HYPERLINK(1)"]


# ----------------------------------------------------------- model, predict workers


def test_a_model_without_a_manifest_or_hash_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("PYCARET_IMAGES_MODEL_PATH", str(tmp_path / "m" / "m.onnx"))
    from pycaret_server.config import get_settings
    from pycaret_server.images.embedder import get_embedder, model_available, reset_embedder

    get_settings.cache_clear()
    reset_embedder()
    fake_model(tmp_path / "m" / "m.onnx", with_manifest=False)
    assert model_available() is False
    with pytest.raises(ImageError) as exc:
        get_embedder()
    assert exc.value.code == "image_model_unavailable"
    (tmp_path / "m" / "manifest.json").write_text('{"id": "x"}')  # no sha256
    reset_embedder()
    assert model_available() is False
    with pytest.raises(ImageError):
        get_embedder()
    fake_model(tmp_path / "m" / "m.onnx")
    reset_embedder()
    assert model_available() is True
    get_settings.cache_clear()


def test_late_predictions_are_cancelled_and_stop_between_images():
    from pycaret_server.images.predict import reset_pool, run_bounded

    reset_pool()
    stopped = []

    def slow(deadline: float) -> None:
        while time.monotonic() < deadline + 5:
            time.sleep(0.01)
            if time.monotonic() > deadline:
                stopped.append(True)
                return

    with pytest.raises(ImageError) as exc:
        run_bounded(slow, timeout=0.2)
    assert (exc.value.code, exc.value.status) == ("image_predict_busy", 503)
    time.sleep(0.3)
    assert stopped == [True]  # the worker noticed the deadline and gave the thread back
    reset_pool()


def test_sanitise_stops_at_an_expired_deadline():
    from pycaret_server.images.predict import PredictImage, sanitise

    with pytest.raises(ImageError) as exc:
        sanitise([PredictImage("a.jpg", image_bytes())], time.monotonic() - 1)
    assert exc.value.code == "image_predict_busy"


# ----------------------------------------------------------- HTTP: auth before bytes


@pytest.fixture
def images_env(tmp_path, monkeypatch):
    monkeypatch.setenv("PYCARET_IMAGES_MODEL_PATH", str(tmp_path / "model" / "m.onnx"))
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "false")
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


def _url(w: World) -> str:
    return f"{API}/workspaces/{w.ws}/image-sources"


def test_an_unauthenticated_upload_is_refused_before_any_byte_is_read_or_stored(
    world, monkeypatch, tmp_path
):
    from pycaret_server.api import image_sources

    def boom(*a, **k):
        raise AssertionError("the body was touched before authentication")

    monkeypatch.setattr(image_sources, "read_upload", boom)
    monkeypatch.setattr(image_sources, "_staging_dir", boom)
    big = os.urandom(3 * 1024 * 1024)
    anon = TestClient(world.client.app)
    r = anon.post(_url(world), files={"file": ("a.zip", big)}, data={"name": "x"})
    assert r.status_code == 401
    r = anon.post(
        _url(world), content=big, headers={"Content-Type": "multipart/form-data; boundary=x"}
    )
    assert r.status_code == 401
    # a read-only member and a stranger are refused the same way, still before the body
    for who in ("wsviewer", "outsider"):
        r = world.client.post(
            _url(world), files={"file": ("a.zip", big)}, data={"name": "x"}, headers=world.h(who)
        )
        assert r.status_code == 403, who


def test_an_oversize_declared_body_is_refused_before_it_is_read(world, monkeypatch):
    from pycaret_server.api import image_sources

    monkeypatch.setenv("PYCARET_IMAGES_MAX_ZIP_BYTES", "100000")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(
        image_sources, "read_upload", lambda *a, **k: (_ for _ in ()).throw(AssertionError("read"))
    )
    body = os.urandom(6 * 1024 * 1024)  # past the cap plus the form overhead
    r = world.client.post(
        _url(world), files={"file": ("a.zip", body)}, data={"name": "x"}, headers=world.h("editor")
    )
    assert (r.status_code, r.json()["code"]) == (413, "upload_exceeds_value_mb_cap")


def test_a_body_without_content_length_or_not_multipart_is_refused(world):
    h = world.h("editor")
    r = world.client.post(
        _url(world), content=b"{}", headers={**h, "Content-Type": "application/json"}
    )
    assert (r.status_code, r.json()["code"]) == (400, "images_upload_invalid")

    def chunks():
        yield b"--x\r\n"

    r = world.client.post(
        _url(world),
        content=chunks(),
        headers={**h, "Content-Type": "multipart/form-data; boundary=x"},
    )
    assert (r.status_code, r.json()["code"]) == (411, "images_upload_invalid")


def test_a_form_without_the_zip_part_is_refused(world):
    r = world.client.post(
        _url(world),
        data={"name": "x"},
        files={"labels": ("l.csv", b"file,label\n")},
        headers=world.h("editor"),
    )
    assert (r.status_code, r.json()["code"]) == (400, "images_upload_invalid")


def test_the_zip_is_capped_while_it_streams_and_nothing_stays_on_disk(world, monkeypatch, tmp_path):
    monkeypatch.setenv("PYCARET_IMAGES_MAX_ZIP_BYTES", "30000")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    staged: list[str] = []
    from pycaret_server.api import image_sources

    real = image_sources._staging_dir

    def spy():
        cm = real()

        class Wrap:
            def __enter__(self):
                p = cm.__enter__()
                staged.append(str(p))
                return p

            def __exit__(self, *a):
                return cm.__exit__(*a)

        return Wrap()

    monkeypatch.setattr(image_sources, "_staging_dir", spy)
    r = world.client.post(
        _url(world),
        files={"file": ("a.zip", os.urandom(200_000))},
        data={"name": "x"},
        headers=world.h("editor"),
    )
    assert (r.status_code, r.json()["code"]) == (413, "upload_exceeds_value_mb_cap")
    assert staged and not os.path.exists(staged[0])  # the partial file was removed


def test_the_sample_set_registers_through_the_child_process(world):
    r = world.client.post(f"{_url(world)}/sample", headers=world.h("editor"))
    assert r.status_code == 201, r.text
    assert {c["label"]: c["count"] for c in r.json()["classes"]} == {
        "checks": 40,
        "dots": 40,
        "stripes": 40,
    }


def test_the_quota_counts_the_stored_photos_not_the_zip(world, monkeypatch):
    from pycaret_server.api import image_sources

    seen: list[int] = []
    monkeypatch.setattr(image_sources, "check_storage_left", lambda db, ws, n: seen.append(n))
    r = world.client.post(
        _url(world),
        files={"file": ("p.zip", colour_zip(12), "application/zip")},
        data={"name": "q"},
        headers=world.h("editor"),
    )
    assert r.status_code == 201
    assert seen[-1] == r.json()["size_bytes"] and seen[-1] > 0  # sum of the re-encoded files


def test_manifest_uri_is_never_in_a_response(world):
    r = world.client.post(
        _url(world),
        files={"file": ("p.zip", colour_zip(12))},
        data={"name": "m"},
        headers=world.h("editor"),
    )
    assert r.status_code == 201
    listed = world.client.get(
        f"{API}/workspaces/{world.ws}/data-sources", headers=world.h("admin")
    ).json()
    one = world.client.get(f"{API}/data-sources/{r.json()['id']}", headers=world.h("admin")).json()
    assert "manifest_uri" not in str(listed) and "manifest_uri" not in str(one)
    assert "file://" not in str(r.json())


# ----------------------------------------------------------- fairness and errors


def _source(world: World, name: str) -> str:
    r = world.client.post(
        _url(world),
        files={"file": ("p.zip", colour_zip(12))},
        data={"name": name},
        headers=world.h("editor"),
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_preparing_is_capped_per_workspace(world: World, monkeypatch) -> None:
    monkeypatch.setenv("PYCARET_IMAGES_EMBED_PER_WORKSPACE", "1")
    from datetime import UTC, datetime

    from pycaret_server.config import get_settings
    from pycaret_server.db import DataSource, get_session

    get_settings.cache_clear()
    a, b = _source(world, "A"), _source(world, "B")
    with get_session() as db:
        ds = db.get(DataSource, a)
        ds.config = {
            **ds.config,
            "features": {
                "status": "running",
                "updated_at": datetime.now(UTC).isoformat(),
                "job_id": "x",
            },
        }
        db.commit()
    r = world.client.post(f"{API}/image-sources/{b}/features", headers=world.h("editor"))
    assert (r.status_code, r.json()["code"]) == (429, "image_embed_busy")


def test_preparing_is_capped_in_all(world: World, monkeypatch) -> None:
    monkeypatch.setenv("PYCARET_IMAGES_EMBED_GLOBAL", "1")
    from pycaret_server.config import get_settings
    from pycaret_server.db import Job, get_session

    get_settings.cache_clear()
    b = _source(world, "B")
    with get_session() as db:
        db.add(Job(kind="image_embed", status="running", payload={}, max_attempts=1))
        db.commit()
    r = world.client.post(f"{API}/image-sources/{b}/features", headers=world.h("editor"))
    assert (r.status_code, r.json()["code"]) == (429, "image_embed_busy")


def test_a_failed_job_shows_members_a_code_not_paths(world: World, monkeypatch) -> None:
    from pycaret_server.images import features

    def boom(*a, **k):
        raise RuntimeError("could not read /srv/secret/bucket-name/key")

    monkeypatch.setattr(features, "embed_source", boom)
    src = _source(world, "Boom")
    assert (
        world.client.post(
            f"{API}/image-sources/{src}/features", headers=world.h("editor")
        ).status_code
        == 202
    )
    end = time.time() + 60
    d = {}
    while time.time() < end:
        d = world.client.get(f"{API}/image-sources/{src}", headers=world.h("editor")).json()
        if (d.get("features") or {}).get("status") == "failed":
            break
        time.sleep(0.2)
    err = d["features"]["error"]
    assert err["code"] == "image_embed_failed"
    assert "/srv/secret" not in str(d) and "RuntimeError" not in str(d)
