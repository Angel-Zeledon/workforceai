"""The per-trial plot cache under ``artifact_dir/plot-cache/<trial_id>/``.

Anomaly plots hold row-level scores and feature values derived from
customer data, so the cache must not outlive its trial: every route that
deletes trials (directly, or through an experiment, project or workspace)
purges their cache directories after the commit. The cache is also capped
in total size (``plot_cache_max_bytes``), least recently written first.
"""

from __future__ import annotations

import contextlib
import logging
import shutil
from collections.abc import Iterable
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

log = logging.getLogger("pycaret_server.storage.plot_cache")

#: Directory name under ``artifact_dir``.
PLOT_CACHE_DIR = "plot-cache"

#: Pseudo-URI that :func:`pycaret_server.storage.purge.purge_objects` maps to
#: :func:`purge_trial_plot_caches`, so workspace erasure needs no new caller code.
PLOT_CACHE_URI_PREFIX = "plot-cache:"


def plot_cache_root() -> Path:
    from pycaret_server.config import get_settings

    return Path(get_settings().artifact_dir) / PLOT_CACHE_DIR


def _safe_trial_dir(root: Path, trial_id: str) -> Path | None:
    """The cache dir of ``trial_id``, or ``None`` for an id that is not a plain name."""
    tid = str(trial_id)
    if not tid or tid in {".", ".."} or any(c in tid for c in "/\\:\x00"):
        return None
    return root / tid


def purge_trial_plot_caches(trial_ids: Iterable[str], root: Path | None = None) -> int:
    """Delete the cache directories of ``trial_ids``. Best-effort; never raises."""
    base = root if root is not None else plot_cache_root()
    removed = 0
    for tid in trial_ids:
        d = _safe_trial_dir(base, tid)
        if d is None or not d.is_dir():
            continue
        try:
            shutil.rmtree(d)
            removed += 1
        except OSError:
            log.warning("could not delete plot cache %s", d, exc_info=True)
    return removed


def sweep_orphan_plot_caches(
    db: Session, root: Path | None = None, min_age_s: float = 24 * 3600
) -> int:
    """Delete cache directories whose trial no longer exists. Best-effort.

    Purging after a delete is best-effort too, so a failed ``rmtree`` leaves
    an orphan behind. Directories younger than ``min_age_s`` are kept: they
    may belong to a trial that is being created. Returns the number removed.
    """
    import time

    from pycaret_server.db import Trial

    base = root if root is not None else plot_cache_root()
    try:
        names = [p for p in base.iterdir() if p.is_dir()]
    except OSError:
        return 0
    cutoff = time.time() - min_age_s
    old = []
    for p in names:
        try:
            if p.stat().st_mtime <= cutoff:
                old.append(p)
        except OSError:
            continue
    if not old:
        return 0
    live: set[str] = set()
    ids = [p.name for p in old]
    for i in range(0, len(ids), 500):
        live.update(db.scalars(select(Trial.id).where(Trial.id.in_(ids[i : i + 500]))).all())
    return purge_trial_plot_caches([n for n in ids if n not in live], root=base)


def trial_ids_for(
    db: Session,
    *,
    experiment_ids: Iterable[str] = (),
    project_ids: Iterable[str] = (),
    workspace_ids: Iterable[str] = (),
) -> list[str]:
    """Ids of the trials an experiment / project / workspace delete removes."""
    from pycaret_server.db import Experiment, Run, Trial

    exp_ids = set(experiment_ids)
    proj_ids = list(project_ids)
    if proj_ids:
        exp_ids.update(
            db.scalars(select(Experiment.id).where(Experiment.project_id.in_(proj_ids))).all()
        )
    ws_ids = list(workspace_ids)
    clauses = []
    if exp_ids:
        run_ids = select(Run.id).where(Run.experiment_id.in_(exp_ids))
        clauses += [Trial.experiment_id.in_(exp_ids), Trial.run_id.in_(run_ids)]
    if ws_ids:
        clauses.append(Trial.workspace_id.in_(ws_ids))
    if not clauses:
        return []
    return sorted(set(db.scalars(select(Trial.id).where(or_(*clauses))).all()))


def enforce_size_cap(root: Path, max_bytes: int, keep: Path | None = None) -> None:
    """Evict the oldest cache entries until ``root`` holds at most ``max_bytes``.

    ``keep`` (the entry just written) is never evicted. Emptied trial
    directories are removed. Best-effort; never raises.
    """
    try:
        entries = []
        total = 0
        for p in root.glob("*/*.json"):
            try:
                st = p.stat()
            except OSError:
                continue
            total += st.st_size
            entries.append((st.st_mtime, st.st_size, p))
        if total <= max_bytes:
            return
        entries.sort(key=lambda e: e[0])
        for _mtime, size, p in entries:
            if total <= max_bytes:
                break
            if keep is not None and p == keep:
                continue
            with contextlib.suppress(OSError):
                p.unlink()
                total -= size
                with contextlib.suppress(OSError):
                    p.parent.rmdir()  # only succeeds once the trial dir is empty
    except OSError:
        log.warning("could not enforce the plot cache size cap", exc_info=True)
