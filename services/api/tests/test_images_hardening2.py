"""Security review round 2: ZIP64, JSON-only IPC, bounded parser, flock slots, deadlines."""

from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import struct
import sys
import tempfile
import time
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
from _images_kit import (
    colour_entries,
    colour_zip,
    evil_child,
    fake_model,
    image_bytes,
    make_zip,
    oversized_reply_child,
    probe_child,
)
from _project_world import World, client, make_world  # noqa: F401

from pycaret_server.errors import ApiError
from pycaret_server.images.errors import ImageError
from pycaret_server.images.ingest import IngestLimits, guard_central_directory, ingest_zip

API = "/api/v1"
LIMITS = IngestLimits(500, 2_000_000, 1_000_000, 64 << 20, 1000, 200, 20)


def _many_records(n: int) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for i in range(n):
            zf.writestr(f"r/{i}.jpg", b"x")
    return buf.getvalue()


def _eocd_at(blob: bytes) -> int:
    return blob.rfind(b"PK\x05\x06")


def _patch_eocd(blob: bytes, *, count: int | None = None, cd_size: int | None = None) -> bytes:
    raw = bytearray(blob)
    at = _eocd_at(blob)
    if count is not None:
        struct.pack_into("<HH", raw, at + 8, count, count)
    if cd_size is not None:
        struct.pack_into("<I", raw, at + 12, cd_size)
    return bytes(raw)


# ---------------------------------------------------------------- A: ZIP64


def test_a_zip64_locator_before_the_end_record_is_refused(tmp_path):
    """The reviewed exploit: the classic fields say 0 entries, a ZIP64 locator says otherwise."""
    blob = _many_records(3000)
    at = _eocd_at(blob)
    fake_zip64_end = b"PK\x06\x06" + b"\x00" * 52
    locator = b"PK\x06\x07" + b"\x00" * 16
    hostile = _patch_eocd(blob[:at] + fake_zip64_end + locator + blob[at:], count=0, cd_size=0)
    z = tmp_path / "z64.zip"
    z.write_bytes(hostile)
    for limits in (LIMITS, replace(LIMITS, max_entries=10_000_000)):
        with pytest.raises(ImageError) as exc:
            ingest_zip(z, tmp_path / "o", limits)
        assert exc.value.code == "images_zip_invalid", exc.value.message
    z.write_bytes(blob[:at] + locator + blob[at:])  # a locator alone is refused too
    with pytest.raises(ImageError):
        guard_central_directory(z, 10_000)


def test_a_record_with_a_zip64_extra_field_is_refused(tmp_path):
    blob = _many_records(3)
    first = blob.find(b"PK\x01\x02")
    nlen, elen, _clen = struct.unpack_from("<HHH", blob, first + 28)
    extra = struct.pack("<HHQ", 1, 8, 123)  # ZIP64 extended information
    patched = bytearray(blob[: first + 46 + nlen] + extra + blob[first + 46 + nlen :])
    struct.pack_into("<H", patched, first + 30, elen + len(extra))
    at = _eocd_at(bytes(patched))
    cd_size = struct.unpack_from("<I", patched, at + 12)[0]
    struct.pack_into("<I", patched, at + 12, cd_size + len(extra))
    z = tmp_path / "x.zip"
    z.write_bytes(bytes(patched))
    with pytest.raises(ImageError) as exc:
        guard_central_directory(z, 1000)
    assert exc.value.code == "images_zip_invalid"
    z.write_bytes(blob)  # the same archive without it is fine
    guard_central_directory(z, 1000)


def test_signatures_are_escapes_not_raw_control_bytes():
    import pycaret_server.images.ingest as mod

    raw = open(mod.__file__, "rb").read()
    assert not [b for b in raw if (b < 9 or 13 < b < 32) and b != 27]
    assert mod._EOCD == bytes([0x50, 0x4B, 5, 6]) and mod._CD_SIG == bytes([0x50, 0x4B, 1, 2])


# ---------------------------------------------------------------- B: IPC is JSON bytes


def test_the_child_reply_is_json_bytes_never_a_pickle(tmp_path, monkeypatch):
    from pycaret_server.images.ingest_child import run_ingest

    marker = tmp_path / "pwned"
    monkeypatch.setenv("PYCARET_TEST_MARKER", str(marker))
    z = tmp_path / "a.zip"
    z.write_bytes(colour_zip(12))
    with pytest.raises(ImageError) as exc:
        run_ingest(z, tmp_path / "f", LIMITS, None, hard_seconds=60, _target=evil_child)
    assert exc.value.code == "image_ingest_failed"
    assert not marker.exists()  # the pickle was never loaded
    with pytest.raises(ImageError) as exc:
        run_ingest(z, tmp_path / "g", LIMITS, None, hard_seconds=60, _target=oversized_reply_child)
    assert exc.value.code == "image_ingest_failed"  # an oversize reply is refused, not read


def test_the_ingest_parent_code_has_no_pickle_channel():
    import pycaret_server.images.ingest_child as mod

    code = [
        line
        for line in open(mod.__file__, encoding="utf8").read().splitlines()
        if not line.lstrip().startswith(("#", '"""'))
    ]
    text = "\n".join(code)
    assert ".recv()" not in text and ".send(" not in text and "import pickle" not in text


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux limits")
def test_the_child_runs_niced_limited_and_dies_with_the_parent(tmp_path):
    from pycaret_server.images.ingest_child import run_ingest

    z = tmp_path / "a.zip"
    z.write_bytes(colour_zip(12))
    with pytest.raises(ImageError) as exc:
        run_ingest(
            z,
            tmp_path / "f",
            LIMITS,
            None,
            hard_seconds=60,
            memory_bytes=4 << 30,
            cpu_seconds=120,
            _target=probe_child,
        )
    seen = json.loads(exc.value.message)
    assert seen["as"] == 4 << 30 and seen["cpu"] == 120
    assert seen["fsize"] == 64 * 1024 * 1024
    assert seen["nice"] >= 10
    assert seen["pdeathsig"] == 9


def test_orphan_staging_folders_are_swept_but_fresh_ones_are_kept():
    from pycaret_server.images.limits import sweep_orphans

    old = Path(tempfile.mkdtemp(prefix="pycaret-upload-"))
    new = Path(tempfile.mkdtemp(prefix="pycaret-upload-"))
    other = Path(tempfile.mkdtemp(prefix="something-else-"))
    past = time.time() - 7200
    os.utime(old, (past, past))
    os.utime(other, (past, past))
    try:
        sweep_orphans(3600)
        assert not old.exists() and new.exists() and other.exists()
    finally:
        for d in (new, other, old):
            shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------- limits of the ingest


def test_the_staging_disk_is_capped(tmp_path):
    z = tmp_path / "a.zip"
    z.write_bytes(colour_zip(12))
    with pytest.raises(ImageError) as exc:
        ingest_zip(z, tmp_path / "o", replace(LIMITS, max_output_bytes=5_000))
    assert exc.value.code == "images_zip_too_large_uncompressed"


def test_macos_metadata_entries_fit_in_the_entry_allowance(tmp_path):
    from pycaret_server.images.limits import ingest_limits

    assert ingest_limits(None, "w").max_entries == min(110_000, 2 * 20_000 + 2_000)
    entries = colour_entries(14)
    for name in list(entries):
        entries["__MACOSX/" + name.replace("/", "/._")] = b"junk"
    z = tmp_path / "mac.zip"
    z.write_bytes(make_zip(entries))
    res = ingest_zip(z, tmp_path / "o", replace(LIMITS, max_entries=2 * 42 + 20))
    assert sum(res.classes.values()) == 42 and res.ignored == 42


# ---------------------------------------------------------------- slots (flock)


def _slot_env(tmp_path, monkeypatch, **env):
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path))
    for k, v in env.items():
        monkeypatch.setenv(k, str(v))
    from pycaret_server.config import get_settings

    get_settings.cache_clear()


def test_a_slot_held_by_another_process_counts_and_dies_with_it(tmp_path, monkeypatch):
    fcntl = pytest.importorskip("fcntl")
    _slot_env(tmp_path, monkeypatch, PYCARET_IMAGES_INGEST_PER_WORKSPACE=1)
    from pycaret_server.config import get_settings
    from pycaret_server.images.limits import ingest_slot

    slots = tmp_path / ".image-slots"
    slots.mkdir()
    fd = os.open(slots / "ws-w1-0.lock", os.O_CREAT | os.O_RDWR)  # "another process"
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with pytest.raises(ImageError) as exc, ingest_slot("w1"):
        pass
    assert exc.value.status == 429
    with ingest_slot("w2"):  # another workspace is not affected
        pass
    os.close(fd)  # the holder dies: the kernel frees the lock, nothing to sweep
    with ingest_slot("w1"):
        pass
    get_settings.cache_clear()


def test_one_person_cannot_hold_two_slots_and_two_people_cannot_hold_all(tmp_path, monkeypatch):
    pytest.importorskip("fcntl")
    _slot_env(
        tmp_path,
        monkeypatch,
        PYCARET_IMAGES_INGEST_PER_WORKSPACE=3,
        PYCARET_IMAGES_INGEST_GLOBAL=3,
    )
    from pycaret_server.config import get_settings
    from pycaret_server.images.limits import ingest_slot

    with ingest_slot("wa", "u1"):
        with pytest.raises(ImageError), ingest_slot("wb", "u1"):
            pass  # the same person in another workspace: refused
        with ingest_slot("wb", "u2"), ingest_slot("wc", "u3"):
            with pytest.raises(ImageError), ingest_slot("wd", "u4"):
                pass  # all three global slots are taken
    with ingest_slot("wd", "u4"):  # everything was released
        pass
    get_settings.cache_clear()


# ---------------------------------------------------------------- F: the multipart reader


class _FakeRequest:
    def __init__(self, body: bytes, *, chunk: int = 4096, gap: float = 0.0):
        self._body, self._chunk, self._gap = body, chunk, gap
        self.headers = {
            "content-type": "multipart/form-data; boundary=BND",
            "content-length": str(len(body)),
        }

    async def stream(self):
        for i in range(0, len(self._body), self._chunk):
            if self._gap:
                await asyncio.sleep(self._gap)
            yield self._body[i : i + self._chunk]


def _form(*parts: tuple[dict[str, str], bytes]) -> bytes:
    out = b""
    for headers, data in parts:
        out += b"--BND\r\n"
        for k, v in headers.items():
            out += f"{k}: {v}\r\n".encode()
        out += b"\r\n" + data + b"\r\n"
    return out + b"--BND--\r\n"


def _disp(name: str, filename: str | None = None) -> dict[str, str]:
    d = f'form-data; name="{name}"'
    return {"Content-Disposition": d + (f'; filename="{filename}"' if filename else "")}


def _read(tmp_path, body: bytes, **kw):
    from pycaret_server.images.upload import read_upload

    async def go():
        req = _FakeRequest(body, **kw)
        return await read_upload(req, tmp_path / "in.zip", max_file_bytes=1 << 20)

    return asyncio.run(go())


def test_a_well_formed_form_is_read_and_the_file_is_written(tmp_path):
    data = os.urandom(300_000)
    form = _read(
        tmp_path,
        _form(
            (_disp("name"), b"My set"),
            (_disp("file", "a.zip"), data),
            (_disp("labels", "l.csv"), b"file,label\n"),
            (_disp("junk"), b"ignored"),
        ),
    )
    assert form.fields == {"name": "My set"} and form.labels == b"file,label\n"
    assert form.file_size == len(data) and (tmp_path / "in.zip").read_bytes() == data


def test_the_parser_refuses_huge_headers_many_parts_and_a_second_file(tmp_path):
    big_header = _form(({**_disp("file", "a.zip"), "X-Pad": "A" * 200_000}, b"zip"))
    many = _form(*[(_disp(f"f{i}"), b"x") for i in range(40)])
    two_files = _form((_disp("file", "a.zip"), b"one"), (_disp("file", "b.zip"), b"two"))
    for body in (big_header, many, two_files):
        with pytest.raises(ApiError) as exc:
            _read(tmp_path, body)
        assert (exc.value.status_code, exc.value.code) == (400, "images_upload_invalid")


def test_a_huge_header_does_not_cost_quadratic_time(tmp_path):
    body = _form(({**_disp("file", "a.zip"), "X-Pad": "A" * 5_000_000}, b"zip"))
    t = time.monotonic()
    with pytest.raises(ApiError):
        _read(tmp_path, body, chunk=512)
    assert (
        time.monotonic() - t < 5
    )  # it stops at the 16 kB cap instead of copying 5 MB 10,000 times


# ---------------------------------------------------------------- E: deadlines


def test_a_stalled_upload_is_cut_and_gives_its_slot_back(tmp_path, monkeypatch):
    pytest.importorskip("fcntl")
    _slot_env(
        tmp_path,
        monkeypatch,
        PYCARET_IMAGES_UPLOAD_IDLE_SECONDS=1,
        PYCARET_IMAGES_INGEST_PER_WORKSPACE=1,
    )
    from pycaret_server.config import get_settings
    from pycaret_server.images.limits import ingest_slot
    from pycaret_server.images.upload import read_upload

    body = _form((_disp("name"), b"x"), (_disp("file", "a.zip"), b"z" * 50_000))

    async def go():
        with ingest_slot("w9", "u9"):  # the slot is held while the body trickles
            req = _FakeRequest(body, chunk=1000, gap=1.5)
            await read_upload(req, tmp_path / "in.zip", max_file_bytes=1 << 20)

    with pytest.raises(ApiError) as exc:
        asyncio.run(go())
    assert (exc.value.status_code, exc.value.code) == (408, "images_upload_timeout")
    with ingest_slot("w9", "u9"):  # released by the timeout
        pass
    get_settings.cache_clear()


def test_the_total_deadline_cuts_a_slow_but_steady_upload(tmp_path, monkeypatch):
    _slot_env(
        tmp_path,
        monkeypatch,
        PYCARET_IMAGES_UPLOAD_IDLE_SECONDS=5,
        PYCARET_IMAGES_UPLOAD_MIN_BYTES_PER_S=1024 * 1024 * 1024,  # absurd floor: ~30 s total
    )
    from pycaret_server.config import get_settings
    from pycaret_server.images import upload

    async def slow() -> None:
        req = _FakeRequest(_form((_disp("file", "a.zip"), b"z" * 2000)), chunk=100, gap=0.1)
        async for _ in upload.timed_stream(req, idle=5, total=0.5):
            pass

    with pytest.raises(TimeoutError):
        asyncio.run(slow())
    get_settings.cache_clear()


# ---------------------------------------------------------------- HTTP level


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


def test_the_sample_route_takes_no_body(world):
    spec = world.client.get(f"{API}/openapi.json").json()
    op = spec["paths"][f"{API}/workspaces/{{workspace_id}}/image-sources/sample"]["post"]
    assert "requestBody" not in op
    url = f"{API}/workspaces/{world.ws}/image-sources/sample?name=Via+query"
    r = world.client.post(url, headers=world.h("editor"))
    assert r.status_code == 201 and r.json()["name"] == "Via query"


def test_an_oversize_predict_body_is_refused_before_it_takes_a_place_in_the_line(
    world, monkeypatch
):
    from test_images_predict import make_image_deployment, post_files

    from pycaret_server.config import get_settings
    from pycaret_server.images.predict import _get_pool, reset_pool

    monkeypatch.setenv("PYCARET_IMAGES_PREDICT_MAX_BODY_BYTES", "100000")
    monkeypatch.setenv("PYCARET_IMAGES_PREDICT_THREADS", "1")
    monkeypatch.setenv("PYCARET_IMAGES_PREDICT_QUEUE", "1")
    get_settings.cache_clear()
    reset_pool()
    make_image_deployment(world, "ahead")
    _pool, slots = _get_pool()
    assert slots.acquire(blocking=False) and slots.acquire(blocking=False)  # the line is full
    try:
        big = b"\xff\xd8\xff" + b"0" * 300_000
        r = post_files(world.client, "ahead", [("big.jpg", big)], world.h("editor"))
        assert (r.status_code, r.json()["code"]) == (413, "image_predict_body_too_large")  # not 429
        r = post_files(world.client, "ahead", [("a.jpg", image_bytes())], world.h("editor"))
        assert r.status_code == 429  # a small one meets the full line
    finally:
        slots.release()
        slots.release()
        reset_pool()
        get_settings.cache_clear()
