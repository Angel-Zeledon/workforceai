"""Payment cards and IBANs inside free text, also when other numbers or words touch them.

A pattern alone cannot say where such a number ends: in ``4111 1111 1111 1111 600 123 456`` or
``ES91 2100 0418 4502 0005 1332 BBVA`` it runs into the next token, the checksum of the longer
text fails, and the number would be missed. These functions test every stretch that starts and
ends where a group does, and keep the ones whose checksum passes. Stretches that overlap are
joined, so a doubtful case hides too much instead of leaving part of a number readable.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

#: Digit groups joined by single spaces or dashes.
_DIGIT_RUN = re.compile(r"(?<!\d)\d+(?:[ -]\d+)*(?!\d)")
_GROUP = re.compile(r"\d+")
#: How cards are written in groups. Inside a longer run only these shapes count, so that parts of
#: order numbers and dates are not taken for cards.
_CARD_SHAPES = frozenset({(4, 4, 4, 4), (4, 6, 5), (4, 6, 4), (4, 4, 4, 4, 3), (4, 4, 4, 1), (4, 4, 5)})
_MAX_GROUPS = max(len(s) for s in _CARD_SHAPES)
_FIRST_DIGITS = "23456"  # of the card networks
_IBAN_START = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}")
_IBAN_TOKEN = re.compile(r" ?[A-Z0-9]+(?![A-Za-z0-9])")
#: 34 characters, each with a space before it at most.
_IBAN_MAX_TEXT = 68

Span = tuple[int, int]


def luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def card_ok(digits: str) -> bool:
    return 13 <= len(digits) <= 19 and len(set(digits)) > 1 and luhn(digits)


def iban_ok(value: str) -> bool:
    v = value.replace(" ", "").upper()
    if not 15 <= len(v) <= 34:
        return False
    try:
        return int("".join(str(int(c, 36)) for c in v[4:] + v[:4])) % 97 == 1
    except ValueError:
        return False


def join_spans(spans: Iterable[Span]) -> list[Span]:
    out: list[Span] = []
    for a, b in sorted(spans):
        if out and a < out[-1][1]:
            out[-1] = (out[-1][0], max(b, out[-1][1]))
        else:
            out.append((a, b))
    return out


def card_spans(text: str) -> list[Span]:
    found: list[Span] = []
    for run in _DIGIT_RUN.finditer(text):
        whole = re.sub(r"\D", "", run.group(0))
        if len(whole) < 13:
            continue
        # The number on its own, however it is grouped. After a dash it is usually the tail of an id.
        after_dash = run.start() > 0 and text[run.start() - 1] == "-"
        if card_ok(whole) and (whole[0] in _FIRST_DIGITS or not after_dash):
            found.append(run.span())
            continue
        groups = [m.span() for m in _GROUP.finditer(text, *run.span())]
        for i, (start, _) in enumerate(groups):
            if text[start] not in _FIRST_DIGITS:
                continue
            for j in range(i, min(i + _MAX_GROUPS, len(groups))):
                shape = tuple(b - a for a, b in groups[i : j + 1])
                if len(shape) > 1 and shape not in _CARD_SHAPES:
                    continue
                end = groups[j][1]
                if card_ok(re.sub(r"\D", "", text[start:end])):
                    found.append((start, end))
    return join_spans(found)


def iban_spans(text: str) -> list[Span]:
    found: list[Span] = []
    for m in _IBAN_START.finditer(text):
        end, best = m.end(), None
        # One token at a time (the first may hold the whole number); the longest valid one wins.
        while (tok := _IBAN_TOKEN.match(text, end)) and tok.end() - m.start() <= _IBAN_MAX_TEXT:
            end = tok.end()
            if iban_ok(text[m.start() : end]):
                best = end
        if best is not None:
            found.append((m.start(), best))
    return join_spans(found)


def replace_spans(text: str, spans: list[Span], with_: Callable[[int], str]) -> str:
    """``text`` with each span replaced by ``with_(its length)``."""
    out, last = [], 0
    for a, b in spans:
        out += [text[last:a], with_(b - a)]
        last = b
    return "".join([*out, text[last:]])
