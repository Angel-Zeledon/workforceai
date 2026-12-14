"""Masking rules: personal data replaced in span payloads before they are stored.

A rule is a built-in detector (email, phone, payment card, IBAN, national id number, IPv4
address) or a regular expression of the workspace's own, with the text that replaces each
match. Rules apply to every app or to one app (OTLP ``service.name``). Detectors that have a
checksum (cards: Luhn; IBAN: mod 97; Spanish DNI / NIE: check letter) only mask numbers that
pass it, so order ids and timestamps stay readable.

Rules run in a fixed order (cards and IBANs before phones, own expressions last) so that a
long number is masked once, by the most specific detector.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError

DETECTORS = ("email", "phone", "card", "iban", "id_number", "ip_address", "regex")
DEFAULT_REPLACEMENT = {
    "email": "[EMAIL]",
    "phone": "[PHONE]",
    "card": "[CARD]",
    "iban": "[IBAN]",
    "id_number": "[ID]",
    "ip_address": "[IP]",
    "regex": "[MASKED]",
}
#: Detectors run in this order; a span's text is masked by each enabled rule in turn.
_ORDER = {d: n for n, d in enumerate(("card", "iban", "id_number", "email", "ip_address", "phone", "regex"))}
MAX_PATTERN = 300
MAX_TEST_TEXT = 20_000

_EMAIL = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})*\.[A-Za-z]{2,24}\b")
_IPV4 = re.compile(r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?![\d.]*\d)")
_CARD = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-]*\d)")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}\b")
_ID = re.compile(r"\b(?:\d{3}-\d{2}-\d{4}|\d{8}-?[A-Za-z]|[XYZxyz]-?\d{7}-?[A-Za-z])\b")
_PHONE = re.compile(r"(?<![\w+])\+?\(?\d[\d ().-]{6,22}\d(?![\w])")
_DATE_LIKE = re.compile(r"^(?:\d{4}[-./]\d{1,2}[-./]\d{1,2}|\d{1,2}[-./]\d{1,2}[-./]\d{2,4})(?!\d)")
_DNI_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"
#: A quantified group that itself contains a quantifier, e.g. ``(a+)+``: slow on some inputs.
_NESTED_QUANT = re.compile(r"\((?:[^()\\]|\\.)*[+*}](?:[^()\\]|\\.)*\)\s*[+*{]")


def _digits(s: str) -> str:
    return "".join(c for c in s if c.isdigit())


def luhn_ok(number: str) -> bool:
    d = _digits(number)
    if not 13 <= len(d) <= 19 or len(set(d)) == 1:
        return False
    total = 0
    for i, ch in enumerate(reversed(d)):
        n = int(ch)
        if i % 2:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def iban_ok(value: str) -> bool:
    v = value.replace(" ", "").upper()
    if not 15 <= len(v) <= 34:
        return False
    moved = v[4:] + v[:4]
    try:
        num = int("".join(str(int(c, 36)) for c in moved))
    except ValueError:
        return False
    return num % 97 == 1


def id_ok(value: str) -> bool:
    v = value.replace("-", "").upper()
    if len(v) == 9 and v.isdigit():  # US SSN (written with dashes)
        area, group, serial = v[:3], v[3:5], v[5:]
        return area not in ("000", "666") and area[0] != "9" and group != "00" and serial != "0000"
    if len(v) == 9 and v[0] in "XYZ":  # Spanish NIE
        v = str("XYZ".index(v[0])) + v[1:]
    if len(v) == 9 and v[:8].isdigit() and v[8].isalpha():  # Spanish DNI
        return _DNI_LETTERS[int(v[:8]) % 23] == v[8]
    return False


def phone_ok(value: str) -> bool:
    d = _digits(value)
    v = value.strip()
    if not 8 <= len(d) <= 15 or _DATE_LIKE.match(v) or _IPV4.fullmatch(v):
        return False
    if v.startswith("+"):
        return True
    seps = {c for c in v if c in " ().-"}
    if seps == {"."}:  # 3.14159265 is a number; 555.123.4567 a phone
        return v.count(".") >= 2
    # Plain digit runs without a + or separators are usually ids or amounts, not phones.
    return bool(seps)


_BUILTIN: dict[str, tuple[re.Pattern[str], Callable[[str], bool] | None]] = {
    "email": (_EMAIL, None),
    "ip_address": (_IPV4, None),
    "card": (_CARD, luhn_ok),
    "iban": (_IBAN, iban_ok),
    "id_number": (_ID, id_ok),
    "phone": (_PHONE, phone_ok),
}


def _invalid(reason: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "genai_mask_rule_invalid",
        "the masking rule is not valid",
        reason=reason,
    )


def compile_pattern(pattern: str | None) -> re.Pattern[str]:
    """Check and compile a rule's own expression (422 ``genai_mask_rule_invalid``)."""
    p = (pattern or "").strip()
    if not p:
        raise _invalid("pattern_required")
    if len(p) > MAX_PATTERN:
        raise _invalid("pattern_too_long")
    if _NESTED_QUANT.search(p) or re.search(r"\\[1-9]", p):
        raise _invalid("pattern_too_complex")
    try:
        rx = re.compile(p)
    except re.error as exc:
        raise _invalid("pattern_syntax") from exc
    if rx.search("") is not None:
        raise _invalid("pattern_matches_empty")
    return rx


@dataclass
class Rule:
    name: str
    detector: str
    replacement: str
    pattern: str | None = None
    service: str | None = None

    def __post_init__(self) -> None:
        if self.detector not in DETECTORS:
            raise _invalid("detector")
        if self.detector == "regex":
            self._rx = compile_pattern(self.pattern)
            self._check: Callable[[str], bool] | None = None
        else:
            self._rx, self._check = _BUILTIN[self.detector]

    def applies_to(self, service_name: str | None) -> bool:
        return self.service is None or self.service == service_name

    def apply(self, text: str) -> tuple[str, int]:
        n = 0

        def sub(m: re.Match[str]) -> str:
            nonlocal n
            if self._check is not None and not self._check(m.group(0)):
                return m.group(0)
            n += 1
            return self.replacement

        return self._rx.sub(sub, text), n


def sort_rules(rules: Iterable[Rule]) -> list[Rule]:
    return sorted(rules, key=lambda r: _ORDER.get(r.detector, 99))


def mask_text(text: str, rules: list[Rule]) -> tuple[str, dict[str, int]]:
    """``text`` with every rule applied, and the matches per rule name."""
    counts: dict[str, int] = {}
    for r in rules:
        text, n = r.apply(text)
        if n:
            counts[r.name] = counts.get(r.name, 0) + n
    return text, counts


def rule_from_row(row: Any) -> Rule | None:
    """A stored rule as a :class:`Rule`; ``None`` when it no longer compiles (skipped)."""
    try:
        return Rule(
            name=row.name,
            detector=row.detector,
            replacement=row.replacement,
            pattern=row.pattern,
            service=row.service,
        )
    except ApiError:
        return None


class Masker:
    """The enabled rules of one workspace, applied to spans of one ingest batch."""

    def __init__(self, rules: list[Rule]) -> None:
        self.rules = sort_rules(rules)
        self._by_service: dict[str | None, list[Rule]] = {}

    @classmethod
    def for_workspace(cls, db: Session, workspace_id: str) -> Masker:
        from pycaret_server.genai.models import GenaiMaskRule

        rows = db.scalars(
            select(GenaiMaskRule).where(
                GenaiMaskRule.workspace_id == workspace_id, GenaiMaskRule.enabled.is_(True)
            )
        )
        return cls([r for r in (rule_from_row(row) for row in rows) if r is not None])

    def __bool__(self) -> bool:
        return bool(self.rules)

    def rules_for(self, service_name: str | None) -> list[Rule]:
        if service_name not in self._by_service:
            self._by_service[service_name] = [r for r in self.rules if r.applies_to(service_name)]
        return self._by_service[service_name]

    def text(self, value: str | None, rules: list[Rule], counts: dict[str, int]) -> str | None:
        if not value or not rules:
            return value
        out, c = mask_text(value, rules)
        for k, v in c.items():
            counts[k] = counts.get(k, 0) + v
        return out

    def value(self, value: Any, rules: list[Rule], counts: dict[str, int]) -> Any:
        """Strings are masked; lists and dicts are masked element by element."""
        if isinstance(value, str):
            return self.text(value, rules, counts)
        if isinstance(value, list):
            return [self.value(v, rules, counts) for v in value]
        if isinstance(value, dict):
            return {k: self.value(v, rules, counts) for k, v in value.items()}
        return value
