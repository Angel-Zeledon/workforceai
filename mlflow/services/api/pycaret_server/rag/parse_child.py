"""Child process that extracts text from one uploaded document (PDF, DOCX, HTML, TXT, MD).

Run as a SCRIPT by ``python -I parse_child.py ...``: it imports nothing of the server
(no settings, no database, no secrets), only the standard library and, for PDFs, ``pypdf``.
It prints ONE JSON line on stdout: ``{"ok": true, "pages": [[page|null, text], ...]}`` or
``{"ok": false, "code": "<fixed code>"}``. Containment, not a privilege boundary: the
parent sets a scrubbed environment, an empty cwd and a wall-clock watchdog; this script adds
address-space / CPU / file-size limits and refuses network use from Python code.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import zipfile

MAX_ENTRIES = 400
MAX_UNCOMPRESSED = 40 * 1024 * 1024
MAX_RATIO = 100
MAX_XML = 20 * 1024 * 1024
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class Refuse(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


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
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))


def _decode(raw: bytes) -> str:
    if b"\x00" in raw[:8192] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise Refuse("rag_file_corrupt")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", "replace")
    return raw.decode("utf-8-sig", "replace")


def parse_text(raw: bytes, _max_pages: int) -> list[tuple[int | None, str]]:
    return [(None, _decode(raw))]


def _bounded(zf: zipfile.ZipFile, name: str) -> bytes:
    with zf.open(name) as fh:
        data = fh.read(MAX_XML + 1)
    if len(data) > MAX_XML:
        raise Refuse("rag_unsafe_archive")
    return data


_SKIP_TAGS = {"script", "style", "noscript", "template", "svg", "head", "iframe", "object", "embed", "canvas", "form", "nav", "footer", "aside"}
_BLOCK_TAGS = {
    "p", "div", "section", "article", "main", "br", "hr", "li", "ul", "ol", "table", "tr", "blockquote", "pre",
    "h1", "h2", "h3", "h4", "h5", "h6", "dd", "dt", "dl", "figcaption", "header", "details", "summary",
}  # fmt: skip


def parse_html(raw: bytes, _max_pages: int) -> list[tuple[int | None, str]]:
    """Visible text of an HTML page: scripts, styles and page chrome dropped, headings kept as markdown."""
    from html.parser import HTMLParser

    text = _decode(raw)

    class _Text(HTMLParser):
        def __init__(self) -> None:
            super().__init__(convert_charrefs=True)
            self.out: list[str] = []
            self.skip = 0
            self.title = ""
            self._in_title = False
            self._heading = 0

        def handle_starttag(self, tag: str, attrs: list) -> None:
            if tag == "title":
                self._in_title = True
            if tag in _SKIP_TAGS:
                self.skip += 1
                return
            if self.skip:
                return
            if tag in _BLOCK_TAGS:
                self.out.append("\n\n")
            if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                self.out.append("#" * int(tag[1]) + " ")
            if tag == "li":
                self.out.append("- ")

        def handle_endtag(self, tag: str) -> None:
            if tag == "title":
                self._in_title = False
            if tag in _SKIP_TAGS:
                self.skip = max(0, self.skip - 1)
                return
            if not self.skip and tag in _BLOCK_TAGS:
                self.out.append("\n\n")

        def handle_data(self, data: str) -> None:
            if self._in_title and not self.title:
                self.title = data.strip()
            if not self.skip:
                self.out.append(data)

    p = _Text()
    try:
        p.feed(text)
        p.close()
    except Exception as exc:  # noqa: BLE001 - html.parser raises on a few malformed inputs
        raise Refuse("rag_file_corrupt") from exc
    body = re.sub(r"[ \t\r\f\v]+", " ", "".join(p.out))
    body = re.sub(r"\n[ ]+", "\n", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    if p.title and not body.startswith("#"):
        body = f"# {p.title}\n\n{body}"
    return [(None, body)]


def parse_docx(raw: bytes, _max_pages: int) -> list[tuple[int | None, str]]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise Refuse("rag_file_corrupt") from exc
    infos = zf.infolist()
    if len(infos) > MAX_ENTRIES:
        raise Refuse("rag_unsafe_archive")
    total = 0
    for i in infos:
        total += i.file_size
        if i.file_size > 0 and i.compress_size > 0 and i.file_size / i.compress_size > MAX_RATIO and i.file_size > 1_000_000:
            raise Refuse("rag_unsafe_archive")
        lower = i.filename.lower()
        if "vbaproject" in lower:
            raise Refuse("rag_docx_macros")
    if total > MAX_UNCOMPRESSED:
        raise Refuse("rag_unsafe_archive")
    names = {i.filename for i in infos}
    if "word/document.xml" not in names:
        raise Refuse("rag_file_corrupt")
    if "[Content_Types].xml" in names:
        ct = _bounded(zf, "[Content_Types].xml").lower()
        if b"macroenabled" in ct or b"vbaproject" in ct:
            raise Refuse("rag_docx_macros")
    import xml.etree.ElementTree as ET  # noqa: N817

    parts = ["word/document.xml"] + [n for n in ("word/footnotes.xml", "word/endnotes.xml") if n in names]
    paras: list[str] = []
    for part in parts:
        xml = _bounded(zf, part)
        if re.search(rb"<!\s*(doctype|entity)", xml, re.IGNORECASE):
            raise Refuse("rag_unsafe_archive")
        try:
            root = ET.fromstring(xml)  # noqa: S314 - DOCTYPE / ENTITY refused above
        except ET.ParseError as exc:
            raise Refuse("rag_file_corrupt") from exc
        for p in root.iter(_W + "p"):
            buf = []
            for el in p.iter():
                if el.tag == _W + "t" and el.text:
                    buf.append(el.text)
                elif el.tag in (_W + "tab", _W + "br"):
                    buf.append(" ")
            line = "".join(buf).strip()
            if line:
                paras.append(line)
    return [(None, "\n\n".join(paras))]


def parse_pdf(raw: bytes, max_pages: int) -> list[tuple[int | None, str]]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise Refuse("rag_parse_unavailable") from exc
    try:
        reader = PdfReader(io.BytesIO(raw), strict=False)
        if reader.is_encrypted:
            raise Refuse("rag_pdf_encrypted")
        n = len(reader.pages)
        if n > max_pages:
            raise Refuse("rag_too_many_pages")
        pages = []
        for i in range(n):
            pages.append((i + 1, reader.pages[i].extract_text() or ""))
        return pages
    except Refuse:
        raise
    except Exception as exc:  # noqa: BLE001
        raise Refuse("rag_file_corrupt") from exc


PARSERS = {"txt": parse_text, "md": parse_text, "html": parse_html, "docx": parse_docx, "pdf": parse_pdf}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", required=True)
    ap.add_argument("--file", required=True)
    ap.add_argument("--mem", type=int, default=0)
    ap.add_argument("--cpu-seconds", type=int, default=0)
    ap.add_argument("--max-pages", type=int, default=200)
    ap.add_argument("--max-chars", type=int, default=1_000_000)
    a = ap.parse_args()
    _sandbox(a.mem, a.cpu_seconds)
    try:
        if a.kind not in PARSERS:
            raise Refuse("rag_file_type_unsupported")
        with open(a.file, "rb") as fh:
            raw = fh.read()
        pages = PARSERS[a.kind](raw, a.max_pages)
        total = sum(len(t) for _p, t in pages)
        if total > a.max_chars * 2:
            raise Refuse("rag_too_much_text")
        out = {"ok": True, "pages": [[p, t] for p, t in pages]}
    except Refuse as exc:
        out = {"ok": False, "code": exc.code}
    except MemoryError:
        out = {"ok": False, "code": "rag_too_much_text"}
    except Exception:  # noqa: BLE001
        out = {"ok": False, "code": "rag_parse_failed"}
    sys.stdout.write(json.dumps(out, ensure_ascii=False))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
