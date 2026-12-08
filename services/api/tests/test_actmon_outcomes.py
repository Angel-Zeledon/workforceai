"""BIZFIX H6: real outcomes by business id, matched to the lists that scored them."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_security_deploy_authz import _deployment


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _scored(w: World, dep: str, rows: list[tuple[str, str, str | None, bool]], *, days_ago: int = 1):
    from pycaret_server.db import Deployment, ScoredRow
    from pycaret_server.db import session as sess_mod

    when = datetime.now(UTC) - timedelta(days=days_ago)
    with sess_mod.session_factory() as db:
        d = db.get(Deployment, dep)
        d.decision_rule = {"trial_id": w.trial, "positive_class": "yes", "threshold": 0.5}
        for bid, predicted, decision, control in rows:
            db.add(
                ScoredRow(
                    deployment_id=dep,
                    workspace_id=w.ws,
                    source="batch",
                    source_id="b1",
                    id_key="customer_id",
                    business_id=bid,
                    predicted=predicted,
                    score=None,
                    decision=decision,
                    control=control,
                    trial_id=w.trial,
                    scored_at=when,
                )
            )
        db.commit()


def _post(w: World, dep: str, outcomes, who: str = "editor"):
    return w.client.post(
        f"/api/v1/deployments/{dep}/outcomes", json={"outcomes": outcomes}, headers=w.h(who)
    )


def test_outcomes_give_real_accuracy_and_acted_vs_control(world: World) -> None:
    from pycaret_server.action_monitor import _hash_id

    w = world
    dep = _deployment(w, "out-dep", "workspace")
    _scored(
        w,
        dep,
        [
            ("c1", "yes", "yes", False),
            ("c2", "yes", "yes", False),
            ("c3", "yes", "yes", True),
            ("c4", "no", "no", False),
            ("c5", "no", "no", False),
            ("c6", "yes", "yes", False),
            (_hash_id("secret-id"), "no", "no", False),
        ],
    )
    old = (datetime.now(UTC) - timedelta(days=3)).isoformat()
    r = _post(
        w,
        dep,
        [
            {"id": "c1", "value": "yes"},
            {"id": "c2", "value": 0},
            {"id": "c3", "value": "no"},
            {"id": "c4", "value": False},
            {"id": "c5", "value": "1"},
            # Seen before the list was scored: not its outcome.
            {"id": "c6", "value": "yes", "observed_at": old},
            # Stored hashed (record keeping): still matched by the id as sent.
            {"id": "secret-id", "value": "no"},
            {"id": "zz", "value": "yes"},
        ],
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"accepted": 8, "matched": 7, "unknown_ids": ["zz"]}

    b = w.client.get(f"/api/v1/deployments/{dep}/outcomes", headers=w.h("wsviewer")).json()
    assert b["positive_class"] == "yes" and b["has_outcomes"] is True
    (lst,) = b["lists"]
    assert lst["source"] == "batch" and lst["scored"] == 7 and lst["with_outcome"] == 6
    # Right: c1, c4, secret-id. Wrong: c2, c3, c5.
    assert lst["accuracy"] == pytest.approx(3 / 6) and lst["mae"] is None
    g = lst["groups"]
    assert g["acted"] == {"n": 3, "with_outcome": 2, "positive": 1, "rate": 0.5}
    assert g["control"] == {"n": 1, "with_outcome": 1, "positive": 0, "rate": 0.0}
    assert g["not_acted"]["n"] == 3 and g["not_acted"]["positive"] == 1


def test_outcome_errors_are_coded_and_writers_only(world: World) -> None:
    w = world
    dep = _deployment(w, "out-err", "workspace")
    bad = _post(w, dep, [])
    assert bad.status_code == 400 and bad.json()["code"] == "outcomes_required"
    big = _post(w, dep, [{"id": f"c{i}", "value": 1} for i in range(10_001)])
    assert big.status_code == 413 and big.json()["code"] == "too_many_outcomes"
    r = _post(w, dep, [{"id": "c1", "value": 1}, {"id": " ", "value": 1}])
    assert r.status_code == 422 and r.json()["code"] == "outcome_invalid"
    assert r.json()["params"]["index"] == 1
    future = (datetime.now(UTC) + timedelta(days=5)).isoformat()
    r = _post(w, dep, [{"id": "c1", "value": 1, "observed_at": future}])
    assert r.status_code == 422 and r.json()["code"] == "outcome_in_the_future"
    assert _post(w, dep, [{"id": "c1", "value": 1, "extra": 2}]).status_code == 422
    assert _post(w, dep, [{"id": "c1", "value": 1}], who="wsviewer").status_code == 403
    assert w.client.post(f"/api/v1/deployments/{dep}/outcomes", json={"outcomes": []}).status_code == 401
    assert w.client.get(f"/api/v1/deployments/{dep}/outcomes", headers=w.h("wsviewer")).status_code == 200
    assert w.client.get(f"/api/v1/deployments/{dep}/outcomes", params={"window_days": 0}, headers=w.h("editor")).status_code == 422


def test_numeric_outcomes_report_mean_absolute_error(world: World) -> None:
    from pycaret_server.action_monitor import same_label

    w = world
    dep = _deployment(w, "out-num", "workspace")
    _scored(w, dep, [("a", "10.0", None, False), ("b", "4", None, False)])
    assert _post(w, dep, [{"id": "a", "value": 12}, {"id": "b", "value": 4}]).status_code == 200
    (lst,) = w.client.get(f"/api/v1/deployments/{dep}/outcomes", headers=w.h("editor")).json()["lists"]
    assert lst["mae"] == pytest.approx(1.0) and lst["accuracy"] is None and lst["groups"] is None
    assert same_label("Yes", True) and same_label(1.0, "1") and not same_label("yes", "no")


def test_control_group_is_stable_per_customer_and_capped() -> None:
    from pycaret_server.action_monitor import CONTROL_PCT_MAX, clean_control_pct, control_mask

    ids = pd.Series([f"c{i}" for i in range(4000)])
    eligible = pd.Series([i % 2 == 0 for i in range(4000)])
    a = control_mask("dep-1", ids, eligible, 10, seed="run-1")
    b = control_mask("dep-1", ids, eligible, 10, seed="run-2")
    assert a.equals(b)  # the same customers on every run
    assert not a[~eligible].any()  # only rows the rule acts on
    assert 0.07 < a.sum() / eligible.sum() < 0.13
    assert not control_mask("dep-2", ids, eligible, 10, seed="x").equals(a)
    # Without ids: a draw per run.
    no_ids = control_mask("dep-1", None, eligible, 20, seed="run-1")
    assert 0.15 < no_ids.sum() / eligible.sum() < 0.25
    assert control_mask("dep-1", ids, eligible, 0, seed="x").sum() == 0
    assert clean_control_pct(None) == 0 and clean_control_pct(10) == 10
    for bad in (-1, CONTROL_PCT_MAX + 1, 1.5, True, "10"):
        with pytest.raises(ValueError):
            clean_control_pct(bad)
