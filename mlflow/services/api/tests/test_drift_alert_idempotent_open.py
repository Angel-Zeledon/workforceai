"""F5: opening a drift alert is idempotent under concurrent drift checks."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from test_drift_alerts_retraining import (  # noqa: F401
    _bootstrap,
    _seed,
    _session,
    client,
    fired,
)


def _report(s, dep_id: str, user: str):
    from pycaret_server.db import DriftReport

    now = datetime.now(UTC)
    r = DriftReport(
        deployment_id=dep_id,
        window_start=now - timedelta(days=1),
        window_end=now,
        drift_score=0.9,
        drift_status="severe",
        feature_drift_json={"x": {"score": 0.9, "kind": "psi"}},
        created_by=user,
    )
    s.add(r)
    s.commit()
    return r


def test_two_concurrent_openers_make_one_alert_and_one_notification(client, fired, monkeypatch):
    from pycaret_server import drift_monitor
    from pycaret_server.db import DriftAlert
    from pycaret_server.notifications import register_email_notifier

    emails: list[str] = []
    register_email_notifier(lambda db, kind, payload: emails.append(kind) or "sent")
    _tok, ws = _bootstrap(client)
    ids = _seed(ws)
    dep = ids["deployment"]

    a, b = _session(), _session()
    try:
        ra, rb = _report(a, dep, ids["user"]), _report(b, dep, ids["user"])

        # Both checkers look first and see no open alert (the race window);
        # only then do they both try to open one.
        barrier = {"seen": 0}
        real_scalars = a.scalars

        def scalars_a(stmt, *args, **kw):
            out = real_scalars(stmt, *args, **kw)
            if barrier["seen"] == 0:
                barrier["seen"] = 1
                # B runs to completion between A's lookup and A's insert.
                assert drift_monitor.evaluate_drift_report(b, rb) is not None
            return out

        monkeypatch.setattr(a, "scalars", scalars_a)
        alert_a = drift_monitor.evaluate_drift_report(a, ra)
    finally:
        a.close()
        b.close()

    s = _session()
    try:
        assert s.scalar(select(func.count()).select_from(DriftAlert)) == 1
        row = s.scalars(select(DriftAlert)).one()
        assert alert_a is not None and alert_a.id == row.id
        assert row.status == "open"
    finally:
        s.close()
    assert [e for e, _ in fired] == ["drift.alert"]
    assert emails == ["drift_alert"]


def test_unique_index_rejects_a_second_live_alert(client):
    import pytest
    from sqlalchemy.exc import IntegrityError

    from pycaret_server.db import DriftAlert

    _tok, ws = _bootstrap(client)
    ids = _seed(ws)
    now = datetime.now(UTC)

    def mk(status: str) -> DriftAlert:
        return DriftAlert(
            workspace_id=ws,
            deployment_id=ids["deployment"],
            status=status,
            psi_threshold=0.2,
            breached_features=[],
            max_psi=0.5,
            first_seen_at=now,
            last_seen_at=now,
        )

    s = _session()
    try:
        s.add_all([mk("resolved"), mk("resolved"), mk("open")])
        s.commit()  # history of resolved alerts is unrestricted
        s.add(mk("open"))
        with pytest.raises(IntegrityError):
            s.commit()
    finally:
        s.rollback()
        s.close()
