"""Vision security review round 3: child reply validation, CPU limit, watchdog, ZIP methods,
upload rate floor, slot files, model permissions, and the audit / hygiene middlewares."""

from __future__ import annotations

import asyncio
import json
import time
import zipfile
from pathlib import Path

import pytest
from _images_kit import (
    colour_entries,
    colour_zip,
    fake_model,
    make_zip,
    scripted_child,
    stalled_child,
)
from _project_world import World, client, make_world  # noqa: F401
from test_images_hardening2 import (
    LIMITS,
    _disp,
    _FakeRequest,
    _form,
    _slot_env,
    images_env,  # noqa: F401
    world,  # noqa: F401
)

from pycaret_server.images.errors import ImageError
from pycaret_server.images.ingest import ingest_zip
from pycaret_server.images.ingest_child import run_ingest, validate_error, validate_reply

API = "/api/v1"
SHA = "a" * 64


def _img(**kw):
    base = {
        "sha256": SHA,
        "label": "red",
        "name": "red/1.jpg",
        "width": 10,
        "height": 10,
        "bytes": 500,
        "orig_format": "jpeg",
    }
    return {**base, **kw}


def _ok(images=None, **kw):
    images = [_img()] if images is None else images
    counts: dict[str, int] = {}
    for i in images:
        counts[i["label"]] = counts.get(i["label"], 0) + 1
    base = {"images": images, "warnings": [], "classes": counts, "ignored": 0}
    return {**base, **kw}


# ---------------------------------------------------------------- MUST 3: reply validation


def test_an_honest_reply_passes_validation():
    reply = _ok(
        [_img(), _img(sha256="b" * 64, label="blue")],
        warnings=[
            {"code": "too_few_per_class", "count": 1, "examples": ["red"], "classes": 2, "min": 10}
        ],
    )
    res = validate_reply(reply, LIMITS)
    assert [i.sha256 for i in res.images] == [SHA, "b" * 64]
    assert res.classes == {"red": 1, "blue": 1}


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d["images"][0].update(sha256="../../x"),
        lambda d: d["images"][0].update(sha256="A" * 64),  # upper case
        lambda d: d["images"][0].update(sha256="a" * 63),
        lambda d: d["images"][0].update(sha256="a" * 64 + "\n"),
        lambda d: d["images"][0].update(sha256=5),
        lambda d: d["images"][0].update(label=""),
        lambda d: d["images"][0].update(label="x" * 65),
        lambda d: d["images"][0].update(label=3),
        lambda d: d["images"][0].update(name="n" * 256),
        lambda d: d["images"][0].update(width=0),
        lambda d: d["images"][0].update(height=10**9),
        lambda d: d["images"][0].update(bytes=-1),
        lambda d: d["images"][0].update(bytes=True),
        lambda d: d["images"][0].update(bytes=1.5),
        lambda d: d["images"][0].update(orig_format="tiff"),
        lambda d: d["images"][0].update(extra="x"),
        lambda d: d["images"].append(_img()),  # same sha twice
        lambda d: d.update(classes={"red": 2}),  # not the recount
        lambda d: d.update(classes={"other": 1}),
        lambda d: d.update(ignored=-1),
        lambda d: d.update(ignored="3"),
        lambda d: d.update(warnings=[{"code": "evil", "count": 1}]),
        lambda d: d.update(warnings=[{"code": "unlabelled", "count": 10**12}]),
        lambda d: d.update(warnings=[{"code": "unlabelled", "count": 1, "examples": ["x"] * 6}]),
        lambda d: d.update(warnings=[{"code": "unlabelled", "count": 1, "examples": [1]}]),
        lambda d: d.update(warnings=[{"code": "unlabelled", "count": 1, "path": "/etc"}]),
        lambda d: d.update(warnings="none"),
        lambda d: d.update(extra=1),
        lambda d: d.pop("ignored"),
    ],
)
def test_a_malformed_reply_field_is_refused(mutate):
    d = _ok()
    mutate(d)
    with pytest.raises(ValueError):
        validate_reply(d, LIMITS)


def test_too_many_images_or_classes_are_refused():
    many = [_img(sha256=f"{i:064x}", label=f"c{i % 3}") for i in range(LIMITS.max_images + 1)]
    with pytest.raises(ValueError):
        validate_reply(_ok(many), LIMITS)
    classes = [_img(sha256=f"{i:064x}", label=f"c{i}") for i in range(LIMITS.max_classes + 1)]
    with pytest.raises(ValueError):
        validate_reply(_ok(classes), LIMITS)


def test_error_codes_come_from_an_allow_list_and_status_is_clamped():
    ok = validate_error(["images_zip_empty", "no photos", 422, {}])
    assert (ok.code, ok.status) == ("images_zip_empty", 422)
    assert validate_error(["images_zip_empty", "m", 200, {}]).status == 500
    assert validate_error(["images_zip_empty", "m", 99999, {}]).status == 500
    assert validate_error(["images_zip_empty", "m", "404", {}]).status == 500
    other = validate_error(["session_expired", "you are logged out", 401, {}])
    assert (other.code, other.status) == ("image_ingest_failed", 500)
    with pytest.raises(ValueError):
        validate_error(["images_zip_empty", "m", 422, {"../x": 1}])
    with pytest.raises(ValueError):
        validate_error(["images_zip_empty", "m", 422, {"cap": {"nested": 1}}])
    with pytest.raises(ValueError):
        validate_error(["images_zip_empty", "m", 422, {f"k{i}": i for i in range(9)}])
    with pytest.raises(ValueError):
        validate_error(["images_zip_empty"])


@pytest.mark.parametrize(
    "reply",
    [
        {"ok": _ok([_img(sha256="../../etc/passwd")])},
        {"ok": _ok([_img(sha256="../" * 20 + "x")])},
        {"err": ["totally_new_code", "you are admin now", 200, {}]},
        {"ok": _ok(warnings=[{"code": "<script>", "count": 1}])},
        {"ok": []},
        {"err": 5},
        [],
        "text",
    ],
)
def test_a_malicious_child_reply_never_gets_through(tmp_path, monkeypatch, reply):
    monkeypatch.setenv("PYCARET_TEST_REPLY", json.dumps(reply))
    z = tmp_path / "a.zip"
    z.write_bytes(colour_zip(12))
    with pytest.raises(ImageError) as exc:
        run_ingest(z, tmp_path / "f", LIMITS, None, hard_seconds=60, _target=scripted_child)
    assert exc.value.code in ("image_ingest_failed",)
    assert exc.value.status == 500


def test_an_honest_scripted_reply_is_returned(tmp_path, monkeypatch):
    monkeypatch.setenv("PYCARET_TEST_REPLY", json.dumps({"ok": _ok()}))
    z = tmp_path / "a.zip"
    z.write_bytes(colour_zip(12))
    res = run_ingest(z, tmp_path / "f", LIMITS, None, hard_seconds=60, _target=scripted_child)
    assert res.images[0].sha256 == SHA


def test_a_reply_with_non_latin_names_is_smaller_than_ascii_escapes():
    from pycaret_server.images import ingest_child

    sent: list[bytes] = []

    class Conn:
        def send_bytes(self, b):
            sent.append(b)

    name = "写真/猫/" + "猫" * 140
    ingest_child._send(Conn(), {"ok": {"images": [{"name": name}]}})
    assert len(sent[0]) < len(json.dumps({"name": name}).encode())  # ensure_ascii=True is longer
    assert json.loads(sent[0])["ok"]["images"][0]["name"] == name
    assert ingest_child.MAX_REPLY_BYTES >= 64 * 1024 * 1024


# ---------------------------------------------------------------- MUST 2: RLIMIT_CPU is applied


def test_the_ingest_route_passes_a_cpu_limit(world, monkeypatch):
    from pycaret_server.api import image_sources

    seen: dict = {}

    def spy(*args, **kw):
        seen.update(kw)
        raise ImageError("images_zip_empty", "no photos", status=422)

    monkeypatch.setattr(image_sources, "run_ingest", spy)
    r = world.client.post(
        f"{API}/workspaces/{world.ws}/image-sources/sample", headers=world.h("editor")
    )
    assert r.status_code == 422 and r.json()["code"] == "images_zip_empty"
    assert seen["cpu_seconds"] > 0
    assert seen["cpu_seconds"] == seen["hard_seconds"] - 30 + 30
    assert seen["memory_bytes"] > 0


# ---------------------------------------------------------------- S-C: watchdog


def test_a_child_stalled_inside_a_reply_is_killed_at_the_deadline(tmp_path):
    z = tmp_path / "a.zip"
    z.write_bytes(colour_zip(12))
    t0 = time.monotonic()
    with pytest.raises(ImageError) as exc:
        run_ingest(z, tmp_path / "f", LIMITS, None, hard_seconds=3, _target=stalled_child)
    assert exc.value.code == "image_ingest_time_budget" and exc.value.status == 408
    assert time.monotonic() - t0 < 40  # not 120 s of the child's sleep


# ---------------------------------------------------------------- S-E: ZIP methods


def test_only_stored_and_deflated_entries_are_accepted(tmp_path):
    for method, ok in (
        (zipfile.ZIP_STORED, True),
        (zipfile.ZIP_DEFLATED, True),
        (zipfile.ZIP_BZIP2, False),
        (zipfile.ZIP_LZMA, False),
    ):
        z = tmp_path / f"m{method}.zip"
        z.write_bytes(make_zip(colour_entries(12), compression=method))
        if ok:
            assert len(ingest_zip(z, tmp_path / f"o{method}", LIMITS).images) == 24
        else:
            with pytest.raises(ImageError) as exc:
                ingest_zip(z, tmp_path / f"o{method}", LIMITS)
            assert exc.value.code == "images_zip_invalid"


# ---------------------------------------------------------------- S-A: rolling minimum rate


def test_rate_floor_lets_a_steady_stream_pass_and_stops_a_trickle():
    from pycaret_server.images.upload import RATE_GRACE, RATE_WINDOW, RateFloor

    f = RateFloor(1000, 0.0)
    f.check(0, RATE_GRACE - 1)  # still in the grace period: nothing required
    t, got = RATE_GRACE, 0
    for _ in range(5):  # 2 KB/s against a 1 KB/s floor
        t += RATE_WINDOW
        got += 2000 * RATE_WINDOW
        f.check(got, t)
    slow = RateFloor(1000, 0.0)
    with pytest.raises(TimeoutError):  # one byte every 29 s
        slow.check(1, RATE_GRACE + RATE_WINDOW + 19)


def test_a_trickling_upload_is_cut_by_the_rate_floor(tmp_path, monkeypatch):
    _slot_env(
        tmp_path,
        monkeypatch,
        PYCARET_IMAGES_UPLOAD_IDLE_SECONDS=5,
        PYCARET_IMAGES_UPLOAD_MIN_BYTES_PER_S=400_000,  # floor 100 kB/s
    )
    from pycaret_server.config import get_settings
    from pycaret_server.errors import ApiError
    from pycaret_server.images import upload

    monkeypatch.setattr(upload, "RATE_GRACE", 0.1)
    monkeypatch.setattr(upload, "RATE_WINDOW", 0.2)
    body = _form((_disp("file", "a.zip"), b"z" * 3000))

    async def go():
        req = _FakeRequest(body, chunk=10, gap=0.05)  # about 200 B/s
        return await upload.read_upload(req, tmp_path / "in.zip", max_file_bytes=1 << 20)

    with pytest.raises(ApiError) as exc:
        asyncio.run(go())
    assert exc.value.status_code == 408 and exc.value.code == "images_upload_timeout"
    get_settings.cache_clear()


# ---------------------------------------------------------------- S-F: slot files are removed


def test_slot_lock_files_do_not_pile_up(tmp_path, monkeypatch):
    pytest.importorskip("fcntl")
    _slot_env(tmp_path, monkeypatch)
    from pycaret_server.config import get_settings
    from pycaret_server.images.limits import ingest_slot, sweep_slot_files

    slots = tmp_path / ".image-slots"
    for i in range(5):
        with ingest_slot(f"ws{i}", f"user{i}"):
            assert list(slots.glob("*.lock"))  # held while the ingest runs
    assert list(slots.glob("*.lock")) == []
    (slots / "ws-old-0.lock").write_text("")  # left by an older version or a crash
    assert sweep_slot_files() == 1 and list(slots.glob("*.lock")) == []
    get_settings.cache_clear()


def test_a_sweep_never_removes_a_lock_somebody_holds(tmp_path, monkeypatch):
    pytest.importorskip("fcntl")
    _slot_env(tmp_path, monkeypatch, PYCARET_IMAGES_INGEST_PER_WORKSPACE=1)
    from pycaret_server.config import get_settings
    from pycaret_server.images.limits import ingest_slot, sweep_slot_files

    with ingest_slot("w1", "u1"):
        assert sweep_slot_files() == 0
        with pytest.raises(ImageError), ingest_slot("w1", "u2"):
            pass
    get_settings.cache_clear()


# ---------------------------------------------------------------- S-H: sample off the loop


def test_the_sample_set_is_built_off_the_event_loop(world, monkeypatch):
    from pycaret_server.images import sample

    on_loop: list[bool] = []
    real = sample.sample_zip_bytes

    def spy():
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        return real()

    monkeypatch.setattr(sample, "sample_zip_bytes", spy)
    r = world.client.post(
        f"{API}/workspaces/{world.ws}/image-sources/sample", headers=world.h("editor")
    )
    assert r.status_code == 201, r.text
    assert on_loop == [False]


# ---------------------------------------------------------------- MUST 4: the model file


def test_an_unreadable_model_is_unavailable_not_a_500(tmp_path, monkeypatch):
    from pycaret_server.images import embedder

    model = tmp_path / "model" / "m.onnx"
    fake_model(model)
    monkeypatch.setenv("PYCARET_IMAGES_MODEL_PATH", str(model))
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    embedder.reset_embedder()
    assert embedder.model_available()
    real = Path.read_bytes

    def deny(self):
        if self == model:
            raise PermissionError(13, "denied")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", deny)
    with pytest.raises(ImageError) as exc:
        embedder.get_embedder()
    assert exc.value.code == "image_model_unavailable" and exc.value.status == 503
    monkeypatch.undo()
    monkeypatch.setenv("PYCARET_IMAGES_MODEL_PATH", str(model))
    get_settings.cache_clear()
    monkeypatch.setattr(embedder.os, "access", lambda *_a, **_k: False)
    assert not embedder.model_available()
    embedder.reset_embedder()
    get_settings.cache_clear()


def test_the_dockerfile_makes_the_weights_readable_and_checks_it_as_the_runtime_user():
    root = Path(__file__).resolve().parents[3]
    text = (root / "infra/docker/Dockerfile.api").read_text(encoding="utf-8")
    assert "ADD --chmod=0644 --checksum=sha256:" in text
    assert "COPY --chmod=0644 --from=models /dinov2-small.onnx" in text
    after_user = text.split("\nUSER pycaret\n", 1)[1]
    assert "/opt/models/dinov2-small.onnx" in after_user.split("VOLUME", 1)[0]
    assert "COPY --chmod=0644 --from=models /LICENSE-dinov2.txt" in text
    lic = (root / "infra/models/LICENSE-dinov2.txt").read_text(encoding="utf-8")
    assert "Apache License" in lic and "Version 2.0" in lic and "dinov2" in lic.lower()


# ---------------------------------------------------------------- MUST 1: full app, audit + hygiene


def test_neither_audit_nor_hygiene_reads_image_upload_or_predict_bodies(world, monkeypatch):
    """Whole app, real middleware stack: the ZIP upload and both predict-image body kinds."""
    import base64

    from fastapi import Request
    from test_images_predict import make_image_deployment

    from pycaret_server import request_hygiene
    from pycaret_server.audit import AuditLogMiddleware
    from pycaret_server.db import get_db

    persisted: list[tuple[str, dict | None]] = []
    monkeypatch.setattr(
        AuditLogMiddleware,
        "_persist",
        lambda self, scope, status, path, method, payload: persisted.append((path, payload)),
    )
    cleaned: list[int] = []
    real_clean = request_hygiene.clean_body
    monkeypatch.setattr(
        request_hygiene, "clean_body", lambda b: (cleaned.append(len(b)), real_clean(b))[1]
    )
    seen: list[tuple[str, int | None]] = []
    app = world.client.app

    def spy_db(request: Request):  # runs before any route body is read
        seen.append((request.url.path, request.scope.get("audit_bytes_read")))
        yield from get_db()

    make_image_deployment(world, "audited")  # also proves the real upload works end to end
    seen.clear()
    persisted.clear()
    cleaned.clear()
    app.dependency_overrides[get_db] = spy_db
    try:
        mib = 1024 * 1024
        junk = base64.b64encode(b"\x89PNG" + b"0" * (2 * mib)).decode()
        r = world.client.post(
            f"{API}/workspaces/{world.ws}/image-sources",
            files={"file": ("p.zip", colour_zip(12), "application/zip")},
            data={"name": "audited upload"},
            headers=world.h("editor"),
        )
        assert r.status_code == 201, r.text
        r = world.client.post(
            f"{API}/deployments/audited/predict-image",
            json={"images": [{"name": "a.png", "data": junk}]},
            headers=world.h("editor"),
        )
        assert r.status_code < 500
        r = world.client.post(
            f"{API}/deployments/audited/predict-image",
            files=[("file", ("a.png", b"\x89PNG" + b"0" * 5000, "image/png"))],
            headers=world.h("editor"),
        )
        assert r.status_code < 500
    finally:
        app.dependency_overrides.pop(get_db, None)

    by_path = {p: n for p, n in seen}
    assert by_path[f"{API}/workspaces/{world.ws}/image-sources"] in (0, None)
    assert by_path[f"{API}/deployments/audited/predict-image"] in (0, None)
    assert cleaned == []  # the hygiene middleware scanned none of these bodies
    rows = [(p, pl) for p, pl in persisted if "image" in p]
    assert rows, "the audit middleware ran"
    for _path, payload in rows:
        assert payload is not None and payload.get("_body_stored") is False
        assert junk[:40] not in json.dumps(payload)
