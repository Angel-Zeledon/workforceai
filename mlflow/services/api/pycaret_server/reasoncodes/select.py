"""From contributions to reasons: group by code, drop what must not be said, rank, cut to N."""

from __future__ import annotations

from typing import Any

import numpy as np


def allowed_matrix(
    entries: list[dict[str, Any]], feats: list[str]
) -> tuple[np.ndarray, list[dict[str, Any]]]:
    """``(G, codes)``: ``G[j, e] = 1`` when input ``j`` belongs to the allowed entry ``codes[e]``."""
    index = {f: j for j, f in enumerate(feats)}
    codes = [e for e in entries if e.get("allowed", True)]
    g = np.zeros((len(feats), len(codes)))
    for e_i, e in enumerate(codes):
        for f in e["features"]:
            j = index.get(f)
            if j is not None:
                g[j, e_i] = 1.0
    return g, codes


def exclusion_of(entries: list[dict[str, Any]], feature: str) -> str | None:
    """Why an input can never be a reason: ``not_allowed``, ``unmapped`` or ``None``."""
    for e in entries:
        if feature in e["features"]:
            return None if e.get("allowed", True) else "not_allowed"
    return "unmapped"


def pick(
    contrib: np.ndarray,
    feats: list[str],
    entries: list[dict[str, Any]],
    *,
    top_n: int,
    min_contribution: float,
) -> list[list[dict[str, Any]]]:
    """Per row, up to ``top_n`` reasons ``{rank, code, impact, features}``.

    A code's impact is the net contribution of its inputs; only codes that pushed
    toward the adverse outcome by more than ``min_contribution`` qualify. Order:
    impact (high first), then code. Not-allowed and unmapped inputs are ignored.
    """
    g, codes = allowed_matrix(entries, feats)
    if g.shape[1] == 0 or len(contrib) == 0:
        return [[] for _ in range(len(contrib))]
    scores = contrib @ g
    names = [e["code"] for e in codes]
    out: list[list[dict[str, Any]]] = []
    for i in range(len(contrib)):
        cand = [
            (float(scores[i, e_i]), names[e_i], e_i)
            for e_i in range(len(codes))
            if scores[i, e_i] > min_contribution
        ]
        cand.sort(key=lambda t: (-round(t[0], 9), t[1]))
        row: list[dict[str, Any]] = []
        for rank, (impact, code, e_i) in enumerate(cand[:top_n], start=1):
            feats_in = [
                f for f in codes[e_i]["features"] if f in feats and contrib[i, feats.index(f)] > 0
            ]
            feats_in.sort(key=lambda f: -contrib[i, feats.index(f)])
            row.append(
                {"rank": rank, "code": code, "impact": round(impact, 4), "features": feats_in}
            )
        out.append(row)
    return out


def with_texts(
    reasons: list[dict[str, Any]], entries: list[dict[str, Any]], language: str
) -> list[dict[str, Any]]:
    """Add ``text`` (in ``language``), ``text_en`` and ``text_es`` to each reason."""
    by_code = {e["code"]: e for e in entries}
    out = []
    for r in reasons:
        text = (by_code.get(r["code"]) or {}).get("text") or {}
        out.append(
            {
                **r,
                "text": text.get(language) or text.get("en") or "",
                "text_en": text.get("en", ""),
                "text_es": text.get("es", ""),
            }
        )
    return out


def top_features(
    contrib_row: np.ndarray,
    values: dict[str, Any],
    feats: list[str],
    entries: list[dict[str, Any]],
    limit: int = 8,
) -> list[dict[str, Any]]:
    """The inputs that pushed hardest toward the adverse outcome, each with why it may not be a reason."""
    order = sorted(range(len(feats)), key=lambda j: (-contrib_row[j], feats[j]))
    out = []
    for j in order[:limit]:
        if contrib_row[j] <= 0:
            break
        f = feats[j]
        out.append(
            {
                "feature": f,
                "value": values.get(f),
                "contribution": round(float(contrib_row[j]), 4),
                "excluded": exclusion_of(entries, f),
            }
        )
    return out
