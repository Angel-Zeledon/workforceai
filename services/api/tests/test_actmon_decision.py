"""BIZFIX H4: one action rule for every output, recalculated (never dropped) on a model change."""

from __future__ import annotations

import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_decision_api import _put, world  # noqa: F401
from test_security_deploy_authz import _deployment


def _dep(rule: dict | None, trial_id: str | None = "t1"):
    from pycaret_server.db import Deployment

    return Deployment(trial_id=trial_id, decision_rule=rule)


RULE = {"trial_id": "t1", "positive_class": "yes", "threshold": 0.5, "mode": "recommended"}


# ------------------------------------------------------------------ same rule everywhere


def test_table_outputs_get_decision_and_rank_with_the_endpoint_cut_off() -> None:
    from pycaret_server.api.decision import apply_rule, apply_rule_frame

    scored = pd.DataFrame(
        {"prediction": ["yes", "no", "yes"], "probability_no": [0.3, 0.8, 0.1], "probability_yes": [0.7, 0.2, 0.9]}
    )
    cols = apply_rule_frame(_dep(dict(RULE)), scored)
    assert cols == {"decision": "decision", "rank": "rank", "score": "probability_yes"}
    assert scored["decision"].tolist() == ["yes", "no", "yes"]
    assert scored["rank"].tolist() == [2, 3, 1]
    # The same rows through the online endpoint get the same yes/no.
    rows = [{"probabilities": {"yes": p, "no": 1 - p}} for p in (0.7, 0.2, 0.9)]
    apply_rule(_dep(dict(RULE)), rows)
    assert [r["decision"] for r in rows] == scored["decision"].tolist()


def test_table_outputs_keep_user_columns_and_stay_off_without_a_live_rule() -> None:
    from pycaret_server.api.decision import apply_rule_frame

    scored = pd.DataFrame({"decision": ["mine"], "rank": [9], "probability_yes": [0.6]})
    cols = apply_rule_frame(_dep(dict(RULE)), scored)
    assert cols["decision"] == "decision_predicted" and cols["rank"] == "rank_predicted"
    assert scored["decision"].tolist() == ["mine"] and scored["decision_predicted"].tolist() == ["yes"]
    fresh = pd.DataFrame({"probability_yes": [0.9]})
    assert apply_rule_frame(_dep(None), fresh) is None
    assert apply_rule_frame(_dep({**RULE, "trial_id": "other"}), fresh) is None
    assert apply_rule_frame(_dep({**RULE, "needs_review": "x"}), fresh) is None
    assert apply_rule_frame(_dep(dict(RULE)), pd.DataFrame({"prediction": [1]})) is None
    assert "decision" not in fresh.columns


def test_public_form_uses_the_deployment_rule_and_keeps_its_texts() -> None:
    from pycaret_server.api.decision import form_rule

    form = {"positive_class": "no", "threshold": 0.9, "yes_text": "Call", "no_text": "Wait"}
    out = form_rule(_dep(dict(RULE)), form)
    assert out == {"positive_class": "yes", "threshold": 0.5, "yes_text": "Call", "no_text": "Wait"}
    assert form_rule(_dep(None), form) == form
    assert form_rule(_dep(dict(RULE)), None) is None


# --------------------------------------------------------------- model changes


def _second_trial(w: World, *, stored: bool = True) -> str:
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        first = db.get(Trial, w.trial)
        t = Trial(
            run_id=w.run,
            experiment_id=w.experiment,
            workspace_id=w.ws,
            model_id="lr2",
            status="succeeded",
            stored_path=first.stored_path if stored else None,
        )
        db.add(t)
        db.commit()
        return t.id


def _opted_in(w: World, slug: str) -> str:
    from pycaret_server.db import Deployment
    from pycaret_server.db import session as sess_mod

    dep = _deployment(w, slug, "workspace")
    with sess_mod.session_factory() as db:
        db.get(Deployment, dep).trial_id = w.trial
        db.commit()
    r = w.client.put(f"/api/v1/deployments/{dep}/decision", json={"enabled": True}, headers=w.h("editor"))
    assert r.status_code == 200, r.text
    return dep


def _switch(dep: str, trial_id: str, **kw):
    from pycaret_server.api.decision import recalibrate_rule
    from pycaret_server.db import Deployment
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        d = db.get(Deployment, dep)
        d.trial_id = trial_id
        rule = recalibrate_rule(db, d, **kw)
        db.commit()
        return rule


def test_recommended_rule_is_recalculated_for_the_new_model(world: World, monkeypatch) -> None:  # noqa: F811
    from pycaret_server import notifications
    from pycaret_server.api.decision import load
    from pycaret_server.db import session as sess_mod

    w = world
    fired: list[tuple[str, dict]] = []
    monkeypatch.setattr(notifications, "_fire_webhook", lambda e, p: fired.append((e, p)) or "ok")
    saved = _put(w).json()
    dep = _opted_in(w, "recalc-dep")
    new_trial = _second_trial(w)
    rule = _switch(dep, new_trial, actor_id=w.ids["admin"])
    assert rule["trial_id"] == new_trial and rule["status"] == "recalculated"
    assert rule["mode"] == "recommended" and "needs_review" not in rule
    assert rule["previous_trial_id"] == w.trial and rule["previous_threshold"] == saved["threshold"]
    assert rule["recalibrated_at"]
    with sess_mod.session_factory() as db:
        row = load(db, new_trial)
        # Saved as the new model's decision, with the same numbers and where it came from.
        assert row is not None and row.values["cases"] == 1000 and row.threshold == rule["threshold"]
        assert row.summary["recalibrated_from"]["trial_id"] == w.trial
        assert row.threshold == row.summary["recommended"]["threshold"]
    assert [e for e, _p in fired] == ["deployment.decision_rule_recalibrated"]
    assert "recalculated" in fired[0][1]["summary"]
    # The card reads it from the deployment.
    d = w.client.get(f"/api/v1/deployments/{dep}", headers=w.h("editor")).json()
    assert d["decision_rule"]["status"] == "recalculated"


def test_chosen_cut_off_keeps_the_same_share_of_cases(world: World) -> None:  # noqa: F811
    w = world
    saved = _put(w, threshold=0.8).json()
    dep = _opted_in(w, "share-dep")
    rule = _switch(dep, _second_trial(w))
    assert rule["mode"] == "share" and rule["status"] == "recalculated"
    # Same model behind both trials: the same share of cases is acted on.
    assert rule["threshold"] == pytest.approx(saved["threshold"], abs=0.05)


def test_the_new_models_own_decision_wins(world: World) -> None:  # noqa: F811
    from pycaret_server.db import Trial, TrialDecision
    from pycaret_server.db import session as sess_mod

    w = world
    _put(w)
    dep = _opted_in(w, "own-dep")
    new_trial = _second_trial(w)
    with sess_mod.session_factory() as db:
        t = db.get(Trial, new_trial)
        db.add(
            TrialDecision(
                trial_id=t.id,
                run_id=w.run,
                workspace_id=w.ws,
                positive_class="yes",
                currency="EUR",
                threshold=0.42,
                values={"cases": 10},
                summary={"recommended": {"threshold": 0.3}},
            )
        )
        db.commit()
    rule = _switch(dep, new_trial)
    assert rule["status"] == "saved" and rule["threshold"] == 0.42 and rule["mode"] == "share"


def test_rule_that_cannot_be_priced_waits_for_review_and_is_not_applied(world: World) -> None:  # noqa: F811
    from pycaret_server.api.decision import active_rule
    from pycaret_server.db import Deployment
    from pycaret_server.db import session as sess_mod

    w = world
    saved = _put(w).json()
    dep = _opted_in(w, "review-dep")
    rule = _switch(dep, _second_trial(w, stored=False))
    assert rule["needs_review"] == "decision_model_unknown"
    # Kept (not dropped), pointing at the model it was chosen for, and off.
    assert rule["trial_id"] == w.trial and rule["threshold"] == saved["threshold"]
    with sess_mod.session_factory() as db:
        assert active_rule(db.get(Deployment, dep)) is None
    # Going back to the original model brings it back.
    back = _switch(dep, w.trial)
    assert "needs_review" not in back and back["status"] == "saved"


def test_forced_review_when_the_model_is_unknown(world: World) -> None:  # noqa: F811
    w = world
    _put(w)
    dep = _opted_in(w, "unknown-dep")
    rule = _switch(dep, w.trial, review="decision_model_unknown")
    assert rule["needs_review"] == "decision_model_unknown"


def test_describe_change_sentences() -> None:
    from pycaret_server.api.decision import describe_change

    assert describe_change(None) is None and describe_change(dict(RULE)) is None
    base = {**RULE, "recalibrated_at": "2026-12-07T00:00:00+00:00", "previous_threshold": 0.4}
    assert "0.4000 -> 0.5000" in describe_change({**base, "status": "recalculated"})
    assert "saved for this model" in describe_change({**base, "status": "saved"})
    assert "could not be recalculated" in describe_change({**base, "needs_review": "x"})


def test_needs_review_is_announced_shown_and_cleared_by_confirming(world: World, monkeypatch) -> None:  # noqa: F811
    from pycaret_server import notifications

    w = world
    fired: list[tuple[str, dict]] = []
    monkeypatch.setattr(notifications, "_fire_webhook", lambda e, p: fired.append((e, p)) or "ok")
    _put(w)
    dep = _opted_in(w, "confirm-dep")
    new_trial = _second_trial(w)
    _switch(dep, new_trial, review="decision_model_unknown")
    ((event, payload),) = fired
    assert event == "deployment.decision_rule_recalibrated"
    assert payload["status"] == "needs_review" and payload["needs_review_code"] == "decision_model_unknown"
    # Shown on the deployment until confirmed.
    got = w.client.get(f"/api/v1/deployments/{dep}", headers=w.h("editor")).json()
    assert got["decision_rule"]["needs_review"] == "decision_model_unknown"
    # Saving a decision for the model it serves now confirms the rule.
    r = w.client.put(
        f"/api/v1/runs/{w.run}/trials/{new_trial}/decision",
        json={"currency": "EUR", "values": {"cases": 1000, "value": 100, "act_cost": 5, "miss_cost": 10, "tn_value": 0, "success_pct": 100, "capacity": None}},
        headers=w.h("editor"),
    )
    assert r.status_code == 200, r.text
    rule = w.client.get(f"/api/v1/deployments/{dep}", headers=w.h("editor")).json()["decision_rule"]
    assert rule["trial_id"] == new_trial and "needs_review" not in rule


def test_retention_cases_start_with_a_control_group(world: World) -> None:  # noqa: F811
    from pycaret_server.action_monitor import default_control_pct
    from pycaret_server.db import DataSource, Deployment, Run
    from pycaret_server.db import session as sess_mod
    from pycaret_server.use_case_templates import control_pct_for_sample, get_template

    churn = get_template("churn-prediction")
    assert churn.control_pct == 10
    assert control_pct_for_sample(churn.sample_dataset) == 10
    assert control_pct_for_sample(get_template("sales-forecast").sample_dataset) == 0
    assert control_pct_for_sample(None) == 0

    w = world
    dep = _deployment(w, "churn-dep", "workspace")
    with sess_mod.session_factory() as db:
        d = db.get(Deployment, dep)
        assert default_control_pct(db, d) == 0  # no run behind it
        ds = DataSource(
            workspace_id=w.ws,
            name="churn sample",
            kind="csv_upload",
            config={"sample_name": churn.sample_dataset},
            created_by=w.ids["admin"],
        )
        db.add(ds)
        db.flush()
        db.get(Run, w.run).snapshot = {"data_source_id": ds.id}
        d.run_id = w.run
        db.commit()
    got = w.client.get(f"/api/v1/deployments/{dep}", headers=w.h("editor")).json()
    assert got["default_control_pct"] == 10
    listed = w.client.get("/api/v1/use-case-templates", headers=w.h("viewer")).json()
    assert {t["id"]: t["control_pct"] for t in listed}["churn-prediction"] == 10


def test_customer_pack_churn_models_share_the_packs_control_group(world: World) -> None:  # noqa: F811
    """INT20b: one control group. A model trained on a customer-pack churn table starts at
    10 % and holds out the same customers as the pack's own overdue download."""
    from pycaret_server.action_monitor import (
        RETENTION_CONTROL_PCT,
        control_scope,
        default_control_pct,
    )
    from pycaret_server.db import DataSource, Deployment, Run
    from pycaret_server.db import session as sess_mod

    w = world
    dep = _deployment(w, "pack-churn-dep", "workspace")
    with sess_mod.session_factory() as db:
        d = db.get(Deployment, dep)
        assert control_scope(db, d) == d.id  # nothing behind it: its own id
        ds = DataSource(
            workspace_id=w.ws,
            name="orders - churn training",
            kind="csv_upload",
            config={
                "source": "customers_pack",
                "customers_recipe": {"role": "churn", "orders_source_id": "orders-src-1"},
            },
            created_by=w.ids["admin"],
        )
        db.add(ds)
        db.flush()
        db.get(Run, w.run).snapshot = {"data_source_id": ds.id}
        d.run_id = w.run
        db.commit()
        assert default_control_pct(db, d) == RETENTION_CONTROL_PCT == 10
        assert control_scope(db, d) == "orders-src-1"
        ds.config = {"customers_recipe": {"role": "value", "orders_source_id": "orders-src-1"}}
        db.commit()
        assert default_control_pct(db, d) == 0  # the value model is not a retention list
        assert control_scope(db, d) == "orders-src-1"
