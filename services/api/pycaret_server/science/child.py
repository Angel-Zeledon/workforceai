"""Child process that runs ONE science tool (``python -E -s child.py --file input.json ...``).

Containment, not a privilege boundary: the parent (``runner.py``) sets a scrubbed environment,
an empty working directory and a wall-clock watchdog; this script adds address-space / CPU /
file-size limits and refuses network use from Python code. It prints ONE JSON line:
``{"ok": true, "result": {...}}`` or ``{"ok": false, "code": ..., "en": ..., "es": ..., "params": {...}}``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys


def _sandbox(mem: int, cpu: int) -> None:
    import socket

    def _no(*_a, **_k):
        raise OSError("network is disabled in this process")

    class _NoSocket:
        def __init__(self, *_a, **_k):
            raise OSError("network is disabled in this process")

    socket.socket = _NoSocket  # type: ignore[misc,assignment]
    socket.create_connection = _no  # type: ignore[assignment]
    socket.getaddrinfo = _no  # type: ignore[assignment]
    if not sys.platform.startswith("linux"):
        return
    import ctypes
    import resource

    try:
        ctypes.CDLL(None).prctl(1, 9)  # PR_SET_PDEATHSIG, SIGKILL
    except Exception:  # noqa: BLE001
        pass
    try:
        os.nice(10)
    except OSError:
        pass
    if mem:
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    if cpu:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 3))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (96, 96))


def _emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, separators=(",", ":"), allow_nan=False))
    sys.stdout.write("\n")
    sys.stdout.flush()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--root", required=True, help="directory that contains the pycaret_server package")
    ap.add_argument("--mem", type=int, default=0)
    ap.add_argument("--cpu-seconds", type=int, default=0)
    ap.add_argument("--max-input", type=int, default=16 * 1024 * 1024)
    args = ap.parse_args()
    # Never import from the script's own directory (it holds modules named like the standard library's).
    sys.path[:] = [args.root] + [p for p in sys.path[1:] if p]
    for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[k] = "1"
    os.environ.setdefault("MPLBACKEND", "Agg")
    with open(args.file, "rb") as fh:
        raw = fh.read(args.max_input + 1)
    if len(raw) > args.max_input:
        _emit({"ok": False, "code": "science_too_large", "en": "The input is too large.", "es": "La entrada es demasiado grande.", "params": {}})
        return 0
    req = json.loads(raw)
    _sandbox(args.mem, args.cpu_seconds)
    try:
        from pycaret_server.science import catalog
        from pycaret_server.science.errors import ToolError
        from pycaret_server.science.result import clean

        tool = catalog.get(str(req.get("tool")))
        if tool is None:
            _emit({"ok": False, "code": "science_tool_not_found", "en": "That tool does not exist.", "es": "Esa herramienta no existe.", "params": {}})
            return 0
        try:
            result = clean(tool.run(req.get("params") or {}))
            _emit({"ok": True, "result": result})
        except ToolError as exc:
            _emit({"ok": False, "code": exc.code, "en": exc.en, "es": exc.es, "params": clean(exc.params)})
        except MemoryError:
            _emit({"ok": False, "code": "science_memory", "en": "The calculation needs more memory than allowed.", "es": "El cálculo necesita más memoria de la permitida.", "params": {}})
        except (ArithmeticError, ValueError, ZeroDivisionError, FloatingPointError) as exc:
            _emit({"ok": False, "code": "science_numeric_failure", "en": f"The calculation failed: {str(exc)[:200]}",
                   "es": f"El cálculo falló: {str(exc)[:200]}", "params": {}})
        except Exception as exc:  # noqa: BLE001 - a tool bug must not leak a traceback
            _emit({"ok": False, "code": "science_tool_failed", "en": "The tool failed unexpectedly.",
                   "es": "La herramienta falló de forma inesperada.", "params": {"error": type(exc).__name__}})
    except MemoryError:
        _emit({"ok": False, "code": "science_memory", "en": "The calculation needs more memory than allowed.", "es": "El cálculo necesita más memoria de la permitida.", "params": {}})
    return 0


if __name__ == "__main__":
    sys.exit(main())
