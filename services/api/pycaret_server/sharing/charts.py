"""Draw the charts of a share (in the worker, never in a web request).

``render_share`` runs in a separate process (``python -m
pycaret_server.sharing.render_main``) started by :func:`run_isolated`, which
kills it at a deadline. Only aggregate charts are drawn (see
``snapshot.AGGREGATE_KINDS``); the figures come from the same code as the
results screen (``api/plots._compute_run_plot``) and are frozen as PNG.
Class labels (target values) are replaced by "Class 1", "Class 2", ... unless
the share was made with the option on.
"""

from __future__ import annotations

import logging
import os
import re
import signal
import subprocess
import sys
import time
from typing import Any

_log = logging.getLogger(__name__)

IMAGE_WIDTH = 900
IMAGE_HEIGHT = 560
MAX_IMAGE_BYTES = 1_500_000
MAX_TOTAL_BYTES = 8_000_000
MAX_LABELS = 200


# ------------------------------------------------------------------ figures


def figure_to_png(figure: Any) -> bytes:
    """A plotly figure (object or dict) as a PNG on a white background."""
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
    return _compute_run_plot(task, kind, pipeline, frame, target, snap)


def ranking_bars_figure(ranking: list[dict[str, Any]], metric_names: list[str]) -> dict[str, Any]:
    """One bar per model for the first metric; built from the public payload only."""
    metric = metric_names[0] if metric_names else None
    rows = [m for m in ranking if metric and metric in m["metrics"]]
    return {
        "data": [
            {
                "type": "bar",
                "x": [m["model"] for m in rows],
                "y": [m["metrics"][metric] for m in rows],
                "marker": {"color": "#2563eb"},
            }
        ],
        "layout": {"title": {"text": f"{metric}, by model"}, "yaxis": {"title": {"text": metric}}},
    }


def _plain(figure: Any) -> Any:
    return figure.to_dict() if hasattr(figure, "to_dict") else figure


def anonymize_labels(node: Any, labels: list[str]) -> Any:
    """Copy of a figure dict with class labels replaced by ``Class n``.

    Short labels (up to 2 characters, such as ``0`` / ``1``) are replaced only when
    a text is exactly that label, so numbers inside other texts survive.
    """
    mapping = {lab: f"Class {i + 1}" for i, lab in enumerate(labels)}
    long = sorted((lab for lab in mapping if len(lab) > 2), key=len, reverse=True)
    pattern = (
        re.compile(r"(?<![\w.])(" + "|".join(re.escape(lab) for lab in long) + r")(?![\w])")
        if long
        else None
    )

    def fix(s: str) -> str:
        if s in mapping:
            return mapping[s]
        return pattern.sub(lambda m: mapping[m.group(1)], s) if pattern else s

    def walk(x: Any) -> Any:
        if isinstance(x, str):
            return fix(x)
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [walk(v) for v in x]
        return x

    return walk(node)


def target_labels(frame: Any, target: str | None) -> list[str]:
    if frame is None or not target or target not in getattr(frame, "columns", []):
        return []
    try:
        values = frame[target].dropna().astype(str).unique().tolist()
    except Exception:  # noqa: BLE001
        return []
    return sorted(values)[:MAX_LABELS]


def render_all(
    plan: list[tuple[int, str]],
    trials: list[Any],
    *,
    payload: dict[str, Any],
    frame: Any,
    target: str | None,
    snap: dict[str, Any],
    labels: list[str] | None,
    budget_seconds: float,
) -> list[tuple[int, str, bytes]]:
    """``(model index, kind, png)`` for every chart of ``plan`` that could be drawn.

    ``trials[i]`` is the trial of ranking row ``i``. ``labels`` are the class
    labels to hide (``None``: show them). Stops starting charts when the soft
    budget is spent or the size cap is reached; the hard stop is the process
    kill in :func:`run_isolated`.
    """
    out: list[tuple[int, str, bytes]] = []
    deadline = time.monotonic() + budget_seconds
    total = 0
    task = payload["task"]
    for idx, kind in plan:
        if time.monotonic() >= deadline:
            _log.info("share: chart budget spent, %d charts left out", len(plan) - len(out))
            break
        try:
            if kind == "ranking_bars":
                fig: Any = ranking_bars_figure(payload["ranking"], payload["metric_names"])
            else:
                trial = trials[idx]
                if frame is None or not trial.stored_path:
                    continue
                fig = _plain(compute_figure(task, kind, trial, frame, target, snap))
            if labels:
                fig = anonymize_labels(fig, labels)
            png = figure_to_png(fig)
        except Exception as exc:  # noqa: BLE001 - one bad chart never blocks the share
            _log.warning("share: chart %s skipped (%s)", kind, type(exc).__name__)
            continue
        if not png or len(png) > MAX_IMAGE_BYTES or total + len(png) > MAX_TOTAL_BYTES:
            continue
        total += len(png)
        out.append((idx, kind, png))
    return out


# ------------------------------------------------------------------ the job


def ranked_trials(db: Any, run_id: str) -> list[Any]:
    """Succeeded trials of the run, best first (the baseline after the ranked ones)."""
    from sqlalchemy import select

    from pycaret_server.db import Trial

    rows = list(
        db.scalars(
            select(Trial)
            .where(Trial.run_id == run_id, Trial.status == "succeeded")
            .order_by(Trial.rank.asc().nulls_last(), Trial.created_at.asc())
        ).all()
    )
    rows.sort(key=lambda t: (t.is_baseline, t.rank is None))
    return rows


def render_share(share_id: str, *, budget_seconds: float | None = None) -> str:
    """Fill in the dataset shape and the charts of a share. Returns its new status."""
    from pycaret_server.api.plots import load_run_frame
    from pycaret_server.config import get_settings
    from pycaret_server.db import Run, RunShare, RunShareImage, get_session
    from pycaret_server.sharing import snapshot

    settings = get_settings()
    budget = budget_seconds or settings.share_render_timeout_seconds * 0.8
    db = get_session()
    try:
        share = db.get(RunShare, share_id)
        if share is None or share.revoked_at is not None:
            return "gone"
        run = db.get(Run, share.run_id)
        if run is None:
            return "gone"
        payload = dict(share.payload)
        snap = run.snapshot or {}
        trials = ranked_trials(db, run.id)
        frame = None
        try:
            frame = load_run_frame(run, db)
        except Exception:  # noqa: BLE001 - the ranking is still worth publishing
            _log.warning("share: dataset load failed", exc_info=True)
        target = snapshot.target_of(snap)
        if frame is not None:
            payload["dataset"] = {
                **payload["dataset"],
                "rows": int(len(frame)),
                "columns": int(frame.shape[1]),
            }
        plan = snapshot.chart_plan(
            payload["task"],
            payload["ranking"],
            show_column_names=share.show_column_names,
            include_all_models=share.include_all_models,
        )
        labels = None if share.show_class_labels else target_labels(frame, target)
        if payload["task"] == "anomaly" and frame is not None:
            frame = None  # no model chart of the anomaly task is drawn
        rendered = render_all(
            plan,
            trials,
            payload=payload,
            frame=frame,
            target=target,
            snap=snap,
            labels=labels,
            budget_seconds=budget,
        )
        payload["charts"] = [
            {"position": pos, "kind": kind, "model": idx}
            for pos, (idx, kind, _png) in enumerate(rendered)
        ]
        snapshot.validate_payload(payload)
        db.refresh(share)
        if share.revoked_at is not None:
            return "gone"
        for old in list(share.images):
            db.delete(old)
        db.flush()
        for pos, (_idx, _kind, png) in enumerate(rendered):
            db.add(RunShareImage(share_id=share.id, position=pos, png=png))
        share.payload = payload
        share.image_count = len(rendered)
        share.image_bytes = sum(len(png) for _i, _k, png in rendered)
        share.status = "ready"
        db.commit()
        return "ready"
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def mark_failed(share_id: str) -> None:
    """The render did not finish: the link keeps working with the ranking only."""
    from pycaret_server.db import RunShare, get_session

    db = get_session()
    try:
        share = db.get(RunShare, share_id)
        if share is not None and share.status == "rendering":
            share.status = "failed"
            db.commit()
    finally:
        db.close()


def run_isolated(
    share_id: str, timeout: float, argv: list[str] | None = None
) -> tuple[bool, str]:
    """Run :func:`render_share` in a child process killed at ``timeout`` seconds.

    Returns ``(ok, reason)``. The whole process group is killed on a timeout so
    the image renderer's own browser process does not outlive it. ``argv`` is
    for tests.
    """
    cmd = argv or [sys.executable, "-m", "pycaret_server.sharing.render_main", share_id]
    posix = os.name == "posix"
    proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=posix,
    )
    try:
        code = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            if posix:
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except OSError:
            proc.kill()
        proc.wait()
        return False, "timeout"
    return (code == 0), ("ok" if code == 0 else f"exit {code}")
