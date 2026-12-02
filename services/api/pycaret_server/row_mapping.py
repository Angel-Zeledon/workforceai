"""Row mapping: a sheet's header row -> the model's feature names.

A spreadsheet sends ``{"columns": [<header>...], "values": [[<cell>...]...]}``
(what a range looks like) instead of ``{"rows": [{...}]}``. Headers rarely
match the training names letter for letter ("Total Charges" vs
``total_charges``), and users reorder columns, so each header is matched to a
model column in three steps: exact, then normalised (case, accents, spaces,
dashes), then compact (no separators at all). Headers the model does not know
are kept as they are (the predict route reports them in ``ignored_columns``);
two headers that land on the same model column are refused.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

#: Most rows one columnar request may carry (a sheet range).
MAX_COLUMNAR_ROWS = 5000
MAX_COLUMNAR_COLUMNS = 500


def check_cells(n_cells: int) -> None:
    """413 when one predict request carries more cells than the configured cap."""
    from pycaret_server.config import get_settings

    cap = get_settings().predict_max_cells
    if n_cells > cap:
        raise ApiError(
            413,
            "too_many_cells_in_one_request_max_cells",
            f"too many values in one request (max {cap} cells = rows x columns); "
            "send fewer rows or columns per call",
            max_cells=cap,
        )


def count_cells(rows: list[Any]) -> int:
    """Cells of a ``rows`` body (keys of every row object), without copying it."""
    return sum(len(r) if isinstance(r, dict) else 1 for r in rows)

_SEP = re.compile(r"[\s_\-./]+")


def normalise(name: Any) -> str:
    """``" Total-Charges "`` -> ``"total_charges"`` (accents and case dropped)."""
    text = unicodedata.normalize("NFKD", str(name).strip())
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return _SEP.sub("_", text).strip("_")


def compact(name: Any) -> str:
    return normalise(name).replace("_", "")


def match_headers(headers: list[Any], expected: list[str] | None) -> dict[str, str]:
    """``{header: model column}`` for every header that resolves to one.

    ``expected`` ``None`` (the model records no schema) matches nothing: the
    headers are used as written.
    """
    if not expected:
        return {}
    exact = set(expected)
    by_norm: dict[str, str] = {}
    by_compact: dict[str, str] = {}
    for col in expected:
        by_norm.setdefault(normalise(col), col)
        by_compact.setdefault(compact(col), col)
    out: dict[str, str] = {}
    for h in headers:
        key = str(h)
        if key in exact:
            out[key] = key
        elif normalise(key) in by_norm:
            out[key] = by_norm[normalise(key)]
        elif compact(key) in by_compact:
            out[key] = by_compact[compact(key)]
    return out


def map_columnar(
    columns: Any, values: Any, expected: list[str] | None
) -> tuple[list[dict[str, Any]], dict[str, str], list[str]]:
    """Turn ``columns`` + ``values`` into row dicts keyed by the model's names.

    Returns ``(rows, matched, dropped)``: ``matched`` maps each recognised
    header to its model column; ``dropped`` lists the headers the model does
    not know (left out of the rows when the schema is known, so a wide sheet
    does not cost memory for columns that are thrown away anyway). Empty strings become ``None`` (a blank cell is a
    missing value); short rows are padded; blank headers are skipped.
    """
    if (
        not isinstance(columns, list)
        or not isinstance(values, list)
        or not columns
        or not values
        or not all(isinstance(r, list) for r in values)
    ):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "columns_and_values_must_be_non_empty_lists",
            "'columns' must be a non-empty list of names and 'values' a non-empty list of rows",
        )
    if len(columns) > MAX_COLUMNAR_COLUMNS or len(values) > MAX_COLUMNAR_ROWS:
        raise ApiError(
            413,
            "too_many_rows_in_one_request_max_rows",
            f"too many rows in one request (max {MAX_COLUMNAR_ROWS} rows and "
            f"{MAX_COLUMNAR_COLUMNS} columns); send them in several calls",
            max_rows=MAX_COLUMNAR_ROWS,
            max_columns=MAX_COLUMNAR_COLUMNS,
        )
    check_cells(len(columns) * len(values))
    matched = match_headers(columns, expected)
    dropped: list[str] = []
    names: list[str | None] = []
    seen: dict[str, str] = {}
    for h in columns:
        if h is None or str(h).strip() == "":
            names.append(None)
            continue
        target = matched.get(str(h), str(h))
        if expected and str(h) not in matched:
            dropped.append(str(h))
            names.append(None)
            continue
        if target in seen:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "two_columns_map_to_the_same_model_column",
                f"columns {seen[target]!r} and {str(h)!r} both match the model column {target!r}",
                first=seen[target],
                second=str(h),
                column=target,
            )
        seen[target] = str(h)
        names.append(target)
    rows: list[dict[str, Any]] = []
    for raw in values:
        row: dict[str, Any] = {}
        for i, name in enumerate(names):
            if name is None:
                continue
            v = raw[i] if i < len(raw) else None
            row[name] = None if isinstance(v, str) and v == "" else v
        rows.append(row)
    return rows, matched, dropped
