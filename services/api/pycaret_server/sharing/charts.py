"""Render the charts of a share to PNG at share time.

Reuses the plot code of ``api/plots.py`` (``_compute_run_plot``): the figure of
a fitted model on the run's holdout, drawn once and frozen as an image. The
public page only ever serves these bytes. A chart that cannot be drawn (no
model file, no dataset, renderer missing, over the time budget) is left out;
the share is still made.
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

_log = logging.getLogger(__name__)

IMAGE_WIDTH = 900
IMAGE_HEIGHT = 560
MAX_IMAGE_BYTES = 1_500_000
MAX_TOTAL_BYTES = 12_000_000


def figure_to_png(figure: Any) -> bytes:
    """A plotly figure as a PNG on a white background (needs the image renderer)."""
    import plotly.graph_objects as go

    fig = go.Figure(figure) if isinstance(figure, dict) else figure
    fig.update_layout(template="plotly_white", paper_bgcolor="white", plot_bgcolor="white")
    return bytes(fig.to_image(format="png", width=IMAGE_WIDTH, height=IMAGE_HEIGHT, scale=1))


def compute_figure(
    task: str, kind: str, trial: Any, frame: Any, target: str | None, snap: dict[str, Any]
) -> Any:
    """The figure of ``kind`` for ``trial`` (same code path as the results screen)."""
    from pycaret_server.api.plots import _compute_run_plot, _load_pipeline_artifact

    pipeline = _load_pipeline_artifact(trial.stored_path)
    if task == "anomaly":
        from pycaret_server.api.plots import _SAMPLE_SEED
        from pycaret_server.config import get_settings

        cap = get_settings().anomaly_plot_max_rows
        if len(frame) > cap:
            frame = frame.sample(n=cap, random_state=_SAMPLE_SEED).sort_index()
    return _compute_run_plot(task, kind, pipeline, frame, target, snap)


def render_all(
    plan: list[tuple[int, str]],
    trials: list[Any],
    *,
    task: str,
    frame: Any,
    target: str | None,
    snap: dict[str, Any],
    budget_seconds: float,
) -> list[tuple[int, str, bytes]]:
    """``(ranking index, kind, png)`` for every chart of ``plan`` that could be drawn.

    ``trials[i]`` is the trial of ranking row ``i``. Stops starting new charts
    when the time budget is spent or the total size cap is reached.
    """
    out: list[tuple[int, str, bytes]] = []
    if frame is None or not plan:
        return out
    deadline = time.monotonic() + budget_seconds
    total = 0
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        for idx, kind in plan:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _log.info("share: chart budget spent, %d charts left out", len(plan) - len(out))
                break
            trial = trials[idx]
            if not trial.stored_path:
                continue

            def one(t: Any = trial, k: str = kind) -> bytes:
                return figure_to_png(compute_figure(task, k, t, frame, target, snap))

            future = pool.submit(one)
            try:
                png = future.result(timeout=remaining)
            except FutureTimeout:
                _log.warning("share: chart %s timed out", kind)
                break
            except Exception as exc:  # noqa: BLE001 - one bad chart never blocks the share
                _log.warning("share: chart %s skipped (%s)", kind, type(exc).__name__)
                continue
            if not png or len(png) > MAX_IMAGE_BYTES or total + len(png) > MAX_TOTAL_BYTES:
                continue
            total += len(png)
            out.append((idx, kind, png))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return out
