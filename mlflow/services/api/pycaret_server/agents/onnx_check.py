"""Verify an ONNX graph an agent uploaded, in an isolated child process.

ONNX is a graph of standard operators, not code, but the parsers are native code
reading attacker-controlled bytes, so the check never runs in the API process and
never on a request thread (``service.schedule_onnx_verification`` queues it, a
bounded pool runs it). What the child gets and does not get:

* a fresh ``python -I`` interpreter with a scrubbed environment (``PATH`` only,
  proxies disabled, ``HOME``/``TMPDIR`` pointing at its own directory);
* its own private directory (``mkdtemp``, mode 0700) that holds only a copy of the
  file; ``cwd`` is that directory, so a relative external-data path can reach nothing
  else. The child refuses external tensor data anywhere in the model (graph, sparse
  and attribute tensors, subgraphs) and any model with functions;
* POSIX resource limits set by the child's first lines (CPU seconds, address space,
  file size written, open files, no core dumps), not by ``preexec_fn`` (unsafe in a
  threaded server). ``RLIMIT_NPROC`` is deliberately left alone: it counts every
  thread of the server's uid, so a low value would break the child's own threads;
* no network when the host allows it: the child is started under ``unshare --net``
  if that works for this user (checked once). In a container without that privilege
  there is no OS-level network block; the child has no code path that opens a socket
  and gets no proxy settings (documented in docs/compute-agents);
* a wall clock timeout that kills the whole process group, no stdout/stderr pipes
  (it writes one small JSON file that the parent reads, capped);
* NOT available inside a normal container: a different uid or a chroot. The child
  runs as the server's uid and could read what that uid can read (``/data``). That
  is why the verdict is only advisory and why nothing the child sees ever flows back
  except one of four status words and a fixed sentence.

The result status is ``verified`` | ``rejected`` | ``unverified`` (``onnx`` or
``onnxruntime`` not installed here: nothing was checked, so nothing is trusted).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from pycaret_server.config import get_settings

ALLOWED_DOMAINS = ("", "ai.onnx", "ai.onnx.ml")


def verify_mode() -> str:
    """``off`` | ``sandbox`` | ``local``: how (whether) this server checks agents' ONNX files.

    ``sandbox``: the separate no-secrets service (``onnx_sandbox.client``). ``local``: the
    in-process child below, development only (in production it resolves to ``off``). Production
    is ``off`` until the operator sets the sandbox URL and ``PYCARET_AGENT_ONNX_VERIFY``.
    """
    from pycaret_server.onnx_sandbox.routing import agent_backend

    return agent_backend(get_settings())


#: Fixed sentences the UI shows; nothing from the child's own text is ever passed on.
DETAILS = {
    "verified": "",
    "rejected": "This file is not a model graph mymlflow accepts.",
    "unverified": "This server could not check the file.",
    "skipped": "Too many files were waiting to be checked, so this one was not checked.",
}

_CHILD = r"""
import json, sys
tmp, allowed, cpu, mem = sys.argv[1], set(json.loads(sys.argv[2])), int(sys.argv[3]), int(sys.argv[4])
try:
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 5))
    resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1_000_000, 1_000_000))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
except ImportError:  # Windows: no rlimits; the timeout still applies
    pass
try:
    import os
    os.nice(10)  # never compete with the API for the CPU
except (ImportError, AttributeError, OSError):
    pass

def out(status, code=""):
    with open(tmp + "/result.json", "w") as fh:
        fh.write(json.dumps({"status": status, "code": code}))
    sys.exit(0)

try:
    import onnx
    import onnxruntime as ort
except ImportError:
    out("unverified", "missing")

def graphs(g):
    yield g
    for n in g.node:
        for a in n.attribute:
            if a.HasField("g"):
                yield from graphs(a.g)
            for sub in a.graphs:
                yield from graphs(sub)

def tensors(g):
    for sub in graphs(g):
        yield from sub.initializer
        for st in sub.sparse_initializer:
            yield st.values
            yield st.indices
        for n in sub.node:
            for a in n.attribute:
                if a.HasField("t"):
                    yield a.t
                yield from a.tensors
                if a.HasField("sparse_tensor"):
                    yield a.sparse_tensor.values
                    yield a.sparse_tensor.indices
                for st in a.sparse_tensors:
                    yield st.values
                    yield st.indices

try:
    model = onnx.load(tmp + "/model.onnx", load_external_data=False)
    if len(model.functions) > 0:
        out("rejected", "functions")
    for imp in model.opset_import:
        if imp.domain not in allowed:
            out("rejected", "domain")
    for sub in graphs(model.graph):
        for n in sub.node:
            if n.domain not in allowed:
                out("rejected", "domain")
    for t in tensors(model.graph):
        if t.data_location == onnx.TensorProto.EXTERNAL or len(t.external_data) > 0:
            out("rejected", "external")
    onnx.checker.check_model(model)
    so = ort.SessionOptions()
    so.intra_op_num_threads = 1
    so.inter_op_num_threads = 1
    ort.InferenceSession(tmp + "/model.onnx", sess_options=so, providers=["CPUExecutionProvider"])
except SystemExit:
    raise
except BaseException:
    out("rejected", "invalid")
out("verified")
"""


@dataclass(frozen=True)
class OnnxVerdict:
    status: str
    detail: str = ""


@lru_cache(maxsize=1)
def network_isolation_prefix() -> tuple[str, ...]:
    """``("unshare", "--net")`` when this host lets the server's user do that, else ``()``."""
    exe = shutil.which("unshare")
    if exe is None or os.name != "posix":
        return ()
    try:
        r = subprocess.run(  # noqa: S603
            [exe, "--net", "true"], capture_output=True, timeout=5, check=False
        )
    except Exception:  # noqa: BLE001
        return ()
    return (exe, "--net") if r.returncode == 0 else ()


def _scratch_root() -> str | None:
    """A private place inside the artifact directory (not the shared system temp)."""
    root = get_settings().artifact_dir / "agent-tmp"
    try:
        root.mkdir(parents=True, exist_ok=True)
        return str(root)
    except OSError:
        return None


#: Coded errors that mean "the sandbox could not be asked", not "the file is bad".
_TRANSPORT_CODES = frozenset(
    {
        "onnx_sandbox_unavailable",
        "onnx_sandbox_off",
        "onnx_sandbox_busy",
        "onnx_sandbox_timeout",
        "onnx_sandbox_misconfigured",
        "onnx_user_busy",
    }
)


def verify_via_sandbox(path: str) -> OnnxVerdict:
    """Ask the ONNX sandbox service about the file at ``path``; never raises."""
    from pycaret_server.errors import ApiError
    from pycaret_server.onnx_sandbox.client import get_client

    try:
        size = os.path.getsize(path)
        if size > get_settings().onnx_sandbox_max_file_bytes:
            return OnnxVerdict("rejected", DETAILS["rejected"])
        with open(path, "rb") as fh:
            data = fh.read()
        verdict = get_client().verify(data)
    except ApiError as exc:
        status = "unverified" if exc.code in _TRANSPORT_CODES else "rejected"
        return OnnxVerdict(status, DETAILS[status])
    except Exception:  # noqa: BLE001
        return OnnxVerdict("unverified", DETAILS["unverified"])
    status = "verified" if verdict.ok else "rejected"
    return OnnxVerdict(status, DETAILS[status])


def verify_onnx_file(path: str) -> OnnxVerdict:
    """Check the ONNX file at ``path``: in the sandbox service, else in an isolated child; never raises."""
    if verify_mode() == "sandbox":
        return verify_via_sandbox(path)
    s = get_settings()
    timeout = s.agent_onnx_check_timeout_seconds
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONIOENCODING": "utf-8",
        "no_proxy": "*",
        "NO_PROXY": "*",
    }
    if os.name == "nt":  # pragma: no cover - the interpreter needs this to start
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "")
    work = tempfile.mkdtemp(prefix="onnx-check-", dir=_scratch_root())
    try:
        os.chmod(work, 0o700)
        shutil.copyfile(path, Path(work) / "model.onnx")
        env.update({"HOME": work, "TMPDIR": work, "TEMP": work, "TMP": work})
        argv = [
            *network_isolation_prefix(),
            sys.executable,
            "-I",
            "-c",
            _CHILD,
            work,
            json.dumps(ALLOWED_DOMAINS),
            str(timeout),
            str(s.agent_onnx_check_memory_bytes),
        ]
        proc = subprocess.Popen(  # noqa: S603 - fixed argv, scrubbed env, no pipes
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=work,
            env=env,
            start_new_session=(os.name == "posix"),
        )
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill(proc)
            return OnnxVerdict("rejected", DETAILS["rejected"])
        try:
            raw = (Path(work) / "result.json").read_bytes()[:4096]
            status = json.loads(raw.decode("utf-8", "replace"))["status"]
            if status in ("verified", "rejected", "unverified"):
                return OnnxVerdict(status, DETAILS[status])
        except Exception:  # noqa: BLE001
            pass
        # The child died (memory or CPU limit, crash): the graph is not trusted.
        return OnnxVerdict("rejected", DETAILS["rejected"])
    except Exception:  # noqa: BLE001
        return OnnxVerdict("unverified", DETAILS["unverified"])
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _kill(proc: subprocess.Popen) -> None:
    try:
        if os.name == "posix":
            import signal

            os.killpg(proc.pid, signal.SIGKILL)
        else:  # pragma: no cover
            proc.kill()
    except Exception:  # noqa: BLE001
        pass
    try:
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass
