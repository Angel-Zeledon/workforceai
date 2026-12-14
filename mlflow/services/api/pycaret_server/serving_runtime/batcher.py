"""Dynamic batching: requests that arrive within a short window are scored together.

Heavy models (gradient boosting with many trees, neural nets) cost about the same for
one row as for a few hundred, so scoring concurrent requests as one frame raises
throughput. Each request waits at most ``window_ms`` for company; a batch never grows
past ``max_rows`` (one request larger than that is scored alone). If a batch fails,
its requests are scored one by one so a single bad request never fails the others.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass, field

_log = logging.getLogger("pycaret.serving_runtime.batcher")

Score = Callable[[list[dict]], list[dict]]


@dataclass
class _Item:
    rows: list[dict]
    future: Future = field(default_factory=Future)


class DynamicBatcher:
    """Queue + one worker thread that groups requests for ``score``."""

    def __init__(
        self,
        score: Score,
        *,
        max_rows: int = 256,
        window_ms: int = 10,
        on_batch: Callable[[int], None] | None = None,
    ) -> None:
        if max_rows < 1:
            raise ValueError("max_rows must be >= 1")
        self._score = score
        self.max_rows = int(max_rows)
        self.window = max(0, int(window_ms)) / 1000.0
        self._on_batch = on_batch
        self._q: queue.Queue[_Item | None] = queue.Queue()
        self._stopped = False
        self._thread = threading.Thread(target=self._run, name="serving-batcher", daemon=True)
        self._thread.start()
        self.batches = 0

    def submit(self, rows: list[dict], timeout: float | None = None) -> list[dict]:
        """Score ``rows`` (possibly together with other requests); blocks until answered."""
        if self._stopped:
            raise RuntimeError("batcher stopped")
        item = _Item(list(rows))
        self._q.put(item)
        return item.future.result(timeout=timeout)

    def close(self) -> None:
        self._stopped = True
        self._q.put(None)

    # ---------------------------------------------------------------- internals

    def _collect(self, first: _Item) -> tuple[list[_Item], _Item | None]:
        """Requests for one batch, plus the request that did not fit (it opens the next)."""
        batch = [first]
        n = len(first.rows)
        deadline = time.monotonic() + self.window
        while n < self.max_rows:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            try:
                nxt = self._q.get(timeout=left)
            except queue.Empty:
                break
            if nxt is None:
                self._stopped = True
                break
            if n + len(nxt.rows) > self.max_rows:
                return batch, nxt
            batch.append(nxt)
            n += len(nxt.rows)
        return batch, None

    def _run(self) -> None:
        carry: _Item | None = None
        while True:
            first = carry if carry is not None else self._q.get()
            carry = None
            if first is None:
                return
            batch, carry = self._collect(first)
            self._score_group(batch)
            if self._stopped and carry is None and self._q.empty():
                return

    def _score_group(self, batch: list[_Item]) -> None:
        if len(batch) == 1:
            self._score_one(batch[0])
            return
        rows = [r for item in batch for r in item.rows]
        try:
            preds = self._score(rows)
            if len(preds) != len(rows):
                raise ValueError("the model returned a different number of answers")
        except Exception:  # noqa: BLE001 - retried one by one below
            _log.debug("batch of %d requests failed; scoring them one by one", len(batch))
            for item in batch:
                self._score_one(item)
            return
        self.batches += 1
        if self._on_batch is not None:
            self._on_batch(len(rows))
        start = 0
        for item in batch:
            part = preds[start : start + len(item.rows)]
            start += len(item.rows)
            out = []
            for i, p in enumerate(part):
                out.append({**p, "index": i} if isinstance(p, dict) else p)
            item.future.set_result(out)

    def _score_one(self, item: _Item) -> None:
        try:
            preds = self._score(item.rows)
        except BaseException as exc:  # noqa: BLE001 - handed to the waiting request
            item.future.set_exception(exc)
            return
        self.batches += 1
        if self._on_batch is not None:
            self._on_batch(len(item.rows))
        item.future.set_result(preds)
