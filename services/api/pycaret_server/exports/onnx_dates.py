"""Date-part extraction from ISO-8601 text, in ONNX.

ONNX has no date type, so a date column is a string input and the parts are
computed with string ops (``RegexFullMatch`` to validate, ``StringSplit`` /
``StringConcat`` to cut it up) and calendar arithmetic. Supported text is
``YYYY-MM-DD`` optionally followed by ``HH:MM[:SS[.fff]]`` after a space or a
``T``. A missing or unparseable text gives NaN for every part, as ``NaT`` does
in pandas. This is the input contract of date columns; the exporter verifies
it against the training rows before it hands the file over.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np
from onnx import TensorProto as TP

if TYPE_CHECKING:
    from pycaret_server.exports.onnx_graph import Col, Compiler

PATTERN = (
    r"\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])"
    r"([ T]([01]\d|2[0-3]):[0-5]\d(:[0-5]\d(\.\d+)?)?)?"
)
_DIM = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]


def _s(c: Compiler, text: str) -> str:
    return c.b.const(np.array([text], dtype=object))


def _piece(c: Compiler, x: str, delimiter: str, index: int) -> str:
    """The ``index``-th piece (``[N,1]`` strings) of ``x`` split on ``delimiter``.

    The caller guarantees the text has more than ``index`` pieces.
    """
    b = c.b
    pieces, _ = b.op("StringSplit", [x], n_out=2, delimiter=delimiter)  # [N,1,M]
    picked = b.op("Gather", [pieces, b.const(np.array(index, dtype=np.int64))], axis=2)  # [N,1]
    return picked


def _num(c: Compiler, x: str) -> str:
    return c.b.cast(x, TP.DOUBLE)


def date_parts(c: Compiler, col: Col, parts: list[str]) -> dict[str, str]:
    """``{part: double [N,1]}`` for ``parts`` of the ISO date text in ``col``."""
    b = c.b
    ok = b.op("RegexFullMatch", [col.t], pattern=PATTERN)
    safe = b.where(ok, col.t, _s(c, "1970-01-01"))
    year_s = _piece(c, safe, "-", 0)
    month_s = _piece(c, safe, "-", 1)
    rest = _piece(c, safe, "-", 2)  # "DD", "DD HH:MM:SS" or "DDTHH:MM:SS"
    padded = b.op("StringConcat", [rest, _s(c, " 00:00:00")])
    head = _piece(c, padded, " ", 0)  # "DD" or "DDTHH:MM:SS"
    time_space = _piece(c, padded, " ", 1)  # real time after a space, else the padding
    day_t = b.op("StringConcat", [head, _s(c, "T00:00:00")])
    day_s = _piece(c, day_t, "T", 0)
    time_t = _piece(c, day_t, "T", 1)  # real time after a T, else the padding
    year, month, day = _num(c, year_s), _num(c, month_s), _num(c, day_s)

    # A day that does not exist in its month (31 April, 29 February) is NaT.
    leap = b.op(
        "And",
        [
            b.op("Equal", [b.op("Mod", [year, b.f(4.0)], fmod=1), b.f(0.0)]),
            b.op(
                "Or",
                [
                    b.op(
                        "Not", [b.op("Equal", [b.op("Mod", [year, b.f(100.0)], fmod=1), b.f(0.0)])]
                    ),
                    b.op("Equal", [b.op("Mod", [year, b.f(400.0)], fmod=1), b.f(0.0)]),
                ],
            ),
        ],
    )
    month_i = b.cast(b.op("Sub", [month, b.f(1.0)]), TP.INT64)
    dim = b.op("Gather", [b.const(np.asarray(_DIM, dtype=np.float64)), month_i], axis=0)
    dim = b.where(
        b.op("And", [leap, b.op("Equal", [month, b.f(2.0)])]), b.op("Add", [dim, b.f(1.0)]), dim
    )
    valid = b.op("And", [ok, b.op("Not", [b.op("Greater", [day, dim])])])
    nan = b.f(math.nan)

    out: dict[str, str] = {}
    if "year" in parts:
        out["year"] = b.where(valid, year, nan)
    if "month" in parts:
        out["month"] = b.where(valid, month, nan)
    if "day" in parts:
        out["day"] = b.where(valid, day, nan)
    if "quarter" in parts:
        q = b.op(
            "Add",
            [b.op("Floor", [b.op("Div", [b.op("Sub", [month, b.f(1.0)]), b.f(3.0)])]), b.f(1.0)],
        )
        out["quarter"] = b.where(valid, q, nan)
    if "dayofweek" in parts:
        late = b.op("Less", [month, b.f(2.5)])  # January / February count to the previous year
        y = b.where(late, b.op("Sub", [year, b.f(1.0)]), year)
        era = b.op("Floor", [b.op("Div", [y, b.f(400.0)])])
        yoe = b.op("Sub", [y, b.op("Mul", [era, b.f(400.0)])])
        shifted = b.where(
            b.op("Greater", [month, b.f(2.5)]),
            b.op("Sub", [month, b.f(3.0)]),
            b.op("Add", [month, b.f(9.0)]),
        )
        doy = b.op(
            "Add",
            [
                b.op(
                    "Floor",
                    [
                        b.op(
                            "Div",
                            [b.op("Add", [b.op("Mul", [shifted, b.f(153.0)]), b.f(2.0)]), b.f(5.0)],
                        )
                    ],
                ),
                b.op("Sub", [day, b.f(1.0)]),
            ],
        )
        doe = b.op(
            "Add",
            [
                b.op(
                    "Sub",
                    [
                        b.op(
                            "Add",
                            [
                                b.op("Mul", [yoe, b.f(365.0)]),
                                b.op("Floor", [b.op("Div", [yoe, b.f(4.0)])]),
                            ],
                        ),
                        b.op("Floor", [b.op("Div", [yoe, b.f(100.0)])]),
                    ],
                ),
                doy,
            ],
        )
        days = b.op(
            "Sub",
            [b.op("Add", [b.op("Mul", [era, b.f(146097.0)]), doe]), b.f(719468.0)],
        )
        shifted_days = b.op("Add", [days, b.f(3.0)])  # 1970-01-01 was a Thursday (3, Monday = 0)
        dow = b.op(
            "Sub",
            [
                shifted_days,
                b.op("Mul", [b.op("Floor", [b.op("Div", [shifted_days, b.f(7.0)])]), b.f(7.0)]),
            ],
        )
        out["dayofweek"] = b.where(valid, dow, nan)
    if "hour" in parts:
        h_space = _num(c, _piece(c, _s_concat(c, time_space), ":", 0))
        h_t = _num(c, _piece(c, _s_concat(c, time_t), ":", 0))
        out["hour"] = b.where(valid, b.op("Add", [h_space, h_t]), nan)
    return out


def _s_concat(c: Compiler, time_text: str) -> str:
    """``time_text`` with enough ``:`` pieces to always take the first."""
    return c.b.op("StringConcat", [time_text, _s(c, ":00:00")])
