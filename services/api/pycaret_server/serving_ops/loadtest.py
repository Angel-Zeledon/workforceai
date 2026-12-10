"""Load test helper: N predictions against a deployment, latency percentiles.

Two ways to run it:

- server side (``POST /deployments/{id}/load-test``): calls the deployment's backend
  (in-process registry or its serving runtime) directly from the API, so it measures
  model + transport time without auth / logging overhead; nothing is recorded in the
  prediction table and nothing counts toward the monthly volume. Capped and rate limited.
- client side (``pycaret-server load-test URL``, and the client library helper): plain
  HTTP POSTs to the public predict URL, which measures what a caller really sees.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from pycaret_server.serving_ops.slo import percentile


def summarise(
    latencies_ms: list[float],
    errors: list[str],
    *,
    requests: int,
    concurrency: int,
    duration_ms: float,
    backend: str,
) -> dict[str, Any]:
    ok = len(latencies_ms)
    samples: list[str] = []
    for e in errors:
        if e not in samples:
            samples.append(e)
        if len(samples) >= 5:
            break
    return {
        "requests": requests,
        "ok": ok,
        "errors": len(errors),
        "concurrency": concurrency,
        "duration_ms": round(duration_ms, 2),
        "rps": round(requests / (duration_ms / 1000), 2) if duration_ms > 0 else None,
        "latency_ms": {
            "min": round(min(latencies_ms), 3) if latencies_ms else None,
            "mean": round(sum(latencies_ms) / ok, 3) if ok else None,
            "p50": _r(percentile(latencies_ms, 0.50)),
            "p95": _r(percentile(latencies_ms, 0.95)),
            "p99": _r(percentile(latencies_ms, 0.99)),
            "max": round(max(latencies_ms), 3) if latencies_ms else None,
        },
        "backend": backend,
        "error_samples": samples,
        "at": datetime.now(UTC).isoformat(),
    }


def _r(v: float | None) -> float | None:
    return round(v, 3) if v is not None else None


def run(
    call: Callable[[], Any],
    *,
    requests: int,
    concurrency: int,
    backend: str,
) -> dict[str, Any]:
    """Call ``call`` ``requests`` times on ``concurrency`` threads; summary dict."""
    latencies: list[float] = []
    errors: list[str] = []

    def one(_i: int) -> None:
        t0 = time.perf_counter()
        try:
            call()
        except Exception as exc:  # noqa: BLE001 - counted
            code = getattr(exc, "code", None)
            errors.append(str(code) if isinstance(code, str) else type(exc).__name__)
            return
        latencies.append((time.perf_counter() - t0) * 1000)

    t_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=max(1, concurrency), thread_name_prefix="loadtest") as ex:
        list(ex.map(one, range(requests)))
    duration = (time.perf_counter() - t_start) * 1000
    return summarise(
        latencies, errors, requests=requests, concurrency=concurrency, duration_ms=duration, backend=backend
    )


def http_run(
    url: str,
    body: dict[str, Any],
    *,
    requests: int = 100,
    concurrency: int = 4,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Client-side load test: POST ``body`` to a public predict URL ``requests`` times."""
    import httpx

    client = httpx.Client(timeout=timeout, headers=headers or {})

    def call() -> None:
        r = client.post(url, json=body)
        if r.status_code != 200:
            code = None
            try:
                data = r.json() or {}
                err = data.get("error") if isinstance(data, dict) else None
                code = (err or {}).get("code") if isinstance(err, dict) else data.get("code")
            except ValueError:
                code = None
            raise _HttpError(str(code) if code else f"http_{r.status_code}")

    try:
        return run(call, requests=requests, concurrency=concurrency, backend="http")
    finally:
        client.close()


def cli(args: Any) -> int:
    """``pycaret-server load-test URL --requests N --concurrency C --header H --body JSON``."""
    import json
    import sys
    from pathlib import Path

    raw = args.body
    if raw.startswith("@"):
        raw = Path(raw[1:]).read_text(encoding="utf-8")
    try:
        body = json.loads(raw)
    except ValueError:
        print("load-test: --body is not valid JSON", file=sys.stderr)
        return 2
    headers: dict[str, str] = {}
    for h in args.header or []:
        name, sep, value = h.partition(":")
        if not sep or not name.strip():
            print(f"load-test: bad header {h!r} (use 'Name: value')", file=sys.stderr)
            return 2
        headers[name.strip()] = value.strip()
    report = http_run(
        args.url,
        body,
        requests=max(1, int(args.requests)),
        concurrency=max(1, min(int(args.concurrency), 256)),
        headers=headers,
        timeout=float(args.timeout),
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        lat = report["latency_ms"]
        print(
            f"requests {report['requests']}  ok {report['ok']}  errors {report['errors']}  "
            f"rps {report['rps']}"
        )
        print(
            "latency ms  "
            + "  ".join(f"{k} {lat[k]}" for k in ("min", "mean", "p50", "p95", "p99", "max"))
        )
        for e in report["error_samples"]:
            print(f"error: {e}")
    return 0 if report["errors"] == 0 else 1


class _HttpError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code
