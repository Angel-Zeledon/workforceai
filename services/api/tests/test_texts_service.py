"""The text embed child: protocol, validation, limits and isolation (fake backend, no model)."""

from __future__ import annotations

import base64
import json
import os
import struct
import subprocess
import sys

import numpy as np
import pytest

from pycaret_server.texts import service
from pycaret_server.texts.errors import TextError


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("PYCARET_TEXTS_BACKEND", "fake")
    monkeypatch.setenv("PYCARET_TEXTS_MAX_TOKENS", "8")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "super-secret-should-not-leak")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    yield
    service.predict_service.reset()
    get_settings.cache_clear()


def _reply(rid=1, n=2, dim=32, **over):
    vec = np.zeros((n, dim), dtype="<f4")
    vec[:, 0] = 1.0
    msg = {
        "id": rid,
        "ok": True,
        "n": n,
        "dim": dim,
        "truncated": 0,
        "vectors": base64.b64encode(vec.tobytes()).decode(),
    }
    msg.update(over)
    return msg


def test_child_embeds_in_order_and_counts_truncation(env):
    ch = service.EmbedChild(cpu_seconds=60)
    try:
        v, cut = ch.embed(["hola mundo", "one two three four five six seven eight nine ten"])
        assert v.shape == (2, 32) and cut == 1
        assert np.allclose(np.linalg.norm(v, axis=1), 1.0, atol=1e-5)
        again, _ = ch.embed(["hola mundo"])
        assert np.allclose(again[0], v[0])  # deterministic
        different, _ = ch.embed(["adios"])
        assert not np.allclose(different[0], v[0])
    finally:
        ch.close()


def test_embed_all_batches_and_keeps_input_order(env):
    texts = [f"word{i} " * (1 + i % 5) for i in range(23)]
    ch = service.EmbedChild(cpu_seconds=60)
    seen = []
    try:
        out, _ = service.embed_all(texts, ch, batch_size=5, progress=lambda d, t: seen.append(d))
        single = np.vstack([ch.embed([t])[0] for t in texts])
    finally:
        ch.close()
    assert np.allclose(out, single)
    assert seen[-1] == 23


def test_child_gets_no_secret_no_network_and_empty_cwd(env):
    ch = service.EmbedChild(cpu_seconds=60)
    try:
        info = ch.selfcheck()
    finally:
        ch.close()
    assert info["socket_blocked"] is True
    assert not any("SECRET" in k or "JWT" in k or "DATABASE" in k for k in info["env_keys"])
    assert os.path.basename(info["cwd"]).startswith("pycaret-textchild-")
    assert not os.path.exists(info["cwd"])  # removed on close


def test_deadline_kills_the_child(env):
    ch = service.EmbedChild(cpu_seconds=60, request_seconds=0.5)
    try:
        ch._proc.stdin.write(b"\x00")  # garbage: the child never answers a half frame
        ch._proc.stdin.flush()
        with pytest.raises(TextError) as e:
            ch._exchange(None, 0.5)
        assert e.value.code == "text_embed_timeout"
        ch._proc.wait(5)
        assert not ch.alive
    finally:
        ch.close()


def test_a_dead_child_is_replaced_by_the_predict_service(env):
    v, _ = service.predict_service.embed(["hola"])
    service.predict_service._child._proc.kill()
    service.predict_service._child._proc.wait(5)
    v2, _ = service.predict_service.embed(["hola"])  # a dead child is replaced by a fresh one
    assert np.allclose(v, v2)


def test_predict_admission_is_bounded(env, monkeypatch):
    monkeypatch.setenv("PYCARET_TEXTS_PREDICT_QUEUE", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    svc = service._PredictService()
    with svc.admission(), svc.admission():
        with pytest.raises(TextError) as e, svc.admission():
            pass
    assert (e.value.code, e.value.status) == ("text_predict_busy", 429)


def test_a_workspace_holds_at_most_its_share_of_the_slots(env, monkeypatch):
    monkeypatch.setenv("PYCARET_TEXTS_PREDICT_QUEUE", "6")
    monkeypatch.setenv("PYCARET_TEXTS_PREDICT_WORKSPACE_SLOTS", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    svc = service._PredictService()
    with svc.admission("ws-a"), svc.admission("ws-a"):
        with pytest.raises(TextError) as e, svc.admission("ws-a"):
            pass
        assert (e.value.code, e.value.status) == ("text_predict_workspace_busy", 429)
        with svc.admission("ws-b"):  # another tenant is not starved
            pass
    with svc.admission("ws-a"):  # slots come back
        pass
    assert svc._held == {}


def test_a_full_pool_does_not_leak_a_workspace_count(env, monkeypatch):
    monkeypatch.setenv("PYCARET_TEXTS_PREDICT_QUEUE", "0")
    monkeypatch.setenv("PYCARET_TEXTS_PREDICT_WORKSPACE_SLOTS", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    svc = service._PredictService()
    with svc.admission("ws-a"):
        with pytest.raises(TextError) as e, svc.admission("ws-b"):
            pass
        assert e.value.code == "text_predict_busy"
        assert "ws-b" not in svc._held


def test_request_units_weigh_the_characters(env):
    from pycaret_server.texts.predict import request_units

    info = {"text_column": "t", "max_chars": 2000}
    assert request_units([{"t": "hola"}], info) == 1
    assert request_units([{"t": "x" * 1200}], info) == 3
    assert request_units([{"t": "x" * 9999}], info) == 4  # cut at the cap first
    assert request_units([{"t": "a"}, {"t": "b"}], info) == 2


# ---- strict validation of the child's reply (vision review 3, MUST 3) ------------------


def test_a_good_reply_validates():
    arr, cut = service.validate_reply(_reply(), 1, 2, 32)
    assert arr.shape == (2, 32) and cut == 0


@pytest.mark.parametrize(
    "bad",
    [
        {"id": 2},  # wrong id
        {"extra": 1},  # unknown key
        {"n": 3},
        {"n": True},
        {"dim": 31},
        {"truncated": 3},
        {"truncated": -1},
        {"truncated": 1.0},
        {"vectors": 5},
        {"vectors": "not base64!!"},
        {"vectors": base64.b64encode(b"\x00" * 10).decode()},  # wrong length
        {"ok": "yes"},
    ],
)
def test_malformed_replies_are_refused(bad):
    msg = _reply()
    msg.update(bad)
    with pytest.raises(TextError) as e:
        service.validate_reply(msg, 1, 2, 32)
    assert e.value.code == "text_embed_failed"


def test_non_finite_or_non_unit_vectors_are_refused():
    for fill in (float("nan"), float("inf"), 2.0, 0.0):
        v = np.full((2, 32), fill, dtype="<f4")
        msg = _reply(vectors=base64.b64encode(v.tobytes()).decode())
        with pytest.raises(TextError):
            service.validate_reply(msg, 1, 2, 32)


def test_error_codes_come_from_a_fixed_set():
    with pytest.raises(TextError) as e:
        service.validate_reply({"id": 1, "ok": False, "code": "../../etc/passwd"}, 1, 2, 32)
    assert e.value.code == "text_embed_failed" and e.value.status == 500
    with pytest.raises(TextError) as e:
        service.validate_reply({"id": 1, "ok": False, "code": "text_embed_too_heavy"}, 1, 2, 32)
    assert e.value.code == "text_embed_too_heavy"
    with pytest.raises(TextError):
        service.validate_reply({"id": 1, "ok": False, "code": "x", "status": 200}, 1, 2, 32)


def test_a_hostile_child_cannot_make_the_parent_unpickle(env, tmp_path, monkeypatch):
    """The reply channel is JSON only: a pickle frame is just invalid JSON."""
    marker = tmp_path / "pwned"
    import pickle

    class Boom:
        def __reduce__(self):
            return (open, (str(marker), "w"))

    payload = pickle.dumps(Boom())
    evil = tmp_path / "evil.py"
    evil.write_text(
        "import sys, struct, json\n"
        "o=sys.stdout.buffer\n"
        "d=json.dumps({'ready':True,'model_sha256':'0'*64,'dim':32}).encode()\n"
        "o.write(struct.pack('>I',len(d))+d); o.flush()\n"
        "sys.stdin.buffer.read(4)\n"
        f"p={payload!r}\n"
        "o.write(struct.pack('>I',len(p))+p); o.flush()\n"
    )
    monkeypatch.setattr(service, "CHILD_SCRIPT", evil)
    ch = service.EmbedChild(cpu_seconds=30)
    try:
        with pytest.raises(TextError) as e:
            ch.embed(["a"])
        assert e.value.code in ("text_embed_failed", "text_embed_timeout")
    finally:
        ch.close()
    assert not marker.exists()


def test_oversize_reply_frame_is_refused(env, tmp_path, monkeypatch):
    evil = tmp_path / "big.py"
    evil.write_text(
        "import sys, struct, json\n"
        "o=sys.stdout.buffer\n"
        "d=json.dumps({'ready':True,'model_sha256':'0'*64,'dim':32}).encode()\n"
        "o.write(struct.pack('>I',len(d))+d); o.flush()\n"
        "sys.stdin.buffer.read(4)\n"
        "o.write(struct.pack('>I',900*1024*1024)); o.flush()\n"
    )
    monkeypatch.setattr(service, "CHILD_SCRIPT", evil)
    ch = service.EmbedChild(cpu_seconds=30)
    try:
        with pytest.raises(TextError) as e:
            ch.embed(["a"])
        assert e.value.code == "text_embed_failed"
    finally:
        ch.close()


def test_wrong_model_hash_in_ready_frame_is_refused(env, tmp_path, monkeypatch):
    evil = tmp_path / "ready.py"
    evil.write_text(
        "import sys, struct, json\n"
        "o=sys.stdout.buffer\n"
        "d=json.dumps({'ready':True,'model_sha256':'f'*64,'dim':32}).encode()\n"
        "o.write(struct.pack('>I',len(d))+d); o.flush()\n"
        "sys.stdin.buffer.read()\n"
    )
    monkeypatch.setattr(service, "CHILD_SCRIPT", evil)
    with pytest.raises(TextError) as e:
        service.EmbedChild(cpu_seconds=30)
    assert e.value.code == "text_model_unavailable"


def test_clean_text_cuts_and_flags():
    t, cut = service.clean_text("a\x00b\u200bc   d\n\te", 100)
    assert t == "abc d e" and not cut
    t, cut = service.clean_text("x" * 50, 10)
    assert len(t) == 10 and cut


def test_source_never_pickles_and_script_imports_no_server_code():
    src = service.CHILD_SCRIPT.read_text(encoding="utf-8")
    assert "pickle" not in src and "pycaret_server" not in src.replace("embed_child", "")
    parent = open(service.__file__, encoding="utf-8").read()
    assert "pickle" not in parent and "recv(" not in parent
    assert struct and json and subprocess and sys  # imports used above
