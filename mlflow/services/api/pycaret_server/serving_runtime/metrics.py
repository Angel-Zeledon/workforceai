"""Prometheus text exposition (format 0.0.4) without a client library.

Counters, gauges and histograms with labels, thread-safe. Only what the runtime
needs: the scrape output is plain text that Prometheus, prometheus-adapter (HPA on
requests per second or latency) and KEDA read.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Iterable

#: Latency buckets in seconds (5 ms .. 10 s).
LATENCY_BUCKETS: tuple[float, ...] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
)
#: Rows per scored batch (dynamic batching).
BATCH_BUCKETS: tuple[float, ...] = (1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024)

LabelKey = tuple[tuple[str, str], ...]


def _key(labels: dict[str, str] | None) -> LabelKey:
    return tuple(sorted((str(k), str(v)) for k, v in (labels or {}).items()))


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _labels(key: LabelKey, extra: Iterable[tuple[str, str]] = ()) -> str:
    items = list(key) + list(extra)
    if not items:
        return ""
    return "{" + ",".join(f'{k}="{_escape(v)}"' for k, v in items) + "}"


def _num(v: float) -> str:
    if math.isinf(v):
        return "+Inf" if v > 0 else "-Inf"
    if float(v).is_integer():
        return str(int(v))
    return repr(float(v))


class _Histogram:
    __slots__ = ("buckets", "count", "counts", "sum")

    def __init__(self, buckets: tuple[float, ...]) -> None:
        self.buckets = buckets
        self.counts = [0] * len(buckets)
        self.sum = 0.0
        self.count = 0

    def observe(self, value: float) -> None:
        self.sum += value
        self.count += 1
        for i, edge in enumerate(self.buckets):
            if value <= edge:
                self.counts[i] += 1


class Metrics:
    """A tiny metrics registry. Names must be declared with :meth:`describe` first."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._meta: dict[str, tuple[str, str, tuple[float, ...] | None]] = {}
        self._values: dict[str, dict[LabelKey, float]] = {}
        self._hists: dict[str, dict[LabelKey, _Histogram]] = {}
        self.started = time.time()

    def describe(
        self, name: str, kind: str, help_text: str, buckets: tuple[float, ...] | None = None
    ) -> None:
        if kind not in ("counter", "gauge", "histogram"):
            raise ValueError(f"unknown metric kind {kind!r}")
        with self._lock:
            self._meta[name] = (kind, help_text, buckets)
            if kind == "histogram":
                self._hists.setdefault(name, {})
            else:
                self._values.setdefault(name, {})

    def inc(self, name: str, labels: dict[str, str] | None = None, value: float = 1.0) -> None:
        with self._lock:
            series = self._values[name]
            k = _key(labels)
            series[k] = series.get(k, 0.0) + value

    def set(self, name: str, value: float, labels: dict[str, str] | None = None) -> None:
        with self._lock:
            self._values[name][_key(labels)] = float(value)

    def observe(self, name: str, value: float, labels: dict[str, str] | None = None) -> None:
        with self._lock:
            buckets = self._meta[name][2] or LATENCY_BUCKETS
            series = self._hists[name]
            k = _key(labels)
            h = series.get(k)
            if h is None:
                h = series[k] = _Histogram(buckets)
            h.observe(value)

    def value(self, name: str, labels: dict[str, str] | None = None) -> float:
        """Current value of a counter or gauge (tests, health answers)."""
        with self._lock:
            return self._values.get(name, {}).get(_key(labels), 0.0)

    def histogram_count(self, name: str, labels: dict[str, str] | None = None) -> int:
        with self._lock:
            h = self._hists.get(name, {}).get(_key(labels))
            return h.count if h is not None else 0

    def render(self) -> str:
        lines: list[str] = []
        with self._lock:
            for name in sorted(self._meta):
                kind, help_text, _buckets = self._meta[name]
                lines.append(f"# HELP {name} {help_text}")
                lines.append(f"# TYPE {name} {kind}")
                if kind == "histogram":
                    for key, h in sorted(self._hists[name].items()):
                        for edge, n in zip(h.buckets, h.counts, strict=True):
                            lines.append(f"{name}_bucket{_labels(key, [('le', _num(edge))])} {n}")
                        lines.append(f"{name}_bucket{_labels(key, [('le', '+Inf')])} {h.count}")
                        lines.append(f"{name}_sum{_labels(key)} {_num(h.sum)}")
                        lines.append(f"{name}_count{_labels(key)} {h.count}")
                else:
                    for key, v in sorted(self._values[name].items()):
                        lines.append(f"{name}{_labels(key)} {_num(v)}")
        lines.append("# HELP process_start_time_seconds Start time of the process (unix seconds).")
        lines.append("# TYPE process_start_time_seconds gauge")
        lines.append(f"process_start_time_seconds {_num(round(self.started, 3))}")
        return "\n".join(lines) + "\n"


def runtime_metrics() -> Metrics:
    """A registry with every series the serving runtime exposes."""
    m = Metrics()
    m.describe(
        "mymlflow_serving_requests_total",
        "counter",
        "Prediction requests answered, by model and status (ok | error).",
    )
    m.describe("mymlflow_serving_rows_total", "counter", "Rows scored, by model.")
    m.describe(
        "mymlflow_serving_errors_total", "counter", "Failed prediction requests, by model and code."
    )
    m.describe(
        "mymlflow_serving_request_duration_seconds",
        "histogram",
        "Time to answer one prediction request (queueing for a batch included), by model.",
        LATENCY_BUCKETS,
    )
    m.describe(
        "mymlflow_serving_batch_rows",
        "histogram",
        "Rows scored together by one dynamic batch, by model.",
        BATCH_BUCKETS,
    )
    m.describe("mymlflow_serving_inflight_requests", "gauge", "Prediction requests in progress.")
    m.describe("mymlflow_serving_models_loaded", "gauge", "Models held in memory.")
    m.describe(
        "mymlflow_serving_model_loads_total", "counter", "Model loads, by model and status."
    )
    m.describe(
        "mymlflow_serving_log_dropped_total",
        "counter",
        "Prediction log records dropped because the writer queue was full.",
    )
    m.set("mymlflow_serving_inflight_requests", 0)
    m.set("mymlflow_serving_models_loaded", 0)
    return m
