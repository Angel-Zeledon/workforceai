"""Detectores de salarios, correos, telefonos y tarjetas, y las reglas de proteccion de datos del departamento.

Regla de oro: un falso positivo (enmascarar el total de una factura, una fecha o un numero de pedido) rompe el trabajo
de la gente tanto como una fuga. Por eso cada detector exige contexto o una forma que no puede ser otra cosa:
  - salario: un importe solo se enmascara con una palabra de compensacion (salario, sueldo, nomina, salary, payroll,
    bonus, compensation, salario...) pegada a el, con un hueco corto de palabras normales (sin punto ni punto y coma);
  - telefono: solo con prefijo internacional (+52 ...), con lada entre parentesis ((55) 1234 5678) o con una palabra de
    telefono delante (tel, celular, movil, whatsapp, phone...). Un numero suelto de 10 digitos NO es un telefono;
  - correo: forma estandar de direccion;
  - tarjeta: Luhn, solo cuando una regla del departamento la pide.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Callable

Hit = "tuple[int, int, str, str]"  # (start, end, kind, normalized key)


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.casefold()) if unicodedata.category(c) != "Mn")


# ---------------------------------------------------------------- salaries
_SAL_WORD = (r"(?:salari[oa]s?|sueldos?|n[oó]minas?|salary|salaries|payroll|pay\s?check|wages?|bonus(?:es)?|bonos?|"
             r"compensation|compensaci[oó]n(?:es)?|remuneraci[oó]n(?:es)?|aguinaldo|sal[aá]rios?|folha de pagamento|"
             r"remunera[cç][aã]o|gratifica[cç][aã]o|b[oô]nus)")
_CUR_PFX = r"(?:R\$|US\$|MX\$|USD|MXN|EUR|BRL|GBP|[$€£])"
_CUR_SFX = (r"(?:[ \t]?(?:k|mil|mxn|usd|eur|brl|gbp|pesos|euros?|reais|real|d[oó]lares|dollars|mdp|mdd)(?![A-Za-z0-9])|"
            r"[ \t]?[€$])")
_NUM = r"\d{1,3}(?:[.,' ]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
_AMOUNT_CUR = rf"(?:{_CUR_PFX}[ \t]?(?:{_NUM})(?:{_CUR_SFX})?|(?:{_NUM}){_CUR_SFX})"
_AMOUNT_GROUPED = r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?"  # 25,000  1.200,50 (no currency written)
_W = r"[A-Za-zÁÉÍÓÚáéíóúñÑçãõ]+"
_GAP_FWD = rf"(?:[ \t]*(?:{_W}(?:[ \t]+|(?=[:=]))|[:=][ \t]*)){{0,5}}"
_SAL_FWD = re.compile(
    rf"(?<![A-Za-z0-9]){_SAL_WORD}[ \t]*{_GAP_FWD}({_AMOUNT_CUR}|{_AMOUNT_GROUPED})(?![A-Za-z0-9])(?![/\-]\d)", re.I)
_SAL_BARE = re.compile(
    rf"(?<![A-Za-z0-9]){_SAL_WORD}(?:[ \t]+(?:bruto|neto|base|mensual|anual|gross|net|monthly|annual|mensal|l[ií]quido))*"
    r"[ \t]*(?:de|of|is|es|fue|was|[:=]|a|at|igual a|equals?|é|foi)[ \t]*(\d{4,9})(?![A-Za-z0-9])(?![.,/\-]\d)", re.I)
_BACK_GAP = (r"(?:[ \t]+(?:brutos?|netos?|mensuales?|mensual|anuales?|al mes|por mes|per month|monthly|annual|gross|net|"
             r"mensais|de|of|as|en|como|por|for|in|em|a t[ií]tulo de))*")
_SAL_BACK = re.compile(rf"(?<![A-Za-z0-9.,])({_AMOUNT_CUR}){_BACK_GAP}[ \t]+{_SAL_WORD}(?![A-Za-z0-9])", re.I)


def _year_like(v: str) -> bool:
    return v.isdigit() and 1900 <= int(v) <= 2100


def find_salary(text: str) -> "list[Hit]":
    out = []
    for pat in (_SAL_FWD, _SAL_BACK):
        for m in pat.finditer(text):
            v = m.group(1)
            if not any(c.isdigit() for c in v):
                continue
            out.append((m.start(1), m.end(1), "SALARIO", _digits(v)))
    for m in _SAL_BARE.finditer(text):
        v = m.group(1)
        if not _year_like(v):
            out.append((m.start(1), m.end(1), "SALARIO", v))
    return out


# ---------------------------------------------------------------- e-mail
_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+\-])([A-Za-z0-9][A-Za-z0-9._%+\-]{0,63}@(?:[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24})"
    r"(?![A-Za-z0-9@])")


def find_email(text: str) -> "list[Hit]":
    return [(m.start(1), m.end(1), "EMAIL", m.group(1).lower()) for m in _EMAIL_RE.finditer(text)]


# ---------------------------------------------------------------- phones
_PHONE_CTX = (r"(?:tel[eé]fonos?|tel|cel(?:ular)?|m[oó]vil|whats\s?app|wpp|phone|mobile|cell|fax|fone|telefone|"
              r"ll[aá]mame(?: al)?|llamar al|ligar al|call me(?: at)?)")
_NOT_PREV = r"(?<![A-Za-z0-9+.,$€£#/\-])"
_PH_INTL = re.compile(_NOT_PREV + r"(\+\d{1,3}(?:[ .\-]?\(?\d{1,4}\)?){2,6})(?![A-Za-z0-9])")
_PH_PAREN = re.compile(
    _NOT_PREV + r"(\(\d{2,4}\)[ .\-]?\d{3,5}[ .\-]?\d{4}|\(\d{2,4}\)[ .\-]?\d{2,3}[ .\-]?\d{2,3}[ .\-]?\d{2,3})(?![A-Za-z0-9])")
_PH_PLAIN = re.compile(
    rf"(?<![A-Za-z0-9]){_PHONE_CTX}[ \t]*(?:(?:es|is|fue|was|de|[:=.\-]|[Nn]o\.?|n[°º#])[ \t]*)*"
    r"((?:\+\d{1,3}[ .\-]?)?\(?\d{2,4}\)?(?:[ .\-]?\d{2,5}){1,4})(?![A-Za-z0-9])(?![ .\-]?\d)", re.I)


def _phone_ok(raw: str, with_ctx: bool) -> bool:
    d = _digits(raw)
    if not (8 <= len(d) <= 15) or len(set(d)) == 1:
        return False
    return not (with_ctx and len(d) < 9)


def find_phone(text: str) -> "list[Hit]":
    out = []
    for pat, ctx in ((_PH_INTL, False), (_PH_PAREN, False), (_PH_PLAIN, True)):
        for m in pat.finditer(text):
            v = m.group(1).rstrip(" .-")
            if _phone_ok(v, ctx):
                out.append((m.start(1), m.start(1) + len(v), "TEL", _digits(v)))
    return out


# ---------------------------------------------------------------- card (rules only)
_CARD_RE = re.compile(r"(?<![A-Za-z0-9])(\d{4}(?:[ \-]?\d{4}){2}[ \-]?\d{1,7})(?![A-Za-z0-9])(?![ \-]?\d)")


def _luhn(d: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(d)):
        n = int(c) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def find_card(text: str) -> "list[Hit]":
    out = []
    for m in _CARD_RE.finditer(text):
        d = _digits(m.group(1))
        if 13 <= len(d) <= 19 and _luhn(d):
            out.append((m.start(1), m.end(1), "TARJETA", d))
    return out


# ---------------------------------------------------------------- the department's own rules
class PolicyBlocked(Exception):
    """A rule of the department says this kind of data may not go to the model at all. ``kinds`` are plain labels."""

    def __init__(self, kinds: "list[str]") -> None:
        super().__init__(", ".join(kinds))
        self.kinds = kinds


_LABELS = {"IBAN": "IBAN", "CLABE": "CLABE", "CURP": "CURP", "RFC": "RFC", "DNI": "DNI o NIE",
           "NSS": "número de seguridad social", "EMAIL": "correo electrónico", "TARJETA": "tarjeta bancaria",
           "RESERVADO": "palabra reservada"}
MAX_KEYWORDS = 200


class DlpPolicy:
    """The data-protection rules of the request's department (internal/dlp, compiled by the server: the strictest
    action per detector wins): ``{"detectors": {"email": "mask"|"block"}, "keywords": [...], "keyword_action": ...}``.
    Absent or malformed means no rules (never an error)."""

    def __init__(self, raw: Any = None, finders: "dict[str, tuple[str, Callable[[str], list]]] | None" = None) -> None:
        self.detectors: dict[str, str] = {}
        self.keywords: list[str] = []
        self.keyword_action = "mask"
        self._finders = finders or {}
        if not isinstance(raw, dict):
            return
        dets = raw.get("detectors")
        if isinstance(dets, dict):
            for k, a in dets.items():
                if k in self._finders and a in ("mask", "block"):
                    self.detectors[k] = a
        kws = raw.get("keywords")
        if isinstance(kws, list):
            clean = {_fold(str(k)).strip() for k in kws if len(str(k).strip()) >= 3}
            self.keywords = sorted(clean, key=len, reverse=True)[:MAX_KEYWORDS]
        if raw.get("keyword_action") in ("mask", "block"):
            self.keyword_action = raw["keyword_action"]

    @property
    def empty(self) -> bool:
        return not self.detectors and not self.keywords

    def find(self, text: str) -> "list[tuple[int, int, str, str, str]]":
        """(start, end, kind, key, action) of what the rules ask about."""
        out = []
        for det, act in self.detectors.items():
            kind, fn = self._finders[det]
            out.extend((s, e, kind, key, act) for s, e, _k, key in fn(text))
        if self.keywords:
            folded: list[str] = []
            idx: list[int] = []
            for i, ch in enumerate(text):
                for c in _fold(ch):
                    folded.append(c)
                    idx.append(i)
            ft = "".join(folded)
            for kw in self.keywords:
                start = 0
                while True:
                    j = ft.find(kw, start)
                    if j < 0:
                        break
                    e = j + len(kw)
                    before = ft[j - 1] if j else " "
                    after = ft[e] if e < len(ft) else " "
                    if not before.isalnum() and not after.isalnum():
                        out.append((idx[j], idx[e - 1] + 1, "RESERVADO", kw, self.keyword_action))
                    start = e
        return out

    @staticmethod
    def label(kind: str) -> str:
        return _LABELS.get(kind, kind)
