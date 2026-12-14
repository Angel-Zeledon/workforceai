"""Drift of text and embedding inputs.

A text column has no bins to count, so it is profiled by what can be compared without a
model: the distribution of its length (PSI), the share of tokens it uses (Jensen-Shannon
distance over a hashed bag of words, bounded memory) and the share of tokens never seen in
the baseline (out-of-vocabulary rate). An embedding column (a list of numbers per row) is
compared as a cloud of points: the cosine distance between the two centroids and an MMD
estimate with a Gaussian kernel on a bounded sample. Everything is plain Python / NumPy; no
model and no network.

Profiles are small JSON documents stored in ``ModelMonitor.baseline``.
"""

from __future__ import annotations

import math
import re
import zlib
from typing import Any

import numpy as np

from pycaret_server.monitor2 import stats as S

TOKEN_BUCKETS = 512
VOCAB_MAX = 5000
MAX_ROWS = 2000
MAX_TEXT_CHARS = 5000
MAX_DIMS = 4096
MMD_SAMPLE = 300
_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


def tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower()[:MAX_TEXT_CHARS])


def _bucket(tok: str) -> int:
    return zlib.crc32(tok.encode("utf-8")) % TOKEN_BUCKETS


def as_text(v: Any) -> str | None:
    return v if isinstance(v, str) and v.strip() else None


def as_vector(v: Any) -> list[float] | None:
    """``v`` as a list of finite floats (a list, or a JSON-ish string of one), else None."""
    if isinstance(v, str):
        s = v.strip()
        if not (s.startswith("[") and s.endswith("]")):
            return None
        try:
            v = [float(x) for x in s[1:-1].split(",") if x.strip()]
        except ValueError:
            return None
    if not isinstance(v, (list, tuple)) or not v or len(v) > MAX_DIMS:
        return None
    out: list[float] = []
    for x in v:
        f = S.as_number(x)
        if f is None:
            return None
        out.append(f)
    return out


# ------------------------------------------------------------------- text


def text_profile(values: list[Any]) -> dict[str, Any] | None:
    texts = [t for t in (as_text(v) for v in values[:MAX_ROWS]) if t is not None]
    if not texts:
        return None
    lengths = [float(len(t)) for t in texts]
    counts = [0.0] * TOKEN_BUCKETS
    vocab: dict[str, int] = {}
    for t in texts:
        for tok in tokens(t):
            counts[_bucket(tok)] += 1.0
            if tok in vocab or len(vocab) < VOCAB_MAX:
                vocab[tok] = vocab.get(tok, 0) + 1
    total = sum(counts) or 1.0
    top = sorted(vocab.items(), key=lambda kv: (-kv[1], kv[0]))[:VOCAB_MAX]
    return {
        "n": len(texts),
        "length": S.numeric_profile(lengths),
        "token_shares": [round(c / total, 6) for c in counts],
        "vocab": [t for t, _n in top],
    }


def text_drift(profile: dict[str, Any], values: list[Any]) -> dict[str, Any] | None:
    """``{length_psi, token_js, oov_rate, n}`` of ``values`` against ``profile`` (None when no text)."""
    texts = [t for t in (as_text(v) for v in values[:MAX_ROWS]) if t is not None]
    if not texts:
        return None
    psi, _js = S.drift(profile["length"], [float(len(t)) for t in texts])
    counts = [0.0] * TOKEN_BUCKETS
    vocab = set(profile.get("vocab") or [])
    seen = oov = 0
    for t in texts:
        for tok in tokens(t):
            counts[_bucket(tok)] += 1.0
            seen += 1
            if tok not in vocab:
                oov += 1
    total = sum(counts)
    js = None
    if total > 0:
        js = S.js_distance(profile["token_shares"], [c / total for c in counts])
    return {
        "n": len(texts),
        "length_psi": None if psi is None else round(float(psi), 6),
        "token_js": None if js is None else round(float(js), 6),
        "oov_rate": round(oov / seen, 6) if seen else None,
        "mean_length": round(sum(len(t) for t in texts) / len(texts), 2),
    }


# --------------------------------------------------------------- embeddings


def _matrix(values: list[Any], dims: int | None = None) -> Any:
    vecs = [v for v in (as_vector(x) for x in values[:MAX_ROWS]) if v is not None]
    if dims is None and vecs:
        dims = len(vecs[0])
    vecs = [v for v in vecs if len(v) == dims]
    if not vecs:
        return None
    return np.asarray(vecs, dtype=float)


def embedding_profile(values: list[Any]) -> dict[str, Any] | None:
    m = _matrix(values)
    if m is None:
        return None
    rng = np.random.default_rng(7)
    idx = rng.permutation(len(m))[:MMD_SAMPLE]
    sample = m[idx]
    # Median pairwise distance of the sample: the kernel bandwidth, fixed at baseline time.
    d = np.sqrt(((sample[:, None, :] - sample[None, :, :]) ** 2).sum(-1))
    pos = d[d > 0]
    bw = float(np.median(pos)) if pos.size else 1.0
    return {
        "n": int(len(m)),
        "dims": int(m.shape[1]),
        "centroid": [round(float(x), 6) for x in m.mean(axis=0)],
        "bandwidth": round(bw, 6) or 1.0,
        "sample": [[round(float(x), 5) for x in row] for row in sample[:MMD_SAMPLE]],
    }


def _mmd2(a: Any, b: Any, bw: float) -> float:
    def k(x: Any, y: Any) -> Any:
        d2 = ((x[:, None, :] - y[None, :, :]) ** 2).sum(-1)
        return np.exp(-d2 / (2.0 * bw * bw))

    kaa, kbb, kab = k(a, a), k(b, b), k(a, b)
    n, m = len(a), len(b)
    if n < 2 or m < 2:
        return 0.0
    # Unbiased estimate: drop the diagonals of the within-sample terms.
    t_a = (kaa.sum() - np.trace(kaa)) / (n * (n - 1))
    t_b = (kbb.sum() - np.trace(kbb)) / (m * (m - 1))
    return float(t_a + t_b - 2.0 * kab.mean())


def embedding_drift(profile: dict[str, Any], values: list[Any]) -> dict[str, Any] | None:
    """``{centroid_distance, mmd, n}`` against ``profile`` (None when no usable vectors)."""
    m = _matrix(values, int(profile.get("dims") or 0) or None)
    if m is None or m.shape[1] != int(profile["dims"]):
        return None
    ref_c = np.asarray(profile["centroid"], dtype=float)
    cur_c = m.mean(axis=0)
    denom = float(np.linalg.norm(ref_c) * np.linalg.norm(cur_c))
    cos = float(ref_c @ cur_c) / denom if denom > 0 else 1.0
    dist = max(0.0, min(2.0, 1.0 - cos))
    rng = np.random.default_rng(11)
    cur = m[rng.permutation(len(m))[:MMD_SAMPLE]]
    ref = np.asarray(profile["sample"], dtype=float)
    mmd = max(0.0, _mmd2(ref, cur, float(profile.get("bandwidth") or 1.0)))
    return {
        "n": int(len(m)),
        "centroid_distance": round(dist, 6),
        "mmd": round(math.sqrt(mmd), 6),
    }


# ------------------------------------------------------------- the window


def build_profiles(
    rows: list[dict[str, Any]], text_cols: list[str], embed_cols: list[str]
) -> tuple[dict[str, Any], dict[str, Any]]:
    texts: dict[str, Any] = {}
    embeds: dict[str, Any] = {}
    for c in text_cols:
        p = text_profile([r.get(c) for r in rows])
        if p:
            texts[c] = p
    for c in embed_cols:
        p = embedding_profile([r.get(c) for r in rows])
        if p:
            embeds[c] = p
    return texts, embeds


def window_drift(
    baseline: dict[str, Any], rows: list[dict[str, Any]]
) -> tuple[dict[str, float], dict[str, Any]]:
    """Window metrics (worst column of each kind) and the per-column details."""
    metrics: dict[str, float] = {}
    details: dict[str, Any] = {}
    texts = baseline.get("text_profiles") or {}
    embeds = baseline.get("embedding_profiles") or {}
    t_out: dict[str, Any] = {}
    for col, prof in texts.items():
        d = text_drift(prof, [r.get(col) for r in rows])
        if d:
            t_out[col] = d
    e_out: dict[str, Any] = {}
    for col, prof in embeds.items():
        d = embedding_drift(prof, [r.get(col) for r in rows])
        if d:
            e_out[col] = d
    for key, metric in (("length_psi", "text_length_psi"), ("token_js", "text_token_js"), ("oov_rate", "text_oov_rate")):
        vals = [d[key] for d in t_out.values() if d.get(key) is not None]
        if vals:
            metrics[metric] = max(vals)
    for key, metric in (("centroid_distance", "embedding_centroid_distance"), ("mmd", "embedding_mmd")):
        vals = [d[key] for d in e_out.values() if d.get(key) is not None]
        if vals:
            metrics[metric] = max(vals)
    if t_out:
        details["text"] = t_out
    if e_out:
        details["embeddings"] = e_out
    return metrics, details
