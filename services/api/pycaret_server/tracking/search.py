"""Search over tracked runs: an own filter language, ordering, paging.

The filter is a list of clauses joined by ``AND``::

    metrics.acc >= 0.9 AND params.model = 'xgb' AND tags.team IN ('a', 'b')

``parse_filter`` turns the text into :class:`Clause` objects, ``search_runs``
runs them as correlated ``EXISTS`` subqueries (portable across SQLite and
Postgres) and ``match_clauses`` evaluates the same clauses in Python for the
callers that filter in memory (logged models, registry searches). Every
refusal is an :class:`~pycaret_server.errors.ApiError` with a position.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import operator
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import Integer, case, func, literal, select
from sqlalchemy.orm import Session

from pycaret_server.db import Run, TrackingInput, TrackingKV, TrackingMetricLatest, TrackingRun
from pycaret_server.errors import ApiError

__all__ = [
    "MAX_CLAUSES",
    "MAX_FILTER_LENGTH",
    "Clause",
    "Order",
    "SearchResult",
    "match_clauses",
    "parse_filter",
    "parse_order_by",
    "search_runs",
]

MAX_FILTER_LENGTH = 4000
MAX_CLAUSES = 20
MAX_LIST_ITEMS = 100
MAX_ORDER_BY = 5
MAX_KEY_LENGTH = 250
MAX_RESULTS_CAP = 1000

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_WORD_STOP = frozenset("=!<>(),'\"`")

#: Field prefix -> clause kind.
_PREFIX = {
    "metrics": "metric",
    "metric": "metric",
    "params": "param",
    "param": "param",
    "tags": "tag",
    "tag": "tag",
    "attributes": "attribute",
    "attribute": "attribute",
    "datasets": "dataset",
    "dataset": "dataset",
}
_STRING_ATTRS = frozenset(
    {"run_id", "run_name", "status", "user_id", "parent_run_id", "experiment_id"}
)
_NUMERIC_ATTRS = frozenset({"start_time", "end_time", "duration"})
_ATTR_ALIASES = {"created": "start_time", "run_uuid": "run_id"}
_DATASET_FIELDS = frozenset({"name", "digest", "context"})
_ORDER_ATTRS = frozenset({"start_time", "end_time", "run_name", "status", "duration"})

_NUMERIC_OPS = frozenset({"=", "!=", "<", "<=", ">", ">=", "is null", "is not null"})
_STRING_OPS = frozenset(
    {"=", "!=", "like", "ilike", "in", "not in", "is null", "is not null"}
)
_COMPARE: dict[str, Callable[[Any, Any], Any]] = {
    "=": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
}
#: Our run states plus the names the protocol clients send.
_STATUS_NAMES = {
    "running": "running",
    "scheduled": "running",
    "queued": "queued",
    "succeeded": "succeeded",
    "finished": "succeeded",
    "failed": "failed",
    "cancelled": "cancelled",
    "killed": "cancelled",
}
_VIEWS = ("active", "deleted", "all")


# ------------------------------------------------------------------ results


@dataclass(frozen=True)
class Clause:
    """One condition: ``kind`` (metric|param|tag|attribute|dataset), ``key``, ``op``, ``value``.

    ``op`` is one of ``= != < <= > >= like ilike in not in is null is not null``;
    ``value`` is a number, a string, a tuple of strings, or None for the null tests.
    """

    kind: str
    key: str
    op: str
    value: Any
    pos: int = 0


@dataclass(frozen=True)
class Order:
    """One sort key: ``kind`` (metric|param|tag|attribute), ``key`` and direction."""

    kind: str
    key: str
    desc: bool = False


@dataclass(frozen=True)
class SearchResult:
    run_ids: list[str]
    next_page_token: str | None
    total: int


def _err(pos: int, reason: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "tracking_search_invalid",
        f"invalid search at position {pos}: {reason}",
        position=pos,
        reason=reason,
    )


# ---------------------------------------------------------------- tokenizer


@dataclass(frozen=True)
class _Tok:
    kind: str  # word | str | num | op | lparen | rparen | comma | end
    value: Any
    pos: int
    end: int
    raw: str = ""


def _read_quoted(text: str, start: int) -> tuple[str, int]:
    """Text between matching quotes; a doubled quote or backslash is one literal character."""
    quote = text[start]
    buf: list[str] = []
    i = start + 1
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == quote:
            if text[i + 1 : i + 2] == quote:
                buf.append(quote)
                i += 2
                continue
            return "".join(buf), i + 1
        if ch == "\\":
            nxt = text[i + 1 : i + 2]
            if nxt == quote or nxt == "\\":
                buf.append(nxt)
                i += 2
                continue
        if _CONTROL.match(ch):
            raise _err(i, "control characters are not allowed inside quotes")
        buf.append(ch)
        i += 1
    raise _err(start, "the quoted text is not closed")


def _tokenize(text: str) -> list[_Tok]:
    toks: list[_Tok] = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if c in "'\"`":
            value, j = _read_quoted(text, i)
            toks.append(_Tok("str", value, i, j, text[i:j]))
            i = j
            continue
        if c == "(":
            toks.append(_Tok("lparen", c, i, i + 1, c))
            i += 1
            continue
        if c == ")":
            toks.append(_Tok("rparen", c, i, i + 1, c))
            i += 1
            continue
        if c == ",":
            toks.append(_Tok("comma", c, i, i + 1, c))
            i += 1
            continue
        if c in "=!<>":
            two = text[i : i + 2]
            if two in ("<=", ">=", "!=", "<>"):
                toks.append(_Tok("op", "!=" if two == "<>" else two, i, i + 2, two))
                i += 2
                continue
            if c == "!":
                raise _err(i, "unexpected '!'; use != to compare")
            toks.append(_Tok("op", c, i, i + 1, c))
            i += 1
            continue
        if c in "+-.0123456789":
            m = _NUMBER.match(text, i)
            if m is None or (m.end() < n and not (text[m.end()].isspace() or text[m.end()] in ",)")):
                raise _err(i, "invalid number")
            raw = m.group(0)
            is_float = any(ch in raw for ch in ".eE")
            num: int | float = float(raw) if is_float else int(raw)
            if isinstance(num, float) and not math.isfinite(num):
                raise _err(i, "the number is too large")
            toks.append(_Tok("num", num, i, m.end(), raw))
            i = m.end()
            continue
        j = i
        while j < n and not text[j].isspace() and text[j] not in _WORD_STOP:
            j += 1
        toks.append(_Tok("word", text[i:j], i, j, text[i:j]))
        i = j
    toks.append(_Tok("end", None, n, n))
    return toks


# ------------------------------------------------------------------- parser


class _Parser:
    def __init__(self, toks: list[_Tok], extra: Mapping[str, bool] | None = None) -> None:
        self.toks = toks
        self.i = 0
        #: Extra attribute names a caller accepts (``name -> is numeric``), for other record kinds.
        self.extra: Mapping[str, bool] = extra or {}

    def peek(self) -> _Tok:
        return self.toks[self.i]

    def next(self) -> _Tok:
        tok = self.toks[self.i]
        if tok.kind != "end":
            self.i += 1
        return tok

    def is_kw(self, tok: _Tok, word: str) -> bool:
        return tok.kind == "word" and tok.value.lower() == word

    # -- field

    def field(self, *, bare_attributes: bool = False) -> tuple[str, str, int]:
        """``(kind, key, pos)`` of a left side such as ``metrics.acc`` or ``params.`a b```."""
        tok = self.next()
        if tok.kind != "word":
            raise _err(tok.pos, "expected a field such as metrics.<name>, params.<name> or tags.<name>")
        word: str = tok.value
        if "." not in word:
            alias = _ATTR_ALIASES.get(word.lower(), word.lower())
            if word.lower() in self.extra:
                return "attribute", word.lower(), tok.pos
            if bare_attributes and alias in _ORDER_ATTRS:
                return "attribute", alias, tok.pos
            raise _err(
                tok.pos,
                f"'{word}' is not a field; start with metrics., params., tags., attributes. or datasets.",
            )
        prefix, rest = word.split(".", 1)
        kind = _PREFIX.get(prefix.lower())
        if kind is None:
            raise _err(
                tok.pos,
                f"unknown field prefix '{prefix}'; use metrics, params, tags, attributes or datasets",
            )
        if rest == "":
            nxt = self.peek()
            if nxt.kind == "str" and nxt.pos == tok.end:
                self.next()
                rest = nxt.value
            else:
                raise _err(tok.end, f"a name is missing after '{prefix}.'")
        if not rest:
            raise _err(tok.pos, "the name is empty")
        if len(rest) > MAX_KEY_LENGTH:
            raise _err(tok.pos, f"the name is longer than {MAX_KEY_LENGTH} characters")
        if kind == "attribute" and rest.lower() in self.extra:
            rest = rest.lower()
        elif kind == "attribute":
            rest = _ATTR_ALIASES.get(rest.lower(), rest.lower())
            if rest not in _STRING_ATTRS | _NUMERIC_ATTRS:
                allowed = ", ".join(sorted(_STRING_ATTRS | _NUMERIC_ATTRS))
                raise _err(tok.pos, f"unknown attribute '{rest}'; use one of {allowed}")
        elif kind == "dataset":
            rest = rest.lower()
            if rest not in _DATASET_FIELDS:
                raise _err(tok.pos, f"unknown dataset field '{rest}'; use name, digest or context")
        return kind, rest, tok.pos

    # -- values

    def scalar(self) -> _Tok:
        tok = self.next()
        if tok.kind in ("str", "num"):
            return tok
        if tok.kind == "word":
            raise _err(tok.pos, "text values must be quoted, for example 'value'")
        raise _err(tok.pos, "expected a value (a number or quoted text)")

    def values(self) -> list[_Tok]:
        lp = self.next()
        if lp.kind != "lparen":
            raise _err(lp.pos, "expected a list in parentheses, for example ('a', 'b')")
        items = [self.scalar()]
        while self.peek().kind == "comma":
            self.next()
            if len(items) >= MAX_LIST_ITEMS:
                raise _err(self.peek().pos, f"a list can have at most {MAX_LIST_ITEMS} items")
            items.append(self.scalar())
        rp = self.next()
        if rp.kind != "rparen":
            raise _err(rp.pos, "expected ',' or ')' in the list")
        return items

    # -- clause

    def operator(self) -> tuple[str, int, list[_Tok] | _Tok | None]:
        """``(op, op_pos, value token(s))``."""
        tok = self.next()
        if tok.kind == "op":
            return tok.value, tok.pos, self.scalar()
        if tok.kind == "word":
            kw = tok.value.lower()
            if kw in ("like", "ilike"):
                return kw, tok.pos, self.scalar()
            if kw == "in":
                return "in", tok.pos, self.values()
            if kw == "not":
                nxt = self.next()
                if not self.is_kw(nxt, "in"):
                    raise _err(nxt.pos, "NOT must be followed by IN")
                return "not in", tok.pos, self.values()
            if kw == "is":
                nxt = self.next()
                if self.is_kw(nxt, "null"):
                    return "is null", tok.pos, None
                if self.is_kw(nxt, "not"):
                    last = self.next()
                    if self.is_kw(last, "null"):
                        return "is not null", tok.pos, None
                    raise _err(last.pos, "expected NULL after IS NOT")
                raise _err(nxt.pos, "expected NULL or NOT NULL after IS")
            if kw in ("and", "or"):
                raise _err(tok.pos, "expected an operator such as =, <, LIKE or IN")
        raise _err(tok.pos, "expected an operator such as =, !=, <, >, LIKE, IN or IS NULL")

    def clause(self) -> Clause:
        kind, key, pos = self.field()
        op, op_pos, raw = self.operator()
        numeric = kind == "metric" or (
            kind == "attribute" and (key in _NUMERIC_ATTRS or bool(self.extra.get(key)))
        )
        allowed = _NUMERIC_OPS if numeric else _STRING_OPS
        if op not in allowed:
            if numeric:
                raise _err(op_pos, "numbers support = != < <= > >= and IS [NOT] NULL only")
            raise _err(op_pos, "text supports = != LIKE ILIKE IN NOT IN and IS [NOT] NULL only")
        value: Any = None
        if raw is not None:
            if numeric:
                assert isinstance(raw, _Tok)
                if raw.kind != "num":
                    raise _err(raw.pos, "expected a number")
                value = raw.value
            elif isinstance(raw, list):
                value = tuple(self._text(t) for t in raw)
            else:
                value = self._text(raw)
            if kind == "attribute" and key == "status" and key not in self.extra and op in ("=", "!=", "in", "not in"):
                value = self._status(value, raw)
        return Clause(kind, key, op, value, pos)

    @staticmethod
    def _text(tok: _Tok) -> str:
        return tok.value if tok.kind == "str" else tok.raw

    @staticmethod
    def _status(value: Any, raw: Any) -> Any:
        def one(text: str, tok: _Tok) -> str:
            mapped = _STATUS_NAMES.get(text.strip().lower())
            if mapped is None:
                raise _err(
                    tok.pos,
                    f"unknown status '{text}'; use running, succeeded, failed or cancelled",
                )
            return mapped

        if isinstance(raw, list):
            return tuple(one(v, t) for v, t in zip(value, raw, strict=True))
        return one(value, raw)

    def clauses(self) -> list[Clause]:
        out: list[Clause] = []
        while True:
            start = self.peek()
            if start.kind == "lparen":
                raise _err(start.pos, "parentheses are not supported; join conditions with AND")
            if len(out) >= MAX_CLAUSES:
                raise _err(start.pos, f"a filter can have at most {MAX_CLAUSES} conditions")
            out.append(self.clause())
            tok = self.peek()
            if tok.kind == "end":
                return out
            if self.is_kw(tok, "or"):
                raise _err(tok.pos, "OR is not supported; join the conditions with AND")
            if not self.is_kw(tok, "and"):
                raise _err(tok.pos, "expected AND between conditions")
            self.next()
            if self.peek().kind == "end":
                raise _err(self.peek().pos, "a condition is missing after AND")


def parse_filter(text: str | None, extra: Mapping[str, bool] | None = None) -> list[Clause]:
    """Parse a filter string into clauses (empty list for no filter).

    ``extra`` adds attribute names (``{"name": False, "created": True}``: True = numeric) that
    may be written bare or as ``attributes.<name>``, for records other than runs.
    """
    if text is None or not text.strip():
        return []
    if not isinstance(text, str):
        raise _err(0, "the filter must be text")
    if len(text) > MAX_FILTER_LENGTH:
        raise _err(MAX_FILTER_LENGTH, f"the filter is longer than {MAX_FILTER_LENGTH} characters")
    return _Parser(_tokenize(text), extra).clauses()


def parse_order_by(items: list[str] | None, extra: Mapping[str, bool] | None = None) -> list[Order]:
    """Parse ``<field> [ASC|DESC]`` items; default is ``start_time DESC``.

    ``extra`` has the same meaning as in :func:`parse_filter`.
    """
    if not items:
        return [Order("attribute", "start_time", True)]
    if len(items) > MAX_ORDER_BY:
        raise _err(0, f"at most {MAX_ORDER_BY} sort keys are allowed")
    out: list[Order] = []
    for item in items:
        if not isinstance(item, str) or not item.strip():
            raise _err(0, "a sort key must be text such as 'metrics.acc DESC'")
        p = _Parser(_tokenize(item), extra)
        kind, key, pos = p.field(bare_attributes=True)
        if kind == "dataset":
            raise _err(pos, "datasets cannot be used to sort")
        if kind == "attribute" and key not in _ORDER_ATTRS and key not in (extra or {}):
            allowed = ", ".join(sorted(_ORDER_ATTRS))
            raise _err(pos, f"cannot sort by '{key}'; use one of {allowed}")
        desc = False
        tok = p.next()
        if tok.kind == "word":
            word = tok.value.lower()
            if word not in ("asc", "desc"):
                raise _err(tok.pos, "expected ASC or DESC")
            desc = word == "desc"
            tok = p.next()
        if tok.kind != "end":
            raise _err(tok.pos, "unexpected text after the sort direction")
        out.append(Order(kind, key, desc))
    return out


# ----------------------------------------------------------------- matching


def _like_regex(pattern: str, *, ignore_case: bool) -> re.Pattern[str]:
    out: list[str] = []
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\" and i + 1 < len(pattern):
            out.append(re.escape(pattern[i + 1]))
            i += 2
            continue
        i += 1
        out.append(".*" if ch == "%" else "." if ch == "_" else re.escape(ch))
    flags = re.DOTALL | (re.IGNORECASE if ignore_case else 0)
    return re.compile("".join(out), flags)


def _test(op: str, actual: Any, value: Any, *, numeric: bool, is_status: bool = False) -> bool:
    if op == "is null":
        return actual is None
    if op == "is not null":
        return actual is not None
    if actual is None:
        return False
    if numeric:
        try:
            a = float(actual)
        except (TypeError, ValueError):
            return False
        return bool(_COMPARE[op](a, float(value)))
    a = str(actual)
    if is_status and op in ("=", "!=", "in", "not in"):
        a = _STATUS_NAMES.get(a.strip().lower(), a)
    if op == "=":
        return a == value
    if op == "!=":
        return a != value
    if op == "in":
        return a in value
    if op == "not in":
        return a not in value
    return _like_regex(value, ignore_case=op == "ilike").fullmatch(a) is not None


def match_clauses(
    clauses: list[Clause],
    *,
    metrics: dict[str, Any],
    params: dict[str, Any],
    tags: dict[str, Any],
    attributes: dict[str, Any],
    datasets: list[dict[str, Any]] | None = None,
    numeric_attrs: frozenset[str] = frozenset(),
) -> bool:
    """True when every clause holds for the given values (same rules as ``search_runs``).

    ``attributes`` uses the attribute names (``start_time`` / ``end_time`` in epoch ms,
    ``duration`` in ms); ``datasets`` is a list of dicts with ``name``, ``digest``, ``context``.
    A missing key fails every test except ``IS NULL``.
    """
    inputs = datasets or []
    for c in clauses:
        if c.kind == "metric":
            ok = _test(c.op, metrics.get(c.key), c.value, numeric=True)
        elif c.kind == "param":
            ok = _test(c.op, params.get(c.key), c.value, numeric=False)
        elif c.kind == "tag":
            ok = _test(c.op, tags.get(c.key), c.value, numeric=False)
        elif c.kind == "attribute":
            ok = _test(
                c.op,
                attributes.get(c.key),
                c.value,
                numeric=c.key in _NUMERIC_ATTRS or c.key in numeric_attrs,
                is_status=c.key == "status" and c.key not in numeric_attrs,
            )
        elif c.op == "is null":
            ok = not inputs
        elif c.op == "is not null":
            ok = bool(inputs)
        else:
            ok = any(_test(c.op, d.get(c.key), c.value, numeric=False) for d in inputs)
        if not ok:
            return False
    return True


# ---------------------------------------------------------------------- SQL


def _glob_literal(ch: str) -> str:
    return f"[{ch}]" if ch in "*?[" else ch


def _like_to_glob(pattern: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\" and i + 1 < len(pattern):
            out.append(_glob_literal(pattern[i + 1]))
            i += 2
            continue
        i += 1
        out.append("*" if ch == "%" else "?" if ch == "_" else _glob_literal(ch))
    return "".join(out)


def _ms_to_dt(ms: float) -> datetime:
    ms = max(0.0, min(float(ms), 253_402_300_799_000.0))
    return datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=ms)


def _column_test(col: Any, op: str, value: Any, dialect: str) -> Any:
    """SQL test of ``col`` (NULL never matches except ``IS NULL``)."""
    if op == "is null":
        return col.is_(None)
    if op == "is not null":
        return col.is_not(None)
    if op in _COMPARE:
        return _COMPARE[op](col, value)
    if op == "in":
        return col.in_(list(value))
    if op == "not in":
        return col.not_in(list(value))
    if op == "ilike":
        return func.lower(col).like(str(value).lower(), escape="\\")
    # LIKE is case sensitive; SQLite's LIKE is not, its GLOB is.
    if dialect == "sqlite":
        return func.glob(_like_to_glob(value), col, type_=Integer) == 1
    return col.like(value, escape="\\")


_ATTR_COLUMNS: dict[str, Any] = {
    "run_id": Run.id,
    "run_name": TrackingRun.name,
    "status": Run.status,
    "user_id": Run.created_by,
    "parent_run_id": TrackingRun.parent_run_id,
    "experiment_id": Run.experiment_id,
    "start_time": Run.started_at,
    "end_time": Run.finished_at,
    "duration": Run.duration_ms,
}


def _exists(*where: Any) -> Any:
    return select(literal(1)).where(*where).correlate(Run).exists()


def _condition(c: Clause, dialect: str) -> Any:
    if c.kind == "attribute":
        col = _ATTR_COLUMNS[c.key]
        value = c.value
        if c.key in ("start_time", "end_time") and value is not None:
            value = _ms_to_dt(value)
        return _column_test(col, c.op, value, dialect)
    if c.kind == "dataset":
        if c.op == "is null":
            return ~_exists(TrackingInput.run_id == Run.id)
        if c.op == "is not null":
            return _exists(TrackingInput.run_id == Run.id)
        col = getattr(TrackingInput, c.key)
        return _exists(TrackingInput.run_id == Run.id, _column_test(col, c.op, c.value, dialect))
    if c.kind == "metric":
        t = TrackingMetricLatest
        base = (t.run_id == Run.id, t.key == c.key)
        if c.op == "is null":
            return ~_exists(*base)
        if c.op == "is not null":
            return _exists(*base)
        return _exists(*base, _column_test(t.value, c.op, c.value, dialect))
    kv = "param" if c.kind == "param" else "tag"
    base = (TrackingKV.run_id == Run.id, TrackingKV.kind == kv, TrackingKV.key == c.key)
    if c.op == "is null":
        return ~_exists(*base)
    if c.op == "is not null":
        return _exists(*base)
    return _exists(*base, _column_test(TrackingKV.value, c.op, c.value, dialect))


def _order_exprs(o: Order) -> list[Any]:
    if o.kind == "attribute":
        col = _ATTR_COLUMNS[o.key]
    elif o.kind == "metric":
        t = TrackingMetricLatest
        col = (
            select(t.value).where(t.run_id == Run.id, t.key == o.key).correlate(Run).scalar_subquery()
        )
    else:
        kv = "param" if o.kind == "param" else "tag"
        col = (
            select(TrackingKV.value)
            .where(TrackingKV.run_id == Run.id, TrackingKV.kind == kv, TrackingKV.key == o.key)
            .correlate(Run)
            .scalar_subquery()
        )
    # Runs without the key sort last in both directions.
    missing_last = case((col.is_(None), 1), else_=0)
    return [missing_last.asc(), col.desc() if o.desc else col.asc()]


# ------------------------------------------------------------------- paging


def _fingerprint(
    experiment_ids: list[str], filter_string: str | None, order_by: list[str] | None, view: str
) -> str:
    payload = json.dumps(
        [sorted(experiment_ids), filter_string or "", list(order_by or []), view],
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _encode_token(offset: int, fingerprint: str) -> str:
    raw = json.dumps({"o": offset, "f": fingerprint}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _bad_token() -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "tracking_page_token_invalid",
        "the page token is not valid for this search; start again from the first page",
    )


def _decode_token(token: str, fingerprint: str) -> int:
    try:
        padded = token + "=" * (-len(token) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, binascii.Error, UnicodeError):
        raise _bad_token() from None
    if (
        not isinstance(data, dict)
        or data.get("f") != fingerprint
        or not isinstance(data.get("o"), int)
        or isinstance(data.get("o"), bool)
        or data["o"] < 0
    ):
        raise _bad_token()
    return data["o"]


def search_runs(
    db: Session,
    *,
    experiment_ids: list[str],
    filter_string: str | None,
    order_by: list[str] | None,
    max_results: int,
    page_token: str | None,
    view: str = "active",
    clauses: list[Clause] | None = None,
    orders: list[Order] | None = None,
) -> SearchResult:
    """Tracked runs of the given experiments matching the filter, ordered and paged.

    ``clauses`` / ``orders`` take already parsed objects (a caller that rewrote some of them);
    ``filter_string`` / ``order_by`` are still what the page token is bound to.
    """
    if view not in _VIEWS:
        raise _err(0, "view must be active, deleted or all")
    clauses = parse_filter(filter_string) if clauses is None else clauses
    orders = parse_order_by(order_by) if orders is None else orders
    limit = max(1, min(int(max_results), MAX_RESULTS_CAP))
    fingerprint = _fingerprint(experiment_ids, filter_string, order_by, view)
    offset = _decode_token(page_token, fingerprint) if page_token else 0
    if not experiment_ids:
        return SearchResult([], None, 0)

    dialect = db.get_bind().dialect.name
    where: list[Any] = [Run.source == "code", Run.experiment_id.in_(list(experiment_ids))]
    if view == "active":
        where.append(TrackingRun.deleted_at.is_(None))
    elif view == "deleted":
        where.append(TrackingRun.deleted_at.is_not(None))
    where.extend(_condition(c, dialect) for c in clauses)

    joined = Run.__table__.join(TrackingRun.__table__, TrackingRun.run_id == Run.id)
    total = db.execute(
        select(func.count()).select_from(joined).where(*where)
    ).scalar_one()
    sort: list[Any] = []
    for o in orders:
        sort.extend(_order_exprs(o))
    sort.extend([Run.started_at.desc(), Run.id.asc()])
    rows = (
        db.execute(
            select(Run.id)
            .select_from(joined)
            .where(*where)
            .order_by(*sort)
            .offset(offset)
            .limit(limit + 1)
        )
        .scalars()
        .all()
    )
    more = len(rows) > limit
    ids = [str(r) for r in rows[:limit]]
    token = _encode_token(offset + limit, fingerprint) if more else None
    return SearchResult(ids, token, int(total))
