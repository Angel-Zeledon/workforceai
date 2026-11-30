"""Verify an ONNX graph an agent uploaded, in an isolated child process.

ONNX is a graph of standard operators, not code, but the parsers are native code
reading attacker-controlled bytes, so the check never runs in the API process:

* a fresh ``python -I`` child (no site customisation, no user site, no env);
* the environment is scrubbed down to ``PATH``: no database URL, no secrets;
* POSIX resource limits: CPU seconds, address space, written file size, open
  files, no core dumps; plus a wall clock timeout that kills the child;
* the working directory is a throw-away temp directory;
* the child only reads the file it is given and prints one JSON line.

The child refuses operator domains outside the standard ones (no custom ops),
external tensor data (a graph that reads other files), and anything
``onnx.checker`` or an onnxruntime session rejects.

Result ``status``: ``verified`` | ``rejected`` | ``unverified`` (``onnx`` /
``onnxruntime`` not installed here: nothing was checked, so nothing is trusted).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from pycaret_server.config import get_settings

ALLOWED_DOMAINS = ("", "ai.onnx", "ai.onnx.ml")

_CHILD = r"""
import json, sys
def out(status, detail=""):
    sys.stdout.write(json.dumps({"status": status, "detail": detail[:280]}))
    sys.exit(0)
try:
    import onnx
    import onnxruntime as ort
except ImportError as exc:
    out("unverified", "onnx / onnxruntime are not installed on the server: " + str(exc))
path, allowed = sys.argv[1], set(json.loads(sys.argv[2]))
try:
    model = onnx.load(path, load_external_data=False)
    for imp in model.opset_import:
        if imp.domain not in allowed:
            out("rejected", "operator set %r is not allowed" % imp.domain)
    for node in model.graph.node:
        if node.domain not in allowed:
            out("rejected", "operator domain %r is not allowed" % node.domain)
    for init in model.graph.initializer:
        if init.data_location == onnx.TensorProto.EXTERNAL:
            out("rejected", "external tensor data is not allowed")
    onnx.checker.check_model(model)
    so = ort.SessionOptions()
    so.intra_op_num_threads = 1
    ort.InferenceSession(path, sess_options=so, providers=["CPUExecutionProvider"])
except SystemExit:
    raise
except BaseException as exc:
    out("rejected", type(exc).__name__ + ": " + str(exc))
out("verified")
"""


@dataclass(frozen=True)
class OnnxVerdict:
    status: str
    detail: str = ""


def _limits(cpu_seconds: int, memory_bytes: int):  # pragma: no cover - runs in the child
    def apply() -> None:
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 5))
        resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
        resource.setrlimit(resource.RLIMIT_FSIZE, (1_000_000, 1_000_000))
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    return apply


def verify_onnx_file(path: str) -> OnnxVerdict:
    """Check the ONNX file at ``path`` in an isolated child; never raises."""
    s = get_settings()
    timeout = s.agent_onnx_check_timeout_seconds
    kwargs: dict = {}
    if os.name == "posix":
        kwargs["preexec_fn"] = _limits(timeout, s.agent_onnx_check_memory_bytes)
        kwargs["start_new_session"] = True
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONIOENCODING": "utf-8"}
    if os.name == "nt":  # pragma: no cover - the interpreter needs this to start
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "")
    try:
        with tempfile.TemporaryDirectory(prefix="onnx-check-") as cwd:
            proc = subprocess.run(  # noqa: S603 - fixed argv, scrubbed env
                [sys.executable, "-I", "-c", _CHILD, str(Path(path)), json.dumps(ALLOWED_DOMAINS)],
                capture_output=True,
                timeout=timeout,
                env=env,
                cwd=cwd,
                check=False,
                **kwargs,
            )
    except subprocess.TimeoutExpired:
        return OnnxVerdict("rejected", "the check took too long")
    except Exception as exc:  # noqa: BLE001
        return OnnxVerdict("unverified", f"the check could not run: {type(exc).__name__}")
    try:
        data = json.loads(proc.stdout[:4096].decode("utf-8", "replace"))
        status = data["status"]
        if status in ("verified", "rejected", "unverified"):
            return OnnxVerdict(status, str(data.get("detail", ""))[:280])
    except Exception:  # noqa: BLE001
        pass
    # The child died (memory or CPU limit, crash): the graph is not trusted.
    return OnnxVerdict("rejected", "the check did not finish (resource limit or crash)")
