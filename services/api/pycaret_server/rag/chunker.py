"""Cut extracted text into overlapping passages and count their terms (BM25 input)."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

STOPWORDS = frozenset(
    """a an the and or of to in on at by for with from as is are was were be been it its this that these those
    do does did not no yes if then than so such can could should would will may might i you he she we they me my
    your our their what which who whom whose when where why how about into over under between per via
    el la los las un una unos unas y o de del al en por para con sin sobre entre es son era eran ser fue
    ha han he hemos que se su sus lo le les mi tu nos como mas pero si ni ya muy este esta estos estas ese esa
    have has had many much any some there here also just get give tell please
    cual cuales quien quienes cuando donde cuanto cuantos cuanta cuantas cuales hay""".split()
)
_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f​-‏‪-‮⁦-⁩﻿]")


def fold(text: str) -> str:
    """Lower case, accents removed."""
    d = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in d if not unicodedata.combining(c))


def tokenize(text: str) -> list[str]:
    """Content words: folded, no stop words, no one-letter tokens, light plural trim."""
    out = []
    for w in _WORD.findall(fold(text)):
        if len(w) < 2 or w in STOPWORDS:
            continue
        if len(w) > 4 and w.endswith("es"):
            w = w[:-2]
        elif len(w) > 3 and w.endswith("s"):
            w = w[:-1]
        out.append(w[:40])
    return out


def term_counts(text: str) -> dict[str, int]:
    return dict(Counter(tokenize(text)))


def clean(text: str) -> str:
    """Control, format and bidi characters out; runs of blanks collapsed; blank lines kept."""
    text = _CTRL.sub(" ", text.replace("\r\n", "\n").replace("\r", "\n"))
    text = re.sub(r"[ \t\f\v]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


@dataclass
class Chunk:
    ordinal: int
    page: int | None
    text: str
    terms: dict[str, int]


_SENT_END = re.compile(r"(?<=[.!?;:])\s+")


def _pieces(text: str, size: int) -> list[str]:
    """Paragraphs, split further on sentences, and on words when one is still too long."""
    out: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = " ".join(para.split())
        if not para:
            continue
        if len(para) <= size:
            out.append(para)
            continue
        for sent in _SENT_END.split(para):
            while len(sent) > size:
                cut = sent.rfind(" ", 0, size)
                cut = cut if cut > size // 2 else size
                out.append(sent[:cut].strip())
                sent = sent[cut:].strip()
            if sent:
                out.append(sent)
    return out


def chunk_pages(pages: list[tuple[int | None, str]], size: int, overlap: int) -> list[Chunk]:
    """Chunks of about ``size`` characters; never across pages; ``overlap`` characters repeat."""
    overlap = min(overlap, size // 2)
    chunks: list[Chunk] = []
    for page, text in pages:
        buf = ""
        for piece in _pieces(text, size):
            if buf and len(buf) + 1 + len(piece) > size:
                chunks.append(Chunk(len(chunks), page, buf, {}))
                tail = buf[-overlap:] if overlap else ""
                # start the next chunk on a word boundary
                tail = tail[tail.find(" ") + 1 :] if " " in tail else ""
                buf = (tail + " " + piece).strip() if tail else piece
            else:
                buf = (buf + " " + piece).strip() if buf else piece
        if buf:
            chunks.append(Chunk(len(chunks), page, buf, {}))
    out = []
    for c in chunks:
        c.terms = term_counts(c.text)
        if c.terms:
            c.ordinal = len(out)
            out.append(c)
    return out
