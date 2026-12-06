"""Decision optimizer API: saved per model from the holdout, deployment opt-in, PDF section."""

from __future__ import annotations

import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_model_report import _pdf_text, _setup
from test_security_deploy_authz import _deployment

VALUES = {
    "cases": 1000,
    "value": 100,
    "act_cost": 5,
    "miss_cost": 10,
    "tn_value": 0,
    "success_pct": 100,
    "capacity": None,
}


@pytest.fixture
def world(client) -> World:  # noqa: F811
    w = make_world(client)
    _setup(w, "classification")
    return w


def _url(w: World) -> str:
    return f"/api/v1/runs/{w.run}/trials/{w.trial}/decision"


def _put(w: World, who="editor", **over):
    body = {"currency": "EUR", "values": {**VALUES, **over.pop("values", {})}, **over}
    return w.client.put(_url(w), json=body, headers=w.h(who))


def test_empty_then_saved_from_the_holdout_only(world: World) -> None:
    w = world
    assert w.client.get(_url(w), headers=w.h("viewer")).json() == {"saved": False}
    r = _put(w)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["saved"] and b["currency"] == "EUR" and b["positive_class"] == "yes"
    s = b["summary"]
    # 300 rows, 70% train: the numbers come from the 90 held-out rows, never the 300.
    assert s["n_pos"] + s["n_neg"] == s["rows_scored"] == s["rows_total"] == 90
    assert b["threshold"] == s["recommended"]["threshold"] == s["threshold"]
    assert s["net"] >= s["nothing"] - 1e-6
    assert sum(s["people"].values()) == pytest.approx(1000)
    again = w.client.get(_url(w), headers=w.h("viewer")).json()
    assert again["threshold"] == b["threshold"] and again["values"]["cases"] == 1000


def test_chosen_threshold_is_kept_and_capacity_binds(world: World) -> None:
    w = world
    r = _put(w, threshold=0.8).json()
    assert r["threshold"] == 0.8 and r["summary"]["threshold"] == 0.8
    capped = _put(w, values={"capacity": 100}).json()
    assert capped["summary"]["contacts"] <= 100 + 1e-6
    assert capped["values"]["capacity"] == 100


def test_permissions_and_validation(world: World) -> None:
    w = world
    assert _put(w, who="viewer").status_code == 403
    assert _put(w, who="outsider").status_code in (403, 404)
    assert w.client.get(_url(w)).status_code == 401
    bad = _put(w, values={"value": -5})
    assert bad.status_code == 400 and bad.json()["code"] == "decision_bad_value"
    assert _put(w, values={"cases": 0}).status_code == 400
    assert _put(w, currency="XXX").status_code == 400
    assert _put(w, threshold=2).status_code == 422
    assert _put(w, extra=1).status_code == 422


def test_regression_is_for_yes_no_models_only(client) -> None:  # noqa: F811
    w = make_world(client)
    _setup(w, "regression")
    r = _put(w)
    assert r.status_code == 422 and r.json()["code"] == "decision_needs_yes_no_model"


def test_impact_endpoint_adds_rank_steps(world: World) -> None:
    w = world
    r = w.client.get(f"/api/v1/runs/{w.run}/trials/{w.trial}/impact", headers=w.h("viewer"))
    rank = r.json()["classification"]["rank"]
    assert rank["pct"][-1] == 100 and len(rank["tp"]) == len(rank["thresholds"]) == len(rank["fp"])


def test_delete_and_deployment_opt_in(world: World, monkeypatch) -> None:
    w = world
    from pycaret_server import serving
    from pycaret_server.db import Deployment
    from pycaret_server.db import session as sess_mod

    dep = _deployment(w, "dec-dep", "workspace")
    with sess_mod.session_factory() as db:
        db.get(Deployment, dep).trial_id = w.trial
        db.commit()
    url = f"/api/v1/deployments/{dep}/decision"
    # Nothing saved yet: coded 409.
    r = w.client.put(url, json={"enabled": True}, headers=w.h("editor"))
    assert r.status_code == 409 and r.json()["code"] == "decision_not_saved_for_model"

    def predict(self, slug, path, rows):  # noqa: ARG001
        probs = [0.95, 0.05]
        return [
            {"index": i, "prediction": "yes", "probabilities": {"no": 1 - probs[i], "yes": probs[i]}}
            for i in range(len(rows))
        ], 1.0

    monkeypatch.setattr(serving.DeploymentRegistry, "predict", predict)
    rows = {"rows": [{"a": 1}, {"a": 2}]}
    pred = "/api/v1/deployments/dec-dep/predict"

    _put(w, threshold=0.5)
    # Off by default: the response is unchanged.
    b = w.client.post(pred, json=rows, headers=w.h("editor")).json()
    assert "decision_rule" not in b and all("decision" not in p for p in b["predictions"])

    assert w.client.put(url, json={"enabled": True}, headers=w.h("wsviewer")).status_code == 403
    r = w.client.put(url, json={"enabled": True}, headers=w.h("editor"))
    assert r.status_code == 200 and r.json()["decision_rule"]["threshold"] == 0.5
    b = w.client.post(pred, json=rows, headers=w.h("editor")).json()
    assert [p["decision"] for p in b["predictions"]] == ["yes", "no"]
    assert b["decision_rule"] == {"positive_class": "yes", "threshold": 0.5}
    assert b["predictions"][0]["probabilities"]["yes"] == 0.95  # additive

    # Saving a new threshold moves the opted-in deployment with it.
    _put(w, threshold=0.99)
    b = w.client.post(pred, json=rows, headers=w.h("editor")).json()
    assert [p["decision"] for p in b["predictions"]] == ["no", "no"]

    # Forgetting the decision turns it off.
    assert w.client.delete(_url(w), headers=w.h("editor")).status_code == 204
    b = w.client.post(pred, json=rows, headers=w.h("editor")).json()
    assert "decision_rule" not in b and all("decision" not in p for p in b["predictions"])
    assert w.client.get(_url(w), headers=w.h("viewer")).json() == {"saved": False}


def test_rule_ignored_when_the_deployment_serves_another_model() -> None:
    from pycaret_server.api.decision import apply_rule
    from pycaret_server.db import Deployment

    rule = {"trial_id": "t1", "positive_class": "y", "threshold": 0.5}
    d = Deployment(trial_id="t2", decision_rule=dict(rule))
    preds = [{"probabilities": {"y": 0.9}}]
    assert apply_rule(d, preds) is None and "decision" not in preds[0]
    d.decision_rule = {**rule, "trial_id": "t2"}
    assert apply_rule(d, preds) == {"positive_class": "y", "threshold": 0.5}
    assert preds[0]["decision"] == "yes"
    # Rows without the class probability get no decision.
    bare = [{"prediction": 1}]
    assert apply_rule(d, bare) is None and "decision" not in bare[0]


def _report(w: World, lang: str) -> str:
    r = w.client.get(
        f"/api/v1/runs/{w.run}/trials/{w.trial}/report.pdf",
        params={"lang": lang},
        headers=w.h("editor"),
    )
    assert r.status_code == 200, r.text
    return _pdf_text(r.content)


def test_pdf_has_the_decision_section_from_stored_numbers(world: World) -> None:
    w = world
    assert "Qué decisión conviene" not in _report(w, "es")  # nothing saved, nothing said
    saved = _put(w, values={"capacity": 100}, threshold=0.5).json()
    s = saved["summary"]
    es, en = _report(w, "es"), _report(w, "en")
    assert "Qué decisión conviene tomar" in es and "Which decision pays off" in en
    assert "EUR por periodo" in es and "EUR per period" in en
    assert "Tu límite es de 100 casos por periodo" in es
    assert "Your limit is 100 cases per period" in en
    assert f"unos {round(s['of_100_real_reached'])}" in es
    assert f"about {round(s['of_100_real_reached'])}" in en
    assert "no es una promesa" in es and "not a promise" in en
