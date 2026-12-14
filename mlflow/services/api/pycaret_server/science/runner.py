"""Parent side of the science child: spawn it bounded, read one capped JSON line, validate it.

The API process never computes: it validates, calls :func:`run_tool` and stores the answer.
Concurrency is bounded per process (a slot), wall-clock by a watchdog, memory / CPU by the
child's own limits, and the answer by a byte cap.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from pycaret_server.config import get_settings
from pycaret_server.science import catalog
from pycaret_server.science.errors import CODES, ToolError

CHILD = Path(__file__).with_name("child.py")
ROOT = Path(__file__).resolve().parents[2]  # the directory that holds ``pycaret_server``

_SLOT_LOCK = threading.Lock()
_SLOTS: dict[int, threading.BoundedSemaphore] = {}


def _slot() -> threading.BoundedSemaphore:
    n = get_settings().science_concurrency
    with _SLOT_LOCK:
        return _SLOTS.setdefault(n, threading.BoundedSemaphore(n))


def effective_seconds(account_cap: int | None, requested: int | None = None) -> int:
    """Seconds one run may take: the default (or the request), under the server ceiling and the account cap."""
    s = get_settings()
    secs = requested or s.science_default_seconds
    secs = min(secs, s.science_max_seconds)
    if account_cap:
        secs = min(secs, int(account_cap))
    return max(1, int(secs))


def run_tool(tool_id: str, params: dict[str, Any], *, seconds: int | None = None, wait: bool = True) -> dict[str, Any]:
    """Run ``tool_id`` in a child and return its result envelope. Raises ``ToolError`` (a closed code)."""
    s = get_settings()
    tool = catalog.get(tool_id)
    if tool is None:
        raise ToolError("science_tool_not_found", "That tool does not exist.", "Esa herramienta no existe.", tool=tool_id)
    secs = seconds or s.science_default_seconds
    payload = json.dumps({"tool": tool_id, "params": params}, allow_nan=False, default=str).encode()
    if len(payload) > s.science_max_input_bytes:
        raise ToolError("science_too_large", "The input is too large.", "La entrada es demasiado grande.",
                        max_mb=s.science_max_input_bytes // (1024 * 1024))
    sem = _slot()
    if not sem.acquire(timeout=s.science_wait_seconds if wait else 0):
        raise ToolError("science_busy", "The server is running other calculations, try again in a moment.",
                        "El servidor está haciendo otros cálculos, vuelve a intentar en un momento.")
    tmp = tempfile.mkdtemp(prefix="pycaret-sci-")
    try:
        path = Path(tmp) / "input.json"
        path.write_bytes(payload)
        args = [
            sys.executable, "-E", "-s", str(CHILD),
            "--file", str(path), "--root", str(ROOT),
            "--mem", str(s.science_memory_mb * 1024 * 1024),
            "--cpu-seconds", str(int(secs) + 5),
            "--max-input", str(s.science_max_input_bytes + 1024),
        ]
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "VIRTUAL_ENV") if k in os.environ}
        env["LANG"] = "C.UTF-8"
        proc = subprocess.Popen(  # noqa: S603 - fixed argv, our own script
            args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            cwd=tmp, env=env, close_fds=True,
        )
        timer = threading.Timer(secs, proc.kill)
        timer.daemon = True
        timer.start()
        too_big = False
        try:
            cap = s.science_max_output_bytes
            out = proc.stdout.read(cap + 1)  # type: ignore[union-attr]
            if len(out) > cap:
                too_big = True
                proc.kill()
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
        finally:
            timed_out = timer.finished.is_set()
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            try:
                proc.stdout.close()  # type: ignore[union-attr]
            except OSError:
                pass
        if timed_out:
            raise ToolError("science_timeout", f"The calculation took longer than {secs} seconds.",
                            f"El cálculo tardó más de {secs} segundos.", seconds=secs)
        if too_big:
            raise ToolError("science_too_large", "The result is too large.", "El resultado es demasiado grande.",
                            max_mb=s.science_max_output_bytes // (1024 * 1024))
        return _validate(out, proc.returncode)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        sem.release()


def _validate(out: bytes, returncode: int | None) -> dict[str, Any]:
    failed = ToolError("science_tool_failed", "The calculation failed unexpectedly.",
                       "El cálculo falló de forma inesperada.")
    line = out.strip().splitlines()[-1] if out.strip() else b""
    if not line:
        if returncode and returncode < 0:  # killed by a signal: the address-space limit shows up as one
            raise ToolError("science_memory", "The calculation needs more memory than allowed.",
                            "El cálculo necesita más memoria de la permitida.")
        raise failed
    try:
        obj = json.loads(line)
    except ValueError:
        raise failed from None
    if not isinstance(obj, dict):
        raise failed
    if obj.get("ok") is True and isinstance(obj.get("result"), dict):
        res = obj["result"]
        if not isinstance(res.get("blocks"), list):
            raise failed
        return {"blocks": res["blocks"], "metrics": res.get("metrics") or {}, "warnings": res.get("warnings") or []}
    code = obj.get("code")
    if code not in CODES:
        raise failed
    en = str(obj.get("en") or "The calculation failed.")[:600]
    es = str(obj.get("es") or en)[:600]
    params = obj.get("params") if isinstance(obj.get("params"), dict) else {}
    raise ToolError(code, en, es, **{str(k): v for k, v in list(params.items())[:10]})
