"""Draw the charts of a share (in the worker, never in a web request).

``render_share`` runs in a separate process (``python -m
pycaret_server.sharing.render_main``) started by :func:`run_isolated`, which
kills its whole process group at a deadline, caps its memory and gives it its
own temp directory. Only aggregate charts are drawn (see
``snapshot.AGGREGATE_KINDS``); the figures come from the same code as the
results screen (``api/plots._compute_run_plot``) and are frozen as PNG.

Class labels (the target's values) are hidden unless the share was made with
the option on: legends, trace names and axis ticks are rewritten to
"Class 1", "Class 2", ... from the figure JSON, a chart that still contains a
label afterwards is dropped, and above ``MAX_CLASS_CHARTS`` classes the
per-class charts are not drawn at all.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from typing import Any

_log = logging.getLogger(__name__)

IMAGE_WIDTH = 900
IMAGE_HEIGHT = 560
MAX_IMAGE_BYTES = 1_500_000
MAX_TOTAL_BYTES = 8_000_000
#: More classes than this and the per-class charts are refused when labels are hidden.
MAX_CLASS_CHARTS = 50
MAX_LABEL_SCAN = 100_000
#: Charts whose texts are built from class labels.
LABEL_CHARTS = frozenset({"confusion_matrix", "roc_curve", "pr_curve", "calibration_curve"})
_NUMERIC = re.compile(r"^[\d.+\-eE]+$")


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


class _Labels:
    """The class labels of a target and the patterns that find them in text."""

    def __init__(self, labels: list[str]) -> None:
        self.labels = [str(label) for label in labels]
        self.mapping = {lab: f"Class {i + 1}" for i, lab in enumerate(self.labels)}
        numeric = [lab for lab in self.labels if _NUMERIC.match(lab)]
        texty = sorted((lab for lab in self.labels if lab not in set(numeric)), key=len, reverse=True)
        # Words: a label next to letters or digits is part of another word.
        self.text = (
            re.compile(r"(?<!\w)(" + "|".join(re.escape(lab) for lab in texty) + r")(?!\w)")
            if texty
            else None
        )
        # Numbers: only the whole text, or "Class <n>" / "<n> (AUC ...)" legends.
        alt = "|".join(re.escape(lab) for lab in numeric)
        self.num = re.compile(r"^(?:Class )?(" + alt + r")(?=$| \()") if numeric else None
        # What a numeric label looks like when it is still there: bare, or before " (AUC ...)".
        self.num_left = re.compile(r"^(" + alt + r")(?=$| \()") if numeric else None

    def fix(self, s: str) -> str:
        if s in self.mapping:
            return self.mapping[s]
        if self.num:
            s = self.num.sub(lambda m: self.mapping[m.group(1)], s)
        if self.text:
            s = self.text.sub(lambda m: self.mapping[m.group(1)], s)
        return s

    def found_in(self, s: str) -> bool:
        if s in self.mapping:
            return True
        if self.text and self.text.search(s):
            return True
        return bool(self.num_left and self.num_left.match(s))


def anonymize_labels(node: Any, labels: list[str]) -> Any:
    """Copy of a figure dict with class labels replaced by ``Class n``.

    Every label counts, whatever its length or how many there are. Texts are
    matched as whole words (``HR (AUC = 0.93)``); numeric labels only as a whole
    text or a ``<n> (...)`` legend, so numbers inside other texts survive.
    Heatmap axes (confusion matrices) are rewritten whatever their type.
    """
    lab = _Labels(labels)

    def tick(v: Any, i: int) -> str:
        return lab.mapping.get(str(v), f"Class {i + 1}")

    def walk(x: Any) -> Any:
        if isinstance(x, str):
            return lab.fix(x)
        if isinstance(x, dict):
            out = {k: walk(v) for k, v in x.items()}
            if x.get("type") == "heatmap":
                for axis in ("x", "y"):
                    if isinstance(x.get(axis), (list, tuple)):
                        out[axis] = [tick(v, i) for i, v in enumerate(x[axis])]
            return out
        if isinstance(x, (list, tuple)):
            return [walk(v) for v in x]
        return x

    return walk(node)


def leaks_labels(node: Any, labels: list[str]) -> bool:
    """True when a text of the figure still contains a class label."""
    lab = _Labels(labels)

    def walk(x: Any) -> bool:
        if isinstance(x, str):
            return lab.found_in(x)
        if isinstance(x, dict):
            return any(walk(v) for v in x.values())
        if isinstance(x, (list, tuple)):
            return any(walk(v) for v in x)
        return False

    return walk(node)


def target_labels(frame: Any, target: str | None) -> list[str] | None:
    """All class labels of the target as text (``None``: too many to scan)."""
    if frame is None or not target or target not in getattr(frame, "columns", []):
        return []
    try:
        values = frame[target].dropna().astype(str).unique().tolist()
    except Exception:  # noqa: BLE001
        return []
    return None if len(values) > MAX_LABEL_SCAN else sorted(values)


def label_safe_plan(
    plan: list[tuple[int, str]], n_labels: int | None, *, show_class_labels: bool
) -> list[tuple[int, str]]:
    """Without labels, drop the per-class charts when there are too many classes to hide."""
    if show_class_labels or (n_labels is not None and n_labels <= MAX_CLASS_CHARTS):
        return plan
    return [(i, k) for i, k in plan if k not in LABEL_CHARTS]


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

    ``trials[i]`` is the trial of ranking row ``i`` (only ``stored_path`` is read).
    ``labels`` are the class labels to hide (``None`` or empty: nothing to hide).
    Stops starting charts when the soft budget is spent or the size cap is
    reached; the hard stop is the process kill in :func:`run_isolated`.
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
                if leaks_labels(fig, labels):
                    _log.warning("share: chart %s refused: a class label is still in it", kind)
                    continue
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
    """Fill in the dataset shape and the charts of a share. Returns its new status.

    No database session is open while the charts are drawn: what is needed is
    read first, then the session is closed, then a new one stores the result.
    """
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
        opts = {
            "names": share.show_column_names,
            "all": share.include_all_models,
            "classes": share.show_class_labels,
        }
        snap = dict(run.snapshot or {})
        # Only the artifact path of each trial is needed to draw.
        trials = [SimpleNamespace(stored_path=t.stored_path) for t in ranked_trials(db, run.id)]
        frame = None
        try:
            frame = load_run_frame(run, db)
        except Exception:  # noqa: BLE001 - the ranking is still worth publishing
            _log.warning("share: dataset load failed", exc_info=True)
    finally:
        db.close()

    target = snapshot.target_of(snap)
    rows = columns = None
    if frame is not None:
        rows, columns = int(len(frame)), int(frame.shape[1])
        if len(frame) > settings.share_render_max_rows:
            frame = frame.sample(n=settings.share_render_max_rows, random_state=0).sort_index()
    payload["dataset"] = {**payload["dataset"], "rows": rows, "columns": columns}
    plan = snapshot.chart_plan(
        payload["task"],
        payload["ranking"],
        show_column_names=opts["names"],
        include_all_models=opts["all"],
    )
    labels: list[str] | None = []
    if payload["task"] == "classification" and not opts["classes"]:
        labels = target_labels(frame, target)
        plan = label_safe_plan(plan, None if labels is None else len(labels), show_class_labels=False)
        if labels is None:
            labels = []
            plan = [(i, k) for i, k in plan if k not in LABEL_CHARTS]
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
    del frame  # the dataset is not needed to store the result
    payload["charts"] = [
        {"position": pos, "kind": kind, "model": idx}
        for pos, (idx, kind, _png) in enumerate(rendered)
    ]
    snapshot.validate_payload(payload)

    db = get_session()
    try:
        share = db.get(RunShare, share_id)
        if share is None or share.revoked_at is not None:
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


# ------------------------------------------------------------ the child process


def _memory_limit(megabytes: int) -> Any:
    """``preexec_fn`` capping the child's address space (POSIX)."""

    def apply() -> None:
        import resource

        limit = megabytes * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))

    return apply


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    """Kill the child and everything it started (its image renderer's browser too)."""
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        elif proc.poll() is None:
            proc.kill()
    except (ProcessLookupError, PermissionError):
        pass
    except OSError:
        if proc.poll() is None:
            proc.kill()
    proc.wait()


def run_isolated(
    share_id: str,
    timeout: float,
    argv: list[str] | None = None,
    memory_mb: int | None = None,
) -> tuple[bool, str]:
    """Run :func:`render_share` in a child process killed at ``timeout`` seconds.

    Returns ``(ok, reason)``. The child gets its own session and temp
    directory, and an address-space limit (``memory_mb``, from the settings
    when ``None``; 0 turns it off). Whatever happens (success, crash, timeout,
    an interrupted parent) its whole process group is killed and the temp
    directory removed. ``argv`` is for tests.
    """
    from pycaret_server.config import get_settings

    if memory_mb is None:
        memory_mb = get_settings().share_render_memory_mb
    cmd = argv or [sys.executable, "-m", "pycaret_server.sharing.render_main", share_id]
    posix = os.name == "posix"
    tmp = tempfile.mkdtemp(prefix="share-render-")
    env = {**os.environ, "TMPDIR": tmp, "TEMP": tmp, "TMP": tmp}
    proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
        start_new_session=posix,
        preexec_fn=_memory_limit(memory_mb) if posix and memory_mb > 0 else None,  # noqa: PLW1509
    )
    try:
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return False, "timeout"
        return (code == 0), ("ok" if code == 0 else f"exit {code}")
    finally:
        _kill_group(proc)
        shutil.rmtree(tmp, ignore_errors=True)
