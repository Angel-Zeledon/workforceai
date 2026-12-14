"""Validation of a pipeline's policies and the chunking strategies.

The config is the contract (same JSON from the UI, the API, the SDK and an LLM-suggested
payload): unknown keys are refused, numbers are bounded, names are checked here and nowhere else.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import status

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.rag.chunker import Chunk, chunk_pages, term_counts

CHUNK_STRATEGIES = ("paragraph", "sentence", "fixed", "markdown")
EMBEDDING_KINDS = ("none", "hashing", "texts", "endpoint")
INDEX_BACKENDS = ("auto", "pgvector", "hnswlib", "exact")
RETRIEVAL_MODES = ("hybrid", "dense", "keyword")

DEFAULT_CONFIG: dict[str, Any] = {
    "chunking": {"strategy": "paragraph", "size": 900, "overlap": 150},
    "embedding": {"kind": "hashing", "endpoint": None, "dim": None},
    "index": {"backend": "auto"},
    "retrieval": {"mode": "hybrid", "top_k": 5, "min_score": None},
    "generation": {
        "endpoint": None,
        "prompt": None,
        "system": None,
        "max_context_chars": 6000,
        "max_tokens": 600,
    },
}

_SECTIONS = {
    "chunking": {"strategy", "size", "overlap"},
    "embedding": {"kind", "endpoint", "dim"},
    "index": {"backend"},
    "retrieval": {"mode", "top_k", "min_score"},
    "generation": {"endpoint", "prompt", "system", "max_context_chars", "max_tokens"},
}
_ALIAS = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def _bad(message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_config_invalid", message, **params)


def _int(section: str, key: str, value: Any, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise _bad(f"{section}.{key} must be a whole number from {lo} to {hi}", field=f"{section}.{key}", lo=lo, hi=hi)
    return value


def check_name(name: Any) -> str:
    n = str(name or "").strip().lower()
    if not _NAME.match(n):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "ragops_name_invalid",
            "use lowercase letters, digits, dots, dashes and underscores (1 to 64 characters)",
        )
    return n


def normalize_config(raw: dict[str, Any] | None, base: dict[str, Any] | None = None) -> dict[str, Any]:
    """``base`` (or the defaults) with ``raw`` merged in section by section, fully checked."""
    s = get_settings()
    out: dict[str, Any] = {k: dict(v) for k, v in (base or DEFAULT_CONFIG).items()}
    if raw is not None and not isinstance(raw, dict):
        raise _bad("the config must be an object", field="config")
    for section, body in (raw or {}).items():
        if section not in _SECTIONS:
            raise _bad(f"unknown section '{str(section)[:30]}'", field=str(section)[:30])
        if not isinstance(body, dict):
            raise _bad(f"{section} must be an object", field=section)
        extra = set(body) - _SECTIONS[section]
        if extra:
            raise _bad(f"unknown key '{sorted(extra)[0][:30]}' in {section}", field=f"{section}.{sorted(extra)[0][:30]}")
        out.setdefault(section, {}).update(body)
    c = out["chunking"]
    if c["strategy"] not in CHUNK_STRATEGIES:
        raise _bad("chunking.strategy is not one of " + ", ".join(CHUNK_STRATEGIES), field="chunking.strategy")
    c["size"] = _int("chunking", "size", c["size"], 100, 4000)
    c["overlap"] = _int("chunking", "overlap", c["overlap"], 0, 1000)
    if c["overlap"] > c["size"] // 2:
        raise _bad("chunking.overlap cannot be more than half of chunking.size", field="chunking.overlap")
    e = out["embedding"]
    if e["kind"] not in EMBEDDING_KINDS:
        raise _bad("embedding.kind is not one of " + ", ".join(EMBEDDING_KINDS), field="embedding.kind")
    if e["kind"] == "endpoint":
        if not isinstance(e.get("endpoint"), str) or not _ALIAS.match(e["endpoint"]):
            raise _bad("embedding.endpoint must name a gateway endpoint", field="embedding.endpoint")
    else:
        e["endpoint"] = None
    if e["kind"] == "hashing":
        e["dim"] = _int("embedding", "dim", e["dim"] or s.ragops_hashing_dim, 64, 2048)
    elif e.get("dim") is not None:
        e["dim"] = _int("embedding", "dim", e["dim"], 2, 8192)
    i = out["index"]
    if i["backend"] not in INDEX_BACKENDS:
        raise _bad("index.backend is not one of " + ", ".join(INDEX_BACKENDS), field="index.backend")
    r = out["retrieval"]
    if r["mode"] not in RETRIEVAL_MODES:
        raise _bad("retrieval.mode is not one of " + ", ".join(RETRIEVAL_MODES), field="retrieval.mode")
    if r["mode"] != "keyword" and e["kind"] == "none":
        raise _bad("dense and hybrid retrieval need an embedding policy other than 'none'", field="retrieval.mode")
    r["top_k"] = _int("retrieval", "top_k", r["top_k"], 1, 20)
    ms = r.get("min_score")
    if ms is not None and (isinstance(ms, bool) or not isinstance(ms, (int, float)) or not 0 <= ms <= 1):
        raise _bad("retrieval.min_score must be a number from 0 to 1", field="retrieval.min_score")
    g = out["generation"]
    if g.get("endpoint") is not None and (not isinstance(g["endpoint"], str) or not _ALIAS.match(g["endpoint"])):
        raise _bad("generation.endpoint must name a gateway endpoint", field="generation.endpoint")
    if g.get("prompt") is not None and (not isinstance(g["prompt"], str) or not 1 <= len(g["prompt"]) <= 100):
        raise _bad("generation.prompt must be a registry reference such as name:production", field="generation.prompt")
    if g.get("system") is not None and (not isinstance(g["system"], str) or len(g["system"]) > 4000):
        raise _bad("generation.system is limited to 4000 characters", field="generation.system")
    g["max_context_chars"] = _int("generation", "max_context_chars", g["max_context_chars"], 500, 30000)
    g["max_tokens"] = _int("generation", "max_tokens", g["max_tokens"], 16, 4000)
    return out


#: A change in these sections needs a re-cut / re-embed / re-index; the others apply at once.
REBUILD_SECTIONS = ("chunking", "embedding", "index")


def needs_rebuild(old: dict[str, Any], new: dict[str, Any]) -> bool:
    return any(old.get(s) != new.get(s) for s in REBUILD_SECTIONS)


# ------------------------------------------------------------------ chunking

_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(¿¡ÁÉÍÓÚÑ])")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)


def _finish(items: list[tuple[int | None, str]]) -> list[Chunk]:
    out: list[Chunk] = []
    for page, text in items:
        text = text.strip()
        if not text:
            continue
        terms = term_counts(text)
        if terms:
            out.append(Chunk(len(out), page, text, terms))
    return out


def _fixed(pages: list[tuple[int | None, str]], size: int, overlap: int) -> list[tuple[int | None, str]]:
    out: list[tuple[int | None, str]] = []
    for page, text in pages:
        flat = " ".join(text.split())
        start = 0
        while start < len(flat):
            end = min(start + size, len(flat))
            if end < len(flat):
                cut = flat.rfind(" ", start + size // 2, end)
                end = cut if cut > start else end
            out.append((page, flat[start:end]))
            if end >= len(flat):
                break
            nxt = max(end - overlap, start + 1)
            # begin the next window on a word boundary
            sp = flat.find(" ", nxt)
            start = (sp + 1) if 0 <= sp < end else nxt
    return out


def _sentences(pages: list[tuple[int | None, str]], size: int, overlap: int) -> list[tuple[int | None, str]]:
    out: list[tuple[int | None, str]] = []
    for page, text in pages:
        sents: list[str] = []
        for para in re.split(r"\n\s*\n", text):
            para = " ".join(para.split())
            if para:
                sents.extend(x for x in _SENT.split(para) if x)
        buf: list[str] = []
        length = 0
        for sent in sents:
            if buf and length + len(sent) + 1 > size:
                out.append((page, " ".join(buf)))
                keep: list[str] = []
                n = 0
                for prev in reversed(buf):  # overlap = whole trailing sentences up to ``overlap`` chars
                    if n + len(prev) > overlap:
                        break
                    keep.insert(0, prev)
                    n += len(prev) + 1
                buf, length = keep, sum(len(x) + 1 for x in keep)
            buf.append(sent[:size] if len(sent) > size else sent)
            length += len(buf[-1]) + 1
        if buf:
            out.append((page, " ".join(buf)))
    return out


def _markdown(pages: list[tuple[int | None, str]], size: int, overlap: int) -> list[tuple[int | None, str]]:
    out: list[tuple[int | None, str]] = []
    for page, text in pages:
        marks = list(_HEADING.finditer(text))
        if not marks:
            out.extend((page, c.text) for c in chunk_pages([(page, text)], size, overlap))
            continue
        spans = [(0, marks[0].start(), "")] if marks[0].start() > 0 else []
        for idx, m in enumerate(marks):
            end = marks[idx + 1].start() if idx + 1 < len(marks) else len(text)
            spans.append((m.end(), end, m.group(2)))
        for lo, hi, title in spans:
            body = text[lo:hi].strip()
            if not body:
                continue
            head = f"{title}\n\n" if title else ""
            for c in chunk_pages([(page, body)], max(size - len(head), 100), overlap):
                out.append((page, head + c.text))
    return out


def chunk(pages: list[tuple[int | None, str]], policy: dict[str, Any]) -> list[Chunk]:
    """Cut ``pages`` (``(page, text)``) with a chunking policy; chunks never cross pages."""
    strategy, size, overlap = policy["strategy"], int(policy["size"]), int(policy["overlap"])
    if strategy == "paragraph":
        return chunk_pages(pages, size, overlap)
    pieces = {"fixed": _fixed, "sentence": _sentences, "markdown": _markdown}[strategy](pages, size, overlap)
    return _finish(pieces)
