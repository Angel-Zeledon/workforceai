"""Does the table give informative and stable reasons? Run on the model's holdout.

* How often each code appears among denials; a code in more than ``dominant_share`` of them says nothing.
* Denials where no code qualified (every push came from inputs that may not be a reason, or from none).
* Near-identical twins (numeric inputs moved by at most 1% of their spread) that stay denied should
  get the same reasons; the share with the same first reason and the mean overlap of the lists say so.
* Inputs that may not be reasons yet drive many denials (a protected input, or one nobody mapped).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from pycaret_server.reasoncodes import select as sel
from pycaret_server.reasoncodes import table as tbl
from pycaret_server.reasoncodes.engine import SEED, Budget, adverse_score
from pycaret_server.reasoncodes.service import Ctx, explain_frame

MAX_DENIALS_CHECKED = 300
MAX_TWINS = 100
JITTER = 0.01
NO_REASON_LIMIT = 0.05
MIN_TOP1_AGREEMENT = 0.8
FEW_DENIALS = 20
PROTECTED_DRIVER_LIMIT = 0.2


def twins(X: pd.DataFrame, ref: pd.DataFrame, seed: int = SEED) -> pd.DataFrame:
    """A near-identical copy of each row: floats move by up to 1% of their spread in ``ref``."""
    rng = np.random.default_rng(seed)
    out = X.copy().reset_index(drop=True)
    for col in out.columns:
        s = out[col]
        if not pd.api.types.is_numeric_dtype(s) or pd.api.types.is_bool_dtype(s):
            continue
        spread = float(pd.to_numeric(ref[col], errors="coerce").std() or 0.0)
        noise = rng.uniform(-1.0, 1.0, size=len(out)) * JITTER * spread
        if pd.api.types.is_integer_dtype(s):
            if spread < 100:
                continue
            out[col] = (s.to_numpy() + np.round(noise)).astype(s.dtype)
        else:
            out[col] = s.to_numpy(dtype=float) + noise
    return out


def run_check(
    ctx: Ctx, cfg: dict[str, Any], budget: Budget, *, features: list[str] | None = None
) -> dict[str, Any]:
    """The stability report of ``cfg`` on the holdout (see the module docstring)."""
    adverse = cfg["adverse_decision"]
    yes = ctx.p_pos >= ctx.threshold
    mask = yes if adverse == "yes" else ~yes
    idx = np.flatnonzero(mask)
    total = int(len(idx))
    idx = idx[:MAX_DENIALS_CHECKED]
    report: dict[str, Any] = {
        "holdout_rows": int(len(ctx.holdout)),
        "denials": total,
        "denials_checked": int(len(idx)),
        "denial_rate": round(total / len(ctx.holdout), 4) if len(ctx.holdout) else 0.0,
        "table_version": cfg["version"],
        "method": cfg["method"],
        "top_n": cfg["top_n"],
        "reference": ctx.ref.info,
        "codes": [],
        "stability": None,
        "excluded_drivers": [],
        "warnings": [],
    }
    warns: list[dict[str, Any]] = report["warnings"]
    if len(idx) == 0:
        warns.append({"kind": "no_denials"})
        return report
    if len(idx) < FEW_DENIALS:
        warns.append({"kind": "few_denials", "value": int(len(idx)), "limit": FEW_DENIALS})
    X = ctx.holdout.iloc[idx]
    reasons, contrib, _f = explain_frame(ctx, X, cfg, budget)
    n = len(idx)
    no_reason = sum(1 for r in reasons if not r)
    report["no_reason_rate"] = round(no_reason / n, 4)
    if no_reason / n > NO_REASON_LIMIT:
        warns.append(
            {"kind": "no_reasons", "value": round(no_reason / n, 4), "limit": NO_REASON_LIMIT}
        )
    appear: dict[str, int] = {}
    first: dict[str, int] = {}
    for r in reasons:
        for x in r:
            appear[x["code"]] = appear.get(x["code"], 0) + 1
        if r:
            first[r[0]["code"]] = first.get(r[0]["code"], 0) + 1
    by_code = {e["code"]: e for e in cfg["entries"]}
    report["codes"] = [
        {
            "code": c,
            "text": (by_code.get(c, {}).get("text") or {}).get(cfg["language"], ""),
            "appears": appear[c],
            "share": round(appear[c] / n, 4),
            "first": first.get(c, 0),
            "first_share": round(first.get(c, 0) / n, 4),
        }
        for c in sorted(appear, key=lambda c: (-appear[c], c))
    ]
    limit = float(cfg["dominant_share"])
    for row in report["codes"]:
        if row["share"] > limit:
            warns.append(
                {
                    "kind": "dominant_reason",
                    "code": row["code"],
                    "value": row["share"],
                    "limit": limit,
                }
            )
    # Inputs that push toward denial but may not be given as a reason.
    feats = ctx.features
    pos = np.clip(contrib, 0, None)
    drivers = []
    first_feat = pos.argmax(axis=1)
    for j, f in enumerate(feats):
        why = sel.exclusion_of(cfg["entries"], f)
        if why is None:
            continue
        share_first = float(np.mean((first_feat == j) & (pos.max(axis=1) > 0)))
        mean_c = float(pos[:, j].mean())
        if mean_c > 0:
            drivers.append(
                {
                    "feature": f,
                    "excluded": why,
                    "mean_contribution": round(mean_c, 4),
                    "first_share": round(share_first, 4),
                }
            )
    drivers.sort(key=lambda r: (-r["mean_contribution"], r["feature"]))
    report["excluded_drivers"] = drivers[:8]
    for dr in drivers:
        if dr["excluded"] == "not_allowed" and dr["first_share"] > PROTECTED_DRIVER_LIMIT:
            warns.append(
                {
                    "kind": "protected_driving",
                    "feature": dr["feature"],
                    "value": dr["first_share"],
                    "limit": PROTECTED_DRIVER_LIMIT,
                }
            )
    # Near-identical twins.
    take = min(MAX_TWINS, n)
    twin_x = twins(X.iloc[:take], ctx.holdout)
    p_twin = adverse_score(ctx.pipe, twin_x[ctx.features], ctx.positive, "yes")
    still = (p_twin >= ctx.threshold) if adverse == "yes" else (p_twin < ctx.threshold)
    flipped = int(take - still.sum())
    pairs = int(still.sum())
    stab: dict[str, Any] = {"twins": take, "flipped": flipped, "pairs": pairs}
    if pairs:
        t_reasons, _c, _f = explain_frame(ctx, twin_x[still], cfg, budget)
        same_first = 0
        overlap = 0.0
        kept = [reasons[i] for i in range(take) if still[i]]
        for a, b in zip(kept, t_reasons, strict=True):
            sa = [x["code"] for x in a]
            sb = [x["code"] for x in b]
            if (sa[:1] or [None]) == (sb[:1] or [None]):
                same_first += 1
            union = set(sa) | set(sb)
            overlap += (len(set(sa) & set(sb)) / len(union)) if union else 1.0
        stab["top1_agreement"] = round(same_first / pairs, 4)
        stab["overlap"] = round(overlap / pairs, 4)
        if stab["top1_agreement"] < MIN_TOP1_AGREEMENT:
            warns.append(
                {
                    "kind": "unstable",
                    "value": stab["top1_agreement"],
                    "limit": MIN_TOP1_AGREEMENT,
                }
            )
    report["stability"] = stab
    if features is not None:
        for w in tbl.table_warnings(cfg["entries"], features):
            if w["kind"] in ("forbidden_used", "protected_looking_allowed"):
                warns.append({**w})
    return report
