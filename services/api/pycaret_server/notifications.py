"""Per-user email notifications (run finished / run failed / drift alert).

Defaults: only **run failed** is on; the other two are opt-in so a new user
is never emailed about routine success. Every entry point is best-effort: a
lookup or send failure is logged and swallowed so it can never affect a run.

``notify_drift_alert`` is called by ``drift_monitor.run_drift_check`` when a
report lands in ``moderate`` / ``severe``; other alert producers can call it
too (it notifies the deployment creator).
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import mailer
from pycaret_server.db import (
    Deployment,
    Experiment,
    NotificationPreference,
    Run,
    User,
    get_session,
)

_log = logging.getLogger(__name__)

DEFAULT_PREFS: dict[str, bool] = {"run_finished": False, "run_failed": True, "drift_alert": False}


def get_prefs(db: Session, user_id: str) -> dict[str, bool]:
    """Return the user's switches, falling back to :data:`DEFAULT_PREFS`."""
    row = db.scalar(select(NotificationPreference).where(NotificationPreference.user_id == user_id))
    if row is None:
        return dict(DEFAULT_PREFS)
    return {k: bool(getattr(row, k)) for k in DEFAULT_PREFS}


def set_prefs(db: Session, user_id: str, prefs: dict[str, bool]) -> dict[str, bool]:
    """Upsert the user's switches and commit."""
    row = db.scalar(select(NotificationPreference).where(NotificationPreference.user_id == user_id))
    if row is None:
        row = NotificationPreference(user_id=user_id)
        db.add(row)
    for key in DEFAULT_PREFS:
        setattr(row, key, bool(prefs[key]))
    db.commit()
    return get_prefs(db, user_id)


def _recipient(db: Session, user_id: str | None, pref: str) -> User | None:
    if not user_id:
        return None
    user = db.get(User, user_id)
    if user is None or not user.is_active or user.email.endswith("@invalid"):
        return None
    return user if get_prefs(db, user.id).get(pref) else None


def notify_run_finished(run_id: str) -> None:
    """Email the run's creator when it succeeded/failed, per their switches."""
    if not mailer.email_enabled():
        return
    try:
        with get_session() as db:
            run = db.get(Run, run_id)
            if run is None or run.status not in ("succeeded", "failed"):
                return
            failed = run.status == "failed"
            user = _recipient(db, run.created_by, "run_failed" if failed else "run_finished")
            if user is None:
                return
            exp = db.get(Experiment, run.experiment_id)
            exp_name = exp.name if exp is not None else "your experiment"
            base = mailer.web_base_url()
            link = f"{base}/runs/{run.id}" if base else None
            if failed:
                subject = f"Run failed: {exp_name}"
                lines = [f"A run of {exp_name} failed."]
                if run.error:
                    lines.append(f"Error: {run.error[:300]}")
            else:
                subject = f"Run finished: {exp_name}"
                lines = [f"A run of {exp_name} finished successfully."]
            text, page = mailer.notification_message(
                heading=subject, lines=lines, link=link, link_label="View the run"
            )
            to = user.email
        mailer.send_async(to, subject, text, page)
    except Exception:  # noqa: BLE001 - never let a notification affect the run
        _log.exception("run notification failed for run %s", run_id)


def notify_drift_alert(
    db: Session, deployment_id: str, drift_score: float, drift_status: str
) -> None:
    """Email the deployment's creator about a drift alert, per their switches.

    Parameters
    ----------
    db
        Open session (read only here).
    deployment_id
        Deployment that drifted.
    drift_score, drift_status
        Aggregate score and bucket (``moderate`` / ``severe``).
    """
    if not mailer.email_enabled():
        return
    try:
        dep = db.get(Deployment, deployment_id)
        if dep is None:
            return
        user = _recipient(db, dep.created_by, "drift_alert")
        if user is None:
            return
        base = mailer.web_base_url()
        link = f"{base}/deployments/{dep.id}" if base else None
        subject = f"Drift alert ({drift_status}): {dep.endpoint_slug}"
        lines = [
            f"Input drift on deployment {dep.endpoint_slug} is {drift_status}.",
            f"Drift score: {drift_score:.2f} (0 = none, 1 = maximal).",
        ]
        text, page = mailer.notification_message(
            heading=subject, lines=lines, link=link, link_label="View the deployment"
        )
        mailer.send_async(user.email, subject, text, page)
    except Exception:  # noqa: BLE001
        _log.exception("drift notification failed for deployment %s", deployment_id)
