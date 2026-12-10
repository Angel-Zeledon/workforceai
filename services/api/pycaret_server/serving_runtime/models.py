"""The models a serving runtime holds, and how they are loaded.

Interface (what the runtime needs from any model, whatever its flavor)::

    class Predictor(Protocol):
        def predict_rows(self, rows: list[dict]) -> list[dict]: ...   # [{"index","prediction",...}]
        def input_columns(self) -> list[str] | None: ...

A *loader* turns a stored artifact path into a ``Predictor``. The default
``pipeline`` loader is the platform's own cloudpickle pipeline loader (the same one the
in-process registry uses, with its quarantine and ONNX guards), so both serving paths
answer the same contract. Other flavors plug in with :func:`register_loader`; the code-
first packages of the training-jobs branch (``python_function`` and framework flavors)
are meant to arrive this way (integration note in design-serving.md).

One runtime holds many models (multi-model endpoint): least recently used ones are
unloaded past ``max_models``.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from pycaret_server.serving_runtime.batcher import DynamicBatcher


class Predictor(Protocol):
    def predict_rows(self, rows: list[dict]) -> list[dict]: ...

    def input_columns(self) -> list[str] | None: ...


class PipelinePredictor:
    """A fitted pipeline behind the ``Predictor`` interface."""

    def __init__(self, pipe: Any) -> None:
        self.pipe = pipe

    def predict_rows(self, rows: list[dict]) -> list[dict]:
        from pycaret_server.serving import score_rows

        preds, _latency = score_rows(self.pipe, rows)
        return preds

    def input_columns(self) -> list[str] | None:
        from pycaret_server.serving import pipeline_input_columns

        return pipeline_input_columns(self.pipe)


def _load_pipeline(path: str) -> Predictor:
    from pycaret_server.serving import load_pipeline

    return PipelinePredictor(load_pipeline(path))


Loader = Callable[[str], Predictor]
_LOADERS: dict[str, Loader] = {"pipeline": _load_pipeline}


def register_loader(flavor: str, loader: Loader) -> None:
    """Teach the runtime a new model flavor (``flavor`` -> ``loader(path) -> Predictor``)."""
    _LOADERS[flavor] = loader


def loader_for(flavor: str | None) -> Loader:
    try:
        return _LOADERS[flavor or "pipeline"]
    except KeyError:
        raise LookupError(f"no loader for model flavor {flavor!r}") from None


@dataclass
class Batching:
    enabled: bool = False
    max_rows: int = 256
    window_ms: int = 10

    @classmethod
    def from_dict(cls, raw: Any) -> Batching:
        if not isinstance(raw, dict):
            return cls()
        try:
            return cls(
                enabled=bool(raw.get("enabled", False)),
                max_rows=max(1, min(int(raw.get("max_rows", 256)), 10_000)),
                window_ms=max(0, min(int(raw.get("window_ms", 10)), 1_000)),
            )
        except (TypeError, ValueError):
            return cls()


@dataclass
class Entry:
    key: str
    path: str
    predictor: Predictor
    deployment_id: str | None = None
    workspace_id: str | None = None
    flavor: str | None = None
    batching: Batching = field(default_factory=Batching)
    batcher: DynamicBatcher | None = None
    loaded_at: float = field(default_factory=time.time)
    columns: list[str] | None = None

    def close(self) -> None:
        if self.batcher is not None:
            self.batcher.close()
            self.batcher = None


class ModelUnknown(LookupError):
    """A key the runtime does not hold and got no path for."""


class ModelStore:
    """Key -> loaded model, thread-safe, LRU-bounded."""

    def __init__(
        self,
        max_models: int = 20,
        *,
        on_change: Callable[[int], None] | None = None,
        on_batch: Callable[[str, int], None] | None = None,
        on_load: Callable[[str, bool], None] | None = None,
    ) -> None:
        self.max_models = max(1, int(max_models))
        self._lock = threading.RLock()
        self._entries: OrderedDict[str, Entry] = OrderedDict()
        self._key_locks: dict[str, threading.Lock] = {}
        self._on_change = on_change
        self._on_batch = on_batch
        self._on_load = on_load
        #: keys that must be loaded for the runtime to be ready (manifest / DB mode)
        self.expected: set[str] = set()
        self.load_errors: dict[str, str] = {}

    # --------------------------------------------------------------- access

    def get(
        self,
        key: str,
        path: str | None = None,
        *,
        batching: Batching | None = None,
        deployment_id: str | None = None,
        workspace_id: str | None = None,
        flavor: str | None = None,
    ) -> Entry:
        """The entry for ``key``; loads (or swaps to) ``path`` when given and different."""
        with self._lock:
            e = self._entries.get(key)
            if e is not None and (path is None or path == e.path):
                self._entries.move_to_end(key)
                if batching is not None and batching != e.batching:
                    self._set_batching(e, batching)
                return e
            if e is None and path is None:
                raise ModelUnknown(key)
            lock = self._key_locks.setdefault(key, threading.Lock())
        with lock:
            # Another request may have loaded it while this one waited.
            with self._lock:
                e = self._entries.get(key)
                if e is not None and (path is None or path == e.path):
                    return e
            assert path is not None
            try:
                predictor = loader_for(flavor)(path)
            except Exception as exc:
                with self._lock:
                    self.load_errors[key] = f"{type(exc).__name__}: {exc}"[:300]
                if self._on_load is not None:
                    self._on_load(key, False)
                raise
            columns = None
            try:
                columns = predictor.input_columns()
            except Exception:  # noqa: BLE001 - informational only
                columns = None
            new = Entry(
                key=key,
                path=path,
                predictor=predictor,
                deployment_id=deployment_id or (e.deployment_id if e else None),
                workspace_id=workspace_id or (e.workspace_id if e else None),
                flavor=flavor,
                columns=columns,
            )
            self._set_batching(new, batching or (e.batching if e else Batching()))
            with self._lock:
                old = self._entries.pop(key, None)
                self._entries[key] = new
                self.load_errors.pop(key, None)
                evicted = self._evict_over_cap()
            if old is not None:
                old.close()
            for gone in evicted:
                gone.close()
            if self._on_load is not None:
                self._on_load(key, True)
            self._changed()
            return new

    def _set_batching(self, e: Entry, batching: Batching) -> None:
        e.batching = batching
        if e.batcher is not None:
            e.batcher.close()
            e.batcher = None
        if batching.enabled:
            key = e.key
            on_batch = self._on_batch
            e.batcher = DynamicBatcher(
                e.predictor.predict_rows,
                max_rows=batching.max_rows,
                window_ms=batching.window_ms,
                on_batch=(lambda n: on_batch(key, n)) if on_batch is not None else None,
            )

    def _evict_over_cap(self) -> list[Entry]:
        out = []
        while len(self._entries) > self.max_models:
            # Never unload a model the runtime must keep warm if a lazy one can go instead.
            victim = next((k for k in self._entries if k not in self.expected), None)
            if victim is None:
                victim = next(iter(self._entries))
            out.append(self._entries.pop(victim))
        return out

    def unload(self, key: str) -> bool:
        with self._lock:
            e = self._entries.pop(key, None)
            self.expected.discard(key)
        if e is None:
            return False
        e.close()
        self._changed()
        return True

    def predict(self, e: Entry, rows: list[dict]) -> list[dict]:
        if e.batcher is not None:
            return e.batcher.submit(rows)
        return e.predictor.predict_rows(rows)

    # --------------------------------------------------------------- state

    def keys(self) -> list[str]:
        with self._lock:
            return list(self._entries)

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def ready(self) -> bool:
        with self._lock:
            return all(k in self._entries for k in self.expected)

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            entries = list(self._entries.values())
            errors = dict(self.load_errors)
            expected = set(self.expected)
        out = [
            {
                "key": e.key,
                "deployment_id": e.deployment_id,
                "loaded": True,
                "flavor": e.flavor or "pipeline",
                "input_columns": e.columns,
                "batching": {
                    "enabled": e.batching.enabled,
                    "max_rows": e.batching.max_rows,
                    "window_ms": e.batching.window_ms,
                },
                "loaded_at": e.loaded_at,
            }
            for e in entries
        ]
        loaded = {e.key for e in entries}
        for key in sorted(expected - loaded):
            out.append({"key": key, "loaded": False, "error": errors.get(key)})
        return out

    def _changed(self) -> None:
        if self._on_change is not None:
            self._on_change(len(self))
