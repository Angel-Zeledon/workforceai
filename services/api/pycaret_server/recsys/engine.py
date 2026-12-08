"""Pure numpy / scipy recommender engine: no database, no web.

``prepare`` turns an interactions table into capped integer arrays,
``build`` trains (ALS, SVD or the better of both) and evaluates offline
(precision@k, recall@k, hit rate, coverage against a popularity baseline),
``Model`` scores one customer, finds similar products and serialises to a
compressed ``npz`` (no pickle, so loading untrusted bytes cannot run code).
"""

from __future__ import annotations

import io
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import scipy.sparse as sp

METHODS = ("auto", "als", "svd")
MAX_ID_CHARS = 120
MIN_INTERACTIONS = 50
MIN_USERS = 5
MIN_ITEMS = 5
EVAL_USERS = 2000
TEST_FRACTION = 0.2
BIG_TABLE = 100_000  # pairs; above it: fewer ALS sweeps, and ``auto`` tries ALS only
HOLDOUT_MIN_ITEMS = 3  # customers with fewer interactions are never held out
# Share of (customer, product) pairs bought on more than one row from which the table is
# treated as "people buy the same product again" (consumables): suggestions then may repeat.
REPEAT_THRESHOLD = 0.15
NEW_SHARE = 5  # at most one slot in NEW_SHARE (min. 1) goes to products without history


class TimeBudgetExceeded(Exception):  # noqa: N818
    """Training ran past its wall-clock budget."""


class DataError(ValueError):
    """The table cannot be used; ``code`` is the stable API error code."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.params = params


@dataclass
class Caps:
    interactions: int = 300_000
    users: int = 30_000
    items: int = 20_000
    seconds: float = 60.0


@dataclass
class Prepared:
    users: list[str]
    items: list[str]
    u: np.ndarray  # int32 user index per (user, item) pair
    i: np.ndarray  # int32 item index
    v: np.ndarray  # float32 weight (>0)
    t: np.ndarray | None  # float64 time per pair, or None
    sampling: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    repeat: dict[str, Any] = field(default_factory=dict)

    @property
    def shape(self) -> tuple[int, int]:
        return len(self.users), len(self.items)

    def matrix(self, mask: np.ndarray | None = None) -> sp.csr_matrix:
        u, i, v = (self.u, self.i, self.v) if mask is None else (self.u[mask], self.i[mask], self.v[mask])
        return sp.csr_matrix((v, (u, i)), shape=self.shape, dtype=np.float32)


# --------------------------------------------------------------- preparation


def _clean_ids(s: Any) -> Any:
    import pandas as pd

    if pd.api.types.is_float_dtype(s):
        # ids read as floats because of blanks: 12.0 -> "12", not "12.0"
        whole = s.dropna()
        if len(whole) and bool((whole == whole.round()).all()):
            s = s.astype("Int64")
    out = s.astype("string").str.strip().str.slice(0, MAX_ID_CHARS)
    return out.where(out.fillna("") != "")


def prepare(
    df: Any,
    user_col: str,
    item_col: str,
    value_col: str | None = None,
    time_col: str | None = None,
    caps: Caps | None = None,
    seed: int = 0,
) -> Prepared:
    """Aggregate to one row per (customer, product) and apply the size caps."""
    import pandas as pd

    caps = caps or Caps()
    notes: list[str] = []
    work = pd.DataFrame({"u": _clean_ids(df[user_col]), "i": _clean_ids(df[item_col])})
    if value_col:
        work["v"] = pd.to_numeric(df[value_col], errors="coerce")
    if time_col:
        t = pd.to_datetime(df[time_col], errors="coerce", utc=True, format="mixed")
        if t.notna().mean() >= 0.5:
            work["t"] = (t - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds()
        else:
            notes.append("time_ignored")
    work = work.dropna(subset=["u", "i"])
    if value_col:
        work = work[work["v"].notna() & (work["v"] > 0)]
    else:
        work["v"] = 1.0
    if work.empty:
        raise DataError("recsys_too_few_interactions", "no usable rows", rows=0, minimum=MIN_INTERACTIONS)
    work["n"] = 1
    agg: dict[str, str] = {"v": "sum", "n": "sum"}
    if "t" in work:
        agg["t"] = "max"
    g = work.groupby(["u", "i"], sort=False).agg(agg).reset_index()
    # Do customers buy the same product again? (one pair on several rows)
    pair_rate = float((g["n"] > 1).mean()) if len(g) else 0.0
    repeat = {
        "pair_rate": round(pair_rate, 4),
        "detected": bool(pair_rate >= REPEAT_THRESHOLD),
    }
    if value_col:
        g["v"] = np.log1p(g["v"].astype("float64"))
    else:
        g["v"] = 1.0
    before = {
        "interactions": int(len(g)),
        "users": int(g["u"].nunique()),
        "items": int(g["i"].nunique()),
    }
    sampling: dict[str, Any] = {}
    if before["items"] > caps.items:
        top = g.groupby("i").size().nlargest(caps.items).index
        g = g[g["i"].isin(top)]
        notes.append("items_sampled")
    if g["u"].nunique() > caps.users:
        act = g.groupby("u").size()
        rng = np.random.default_rng(seed)
        # Keep the most active customers' pool (top 2x the cap), then a seeded random subset.
        pool = act.nlargest(min(len(act), caps.users * 2)).index.to_numpy()
        keep = rng.choice(pool, size=min(caps.users, len(pool)), replace=False)
        g = g[g["u"].isin(set(keep.tolist()))]
        notes.append("users_sampled")
    if len(g) > caps.interactions:
        g = g.sample(n=caps.interactions, random_state=seed)
        notes.append("interactions_sampled")
    if notes and set(notes) - {"time_ignored"}:
        sampling = {
            "before": before,
            "after": {
                "interactions": int(len(g)),
                "users": int(g["u"].nunique()),
                "items": int(g["i"].nunique()),
            },
        }
    # Drop items / customers left with nothing, then index.
    u_codes, users = pd.factorize(g["u"], sort=True)
    i_codes, items = pd.factorize(g["i"], sort=True)
    if len(g) < MIN_INTERACTIONS or len(users) < MIN_USERS or len(items) < MIN_ITEMS:
        raise DataError(
            "recsys_too_few_interactions",
            "not enough interactions to learn from",
            rows=int(len(g)),
            users=int(len(users)),
            items=int(len(items)),
            minimum=MIN_INTERACTIONS,
        )
    return Prepared(
        users=[str(x) for x in users],
        items=[str(x) for x in items],
        u=u_codes.astype(np.int32),
        i=i_codes.astype(np.int32),
        v=g["v"].to_numpy(dtype=np.float32),
        t=g["t"].to_numpy(dtype=np.float64) if "t" in g else None,
        sampling=sampling,
        notes=notes,
        repeat=repeat,
    )


# ------------------------------------------------------------------ factorisers


def _check(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() > deadline:
        raise TimeBudgetExceeded


def _solve_side(
    R: sp.csr_matrix,
    Y: np.ndarray,
    reg: float,
    alpha: float,
    deadline: float | None,
) -> np.ndarray:
    """One ALS half step: new factors for every row of ``R`` given the other side ``Y``."""
    n, k = R.shape[0], Y.shape[1]
    YtY = Y.T @ Y
    Yz = np.vstack([Y, np.zeros((1, k), dtype=Y.dtype)])  # row n_other = padding
    pad = Y.shape[0]
    X = np.zeros((n, k), dtype=np.float64)
    nnz = np.diff(R.indptr)
    order = np.argsort(nnz, kind="stable")
    eye = reg * np.eye(k)
    pos = 0
    while pos < n:
        _check(deadline)
        end = pos + 1
        while end < n and end - pos < 2048 and (end + 1 - pos) * max(int(nnz[order[end]]), 1) <= 300_000:
            end += 1
        rows = order[pos:end]
        m = int(nnz[rows].max())
        pos += len(rows)
        if m == 0:
            continue
        idx = np.full((len(rows), m), pad, dtype=np.int64)
        w = np.zeros((len(rows), m), dtype=np.float64)
        for r, row in enumerate(rows):
            s, e = R.indptr[row], R.indptr[row + 1]
            idx[r, : e - s] = R.indices[s:e]
            w[r, : e - s] = alpha * R.data[s:e]
        Yg = Yz[idx]  # (b, m, k)
        A = YtY[None] + np.einsum("bmk,bm,bml->bkl", Yg, w, Yg, optimize=True) + eye[None]
        rhs = np.einsum("bmk,bm->bk", Yg, 1.0 + w, optimize=True)
        X[rows] = np.linalg.solve(A, rhs[..., None])[..., 0]
    return X


def als(
    R: sp.csr_matrix,
    factors: int = 24,
    iterations: int = 8,
    reg: float = 0.1,
    alpha: float = 20.0,
    seed: int = 0,
    deadline: float | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Weighted implicit-feedback ALS (Hu, Koren, Volinsky 2008)."""
    rng = np.random.default_rng(seed)
    n_u, n_i = R.shape
    k = max(1, min(factors, min(n_u, n_i)))
    X = rng.normal(0, 0.1, (n_u, k))
    Y = rng.normal(0, 0.1, (n_i, k))
    Rt = R.T.tocsr()
    for _ in range(iterations):
        X = _solve_side(R, Y, reg, alpha, deadline)
        Y = _solve_side(Rt, X, reg, alpha, deadline)
    return X.astype(np.float32), Y.astype(np.float32)


def svd(
    R: sp.csr_matrix, factors: int = 24, seed: int = 0, deadline: float | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Truncated SVD of the IDF-damped matrix; users and items share the singular values."""
    from scipy.sparse.linalg import svds

    _check(deadline)
    n_u, n_i = R.shape
    k = max(1, min(factors, min(n_u, n_i) - 1))
    df = np.asarray((R > 0).sum(axis=0)).ravel().astype(np.float64)
    idf = np.log((1.0 + n_u) / (1.0 + df)) + 1.0
    M = R @ sp.diags(idf)
    v0 = np.random.default_rng(seed).normal(size=min(M.shape))
    U, s, Vt = svds(M.astype(np.float64), k=k, v0=v0)
    root = np.sqrt(np.maximum(s, 0.0))
    _check(deadline)
    return (U * root).astype(np.float32), (Vt.T * root).astype(np.float32)


def _factorise(method: str, R: sp.csr_matrix, factors: int, seed: int, deadline: float | None):
    if method == "als":
        # Big tables get fewer sweeps so the build stays inside its time budget.
        iterations = 8 if R.nnz <= BIG_TABLE else 5
        return als(R, factors=factors, iterations=iterations, seed=seed, deadline=deadline)
    return svd(R, factors=factors, seed=seed, deadline=deadline)


# ------------------------------------------------------------------- model


@dataclass
class Model:
    users: list[str]
    items: list[str]
    user_f: np.ndarray
    item_f: np.ndarray
    popularity: np.ndarray  # distinct customers per item
    seen: sp.csr_matrix  # binary users x items
    method: str
    _uidx: dict[str, int] | None = field(default=None, repr=False)
    _iidx: dict[str, int] | None = field(default=None, repr=False)
    _norms: np.ndarray | None = field(default=None, repr=False)

    def user_index(self, user: str) -> int | None:
        if self._uidx is None:
            self._uidx = {u: n for n, u in enumerate(self.users)}
        return self._uidx.get(user.strip()[:MAX_ID_CHARS])

    def item_index(self, item: str) -> int | None:
        if self._iidx is None:
            self._iidx = {u: n for n, u in enumerate(self.items)}
        return self._iidx.get(item.strip()[:MAX_ID_CHARS])

    def popular(self, k: int, exclude: np.ndarray | None = None) -> list[tuple[str, float]]:
        score = self.popularity.astype(np.float64)
        if exclude is not None and len(exclude):
            score = score.copy()
            score[exclude] = -np.inf
        top = _top(score, k)
        total = float(max(self.seen.shape[0], 1))
        return [(self.items[j], float(self.popularity[j]) / total) for j in top if np.isfinite(score[j])]

    def recommend(
        self,
        user: str,
        k: int,
        exclude_seen: bool = True,
        blocked: np.ndarray | None = None,
    ) -> tuple[bool, list[tuple[str, float]]]:
        """``(known, [(item, score)])``; an unknown customer falls back to the most popular.

        ``blocked``: item indices never returned (out of stock, discontinued).
        """
        u = self.user_index(user)
        if u is None:
            return False, self.popular(k, exclude=blocked)
        seen = self.seen.indices[self.seen.indptr[u] : self.seen.indptr[u + 1]]
        score = self.item_f @ self.user_f[u]
        score = score.astype(np.float64)
        if exclude_seen and len(seen):
            score[seen] = -np.inf
        if blocked is not None and len(blocked):
            score[blocked] = -np.inf
        top = _top(score, k)
        return True, [(self.items[j], float(score[j])) for j in top if np.isfinite(score[j])]

    def similar(
        self, item: str, k: int, blocked: np.ndarray | None = None
    ) -> list[tuple[str, float]] | None:
        j = self.item_index(item)
        if j is None:
            return None
        if self._norms is None:
            self._norms = np.linalg.norm(self.item_f, axis=1) + 1e-9
        sims = (self.item_f @ self.item_f[j]) / (self._norms * self._norms[j])
        sims = sims.astype(np.float64)
        sims[j] = -np.inf
        if blocked is not None and len(blocked):
            sims[blocked] = -np.inf
        top = _top(sims, k)
        return [(self.items[x], float(sims[x])) for x in top if np.isfinite(sims[x])]

    def suggest(
        self,
        user: str,
        k: int,
        exclude_seen: bool = True,
        catalog: Catalog | None = None,
        include_new: bool = True,
    ) -> tuple[bool, list[tuple[str, float, str]]]:
        """Like :meth:`recommend` but honouring a catalogue, as ``(item, score, source)``.

        ``source`` is ``model`` (learned), ``popular`` (customer unknown) or ``new`` (a catalogue
        product with no purchase history, ranked by the customer's categories, then by margin).
        """
        blocked = catalog.blocked_indices(self) if catalog is not None else None
        new: list[str] = []
        if catalog is not None and include_new:
            new = catalog.rank_new(self, user)
        reserve = min(len(new), max(1, k // NEW_SHARE)) if new and k >= 2 else 0
        known, recs = self.recommend(user, k - reserve, exclude_seen, blocked)
        source = "model" if known else "popular"
        out = [(i, s, source) for i, s in recs]
        # Fill what the model could not (everything blocked, tiny catalogue) with new products.
        take = max(reserve, min(len(new), k - len(out))) if new else 0
        out += [(i, 0.0, "new") for i in new[:take]]
        return known, out[:k]

    # ---------------------------------------------------------- serialisation
    def to_bytes(self) -> bytes:
        buf = io.BytesIO()
        np.savez_compressed(
            buf,
            users=np.array(self.users, dtype=str),
            items=np.array(self.items, dtype=str),
            user_f=self.user_f,
            item_f=self.item_f,
            popularity=self.popularity.astype(np.int32),
            seen_indptr=self.seen.indptr.astype(np.int64),
            seen_indices=self.seen.indices.astype(np.int32),
            method=np.array(self.method, dtype=str),
        )
        return buf.getvalue()

    @classmethod
    def from_bytes(cls, blob: bytes) -> Model:
        z = np.load(io.BytesIO(blob), allow_pickle=False)
        users = [str(x) for x in z["users"]]
        items = [str(x) for x in z["items"]]
        indices = z["seen_indices"]
        seen = sp.csr_matrix(
            (np.ones(len(indices), dtype=np.float32), indices, z["seen_indptr"]),
            shape=(len(users), len(items)),
        )
        return cls(users, items, z["user_f"], z["item_f"], z["popularity"], seen, str(z["method"]))


@dataclass
class Catalog:
    """The optional product list of a recommender: what can be shown, and what is new.

    ``off`` are products never shown (out of stock or discontinued); ``info`` carries
    ``item -> (category, margin)``; ``listed`` are the available catalogue products.
    """

    off: set[str] = field(default_factory=set)
    info: dict[str, tuple[str | None, float | None]] = field(default_factory=dict)
    listed: list[str] = field(default_factory=list)
    _blocked: dict[int, np.ndarray] = field(default_factory=dict, repr=False)

    @classmethod
    def from_rows(cls, rows: Any) -> Catalog:
        """``rows``: iterable of ``(item, available, discontinued, category, margin)``."""
        cat = cls()
        for item, available, discontinued, category, margin in rows:
            cat.info[item] = (category, margin)
            if discontinued or not available:
                cat.off.add(item)
            else:
                cat.listed.append(item)
        return cat

    def blocked_indices(self, model: Model) -> np.ndarray:
        key = id(model)
        hit = self._blocked.get(key)
        if hit is None:
            idx = [model.item_index(i) for i in self.off]
            hit = np.array(sorted(j for j in idx if j is not None), dtype=np.int64)
            self._blocked = {key: hit}
        return hit

    def new_products(self, model: Model) -> list[str]:
        """Available catalogue products the model has never seen bought."""
        return [i for i in self.listed if model.item_index(i) is None]

    def rank_new(self, model: Model, user: str) -> list[str]:
        new = self.new_products(model)
        if not new:
            return []
        affinity: dict[str | None, float] = {}
        u = model.user_index(user)
        if u is not None:
            for j in model.seen.indices[model.seen.indptr[u] : model.seen.indptr[u + 1]]:
                c = self.info.get(model.items[j], (None, None))[0]
                if c:
                    affinity[c] = affinity.get(c, 0.0) + 1.0
        crowd: dict[str | None, float] = {}
        for j, item in enumerate(model.items):
            c = self.info.get(item, (None, None))[0]
            if c:
                crowd[c] = crowd.get(c, 0.0) + float(model.popularity[j])

        def key(item: str) -> tuple[float, float, float, str]:
            c, m = self.info.get(item, (None, None))
            return (-affinity.get(c, 0.0), -crowd.get(c, 0.0), -(m if m is not None else 0.0), item)

        return sorted(new, key=key)


def _top(score: np.ndarray, k: int) -> np.ndarray:
    k = min(k, len(score))
    if k <= 0:
        return np.array([], dtype=np.int64)
    part = np.argpartition(-score, k - 1)[:k]
    return part[np.argsort(-score[part], kind="stable")]


# -------------------------------------------------------------- evaluation


def split(p: Prepared, seed: int = 0) -> np.ndarray:
    """Boolean mask over the pairs: True = held out for testing."""
    n = len(p.u)
    key = p.t if p.t is not None else np.random.default_rng(seed).random(n)
    order = np.lexsort((-key, p.u))  # per customer, newest (or random) first
    u_sorted = p.u[order]
    start = np.r_[0, np.flatnonzero(np.diff(u_sorted)) + 1]
    counts = np.diff(np.r_[start, n])
    pos = np.arange(n) - np.repeat(start, counts)
    n_test = np.where(counts >= HOLDOUT_MIN_ITEMS, np.maximum(1, np.round(counts * TEST_FRACTION)), 0)
    test_sorted = pos < np.repeat(n_test, counts)
    mask = np.zeros(n, dtype=bool)
    mask[order] = test_sorted
    return mask


def _metrics(
    scorer: Any,
    train: sp.csr_matrix,
    test: sp.csr_matrix,
    users: np.ndarray,
    k: int,
    n_items: int,
) -> dict[str, float]:
    hits_total = 0.0
    prec = rec = hit = 0.0
    seen_items: set[int] = set()
    for s in range(0, len(users), 256):
        batch = users[s : s + 256]
        scores = scorer(batch).astype(np.float64)
        for r, u in enumerate(batch):
            tr = train.indices[train.indptr[u] : train.indptr[u + 1]]
            scores[r, tr] = -np.inf
            top = _top(scores[r], k)
            te = test.indices[test.indptr[u] : test.indptr[u + 1]]
            h = float(np.isin(top, te).sum())
            hits_total += h
            prec += h / k
            rec += h / max(len(te), 1)
            hit += 1.0 if h > 0 else 0.0
            seen_items.update(top.tolist())
    n = max(len(users), 1)
    return {
        "precision": round(prec / n, 5),
        "recall": round(rec / n, 5),
        "hit_rate": round(hit / n, 5),
        "coverage": round(len(seen_items) / max(n_items, 1), 5),
    }


def evaluate(
    p: Prepared,
    method: str,
    k: int,
    factors: int,
    seed: int,
    deadline: float | None,
) -> dict[str, Any] | None:
    """Hold out part of each customer's history; model vs popularity on the same customers."""
    mask = split(p, seed)
    if not mask.any():
        return None
    train = p.matrix(~mask)
    test = p.matrix(mask)
    pop = np.asarray((train > 0).sum(axis=0)).ravel().astype(np.float64)
    test_users = np.flatnonzero(np.diff(test.indptr) > 0)
    if len(test_users) == 0:
        return None
    rng = np.random.default_rng(seed)
    if len(test_users) > EVAL_USERS:
        test_users = np.sort(rng.choice(test_users, size=EVAL_USERS, replace=False))
    U, V = _factorise(method, train, factors, seed, deadline)
    n_items = p.shape[1]
    model = _metrics(lambda b: U[b] @ V.T, train, test, test_users, k, n_items)
    base = _metrics(lambda b: np.tile(pop, (len(b), 1)), train, test, test_users, k, n_items)
    return {
        "k": k,
        "test_users": int(len(test_users)),
        "split": "time" if p.t is not None else "random",
        "model": model,
        "popularity": base,
        "beats_popularity": model["precision"] > base["precision"],
    }


def build(
    p: Prepared,
    method: str = "auto",
    k: int = 10,
    factors: int = 24,
    seed: int = 0,
    seconds: float = 60.0,
) -> tuple[Model, dict[str, Any]]:
    """Evaluate offline, pick the method, retrain on everything."""
    if method not in METHODS:
        raise ValueError(f"unknown method {method!r}")
    deadline = time.monotonic() + seconds
    candidates = [method]
    if method == "auto":
        candidates = ["als", "svd"] if len(p.u) <= BIG_TABLE * 1.5 else ["als"]
    results: dict[str, dict[str, Any] | None] = {}
    for m in candidates:
        results[m] = evaluate(p, m, k, factors, seed, deadline)
    scored = {m: r for m, r in results.items() if r is not None}
    if scored:
        chosen = max(scored, key=lambda m: scored[m]["model"]["precision"] + (1e-9 if m == "als" else 0))
        evaluation: dict[str, Any] | None = scored[chosen]
    else:
        chosen, evaluation = candidates[0], None
    R = p.matrix()
    U, V = _factorise(chosen, R, factors, seed, deadline)
    seen = R.copy()
    seen.data[:] = 1.0
    pop = np.asarray((R > 0).sum(axis=0)).ravel().astype(np.int32)
    model = Model(p.users, p.items, U, V, pop, seen, chosen)
    metrics: dict[str, Any] = {
        "method": chosen,
        "evaluation": evaluation,
        "compared": {m: (r["model"] if r else None) for m, r in results.items()} if len(candidates) > 1 else None,
        "notes": list(p.notes),
        "sampling": p.sampling or None,
        "repeat": p.repeat or None,
    }
    return model, metrics
