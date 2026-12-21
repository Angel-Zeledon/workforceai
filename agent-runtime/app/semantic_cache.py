"""Optional semantic cache for idempotent, read-only calls. OFF by default; the organization opts in.

What makes it safe (every point has a test that tries to break it, tests/test_gateway.py):
  - SCOPE: an entry belongs to ONE scope string the server builds (organization + department + agent + permission
    scope). A lookup only ever looks inside its own scope; with no scope sent there is no cache. Nothing crosses.
  - CONTEXT: an entry is only served to a call with the very same system prompt, task contract, kind, language, tone and
    data policy (allowed providers, regions, zero retention). A call under a stricter policy never gets an answer that a
    looser one produced.
  - KINDS: a hard allow-list of read-only kinds (summaries, routing, review, split). Never a call that can ask for a tool,
    a consult, chat (history, memory, people), planning or anything run on behalf of someone.
  - DATA: never for tainted/untrusted input, and never when a personal-data marker ([CURP-1], [EMAIL-1]...) is in the
    prompt: the marker hides the value, so two different people would look identical.
  - NUMBERS: a near match must carry exactly the same numbers, dates and addresses; "total 1,200" and "total 1,900"
    are never the same question however alike they read.
  - TTL and size: every entry expires (default 1 h, at most 24 h); memory is bounded per scope and overall. In memory
    only: nothing is written to disk and a restart empties it.
Similarity uses a local hashed bag-of-words embedding: nothing about the text is sent to any third party, so the cache
can never break zero retention or residency, whatever the organization's provider setup.
"""
from __future__ import annotations

import hashlib
import math
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from .gateway import METRICS, GatewayConfig

# Kinds that read and answer, with no tool, no side effect and no dependence on who asks beyond the scope.
ELIGIBLE_KINDS = frozenset({"summarize", "route", "review", "split"})
DIM = 512
MAX_PER_SCOPE = 200
MAX_TOTAL = 4000
MAX_TEXT = 20000  # a longer prompt is never cached (the embedding would hide changes at the end)

_MARKER = re.compile(r"\[(?:CURP|RFC|NSS|DNI|NIE|IBAN|CLABE|PASAPORTE|CIE10|SALARIO|EMAIL|TEL|TARJETA|RESERVADO)-\d+\]")
_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_NUMBERISH = re.compile(r"[^\s]*\d[^\s]*|[^\s]+@[^\s]+")


def embed(text: str) -> list[float]:
    """Hashed unigram+bigram bag of words, L2-normalised. Deterministic, local, no network."""
    words = [w.lower() for w in _WORD.findall(text)]
    vec = [0.0] * DIM
    grams = words + [f"{a} {b}" for a, b in zip(words, words[1:])]
    for g in grams:
        h = int.from_bytes(hashlib.blake2b(g.encode("utf-8"), digest_size=8).digest(), "big")
        vec[h % DIM] += 1.0 if (h >> 63) & 1 else -1.0
    n = math.sqrt(sum(x * x for x in vec))
    return [x / n for x in vec] if n else vec


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def signature(text: str) -> tuple[str, ...]:
    """Every number, date, code and address in the text, sorted: two texts only match if these are identical."""
    return tuple(sorted(t.strip(".,;:()[]\"'").lower() for t in _NUMBERISH.findall(text) if t.strip(".,;:()[]\"'")))


def _h(*parts: Any) -> str:
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()


def policy_fingerprint(policy: Any) -> str:
    """What the data policy allows, so a looser call's answer is never served to a stricter one."""
    return _h(sorted(policy.allowed) if policy.allowed is not None else None, bool(policy.zero_retention_required),
              sorted(policy.zdr_attested), sorted(policy.data_regions), sorted(policy.provider_regions),
              bool(policy.byo_only), sorted(c.id for c in policy.credentials),
              [(r.mode, sorted(r.models)) for r in policy.access])


@dataclass
class _Entry:
    ctx: str
    vec: list[float]
    sig: tuple[str, ...]
    size: int
    payload: Any
    expires: float


class SemanticCache:
    def __init__(self, clock=time.monotonic) -> None:
        self._lock = threading.Lock()
        self._scopes: "OrderedDict[str, list[_Entry]]" = OrderedDict()
        self._total = 0
        self._clock = clock

    def clear(self) -> None:
        with self._lock:
            self._scopes.clear()
            self._total = 0

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {"entries": self._total, "scopes": len(self._scopes)}

    # ---- eligibility
    @staticmethod
    def eligible(kind: str, gw: GatewayConfig | None, scope: str, volatile: str, *, tainted: bool, tools: bool) -> bool:
        if gw is None or not gw.semantic.enabled or not scope or tainted or tools:
            return False
        kinds = set(gw.semantic.kinds) & ELIGIBLE_KINDS if gw.semantic.kinds else set(ELIGIBLE_KINDS)
        if (kind or "").lower() not in kinds:
            return False
        if not volatile or len(volatile) > MAX_TEXT or _MARKER.search(volatile):
            return False
        return True

    @staticmethod
    def context_key(scope: str, kind: str, policy: Any, *contract: Any) -> str:
        return _h(scope, kind, policy_fingerprint(policy), *contract)

    # ---- lookup / store
    def lookup(self, scope: str, ctx: str, text: str, gw: GatewayConfig) -> Any | None:
        now = self._clock()
        vec, sig = embed(text), signature(text)
        best, best_s = None, 0.0
        with self._lock:
            entries = self._scopes.get(scope)
            if not entries:
                return None
            live = [e for e in entries if e.expires > now]
            self._total -= len(entries) - len(live)
            if live:
                self._scopes[scope] = live
            else:
                del self._scopes[scope]
                return None
            for e in live:
                if e.ctx != ctx or e.sig != sig or not (0.8 <= (len(text) + 1) / (e.size + 1) <= 1.25):
                    continue
                s = cosine(vec, e.vec)
                if s > best_s:
                    best, best_s = e, s
            if best is not None and best_s >= gw.semantic.threshold:
                self._scopes.move_to_end(scope)
                return best.payload
        return None

    def store(self, scope: str, ctx: str, text: str, payload: Any, gw: GatewayConfig) -> None:
        e = _Entry(ctx, embed(text), signature(text), len(text), payload, self._clock() + gw.semantic.ttl_s)
        with self._lock:
            entries = self._scopes.setdefault(scope, [])
            entries[:] = [x for x in entries if not (x.ctx == ctx and x.sig == e.sig and cosine(x.vec, e.vec) >= 0.999)]
            entries.append(e)
            self._total = sum(len(v) for v in self._scopes.values())
            while len(entries) > MAX_PER_SCOPE:
                entries.pop(0)
            while self._total > MAX_TOTAL and self._scopes:
                old_scope, old = next(iter(self._scopes.items()))
                if old:
                    old.pop(0)
                if not old:
                    del self._scopes[old_scope]
                self._total = sum(len(v) for v in self._scopes.values())


CACHE = SemanticCache()


def count(outcome: str, kind: str) -> None:
    METRICS.inc(f"semantic_cache.{outcome}")
    METRICS.inc(f"semantic_cache.{outcome}.{kind}")
