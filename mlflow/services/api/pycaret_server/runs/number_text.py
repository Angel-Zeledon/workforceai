"""Numbers that a CSV stored as text: ``$1,234.50``, ``12 %``, ``3,5``, ``(40)``.

Spreadsheets export amounts with a currency sign, percentages with ``%`` and,
in half of the world, decimals with a comma. Only formats with one possible
reading are converted: a column where ``1,234`` could be either a thousand or a
decimal is left as text.
"""

from __future__ import annotations

import re

import pandas as pd

#: Share of the non-empty values that must read as numbers.
MIN_SHARE = 0.95
_CURRENCY = r"[$€£¥₡₹₽R\$]|USD|EUR|GBP|MXN|CRC|CLP|COP|ARS|BRL"
_STRIP = re.compile(rf"(?:{_CURRENCY}|%|\s| | )", re.I)
_PLAIN = re.compile(r"^[+-]?\d+(\.\d+)?([eE][+-]?\d+)?$")
_THOUSANDS_COMMA = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$")
_THOUSANDS_DOT = re.compile(r"^[+-]?\d{1,3}(\.\d{3})+(,\d+)?$")
_DECIMAL_COMMA = re.compile(r"^[+-]?\d+,\d+$")


def parse_number_text(s: pd.Series, min_share: float = MIN_SHARE) -> pd.Series | None:
    """``s`` as floats (NaN where unreadable), or ``None`` when it is not numbers."""
    if pd.api.types.is_numeric_dtype(s) or pd.api.types.is_datetime64_any_dtype(s):
        return None
    filled = s.dropna()
    if filled.empty:
        return None
    text = filled.astype(str).str.strip()
    negative = text.str.match(r"^\(.*\)$")
    text = text.str.replace(r"^\((.*)\)$", r"\1", regex=True)
    text = text.str.replace(_STRIP, "", regex=True)
    if not text.str.contains(r"\d").any():
        return None
    plain = text.str.match(_PLAIN)
    comma_k = text.str.match(_THOUSANDS_COMMA)
    dot_k = text.str.match(_THOUSANDS_DOT) & ~plain
    comma_d = text.str.match(_DECIMAL_COMMA) & ~comma_k
    if comma_d.any() and not dot_k.any():
        # "1,5" settles it: commas are decimals ("1,234" in the same column too).
        if (comma_k & text.str.contains(r"\.")).any() or (plain & text.str.contains(r"\.")).any():
            return None
        out = text.str.replace(",", ".", regex=False)
    elif dot_k.any():
        if comma_k.any():
            return None
        out = text.str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
        # Values with a plain decimal point cannot live next to dotted thousands.
        if (plain & text.str.contains(r"\.\d{1,2}$")).any():
            return None
    elif comma_k.any():
        # Only "1,234"-like values, no other clue: a currency sign or a decimal
        # point says thousands; without one it stays ambiguous.
        clue = (text[comma_k].str.contains(r"\.|,\d{3},")).any() or (
            filled.astype(str).str.contains(_CURRENCY, regex=True).any()
        )
        if not clue and not plain.any():
            return None
        out = text.str.replace(",", "", regex=False)
    else:
        out = text
    numbers = pd.to_numeric(out, errors="coerce")
    if numbers.notna().mean() < min_share:
        return None
    numbers = numbers.where(~negative, -numbers)
    return numbers.reindex(s.index).astype(float)


#: Share of numbers from which the few text values are "not numbers", not a text column.
MOSTLY_SHARE = 0.8


def text_among_numbers(s: pd.Series) -> pd.Series | None:
    """Mask of the values that are not numbers in a column that is mostly numbers.

    ``None`` when the column is not mostly numbers (or every value reads as one).
    """
    if pd.api.types.is_numeric_dtype(s) or parse_number_text(s) is not None:
        return None
    parsed = parse_number_text(s, MOSTLY_SHARE)
    if parsed is None:
        return None
    bad = s.notna() & parsed.isna()
    return bad if bool(bad.any()) else None
