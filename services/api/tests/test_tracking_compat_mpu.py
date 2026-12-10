"""Multipart upload sessions of the MLflow-protocol artifact service (no ``mlflow`` package used)."""

from __future__ import annotations

import hashlib
from urllib.parse import urlparse

import pytest
from test_tracking import World, client, make  # noqa: F401
from test_tracking_compat import _bearer_key

M = "/api/2.0/mlflow"
MPU = "/api/2.0/mlflow-artifacts/mpu"
MA = "/api/2.0/mlflow-artifacts/artifacts"


@pytest.fixture
def w(client) -> World:  # noqa: F811
    return World(client)


def _run(w: World, h: dict[str, str]) -> tuple[str, str]:
    eid = w.c.post(f"{M}/experiments/create", json={"name": "mpu"}, headers=h).json()["experiment_id"]
    rid = w.c.post(f"{M}/runs/create", json={"experiment_id": eid}, headers=h).json()["run"]["info"]["run_id"]
    return eid, rid


def _put_parts(w: World, creds: list[dict], parts: list[bytes]) -> list[dict]:
    out = []
    for cred, data in zip(creds, parts, strict=True):
        u = urlparse(cred["url"])
        r = w.c.put(f"{u.path}?{u.query}", content=data, headers=cred["headers"])
        assert r.status_code == 200, r.text
        assert r.headers["etag"].strip('"') == hashlib.md5(data).hexdigest()  # noqa: S324
        out.append({"part_number": cred["part_number"], "etag": r.headers["etag"]})
    return out


def test_multipart_upload_round_trip(w: World) -> None:
    h = _bearer_key(w)
    eid, rid = _run(w, h)
    path = f"{eid}/{rid}/artifacts/models/big.bin"
    parts = [b"a" * 1000, b"b" * 1000, b"c" * 17]
    r = w.c.post(f"{MPU}/create/{path}", json={"path": "models/big.bin", "num_parts": 3}, headers=h)
    assert r.status_code == 200, r.text
    created = r.json()
    assert len(created["credentials"]) == 3 and [c["part_number"] for c in created["credentials"]] == [1, 2, 3]
    etags = _put_parts(w, created["credentials"], parts)
    done = w.c.post(
        f"{MPU}/complete/{path}", json={"path": "models/big.bin", "upload_id": created["upload_id"], "parts": etags}, headers=h
    )
    assert done.status_code == 200, done.text
    got = w.c.get(f"{MA}/{path}", headers=h)
    assert got.status_code == 200 and got.content == b"".join(parts)
    listing = w.c.get(f"{M}/artifacts/list", params={"run_id": rid, "path": "models"}, headers=h).json()
    assert [f["path"] for f in listing["files"]] == ["models/big.bin"] and listing["files"][0]["file_size"] == 2017
    # the session is gone once it is complete
    again = w.c.post(
        f"{MPU}/complete/{path}", json={"path": "models/big.bin", "upload_id": created["upload_id"], "parts": etags}, headers=h
    )
    assert again.status_code == 404


def test_part_urls_need_their_signature_and_obey_the_cap(make) -> None:
    c = make(PYCARET_TRACKING_MAX_FILE_BYTES="2048")
    w = World(c)
    h = _bearer_key(w)
    eid, rid = _run(w, h)
    path = f"{eid}/{rid}/artifacts/x.bin"
    created = w.c.post(f"{MPU}/create/{path}", json={"num_parts": 2}, headers=h).json()
    u = urlparse(created["credentials"][0]["url"])
    assert w.c.put(u.path, content=b"x").status_code == 403  # no signature
    assert w.c.put(f"{u.path}?sig=wrong", content=b"x").status_code == 403
    other = urlparse(created["credentials"][1]["url"])
    assert w.c.put(f"{u.path}?{other.query}", content=b"x").status_code == 403  # signature of another part
    big = w.c.put(f"{u.path}?{u.query}", content=b"x" * 3000)
    assert big.status_code == 400 and big.json()["error_code"] == "INVALID_PARAMETER_VALUE"


def test_complete_checks_parts_owner_and_path(w: World) -> None:
    h = _bearer_key(w)
    eid, rid = _run(w, h)
    path = f"{eid}/{rid}/artifacts/y.bin"
    created = w.c.post(f"{MPU}/create/{path}", json={"num_parts": 2}, headers=h).json()
    creds = created["credentials"]
    etags = _put_parts(w, creds[:1], [b"one"])
    miss = w.c.post(f"{MPU}/complete/{path}", json={"upload_id": created["upload_id"], "parts": [*etags, {"part_number": 2, "etag": "x"}]}, headers=h)
    assert miss.status_code == 400
    gap = w.c.post(f"{MPU}/complete/{path}", json={"upload_id": created["upload_id"], "parts": [{"part_number": 2, "etag": "x"}]}, headers=h)
    assert gap.status_code == 400
    wrong_path = w.c.post(f"{MPU}/complete/{eid}/{rid}/artifacts/z.bin", json={"upload_id": created["upload_id"], "parts": etags}, headers=h)
    assert wrong_path.status_code == 404
    # abort removes the session
    assert w.c.post(f"{MPU}/abort/{path}", json={"upload_id": created["upload_id"]}, headers=h).status_code == 200
    gone = w.c.post(f"{MPU}/complete/{path}", json={"upload_id": created["upload_id"], "parts": etags}, headers=h)
    assert gone.status_code == 404


def test_create_validates_count_and_access(w: World) -> None:
    h = _bearer_key(w)
    eid, rid = _run(w, h)
    path = f"{eid}/{rid}/artifacts/z.bin"
    for bad in (0, 10_001, "3", None):
        r = w.c.post(f"{MPU}/create/{path}", json={"num_parts": bad}, headers=h)
        assert r.status_code == 400 and r.json()["error_code"] == "INVALID_PARAMETER_VALUE", bad
    assert w.c.post(f"{MPU}/create/{path}", json={"num_parts": 1}).status_code == 401
    other_exp = f"{int(eid) + 99}" if eid.isdigit() else "nope"
    r = w.c.post(f"{MPU}/create/{other_exp}/{rid}/artifacts/z.bin", json={"num_parts": 1}, headers=h)
    assert r.status_code == 404
    r = w.c.post(f"{MPU}/create/{eid}/{rid}/artifacts", json={"num_parts": 1}, headers=h)  # names no file
    assert r.status_code == 400
