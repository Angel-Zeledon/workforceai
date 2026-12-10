"""Notebook servers, pure parts: sizes, container hardening, tickets, tunnel frames, notebook JSON helpers."""

from __future__ import annotations

import asyncio
import json
import time

import pytest

from pycaret_server.notebooks import content as nbc
from pycaret_server.notebooks import pipeline_step, runtime as rt, sizes, tickets, tunnel


@pytest.fixture(autouse=True)
def _jwt(monkeypatch):
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# ------------------------------------------------------------------ sizes


def test_default_catalogue_has_cpu_ram_and_gpu_sizes() -> None:
    cat = sizes.catalogue()
    assert {"small", "medium", "large", "xlarge", "gpu-small"} <= set(cat)
    assert cat["gpu-small"].gpu == 1 and cat["small"].gpu == 0
    assert cat["medium"].cpu == 2 and cat["medium"].memory_mb == 4096


def test_catalogue_override_adds_and_ignores_bad_entries() -> None:
    raw = json.dumps(
        {
            "tiny": {"cpu": 0.5, "memory_mb": 512, "label": "Tiny"},
            "Bad Name": {"cpu": 1, "memory_mb": 1024},
            "huge": {"cpu": 9999, "memory_mb": 1024},
            "nogpu": {"cpu": "x", "memory_mb": 1024},
        }
    )
    cat = sizes.catalogue(raw)
    assert "tiny" in cat and cat["tiny"].label == "Tiny"
    assert not {"Bad Name", "huge", "nogpu"} & set(cat)
    assert "small" in cat  # defaults stay
    assert sizes.catalogue("not json").keys() == sizes.catalogue().keys()
    assert sizes.catalogue("[1, 2]").keys() == sizes.catalogue().keys()


def test_unavailable_reason_checks_plan_then_agent() -> None:
    large, gpu = sizes.catalogue()["large"], sizes.catalogue()["gpu-small"]
    assert sizes.unavailable_reason(large) is None
    assert sizes.unavailable_reason(large, max_cpu=2) == "plan_cpu"
    assert sizes.unavailable_reason(large, max_memory_mb=4096) == "plan_memory"
    assert sizes.unavailable_reason(gpu, allow_gpu=False) == "plan_gpu"
    assert sizes.unavailable_reason(large, agent_info={"cpu_count": 2, "ram_gb": 64}) == "agent_cpu"
    assert sizes.unavailable_reason(large, agent_info={"cpu_count": 16, "ram_gb": 8}) == "agent_memory"
    assert sizes.unavailable_reason(gpu, agent_info={"cpu_count": 16, "ram_gb": 64, "gpus": []}) == "agent_gpu"
    assert (
        sizes.unavailable_reason(gpu, agent_info={"cpu_count": 16, "ram_gb": 64, "gpus": [{"name": "A10"}]}) is None
    )
    # An agent that did not report hardware is not a reason to refuse.
    assert sizes.unavailable_reason(large, agent_info={}) is None


# ------------------------------------------------------------------ container hardening


def _spec(**kw) -> rt.ServerSpec:
    base = dict(
        server_id="11111111-2222-3333-4444-555555555555",
        image="mymlflow/notebook-server:latest",
        flavor="jupyterlab",
        cpu=2,
        memory_mb=4096,
        gpu=0,
        home_volume=rt.home_volume_name("ws-1", "user-1"),
        env={"JUPYTER_TOKEN": "s3cret", "MLFLOW_ES_API_KEY": "pck_secret"},
    )
    base.update(kw)
    return rt.ServerSpec(**base)


def test_container_args_are_hardened_and_carry_no_secret_values() -> None:
    args = rt.build_container_args(_spec())
    joined = " ".join(args)
    assert "--cap-drop ALL" in joined and "no-new-privileges" in joined
    assert "--user 1000:100" in joined
    assert "--memory 4096m" in joined and "--cpus 2" in joined
    assert "127.0.0.1::8888" in joined  # published on loopback only
    assert "0.0.0.0" not in joined
    assert "--privileged" not in joined and "docker.sock" not in joined
    assert "--gpus" not in joined
    # Secrets are passed by NAME, never by value.
    assert "s3cret" not in joined and "pck_secret" not in joined
    assert args.count("--env") == 2 and "JUPYTER_TOKEN" in args
    # The only mount is the user's own named volume.
    mounts = [args[i + 1] for i, a in enumerate(args) if a == "--mount"]
    assert mounts == [f"type=volume,source={rt.home_volume_name('ws-1', 'user-1')},target=/home/jovyan"]
    assert args[-1] == "mymlflow/notebook-server:latest"


def test_gpu_and_network_are_added_only_when_asked() -> None:
    args = rt.build_container_args(_spec(gpu=1, network="mlfes-nb"))
    assert args[args.index("--gpus") + 1] == "1"
    assert args[args.index("--network") + 1] == "mlfes-nb"


@pytest.mark.parametrize(
    "bad",
    [
        {"image": "-v/:/host busybox"},
        {"image": "img with space"},
        {"home_volume": "../etc"},
        {"cpu": 0},
        {"memory_mb": 64},
        {"env": {"lower": "x"}},
        {"network": "a b"},
    ],
)
def test_container_args_refuse_unsafe_input(bad) -> None:
    with pytest.raises(rt.RuntimeError_):
        rt.build_container_args(_spec(**bad))


def test_home_volume_is_per_workspace_and_user() -> None:
    a = rt.home_volume_name("ws-1", "user-1")
    assert a == rt.home_volume_name("ws-1", "user-1")
    assert a != rt.home_volume_name("ws-1", "user-2")
    assert a != rt.home_volume_name("ws-2", "user-1")
    assert rt.base_url_for("abc") == "/api/v1/notebook-servers/abc/proxy/"


def test_user_env_is_filtered() -> None:
    env = rt.clean_user_env(
        {
            "USER_FOO": "bar",
            "MLFLOW_ES_API_KEY": "evil",
            "JUPYTER_TOKEN": "evil",
            "PATH": "/x",
            "USER_BAD": "a\nb",
            "USER_LONG": "x" * 600,
            "USER_OBJ": {"a": 1},
            "lower": "x",
        }
    )
    assert env == {"USER_FOO": "bar"}
    many = {f"USER_{i}": "1" for i in range(100)}
    assert len(rt.clean_user_env(many)) == 20


def test_kubernetes_manifests_have_no_privilege_and_use_secret_refs() -> None:
    pvc, pod, policy = rt.kubernetes_manifests(_spec(gpu=1))
    assert pvc["kind"] == "PersistentVolumeClaim" and pod["kind"] == "Pod" and policy["kind"] == "NetworkPolicy"
    c = pod["spec"]["containers"][0]
    assert c["securityContext"]["allowPrivilegeEscalation"] is False
    assert pod["spec"]["securityContext"]["runAsNonRoot"] is True
    assert pod["spec"]["automountServiceAccountToken"] is False
    assert c["resources"]["limits"]["nvidia.com/gpu"] == "1"
    assert all("secretKeyRef" in e["valueFrom"] for e in c["env"])
    assert "s3cret" not in json.dumps([pvc, pod, policy])


def test_job_args_have_one_bind_mount_and_papermill() -> None:
    args = rt.build_job_args(
        image="img:1", workdir="/tmp/x", cpu=2, memory_mb=2048, env_names=["MLFLOW_ES_API_KEY"],
        kernel="python3", timeout_seconds=600, name="mlfes-nbjob-1",
    )
    assert args[0] == "run" and "--rm" in args and "--cap-drop" in args
    assert [a for a in args if a.startswith("type=bind")] == ["type=bind,source=/tmp/x,target=/work"]
    i = args.index("papermill")
    assert args[i : i + 3] == ["papermill", "/work/in.ipynb", "/work/out.ipynb"]
    assert "600" in args
    with pytest.raises(rt.RuntimeError_):
        rt.build_job_args(
            image="img:1", workdir="/tmp/x", cpu=1, memory_mb=512, env_names=[], kernel="py thon",
            timeout_seconds=1, name="n",
        )


class _Done:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def test_docker_launcher_start_stop_and_alive() -> None:
    calls: list[list[str]] = []

    def runner(argv, env, input_text=None, timeout=120):
        calls.append(argv)
        if argv[1] == "run":
            assert "JUPYTER_TOKEN" in env  # values reach the process through its environment
            return _Done(0, "abc123def456\n")
        if argv[1] == "port":
            return _Done(0, "127.0.0.1:49153\n")
        if argv[1] == "inspect":
            return _Done(0, "true\n")
        return _Done(0)

    d = rt.DockerLauncher(runner)
    info = d.start(_spec())
    assert info == {"handle": "abc123def456", "upstream": "127.0.0.1:49153"}
    assert d.is_alive("abc123def456") is True
    d.stop("abc123def456")
    assert [c[1] for c in calls[-2:]] == ["stop", "rm"]
    with pytest.raises(rt.RuntimeError_):
        d.stop("bad handle; rm -rf /")
    assert d.is_alive("bad handle") is False


def test_docker_launcher_reports_failures() -> None:
    d = rt.DockerLauncher(lambda argv, env, input_text=None, timeout=120: _Done(125, "", "no such image"))
    with pytest.raises(rt.RuntimeError_, match="no such image"):
        d.start(_spec())


def test_write_file_only_inside_home() -> None:
    seen = {}

    def runner(argv, env, input_text=None, timeout=120):
        seen["argv"], seen["input"] = argv, input_text
        return _Done(0)

    d = rt.DockerLauncher(runner)
    d.write_file("abc123", "/home/jovyan/.config/mymlflow/credentials.json", '{"api_key": "k"}')
    assert seen["input"] == '{"api_key": "k"}' and "exec" in seen["argv"]
    for bad in ("/etc/passwd", "/home/jovyan/../etc/x", "/home/jovyan/a b"):
        with pytest.raises(rt.RuntimeError_):
            d.write_file("abc123", bad, "x")


# ------------------------------------------------------------------ tickets


def test_ticket_roundtrip_and_binding() -> None:
    t = tickets.make_ticket("srv-1", "user-1", tickets.PROXY, 60)
    assert tickets.verify_ticket(t, "srv-1", tickets.PROXY) == "user-1"
    assert tickets.verify_ticket(t, "srv-2", tickets.PROXY) is None  # another server
    assert tickets.verify_ticket(t, "srv-1", tickets.ENTER) is None  # another purpose
    assert tickets.verify_ticket(None, "srv-1", tickets.PROXY) is None
    assert tickets.verify_ticket("garbage", "srv-1", tickets.PROXY) is None
    assert tickets.verify_ticket("a.b", "srv-1", tickets.PROXY) is None


def test_ticket_expires_and_tampering_fails() -> None:
    t = tickets.make_ticket("srv-1", "user-1", tickets.ENTER, 60, now=time.time() - 120)
    assert tickets.verify_ticket(t, "srv-1", tickets.ENTER) is None
    good = tickets.make_ticket("srv-1", "user-1", tickets.ENTER, 60)
    body, _, sig = good.partition(".")
    forged = tickets.make_ticket("srv-1", "attacker", tickets.ENTER, 60).split(".")[0] + "." + sig
    assert tickets.verify_ticket(forged, "srv-1", tickets.ENTER) is None
    assert tickets.verify_ticket(body + "." + sig[:-2] + "AA", "srv-1", tickets.ENTER) is None
    assert tickets.verify_ticket("x" * 600, "srv-1", tickets.ENTER) is None


def test_ticket_is_bound_to_the_jwt_secret(monkeypatch) -> None:
    t = tickets.make_ticket("srv-1", "user-1", tickets.PROXY, 60)
    monkeypatch.setenv("PYCARET_JWT_SECRET", "another-secret-another-secret-123456")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    assert tickets.verify_ticket(t, "srv-1", tickets.PROXY) is None


def test_cookie_name_is_per_server() -> None:
    assert tickets.cookie_name("aaaa-bbbb") != tickets.cookie_name("aaaa-cccc")
    assert tickets.cookie_name("aaaa-bbbb").startswith("mlfes_nb_")


# ------------------------------------------------------------------ tunnel


def test_forward_headers_drop_platform_credentials() -> None:
    out = tunnel.forward_headers(
        [("Authorization", "Bearer x"), ("Cookie", "a=b"), ("X-API-Key", "k"), ("Accept", "*/*"), ("Host", "h"),
         ("Upgrade", "websocket")]
    )
    assert out == [["Accept", "*/*"]]
    resp = tunnel.clean_response_headers(
        [["Content-Type", "x"], ["Server", "tornado"], ["X-Frame-Options", "DENY"], ["Set-Cookie", "a=b"],
         ["Bad", "a\r\nInjected: 1"]]
    )
    assert resp == [("Content-Type", "x"), ("Set-Cookie", "a=b")]


def _run(coro):
    return asyncio.run(coro)


def test_http_request_response_roundtrip_with_extra_header() -> None:
    sent: list[dict] = []

    async def go():
        async def send(f):
            sent.append(f)

        conn = tunnel.TunnelConnection("s", send, timeout=2)

        async def agent():
            await asyncio.sleep(0.02)
            f = sent[0]
            conn.deliver({"t": "res", "id": f["id"], "status": 201, "headers": [["x-a", "1"], ["server", "z"]]})
            conn.deliver({"t": "chunk", "id": f["id"], "data": tunnel.b64(b"he")})
            conn.deliver({"t": "chunk", "id": f["id"], "data": tunnel.b64(b"llo")})
            conn.deliver({"t": "end", "id": f["id"]})

        task = asyncio.create_task(agent())
        r = await conn.http(
            "POST", "/p", "q=1", [("cookie", "x"), ("accept", "a")], b"body", extra_headers=[("Authorization", "token t")]
        )
        body = b"".join([c async for c in r.body()])
        await task
        return r, body, conn

    r, body, conn = _run(go())
    assert r.status == 201 and r.headers == [("x-a", "1")] and body == b"hello"
    frame = sent[0]
    assert frame["t"] == "req" and frame["path"] == "/p" and frame["query"] == "q=1"
    assert tunnel.unb64(frame["body"]) == b"body"
    assert ["Authorization", "token t"] in frame["headers"] and ["cookie", "x"] not in frame["headers"]
    assert conn.open_streams == 0  # the stream is released once the body is read


def test_error_frame_and_closed_tunnel_raise() -> None:
    async def go():
        sent = []

        async def send(f):
            sent.append(f)

        conn = tunnel.TunnelConnection("s", send, timeout=2)

        async def agent():
            await asyncio.sleep(0.02)
            conn.deliver({"t": "err", "id": sent[0]["id"], "message": "boom"})

        asyncio.create_task(agent())
        with pytest.raises(tunnel.TunnelError, match="boom"):
            await conn.http("GET", "/", "", [], None)
        conn.close()
        with pytest.raises(tunnel.TunnelError):
            await conn.http("GET", "/", "", [], None)

    _run(go())


def test_timeout_when_the_server_does_not_answer() -> None:
    async def go():
        async def send(f):
            pass

        conn = tunnel.TunnelConnection("s", send, timeout=0.05)
        with pytest.raises(tunnel.TunnelError, match="too long"):
            await conn.http("GET", "/", "", [], None)
        assert conn.open_streams == 0

    _run(go())


def test_stream_limit_is_enforced() -> None:
    async def go():
        async def send(f):
            pass

        conn = tunnel.TunnelConnection("s", send, max_streams=2, timeout=0.05)
        t1 = asyncio.create_task(conn.http("GET", "/a", "", [], None))
        t2 = asyncio.create_task(conn.http("GET", "/b", "", [], None))
        await asyncio.sleep(0.01)
        with pytest.raises(tunnel.TunnelError, match="too many"):
            await conn.http("GET", "/c", "", [], None)
        for t in (t1, t2):
            with pytest.raises(tunnel.TunnelError):
                await t

    _run(go())


def test_websocket_relay_through_the_tunnel() -> None:
    async def go():
        sent: list[dict] = []

        async def send(f):
            sent.append(f)

        conn = tunnel.TunnelConnection("s", send, timeout=2)

        async def agent():
            await asyncio.sleep(0.02)
            sid = sent[0]["id"]
            conn.deliver({"t": "ws_ok", "id": sid, "subprotocol": "v1"})
            conn.deliver({"t": "ws_msg", "id": sid, "text": "hello"})
            conn.deliver({"t": "ws_close", "id": sid, "code": 1000})

        asyncio.create_task(agent())
        ws = await conn.open_ws("/ws", "a=1", [("origin", "o")], ["v1"], extra_headers=[("Authorization", "token t")])
        assert ws.subprotocol == "v1"
        await ws.send_text("ping")
        await ws.send_bytes(b"\x00\x01")
        first = await ws.recv(1)
        last = await ws.recv(1)
        await ws.close()
        return sent, first, last, ws

    sent, first, last, ws = _run(go())
    assert sent[0]["t"] == "ws_open" and ["Authorization", "token t"] in sent[0]["headers"]
    assert sent[1] == {"t": "ws_msg", "id": sent[0]["id"], "text": "ping"}
    assert tunnel.unb64(sent[2]["data"]) == b"\x00\x01"
    assert first["text"] == "hello" and last["t"] == "ws_close" and ws.closed


def test_ws_refused_by_the_server_raises() -> None:
    async def go():
        sent = []

        async def send(f):
            sent.append(f)

        conn = tunnel.TunnelConnection("s", send, timeout=2)

        async def agent():
            await asyncio.sleep(0.02)
            conn.deliver({"t": "err", "id": sent[0]["id"], "message": "403"})

        asyncio.create_task(agent())
        with pytest.raises(tunnel.TunnelError):
            await conn.open_ws("/ws", "", [], [])

    _run(go())


def test_broker_replaces_and_unregisters() -> None:
    async def noop(f):
        pass

    b = tunnel.TunnelBroker()
    c1, c2 = tunnel.TunnelConnection("s", noop), tunnel.TunnelConnection("s", noop)
    b.register(c1)
    assert b.connected("s") and b.get("s") is c1
    b.register(c2)
    assert c1.closed and b.get("s") is c2
    b.unregister(c1)  # a stale connection cannot remove the new one
    assert b.get("s") is c2
    b.unregister(c2)
    assert not b.connected("s")
    b.register(tunnel.TunnelConnection("t", noop))
    b.reset()
    assert not b.connected("t")


def test_deliver_ignores_unknown_streams_and_full_queues() -> None:
    async def go():
        async def noop(f):
            pass

        conn = tunnel.TunnelConnection("s", noop, timeout=0.05)
        conn.deliver({"t": "chunk", "id": "nope"})
        conn.deliver({"t": "chunk"})
        s = conn._open()
        for _ in range(300):
            conn.deliver({"t": "chunk", "id": s.id})
        assert conn.open_streams == 0  # a stream whose reader is stuck is dropped, not buffered forever

    _run(go())


# ------------------------------------------------------------------ notebook JSON helpers

NB = {
    "nbformat": 4,
    "nbformat_minor": 5,
    "metadata": {},
    "cells": [
        {"cell_type": "markdown", "metadata": {}, "source": ["# Title\n", "text"]},
        {
            "cell_type": "code", "execution_count": 3, "metadata": {"tags": ["parameters"]}, "outputs": [],
            "source": ["alpha = 0.5\n", "name = 'x'\n", "flag = True\n", "items = [1, 2]\n", "nothing = None\n",
                       "cfg = {'a': 1}\n", "n: int = 4\n", "computed = alpha * 2\n"],
        },
        {
            "cell_type": "code", "execution_count": 4, "metadata": {},
            "outputs": [{"output_type": "stream", "text": "x"}, {"output_type": "error", "ename": "E"}],
            "source": ["%matplotlib inline\n", "!ls\n", "print(alpha)\n"],
        },
    ],
}


def test_parameter_schema_reads_literals_only() -> None:
    schema = nbc.parameter_schema(NB)
    assert schema["alpha"] == {"type": "number", "default": 0.5}
    assert schema["name"] == {"type": "string", "default": "x"}
    assert schema["flag"]["type"] == "boolean"
    assert schema["items"] == {"type": "array", "default": [1, 2]}
    assert schema["nothing"] == {"type": "null", "default": None}
    assert schema["cfg"]["type"] == "object"
    assert schema["n"] == {"type": "integer", "default": 4}
    assert "computed" not in schema  # not a literal
    assert nbc.parameter_schema({"cells": []}) == {}


def test_inject_parameters_adds_a_cell_after_the_parameters_cell() -> None:
    out = nbc.inject_parameters(NB, {"alpha": 2.5, "name": 'a"b\n', "items": [1, None, True], "cfg": {"k": "v"}})
    cells = out["cells"]
    assert cells[2]["metadata"]["tags"] == ["injected-parameters"] and len(cells) == len(NB["cells"]) + 1
    src = "".join(cells[2]["source"])
    ns: dict = {}
    exec(src, {}, ns)  # the injected cell is valid Python that rebuilds the values
    assert ns["alpha"] == 2.5 and ns["name"] == 'a"b\n' and ns["items"] == [1, None, True] and ns["cfg"] == {"k": "v"}
    assert len(NB["cells"]) == 3  # the input is not modified


def test_inject_is_idempotent_and_handles_no_parameters_cell() -> None:
    once = nbc.inject_parameters(NB, {"alpha": 1})
    twice = nbc.inject_parameters(once, {"alpha": 2})
    assert sum("injected-parameters" in c.get("metadata", {}).get("tags", []) for c in twice["cells"]) == 1
    assert "alpha = 2" in "".join(twice["cells"][2]["source"])
    plain = {"nbformat": 4, "cells": [{"cell_type": "code", "metadata": {}, "source": "print(1)", "outputs": []}]}
    assert nbc.inject_parameters(plain, {"x": 1})["cells"][0]["metadata"]["tags"] == ["injected-parameters"]
    assert nbc.inject_parameters(once, {})["cells"] == NB["cells"]


@pytest.mark.parametrize(
    "params",
    [
        {"1bad": 1}, {"class": 1}, {"a b": 1}, {"x": float("nan")}, {"x": object()}, {"x": {1: 2}},
        {"x": [[[[[[[[1]]]]]]]]}, {"x": "a" * 70_000}, ["not", "a", "dict"],
    ],
)
def test_bad_parameters_are_refused(params) -> None:
    with pytest.raises(nbc.NotebookContentError):
        nbc.inject_parameters(NB, params)  # type: ignore[arg-type]


def test_a_string_parameter_cannot_break_out_of_its_literal() -> None:
    evil = '"; __import__("os").system("x"); "'
    out = nbc.inject_parameters(NB, {"name": evil})
    src = "".join(out["cells"][2]["source"])
    ns: dict = {}
    exec(src, {"__import__": None}, ns)  # would raise if the payload ran as code
    assert ns["name"] == evil


def test_strip_outputs_and_error_cells() -> None:
    assert nbc.count_error_cells(NB) == 1
    stripped = nbc.strip_outputs(NB)
    assert nbc.count_error_cells(stripped) == 0
    assert all(c.get("outputs", []) == [] and c.get("execution_count") is None
               for c in stripped["cells"] if c["cell_type"] == "code")
    assert NB["cells"][2]["outputs"]  # copy, not in place


def test_script_export_comments_magics_and_markdown() -> None:
    py = nbc.to_script(nbc.inject_parameters(NB, {"alpha": 1}))
    assert "# # Title" in py and "# %matplotlib inline" in py and "# !ls" in py
    assert "print(alpha)" in py and "injected" not in py.lower().replace("# exported", "")
    compile(py, "nb.py", "exec")


def test_diff_reports_added_removed_changed_cells() -> None:
    a = {"nbformat": 4, "cells": [
        {"cell_type": "code", "source": "a = 1"}, {"cell_type": "code", "source": "b = 2"},
        {"cell_type": "markdown", "source": "doc"}]}
    b = {"nbformat": 4, "cells": [
        {"cell_type": "code", "source": "a = 1"}, {"cell_type": "code", "source": "b = 3"},
        {"cell_type": "code", "source": "c = 4"}]}
    ops = {(c["op"], c["index"]) for c in nbc.diff(a, b)}
    assert ("changed", 1) in ops
    changed = next(c for c in nbc.diff(a, b) if c["op"] == "changed" and c["index"] == 1)
    assert "-b = 2" in changed["diff"] and "+b = 3" in changed["diff"]
    assert nbc.diff(a, a) == []
    assert {c["op"] for c in nbc.diff({"cells": []}, a)} == {"added"}
    assert {c["op"] for c in nbc.diff(a, {"cells": []})} == {"removed"}


def test_validate_rejects_non_notebooks() -> None:
    for bad in (None, [], {"cells": []}, {"nbformat": 4, "cells": "x"}, {"nbformat": 4, "cells": [1]},
                {"nbformat": 4, "cells": [{"cell_type": "weird"}]}):
        with pytest.raises(nbc.NotebookContentError):
            nbc.validate(bad)
    assert nbc.validate(NB) is NB


def test_sha256_is_stable_for_equal_content() -> None:
    b1, d1 = nbc.sha256_of(NB)
    b2, d2 = nbc.sha256_of(json.loads(json.dumps(NB)))
    assert (b1, d1) == (b2, d2) and len(d1) == 64


def test_pipeline_step_description() -> None:
    step = pipeline_step.build_step(notebook_id="nb-1", name="train", version=3, content=NB, kernel="python3")
    assert step["kind"] == "notebook" and step["notebook_id"] == "nb-1" and step["version"] == 3
    assert step["runner"] == "pycaret_server.notebooks.jobs.submit_run"
    assert step["parameters"]["alpha"]["default"] == 0.5
    assert step["inputs"]["parameters"]["name"] == "x"
    assert step["code_cells"] == 2 and step["resources"] == {"runs_on": "compute_agent"}
    json.dumps(step)


def test_device_user_codes_are_short_and_unambiguous() -> None:
    from pycaret_server.api import device_auth as d

    for _ in range(50):
        code = d.new_user_code()
        assert len(code) == 9 and code[4] == "-"
        assert not set("01OIL") & set(code.replace("-", ""))
    assert d.normalise_user_code("abcd efgh") == "ABCD-EFGH"
    assert d.normalise_user_code("abcdefgh") == "ABCD-EFGH"
