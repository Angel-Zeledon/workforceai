"""Parent side of the parse child: spawn it bounded, read one capped JSON line, validate it."""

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
from pycaret_server.rag.chunker import clean
from pycaret_server.rag.errors import RagError

CHILD = Path(__file__).with_name("parse_child.py")
KINDS = ("pdf", "docx", "html", "txt", "md")
#: What the child may answer; anything else becomes ``rag_parse_failed``.
CHILD_CODES = {
    "rag_file_type_unsupported": 422,
    "rag_file_corrupt": 422,
    "rag_too_many_pages": 422,
    "rag_too_much_text": 422,
    "rag_pdf_encrypted": 422,
    "rag_docx_macros": 422,
    "rag_unsafe_archive": 422,
    "rag_parse_unavailable": 503,
    "rag_parse_failed": 500,
}
_MESSAGES = {
    "rag_file_type_unsupported": "only PDF, DOCX, HTML, TXT and MD files can be added",
    "rag_file_corrupt": "the file is damaged or is not what its name says",
    "rag_too_many_pages": "the document has more pages than allowed",
    "rag_too_much_text": "the document has more text than allowed",
    "rag_pdf_encrypted": "the PDF is password protected",
    "rag_docx_macros": "documents with macros are not accepted",
    "rag_unsafe_archive": "the document looks unsafe and was refused",
    "rag_parse_unavailable": "reading this kind of file is not available on this server",
    "rag_parse_failed": "the document could not be read",
}


def kind_of(filename: str, raw: bytes) -> str:
    """The document kind from the extension, checked against the first bytes."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in ("markdown",):
        ext = "md"
    if ext in ("htm", "xhtml"):
        ext = "html"
    if ext in ("docm", "dotm"):
        raise RagError("rag_docx_macros", _MESSAGES["rag_docx_macros"])
    if ext not in KINDS:
        raise RagError("rag_file_type_unsupported", _MESSAGES["rag_file_type_unsupported"])
    if ext == "pdf" and not raw[:1024].lstrip().startswith(b"%PDF-"):
        raise RagError("rag_file_corrupt", _MESSAGES["rag_file_corrupt"])
    if ext == "docx" and not raw.startswith(b"PK\x03\x04"):
        raise RagError("rag_file_corrupt", _MESSAGES["rag_file_corrupt"])
    return ext


_SLOT_LOCK = threading.Lock()
_SLOTS: dict[int, threading.BoundedSemaphore] = {}


def _slot() -> threading.BoundedSemaphore:
    n = get_settings().rag_parse_concurrency
    with _SLOT_LOCK:
        return _SLOTS.setdefault(n, threading.BoundedSemaphore(n))


def extract(raw: bytes, kind: str) -> list[tuple[int | None, str]]:
    """Pages of cleaned text. Raises ``RagError`` with a fixed code."""
    s = get_settings()
    sem = _slot()
    if not sem.acquire(timeout=s.rag_parse_wait_seconds):
        raise RagError("rag_busy", "the server is reading other documents, try again in a moment", 429)
    tmp = tempfile.mkdtemp(prefix="pycaret-rag-")
    try:
        path = Path(tmp) / "input.bin"
        path.write_bytes(raw)
        args = [
            sys.executable,
            "-I",
            str(CHILD),
            "--kind",
            kind,
            "--file",
            str(path),
            "--mem",
            str(s.rag_parse_memory_mb * 1024 * 1024),
            "--cpu-seconds",
            str(int(s.rag_parse_seconds) + 5),
            "--max-pages",
            str(s.rag_max_pages),
            "--max-chars",
            str(s.rag_max_chars),
        ]
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "LD_LIBRARY_PATH") if k in os.environ}
        env["LANG"] = "C.UTF-8"
        proc = subprocess.Popen(  # noqa: S603 - fixed argv, our own script
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=tmp,
            env=env,
            close_fds=True,
        )
        timer = threading.Timer(s.rag_parse_seconds, proc.kill)
        timer.daemon = True
        timer.start()
        try:
            cap = s.rag_max_chars * 8 + 4096
            out = proc.stdout.read(cap + 1)  # type: ignore[union-attr]
            if len(out) > cap:
                proc.kill()
                raise RagError("rag_parse_failed", _MESSAGES["rag_parse_failed"], 500)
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
            raise RagError("rag_parse_timeout", "reading the document took longer than allowed", 408)
        return _validate(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        sem.release()


def _validate(out: bytes) -> list[tuple[int | None, str]]:
    s = get_settings()
    try:
        msg: Any = json.loads(out)
    except (ValueError, RecursionError):
        raise RagError("rag_parse_failed", _MESSAGES["rag_parse_failed"], 500) from None
    if type(msg) is not dict or type(msg.get("ok")) is not bool:
        raise RagError("rag_parse_failed", _MESSAGES["rag_parse_failed"], 500)
    if not msg["ok"]:
        code = msg.get("code")
        if type(code) is not str or code not in CHILD_CODES or set(msg) != {"ok", "code"}:
            code = "rag_parse_failed"
        raise RagError(code, _MESSAGES[code], CHILD_CODES[code])
    pages = msg.get("pages")
    if set(msg) != {"ok", "pages"} or type(pages) is not list or len(pages) > max(s.rag_max_pages, 1) * 4:
        raise RagError("rag_parse_failed", _MESSAGES["rag_parse_failed"], 500)
    result: list[tuple[int | None, str]] = []
    total = 0
    for item in pages:
        if (
            type(item) is not list
            or len(item) != 2
            or not (item[0] is None or (type(item[0]) is int and 1 <= item[0] <= 100_000))
            or type(item[1]) is not str
        ):
            raise RagError("rag_parse_failed", _MESSAGES["rag_parse_failed"], 500)
        text = clean(item[1])
        total += len(text)
        if total > s.rag_max_chars:
            raise RagError("rag_too_much_text", _MESSAGES["rag_too_much_text"], 422, max_chars=s.rag_max_chars)
        if text:
            result.append((item[0], text))
    if not result:
        raise RagError("rag_no_text", "no readable text was found (scanned pages are not supported)", 422)
    return result
