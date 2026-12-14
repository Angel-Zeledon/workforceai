"""Serving-time text handling: validate raw rows, embed in the bounded child service."""

from __future__ import annotations

from typing import Any

from pycaret_server.config import get_settings
from pycaret_server.texts import service
from pycaret_server.texts.errors import TextError
from pycaret_server.texts.features import ROW_COLUMN
from pycaret_server.texts.service import clean_text, feature_columns_for


def texts_from_rows(rows: list[Any], info: dict[str, Any]) -> list[str]:
    """The text of each row (``rows[i][text_column]``), size-checked, as a list of strings."""
    s = get_settings()
    col = str(info["text_column"])
    if len(rows) > s.texts_predict_max_rows:
        raise TextError(
            "text_predict_over_limit",
            f"at most {s.texts_predict_max_rows} texts per request",
            status=413,
            cap=s.texts_predict_max_rows,
        )
    out: list[str] = []
    for r in rows:
        v = r.get(col) if isinstance(r, dict) else None
        if not isinstance(v, str) or not v.strip():
            raise TextError(
                "text_predict_no_text",
                f"every row needs the text in the {col!r} field",
                status=422,
                column=col,
            )
        if len(v) > s.texts_max_chars * 8:  # refuse absurd bodies before any cleaning work
            v = v[: s.texts_max_chars * 8]
        out.append(v)
    return out


UNIT_CHARS = 500


def request_units(rows: list[Any], info: dict[str, Any]) -> int:
    """Cost of a request against the text budgets: 1 unit per 500 characters (cut at the cap), >= 1 per text."""
    s = get_settings()
    col = str(info.get("text_column"))
    cap = int(info.get("max_chars") or s.texts_max_chars)
    units = 0
    for r in rows[: s.texts_predict_max_rows]:
        v = r.get(col) if isinstance(r, dict) else None
        n = min(len(v), cap) if isinstance(v, str) else 0
        units += max(1, -(-n // UNIT_CHARS))
    return max(1, units)


def embed_rows(
    rows: list[Any], info: dict[str, Any], workspace_id: str | None = None
) -> tuple[list[dict[str, Any]], list[bool]]:
    """Feature rows (``source_row`` + ``emb_*``) for raw text rows, and a truncated flag per row."""
    s = get_settings()
    texts = texts_from_rows(rows, info)
    cleaned = [clean_text(t, int(info.get("max_chars") or s.texts_max_chars)) for t in texts]
    if any(not t for t, _c in cleaned):
        raise TextError(
            "text_predict_no_text", "a text is empty", status=422, column=str(info["text_column"])
        )
    mi = service.model_info()
    if mi.sha256 != info.get("model_sha256") or int(info.get("max_tokens") or 0) != s.texts_max_tokens:
        raise TextError(
            "text_model_mismatch",
            "this classifier was trained with a different text model than the one installed",
            status=409,
        )
    with service.predict_service.admission(workspace_id):
        vecs, _cut = service.predict_service.embed([t for t, _c in cleaned])
    cols = feature_columns_for(mi.dim)
    feat_rows = []
    for v in vecs:
        row: dict[str, Any] = {ROW_COLUMN: -1}
        row.update({c: float(f"{x:.5g}") for c, x in zip(cols, v.tolist(), strict=True)})
        feat_rows.append(row)
    return feat_rows, [c for _t, c in cleaned]
