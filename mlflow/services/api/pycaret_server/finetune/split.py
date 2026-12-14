"""Deterministic train / eval split shared by the server and the training script."""

from __future__ import annotations

import random


def split_indices(n: int, eval_fraction: float, seed: int) -> tuple[list[int], list[int]]:
    """``(train, eval)`` row positions; at least one row in each side when ``n >= 2``."""
    idx = list(range(n))
    random.Random(seed).shuffle(idx)
    k = min(max(1, round(n * eval_fraction)), n - 1) if n >= 2 else 0
    return sorted(idx[k:]), sorted(idx[:k])
