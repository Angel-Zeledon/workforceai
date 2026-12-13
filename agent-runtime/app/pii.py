"""Enmascarado de datos personales antes de llegar al modelo (identificadores nacionales y bancarios).

Por defecto, ningun RFC, CURP, DNI/NIE, NSS, IBAN, CLABE, pasaporte ni codigo de diagnostico sale hacia el proveedor
del modelo: cada valor se cambia por un marcador estable DENTRO DE UNA SOLICITUD (``[CURP-1]``: el mismo valor, el mismo
marcador) y el modelo puede seguir hablando de el. Al volver la respuesta, los marcadores se reemplazan por los valores
reales de ESA misma solicitud (y de ninguna otra: cada solicitud tiene su propio ``PiiMasker``, nada es global).

Modos (``house_rules.pii_mode``, decide el servidor por departamento; el valor por defecto es ``mask``):
  - ``mask``   : se enmascara y la respuesta recupera los valores reales (el entregable es util para quien los escribio).
  - ``strict`` : se enmascara y la respuesta NUNCA los recupera (los marcadores quedan tal cual).
  - ``allow``  : el departamento declaro que la tarea necesita los identificadores (p. ej. nomina): no se toca nada.

Validacion estricta para no inventar falsos positivos: digito de control en CLABE, mod 97 en IBAN, letra en DNI/NIE,
estructura y fecha real en CURP/RFC; NSS, pasaporte y diagnosticos solo con una palabra de contexto delante.

Lo que NO hace: no entiende texto libre de salud ("tiene diabetes") ni nombres propios; ver docs/seguridad-datos-y-retencion.md.
"""
from __future__ import annotations

import datetime as _dt
import os
import re
from typing import Any, Callable

from .pii_detect import (DlpPolicy, PolicyBlocked, find_card, find_email, find_phone,  # noqa: F401
                         find_salary)

MODES = ("mask", "strict", "allow")
# Never touched: credentials and image payloads (base64 can contain any digit run).
_SKIP_KEYS = frozenset({"images", "provider_credentials", "credential", "dlp_rules",
                        "gateway", "model_tiers", "cache_scope"})

_KINDS = ("CURP", "RFC", "NSS", "DNI", "NIE", "IBAN", "CLABE", "PASAPORTE", "CIE10",
          "SALARIO", "EMAIL", "TEL", "TARJETA", "RESERVADO")
_KIND_ALT = "|".join(_KINDS)
# A marker typed (or planted in a file) by someone else: it is defused so it can never be "restored".
_LOOKALIKE = re.compile(rf"\[((?:{_KIND_ALT})-\d+)\]")
_MARKER = re.compile(rf"\[((?:{_KIND_ALT})-\d+)\]")


def normalize_mode(value: Any) -> str:
    """Unknown or empty -> the operator default; an unknown operator default -> mask (fail closed)."""
    v = str(value or "").strip().lower()
    if v in MODES:
        return v
    d = os.getenv("PII_DEFAULT_MODE", "mask").strip().lower()
    return d if d in MODES else "mask"


# ---------------------------------------------------------------- validators
_SEP = r"(?:[ \t\-]|\r?\n)"  # one separator inside a number written in groups (or split over two lines)
_NOT_AFTER = r"(?<![A-Za-z0-9])"
_NOT_BEFORE = r"(?![A-Za-z0-9])"


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _alnum(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", s).upper()


def _valid_date(yy: str, mm: str, dd: str) -> bool:
    try:
        m, d = int(mm), int(dd)
        if not (1 <= m <= 12):
            return False
        # year is two digits: 4-digit leap years are ambiguous, so February 29 is accepted
        year = 2000 if m == 2 and d == 29 else 2001
        _dt.date(year, m, d)
        return True
    except ValueError:
        return False


_CURP_STATES = ("AS|BC|BS|CC|CL|CM|CS|CH|DF|DG|GT|GR|HG|JC|MC|MN|MS|NT|NL|OC|PL|QT|QR|SP|SL|SR|TC|TS|TL|VZ|YN|ZS|NE")
_CURP_RE = re.compile(
    rf"{_NOT_AFTER}([A-Z]{{4}}\d{{6}}[HMX](?:{_CURP_STATES})[B-DF-HJ-NP-TV-Z]{{3}}[A-Z0-9]\d){_NOT_BEFORE}", re.I)
_RFC_RE = re.compile(rf"{_NOT_AFTER}([A-ZÑ&]{{3,4}}\d{{6}}[A-Z0-9]{{3}}){_NOT_BEFORE}", re.I)
_DNI_RE = re.compile(rf"{_NOT_AFTER}(\d{{8}}[ \-]?[A-Za-z]){_NOT_BEFORE}")
_NIE_RE = re.compile(rf"{_NOT_AFTER}([XYZxyz][ \-]?\d{{7}}[ \-]?[A-Za-z]){_NOT_BEFORE}")
_IBAN_RE = re.compile(
    rf"{_NOT_AFTER}([A-Za-z]{{2}}\d{{2}}(?:{_SEP}?[A-Za-z0-9]{{4}}){{2,7}}(?:{_SEP}?[A-Za-z0-9]{{1,3}})?)", re.I)
_CLABE_RE = re.compile(rf"(?<![A-Za-z0-9])(?<!\d[ \-])(\d(?:{_SEP}?\d){{17}})(?![A-Za-z0-9])(?!{_SEP}?\d)")
_CTX_GAP = r"[ \t]*(?:(?:es|is|fue|was)\b)?[ \t]*[:=#.\-]*[ \t]*(?:n[uú]m(?:ero)?\.?|no\.?|n[°º])?[ \t]*[:=#.\-]*[ \t]*"
_NSS_RE = re.compile(
    rf"(?:\bnss\b|\bimss\b|n[uú]mero de seguridad social|seguro social|social security(?: number)?|\bssn\b|afiliaci[oó]n){_CTX_GAP}"
    rf"(\d(?:[ \-]?\d){{10}})(?![A-Za-z0-9])(?![ \-]?\d)", re.I)
_PASSPORT_RE = re.compile(
    rf"(?:\bpasaporte\b|\bpassport\b|\bpasaporte n[uú]m){_CTX_GAP}([A-Z0-9]{{6,9}})(?![A-Za-z0-9])", re.I)
_CIE_RE = re.compile(
    r"(?:\bcie[ -]?10\b|\bicd[ -]?10\b|\bdiagn[oó]stico\b|\bdiagnosis\b|\bcie\b)[ \t]*[:=\-]?[ \t]*"
    r"((?:[A-TV-Z]\d{2}(?:\.\d{1,4})?)(?:[ ,;]+[A-TV-Z]\d{2}(?:\.\d{1,4})?)*)(?![A-Za-z0-9])", re.I)

# Value length of each IBAN country that matters for a corporate (others: only the general 15..34 limits + mod 97).
_IBAN_LEN = {"ES": 24, "DE": 22, "FR": 27, "IT": 27, "PT": 25, "GB": 22, "NL": 18, "BE": 16, "CH": 21, "AT": 20,
             "IE": 22, "LU": 20, "PL": 28, "SE": 24, "NO": 15, "DK": 18, "FI": 18, "GR": 27, "CZ": 24, "RO": 24,
             "HU": 28, "SK": 24, "BR": 29, "CR": 22, "DO": 28, "GT": 28, "SV": 28, "AE": 23, "SA": 24, "TR": 26}
_DNI_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"


def _iban_ok(raw: str) -> bool:
    v = _alnum(raw)
    if not (15 <= len(v) <= 34) or not v[:2].isalpha() or not v[2:4].isdigit():
        return False
    want = _IBAN_LEN.get(v[:2])
    if want is not None and len(v) != want:
        return False
    n = "".join(str(int(c, 36)) for c in v[4:] + v[:4])
    return int(n) % 97 == 1


def _clabe_ok(raw: str) -> bool:
    d = _digits(raw)
    if len(d) != 18 or d[:3] == "000":
        return False
    total = sum((int(c) * (3, 7, 1)[i % 3]) % 10 for i, c in enumerate(d[:17]))
    return (10 - total % 10) % 10 == int(d[17])


def _curp_ok(raw: str) -> bool:
    v = raw.upper()
    return _valid_date(v[4:6], v[6:8], v[8:10])


def _rfc_ok(raw: str) -> bool:
    v = raw.upper()
    head = 4 if re.fullmatch(r"[A-ZÑ&]{4}\d{6}[A-Z0-9]{3}", v) else 3
    if len(v) != head + 9:
        return False
    return _valid_date(v[head:head + 2], v[head + 2:head + 4], v[head + 4:head + 6])


def _dni_ok(raw: str) -> bool:
    v = _alnum(raw)
    return len(v) == 9 and v[:8].isdigit() and _DNI_LETTERS[int(v[:8]) % 23] == v[8]


def _nie_ok(raw: str) -> bool:
    v = _alnum(raw)
    if len(v) != 9 or v[0] not in "XYZ" or not v[1:8].isdigit():
        return False
    return _DNI_LETTERS[int("XYZ".index(v[0]) * 10 ** 7 + int(v[1:8])) % 23] == v[8]


def _nss_ok(raw: str) -> bool:
    d = _digits(raw)
    if len(d) != 11:
        return False
    total = 0
    for i, c in enumerate(d[:10]):
        n = int(c) * (1 if i % 2 == 0 else 2)
        total += n - 9 if n > 9 else n
    return (10 - total % 10) % 10 == int(d[10])


def _passport_ok(raw: str) -> bool:
    v = _alnum(raw)
    return any(c.isdigit() for c in v)


Finder = Callable[[str], "list[tuple[int, int, str, str]]"]  # (start, end, kind, normalized key)


def _simple(kind: str, pat: re.Pattern[str], ok: Callable[[str], bool], norm: Callable[[str], str] = _alnum, group: int = 1) -> Finder:
    def find(text: str) -> list[tuple[int, int, str, str]]:
        out = []
        for m in pat.finditer(text):
            val = m.group(group)
            if ok(val):
                out.append((m.start(group), m.end(group), kind, norm(val)))
        return out
    return find


def _find_iban(text: str) -> list[tuple[int, int, str, str]]:
    """The regex is greedy and may swallow the next word ("... 1332 pero"): the longest prefix that IS a valid IBAN wins."""
    out = []
    pos = 0
    for m in _IBAN_RE.finditer(text):
        if m.start(1) < pos:
            continue
        start, span = m.start(1), m.group(1)
        idx = [i for i, c in enumerate(span) if c.isalnum()]
        for n in range(min(len(idx), 34), 14, -1):
            end = start + idx[n - 1] + 1
            if end < len(text) and text[end].isalnum():
                continue
            if _iban_ok(span[:idx[n - 1] + 1]):
                out.append((start, end, "IBAN", _alnum(span[:idx[n - 1] + 1])))
                pos = end
                break
    return out


def _cie(text: str) -> list[tuple[int, int, str, str]]:
    return [(m.start(1), m.end(1), "CIE10", _alnum(m.group(1))) for m in _CIE_RE.finditer(text)]


# Order = priority when two detectors overlap (the earlier one wins).
_FINDERS: tuple[Finder, ...] = (
    _find_iban,
    _simple("CLABE", _CLABE_RE, _clabe_ok, _digits),
    _simple("CURP", _CURP_RE, _curp_ok),
    _simple("RFC", _RFC_RE, _rfc_ok),
    _simple("NIE", _NIE_RE, _nie_ok),
    _simple("DNI", _DNI_RE, _dni_ok),
    _simple("NSS", _NSS_RE, _nss_ok, _digits),
    _simple("PASAPORTE", _PASSPORT_RE, _passport_ok),
    _cie,
    find_salary,
    find_email,
    find_phone,
)
# Detector of the data-protection rules (internal/dlp) -> (marker kind, the finder the runtime has for it).
_POLICY_FINDERS: dict[str, tuple[str, Finder]] = {
    "iban": ("IBAN", _find_iban), "clabe": ("CLABE", _FINDERS[1]), "curp": ("CURP", _FINDERS[2]),
    "rfc": ("RFC", _FINDERS[3]), "dni": ("DNI", _FINDERS[5]), "nss": ("NSS", _FINDERS[6]),
    "email": ("EMAIL", find_email), "card": ("TARJETA", find_card),
}


class PiiMasker:
    """The masking state of ONE request. Never share an instance between requests."""

    def __init__(self, mode: str = "mask", policy: Any = None) -> None:
        self.mode = normalize_mode(mode)
        self.policy = policy if isinstance(policy, DlpPolicy) else DlpPolicy(policy, _POLICY_FINDERS)
        self._ids: dict[tuple[str, str], str] = {}  # (kind, normalized value) -> marker
        self._values: dict[str, str] = {}  # marker -> the value as first written
        self._count: dict[str, int] = {}

    @property
    def active(self) -> bool:
        return self.mode != "allow" or not self.policy.empty

    @property
    def restores(self) -> bool:
        return self.mode in ("mask", "allow")  # allow: only the department's own rules acted; the answer gets values back

    def _marker(self, kind: str, key: str, original: str) -> str:
        mk = self._ids.get((kind, key))
        if mk is None:
            n = self._count[kind] = self._count.get(kind, 0) + 1
            mk = f"[{kind}-{n}]"
            self._ids[(kind, key)] = mk
            self._values[mk] = original
        return mk

    def mask(self, text: str) -> str:
        if not self.active or not isinstance(text, str) or not text:
            return text
        # A marker that was already in the text is not ours: defuse it so restore() can never act on it.
        text = _LOOKALIKE.sub(r"(\1)", text)
        found: list[tuple[int, int, str, str]] = []
        if not self.policy.empty:  # the department's rules go first: they win an overlap
            blocked: list[str] = []
            for s, e, kind, key, act in self.policy.find(text):
                if act == "block":
                    blocked.append(self.policy.label(kind))
                elif not any(s < fe and fs < e for fs, fe, _k, _n in found):
                    found.append((s, e, kind, key))
            if blocked:
                raise PolicyBlocked(sorted(set(blocked)))
        if self.mode != "allow":
            for find in _FINDERS:
                for s, e, kind, key in find(text):
                    if not any(s < fe and fs < e for fs, fe, _k, _n in found):
                        found.append((s, e, kind, key))
        if not found:
            return text
        found.sort()
        out, pos = [], 0
        for s, e, kind, key in found:
            out.append(text[pos:s])
            out.append(self._marker(kind, key, text[s:e]))
            pos = e
        out.append(text[pos:])
        return "".join(out)

    def restore(self, text: str) -> str:
        if not self.restores or not isinstance(text, str) or not self._values or "[" not in text:
            return text
        return _MARKER.sub(lambda m: self._values.get(m.group(0), m.group(0)), text)

    def mask_any(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.mask(value)
        if isinstance(value, list):
            return [self.mask_any(v) for v in value]
        if isinstance(value, dict):
            return {k: (v if k in _SKIP_KEYS else self.mask_any(v)) for k, v in value.items()}
        return value

    def restore_any(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.restore(value)
        if isinstance(value, list):
            return [self.restore_any(v) for v in value]
        if isinstance(value, dict):
            return {k: self.restore_any(v) for k, v in value.items()}
        return value

    def stats(self) -> dict[str, int]:
        """How many distinct values of each kind were masked (counts only: never the values)."""
        return dict(self._count)
