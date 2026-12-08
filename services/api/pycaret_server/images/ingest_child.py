"""Run the ZIP ingest in a child process that a wall-clock deadline can kill.

Decoding untrusted images is the one CPU- and memory-hungry thing the API does
for a stranger's bytes. A thread cannot be cancelled and an out-of-memory error
in it takes the API down, so the work happens in a short-lived ``spawn``-ed
process. The child imports only the ingest code (Pillow, no server settings, no
database) and talks to the parent through ONE channel: size-capped JSON bytes.
No object is ever unpickled in the API process, so a decoder bug that gives
code execution in the child cannot reach the API through the pipe.

This is containment, not a privilege boundary: the child runs as the same user
and inherits the parent's environment, so a decoder exploit still sees what
the API process sees. What the design buys is that it cannot corrupt the API's
memory, cannot outlive the deadline, and cannot make the parent trust it: the
parent re-validates every field of the reply (``validate_reply``) before any of
it becomes a path, a key or a message. A separate uid or a seccomp profile is
the next step if this ever has to hold against a determined attacker.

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
import re
import sys
import threading
import unicodedata
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

from pycaret_server.images.errors import ImageError
from pycaret_server.images.ingest import IngestedImage, IngestLimits, IngestResult

#: Largest reply the parent reads (50,000 photos at about 300 bytes each, with room).
MAX_REPLY_BYTES = 64 * 1024 * 1024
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
    # ensure_ascii=False: non-Latin names cost 3 bytes, not 6 (``\\uXXXX``), in the reply.
    conn.send_bytes(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8", "replace"))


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


#: Error codes the child may legitimately raise; anything else is ``image_ingest_failed``.
CHILD_ERROR_CODES = frozenset(
    {
        "images_csv_invalid",
        "images_zip_invalid",
        "images_zip_too_many_entries",
        "images_zip_unsafe_entry",
        "images_zip_encrypted",
        "images_zip_too_large_uncompressed",
        "images_zip_bomb",
        "images_over_plan_limit",
        "images_zip_empty",
        "images_need_two_classes",
        "images_too_many_classes",
        "images_runtime_missing",
        "image_ingest_time_budget",
        "image_ingest_too_heavy",
        "image_ingest_failed",
    }
)
CHILD_WARNING_CODES = frozenset(
    {
        "unsupported_format",
        "unlabelled",
        "too_large",
        "too_many_pixels",
        "unreadable",
        "duplicate_in_class",
        "duplicate_across_classes",
        "csv_unmatched",
        "too_few_per_class",
        "class_imbalance",
    }
)
_WARNING_NUMBERS = ("classes", "min", "ratio")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_FORMATS = frozenset({"jpeg", "png", "webp"})
_MAX_PARAMS = 8


def _bad(why: str) -> ValueError:
    return ValueError(why)


def _int(v: Any, lo: int, hi: int) -> int:
    if type(v) is not int or not lo <= v <= hi:  # bool is not an int here
        raise _bad("int out of range")
    return v


_BIDI = frozenset("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


def _text(v: Any, lo: int, hi: int) -> str:
    """A bounded string without control characters, line separators or bidi overrides.

    Labels and names reach the database, JSON answers and CSV/HTML views; a newline or a
    right-to-left override in them would forge log lines or reorder what a person reads.
    """
    if type(v) is not str or not lo <= len(v) <= hi:
        raise _bad("string out of range")
    for c in v:
        if c in _BIDI or unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp"):
            raise _bad("control character in text")
    return v


def validate_reply(d: Any, limits: IngestLimits) -> IngestResult:
    """Strictly check the child's ``ok`` payload; ``ValueError`` on anything odd.

    The parent uses these values as file names and storage keys, so nothing the
    child says is trusted: hashes are exactly 64 lowercase hex characters,
    numbers are bounded ints, strings are bounded, the counts add up.
    """
    if type(d) is not dict or set(d) != {"images", "warnings", "classes", "ignored"}:
        raise _bad("shape")
    imgs, warns, classes = d["images"], d["warnings"], d["classes"]
    if type(imgs) is not list or len(imgs) > limits.max_images:
        raise _bad("images")
    out: list[IngestedImage] = []
    seen: set[str] = set()
    for i in imgs:
        if type(i) is not dict or set(i) != {
            "sha256", "label", "name", "width", "height", "bytes", "orig_format"
        }:  # fmt: skip
            raise _bad("image shape")
        sha = i["sha256"]
        if type(sha) is not str or _SHA256.fullmatch(sha) is None or sha in seen:
            raise _bad("sha256")
        seen.add(sha)
        if i["orig_format"] not in _FORMATS:
            raise _bad("format")
        out.append(
            IngestedImage(
                sha256=sha,
                label=_text(i["label"], 1, 64),
                name=_text(i["name"], 0, 255),
                width=_int(i["width"], 1, 65535),
                height=_int(i["height"], 1, 65535),
                bytes=_int(i["bytes"], 1, 256 * 1024 * 1024),
                orig_format=i["orig_format"],
            )
        )
    if type(classes) is not dict or classes != dict(Counter(i.label for i in out)):
        raise _bad("classes do not match the photos")
    if len(classes) > limits.max_classes:
        raise _bad("classes")
    if type(warns) is not list or len(warns) > 64:
        raise _bad("warnings")
    clean: list[dict[str, Any]] = []
    for w in warns:
        if type(w) is not dict or w.get("code") not in CHILD_WARNING_CODES:
            raise _bad("warning code")
        if not set(w) <= {"code", "count", "examples", *_WARNING_NUMBERS}:
            raise _bad("warning keys")
        item: dict[str, Any] = {"code": w["code"], "count": _int(w.get("count"), 0, 10_000_000)}
        ex = w.get("examples", [])
        if type(ex) is not list or len(ex) > 5:
            raise _bad("examples")
        item["examples"] = [_text(e, 0, 120) for e in ex]
        for k in _WARNING_NUMBERS:
            if k in w:
                v = w[k]
                if type(v) not in (int, float) or not 0 <= v <= 1e9:
                    raise _bad("warning number")
                item[k] = v
        clean.append(item)
    return IngestResult(
        images=out,
        warnings=clean,
        classes=dict(classes),
        ignored=_int(d["ignored"], 0, 100_000_000),
    )


def validate_error(e: Any) -> ImageError:
    """Turn the child's ``err`` payload into an ``ImageError`` it may not shape freely."""
    if type(e) is not list or len(e) != 4:
        raise _bad("error shape")
    code, message, status, params = e
    if code not in CHILD_ERROR_CODES:
        return _failed()
    if type(params) is not dict or len(params) > _MAX_PARAMS:
        raise _bad("params")
    clean: dict[str, Any] = {}
    for k, v in params.items():
        if type(k) is not str or not re.fullmatch(r"[a-z_]{1,32}", k):
            raise _bad("param name")
        if type(v) is str:
            v = v[:100]
        elif type(v) not in (int, float, bool):
            raise _bad("param value")
        clean[k] = v
    status = status if type(status) is int and 400 <= status <= 599 else 500
    return ImageError(code, _text(message, 0, 300)[:300], status=status, **clean)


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
    # Watchdog: ``poll`` returns as soon as one byte arrives and ``recv_bytes`` then
    # waits for the whole message, so a child that starts a reply and stalls would
    # block here for ever. The timer kills it at the deadline whatever we are
    # blocked on; the closed pipe then ends the read with EOF.
    fired = threading.Event()

    def _expire() -> None:
        fired.set()
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass

    watchdog = threading.Timer(hard_seconds, _expire)
    watchdog.daemon = True
    watchdog.start()
    timeout = ImageError(
        "image_ingest_time_budget",
        "checking the photos took longer than allowed; upload fewer or smaller photos",
        status=408,
    )
    try:
        if not recv.poll(hard_seconds):
            raise timeout
        try:
            raw = recv.recv_bytes(MAX_REPLY_BYTES)  # bytes only, never an unpickled object
        except (EOFError, OSError) as exc:  # died without an answer, or an oversize reply
            raise (timeout if fired.is_set() else _failed()) from exc
    finally:
        watchdog.cancel()
        if proc.is_alive():
            proc.kill()
        proc.join(5)
        recv.close()
    try:
        msg = json.loads(raw)
        if type(msg) is not dict:
            raise _bad("shape")
        if "ok" in msg:
            return validate_reply(msg["ok"], limits)
        return_error = validate_error(msg["err"])
    except (ValueError, KeyError, TypeError, RecursionError) as exc:  # not our JSON: refuse
        raise _failed() from exc
    raise return_error
