"""Run the ZIP ingest in a child process that a wall-clock deadline can kill.

Decoding untrusted images is the one CPU- and memory-hungry thing the API does
for a stranger's bytes. A thread cannot be cancelled and an out-of-memory error
in it takes the API down, so the work happens in a short-lived ``spawn``-ed
process: its address space is capped (Linux), and the parent kills it when the
total time is up, whatever it is doing. The child imports only the ingest code
(Pillow, no server settings, no database).
"""

from __future__ import annotations

import multiprocessing as mp
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from pycaret_server.images.errors import ImageError
from pycaret_server.images.ingest import IngestedImage, IngestLimits, IngestResult


def _child(
    conn: Any, zip_path: str, staging: str, limits: dict[str, Any], labels: bytes | None, mem: int
) -> None:
    try:
        if mem and sys.platform.startswith("linux"):
            import resource

            resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
        from pycaret_server.images.ingest import ingest_zip

        res = ingest_zip(Path(zip_path), Path(staging), IngestLimits(**limits), labels)
        conn.send(("ok", asdict(res)))
    except ImageError as exc:
        conn.send(("err", exc.code, exc.message, exc.status, exc.params))
    except MemoryError:
        conn.send(
            (
                "err",
                "image_ingest_too_heavy",
                "the photos need more memory than allowed to check",
                413,
                {"megapixels": 0},
            )
        )
    except BaseException:  # noqa: BLE001 - nothing may escape without an answer
        conn.send(("err", "image_ingest_failed", "the photos could not be checked", 500, {}))
    finally:
        conn.close()


def _result(d: dict[str, Any]) -> IngestResult:
    return IngestResult(
        images=[IngestedImage(**i) for i in d["images"]],
        warnings=d["warnings"],
        classes=d["classes"],
        ignored=d["ignored"],
    )


def run_ingest(
    zip_path: Path,
    staging: Path,
    limits: IngestLimits,
    labels: bytes | None,
    *,
    hard_seconds: float,
    memory_bytes: int = 0,
) -> IngestResult:
    """Ingest in a child process; kill it after ``hard_seconds`` (coded 408)."""
    ctx = mp.get_context("spawn")
    recv, send = ctx.Pipe(duplex=False)
    proc = ctx.Process(
        target=_child,
        args=(send, str(zip_path), str(staging), asdict(limits), labels, memory_bytes),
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
            msg = recv.recv()
        except EOFError as exc:  # the child died without an answer (killed, out of memory)
            raise ImageError(
                "image_ingest_failed", "the photos could not be checked", status=500
            ) from exc
    finally:
        if proc.is_alive():
            proc.kill()
        proc.join(5)
        recv.close()
    if msg[0] == "ok":
        return _result(msg[1])
    _tag, code, message, status, params = msg
    raise ImageError(code, message, status=status, **params)
