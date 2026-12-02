"""Run the ZIP ingest in a child process that a wall-clock deadline can kill.

Decoding untrusted images is the one CPU- and memory-hungry thing the API does
for a stranger's bytes. A thread cannot be cancelled and an out-of-memory error
in it takes the API down, so the work happens in a short-lived ``spawn``-ed
process. The child imports only the ingest code (Pillow, no server settings, no
database) and talks to the parent through ONE channel: size-capped JSON bytes.
No object is ever unpickled in the API process, so a decoder bug that gives
code execution in the child cannot reach the API through the pipe.

Limits (Linux): address space, CPU seconds, the size of any file it writes and
a lower scheduling priority; it dies with its parent (``PR_SET_PDEATHSIG``).
On other systems (macOS and Windows are development hosts only) none of those
limits exist: what remains is the parent's wall-clock kill and the cooperative
budgets inside ``ingest_zip``.
"""

from __future__ import annotations

import json
import multiprocessing as mp
import os
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from pycaret_server.images.errors import ImageError
from pycaret_server.images.ingest import IngestedImage, IngestLimits, IngestResult

#: Largest reply the parent reads (50,000 photos at about 300 bytes each, with room).
MAX_REPLY_BYTES = 32 * 1024 * 1024
#: Largest file the child may write (re-encoded photos are at most about 1 MB).
MAX_FILE_BYTES = 64 * 1024 * 1024
_PR_SET_PDEATHSIG = 1
_SIGKILL = 9


def _sandbox(mem: int, cpu_seconds: int) -> None:
    """Best-effort resource limits of the child (see the module docstring)."""
    if not sys.platform.startswith("linux"):
        return
    import ctypes
    import resource

    try:  # die with the parent: no orphan keeps working after the API is killed
        ctypes.CDLL(None).prctl(_PR_SET_PDEATHSIG, _SIGKILL)
    except Exception:  # noqa: BLE001
        pass
    try:
        os.nice(10)
    except OSError:
        pass
    if mem:
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    if cpu_seconds:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 5))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FILE_BYTES, MAX_FILE_BYTES))


def _send(conn: Any, payload: dict[str, Any]) -> None:
    conn.send_bytes(json.dumps(payload, separators=(",", ":")).encode("utf-8"))


def _child(
    conn: Any,
    zip_path: str,
    staging: str,
    limits: dict[str, Any],
    labels: bytes | None,
    mem: int,
    cpu_seconds: int,
) -> None:
    try:
        _sandbox(mem, cpu_seconds)
        from pycaret_server.images.ingest import ingest_zip

        res = ingest_zip(Path(zip_path), Path(staging), IngestLimits(**limits), labels)
        _send(conn, {"ok": asdict(res)})
    except ImageError as exc:
        _send(
            conn,
            {"err": [exc.code, exc.message, exc.status, exc.params]},
        )
    except MemoryError:
        _send(
            conn,
            {
                "err": [
                    "image_ingest_too_heavy",
                    "the photos need more memory than allowed to check",
                    413,
                    {"megapixels": 0},
                ]
            },
        )
    except BaseException:  # noqa: BLE001 - nothing may escape without an answer
        _send(conn, {"err": ["image_ingest_failed", "the photos could not be checked", 500, {}]})
    finally:
        conn.close()


def _result(d: dict[str, Any]) -> IngestResult:
    return IngestResult(
        images=[IngestedImage(**i) for i in d["images"]],
        warnings=list(d["warnings"]),
        classes=dict(d["classes"]),
        ignored=int(d["ignored"]),
    )


def _failed() -> ImageError:
    return ImageError("image_ingest_failed", "the photos could not be checked", status=500)


def run_ingest(
    zip_path: Path,
    staging: Path,
    limits: IngestLimits,
    labels: bytes | None,
    *,
    hard_seconds: float,
    memory_bytes: int = 0,
    cpu_seconds: int = 0,
    _target: Any = None,
) -> IngestResult:
    """Ingest in a child process; kill it after ``hard_seconds`` (coded 408)."""
    ctx = mp.get_context("spawn")
    recv, send = ctx.Pipe(duplex=False)
    proc = ctx.Process(
        target=_target or _child,
        args=(send, str(zip_path), str(staging), asdict(limits), labels, memory_bytes, cpu_seconds),
        daemon=True,
    )
    proc.start()
    send.close()
    try:
        if not recv.poll(hard_seconds):
            raise ImageError(
                "image_ingest_time_budget",
                "checking the photos took longer than allowed; upload fewer or smaller photos",
                status=408,
            )
        try:
            raw = recv.recv_bytes(MAX_REPLY_BYTES)  # bytes only, never an unpickled object
        except (EOFError, OSError) as exc:  # died without an answer, or an oversize reply
            raise _failed() from exc
    finally:
        if proc.is_alive():
            proc.kill()
        proc.join(5)
        recv.close()
    try:
        msg = json.loads(raw)
        if "ok" in msg:
            return _result(msg["ok"])
        code, message, status, params = msg["err"]
        code = str(code)
        return_error = ImageError(code, str(message), status=int(status), **dict(params))
    except (ValueError, KeyError, TypeError) as exc:  # not our JSON: refuse, do not guess
        raise _failed() from exc
    raise return_error
