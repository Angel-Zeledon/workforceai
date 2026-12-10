"""Data labeling: the pure rules (labels, consensus, agreement), then the HTTP flow."""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from test_security_datasources import _admin, _user, _ws
from test_security_datasources import client as _client_fixture

from pycaret_server.labeling import activelearn, core

client = _client_fixture

API = "/api/v1"
NAMES = ["pos", "neg"]


# --------------------------------------------------------------------- core


def test_schema_rules_and_shortcuts():
    s = core.normalize_schema({"labels": ["Cat", {"name": "Dog", "key": "d", "color": "#112233"}]}, "classification")
    assert [x["name"] for x in s["labels"]] == ["Cat", "Dog"]
    assert s["labels"][0]["key"] == "1" and s["labels"][1]["key"] == "d" and s["labels"][1]["color"] == "#112233"
    with pytest.raises(core.LabelingError) as e:
        core.normalize_schema({"labels": ["a"]}, "classification")
    assert e.value.code == "labeling_label_count"
    with pytest.raises(core.LabelingError) as e:
        core.normalize_schema({"labels": ["a", "A"]}, "classification")
    assert e.value.code == "labeling_label_duplicate"
    with pytest.raises(core.LabelingError) as e:
        core.normalize_schema({"labels": "nope"}, "classification")
    assert e.value.code == "labeling_labels_needed"
    with pytest.raises(core.LabelingError) as e:
        core.normalize_schema({"labels": ["a", "b"], "instructions": "x" * 5000}, "classification")
    assert e.value.code == "labeling_instructions_too_long"


def test_clean_label_per_task():
    assert core.clean_label("classification", "pos", NAMES) == "pos"
    with pytest.raises(core.LabelingError):
        core.clean_label("classification", "other", NAMES)
    with pytest.raises(core.LabelingError):
        core.clean_label("classification", ["pos"], NAMES)
    assert core.clean_label("multilabel", ["neg", "pos", "neg"], NAMES) == ["neg", "pos"]
    assert core.clean_label("multilabel", [], NAMES) == []
    spans = core.clean_label(
        "spans", [{"start": 6, "end": 9, "label": "neg"}, {"start": 0, "end": 5, "label": "pos"}], NAMES, text_len=10
    )
    assert [s["start"] for s in spans] == [0, 6]
    with pytest.raises(core.LabelingError) as e:
        core.clean_label("spans", [{"start": 0, "end": 5, "label": "pos"}, {"start": 4, "end": 8, "label": "neg"}], NAMES)
    assert e.value.code == "labeling_span_overlap"
    with pytest.raises(core.LabelingError) as e:
        core.clean_label("spans", [{"start": 0, "end": 50, "label": "pos"}], NAMES, text_len=10)
    assert e.value.code == "labeling_span_invalid"
    box = {"x": 0.1, "y": 0.1, "w": 0.5, "h": 0.5, "label": "pos"}
    assert core.clean_label("boxes", [box], NAMES)[0]["w"] == 0.5
    for bad in ({**box, "x": 0.8}, {**box, "w": 0}, {**box, "label": "zzz"}, {"x": 1}):
        with pytest.raises(core.LabelingError):
            core.clean_label("boxes", [bad], NAMES)


def test_consensus_rules():
    assert core.resolve("classification", ["pos"], 2, "unanimous") == ("open", None)
    assert core.resolve("classification", ["pos", "pos"], 2, "unanimous") == ("agreed", "pos")
    assert core.resolve("classification", ["pos", "neg"], 2, "unanimous")[0] == "conflict"
    assert core.resolve("classification", ["pos", "pos", "neg"], 3, "unanimous")[0] == "conflict"
    assert core.resolve("classification", ["pos", "pos", "neg"], 3, "majority") == ("agreed", "pos")
    assert core.resolve("classification", ["pos", "neg"], 2, "majority")[0] == "conflict"
    assert core.resolve("multilabel", [["a", "b"], ["a", "b"]], 2, "unanimous")[0] == "agreed"
    assert core.resolve("multilabel", [["a"], ["a", "b"]], 2, "unanimous")[0] == "conflict"


def test_box_and_span_agreement():
    a = [{"x": 0.1, "y": 0.1, "w": 0.4, "h": 0.4, "label": "pos"}]
    near = [{"x": 0.12, "y": 0.1, "w": 0.4, "h": 0.4, "label": "pos"}]
    far = [{"x": 0.6, "y": 0.6, "w": 0.3, "h": 0.3, "label": "pos"}]
    other = [{"x": 0.1, "y": 0.1, "w": 0.4, "h": 0.4, "label": "neg"}]
    assert core.agree("boxes", a, near)
    assert not core.agree("boxes", a, far)
    assert not core.agree("boxes", a, other)
    s1 = [{"start": 0, "end": 4, "label": "pos"}]
    assert core.agree("spans", s1, [{"start": 0, "end": 4, "label": "pos"}])
    assert not core.agree("spans", s1, [{"start": 0, "end": 5, "label": "pos"}])
    assert core.object_f1("spans", s1, s1 + [{"start": 6, "end": 8, "label": "neg"}]) == pytest.approx(2 / 3)
    assert core.object_f1("boxes", [], []) == 1.0


def test_kappa_values():
    assert core.cohen_kappa(["A", "A", "B", "B"], ["A", "A", "B", "B"]) == pytest.approx(1.0)
    assert core.cohen_kappa(["A", "A", "B", "B"], ["A", "B", "A", "B"]) == pytest.approx(0.0)
    assert core.cohen_kappa(["A"] * 3, ["A"] * 3) is None
    assert core.cohen_kappa([], []) is None
    assert core.fleiss_kappa([["A", "A"], ["B", "B"], ["A", "A"], ["B", "B"]]) == pytest.approx(1.0)
    # Textbook-style check: 3 raters, 2 categories.
    rows = [["A", "A", "A"], ["A", "A", "B"], ["A", "B", "B"], ["B", "B", "B"]]
    k = core.fleiss_kappa(rows)
    assert k is not None and 0.0 < k < 1.0
    assert core.fleiss_kappa([["A", "A"]]) is None
    assert core.kappa_band(0.9) == "almost_perfect" and core.kappa_band(-0.1) == "poor"
    assert core.kappa_band(0.5) == "moderate" and core.kappa_band(None) is None


def test_agreement_report():
    per_item = [
        [("u1", "A"), ("u2", "A")],
        [("u1", "A"), ("u2", "B")],
        [("u1", "B"), ("u2", "B")],
        [("u1", "A")],  # one answer: not compared
    ]
    r = core.agreement_report("classification", per_item, ["A", "B"], 2)
    assert r["items_compared"] == 3 and r["percent_agreement"] == pytest.approx(0.667, abs=0.001)
    assert r["pairs"][0]["items"] == 3 and r["cohen_kappa_mean"] is not None
    assert r["fleiss_kappa"] is not None
    ml = core.agreement_report(
        "multilabel", [[("u1", ["A"]), ("u2", ["A"])], [("u1", ["B"]), ("u2", ["A", "B"])]], ["A", "B"], 2
    )
    assert ml["percent_agreement"] == 0.5
    sp = core.agreement_report(
        "spans",
        [[("u1", [{"start": 0, "end": 2, "label": "A"}]), ("u2", [{"start": 0, "end": 2, "label": "A"}])]],
        ["A"],
        2,
    )
    assert sp["mean_overlap"] == 1.0 and sp["fleiss_kappa"] is None
    assert core.agreement_report("classification", [[("u1", "A")]], ["A"], 2)["percent_agreement"] is None


def test_uncertainty_measures():
    assert activelearn.uncertainty([0.5, 0.5], "least_confidence") == pytest.approx(0.5)
    assert activelearn.uncertainty([0.5, 0.5], "entropy") == pytest.approx(1.0)
    assert activelearn.uncertainty([0.99, 0.01], "margin") < activelearn.uncertainty([0.6, 0.4], "margin")
    assert activelearn.uncertainty([1.0], "entropy") == 0.0
    assert activelearn.confidence_uncertainty(0.8) == pytest.approx(0.2)
    assert activelearn.confidence_uncertainty(None) is None
    with pytest.raises(activelearn.NotEnoughLabels):
        activelearn.score_with_model([("a", "x")] * 3, ["b"], multilabel=False, measure="margin")


def test_active_learning_model_ranks_open_items():
    labeled = [("good great nice", "pos")] * 12 + [("bad awful poor", "neg")] * 12
    scores, info = activelearn.score_with_model(
        labeled, ["good great", "bad awful", "good bad awful nice"], multilabel=False, measure="margin"
    )
    assert info["trained_on"] == 24 and len(scores) == 3
    assert scores[2] > scores[0] and scores[2] > scores[1]


# --------------------------------------------------------------------- HTTP


def _csv(n: int) -> bytes:
    rows = ["text,id"]
    for i in range(n):
        word = "good great" if i % 2 == 0 else "bad awful"
        rows.append(f"{word} item {i},{i}")
    return ("\n".join(rows) + "\n").encode()


def _setup(client: TestClient, n: int = 6):
    h = _admin(client)
    ws = _ws(client, h)
    r = client.post(
        f"{API}/workspaces/{ws}/data-sources/upload",
        headers=h,
        data={"name": "reviews"},
        files={"file": ("r.csv", io.BytesIO(_csv(n)), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return h, ws, r.json()["id"]


def _project(client, h, ws, ds, **over):
    body = {
        "name": "sentiment",
        "data_source_id": ds,
        "modality": "text",
        "task": "classification",
        "text_column": "text",
        "schema": {"labels": [{"name": "pos"}, {"name": "neg"}], "instructions": "Pick the mood."},
        "annotators_per_item": 2,
        **over,
    }
    r = client.post(f"{API}/workspaces/{ws}/labeling/projects", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _answer(client, h, pid, label, **extra):
    nxt = client.get(f"{API}/labeling/projects/{pid}/next", headers=h)
    assert nxt.status_code == 200, nxt.text
    item = nxt.json()["item"]
    assert item is not None
    r = client.post(
        f"{API}/labeling/projects/{pid}/items/{item['id']}/answer", headers=h, json={"label": label, **extra}
    )
    assert r.status_code == 200, r.text
    return item, r.json()


def _me(client, h) -> str:
    return client.get(f"{API}/auth/me", headers=h).json()["id"]


def _team(client, h, ws, pid):
    a_id, a = _user("ann-a@example.com", ws, "annotator")
    b_id, b = _user("ann-b@example.com", ws, "annotator")
    r_id, rv = _user("rev@example.com", ws, "annotator")
    for uid, role in ((a_id, "annotator"), (b_id, "annotator"), (r_id, "reviewer")):
        r = client.put(f"{API}/labeling/projects/{pid}/members/{uid}", headers=h, json={"role": role})
        assert r.status_code == 200, r.text
    return a, b, rv


def test_options_and_create_validation(client):
    h, ws, ds = _setup(client)
    o = client.get(f"{API}/workspaces/{ws}/labeling/options", headers=h).json()
    assert o["modalities"]["text"] == ["classification", "multilabel", "spans"]
    assert o["limits"]["max_items"] >= 1 and "unanimous" in o["consensus_rules"]
    url = f"{API}/workspaces/{ws}/labeling/projects"
    base = {
        "name": "p",
        "data_source_id": ds,
        "modality": "text",
        "task": "classification",
        "text_column": "text",
        "schema": {"labels": ["a", "b"]},
    }
    assert client.post(url, headers=h, json={**base, "task": "boxes"}).json()["code"] == "labeling_task_not_for_data"
    assert client.post(url, headers=h, json={**base, "text_column": "zz"}).json()["code"] == "labeling_text_column_needed"
    assert client.post(url, headers=h, json={**base, "schema": {"labels": ["a"]}}).json()["code"] == "labeling_label_count"
    assert client.post(url, headers=h, json={**base, "modality": "image", "task": "boxes"}).json()["code"] == "labeling_needs_image_source"
    ok = client.post(url, headers=h, json=base)
    assert ok.status_code == 201 and ok.json()["item_count"] == 6 and ok.json()["my_role"] == "manager"
    assert client.post(url, headers=h, json=base).json()["code"] == "labeling_name_taken"
    assert client.post(url, headers=h, json={**base, "name": "q", "data_source_id": "nope"}).status_code == 404


def test_two_annotators_agree_conflict_and_adjudication(client):
    h, ws, ds = _setup(client)
    p = _project(client, h, ws, ds)
    pid = p["id"]
    a, b, rv = _team(client, h, ws, pid)

    i0a, r = _answer(client, a, pid, "pos", seconds=3.5)
    assert r["status"] == "open"  # one of two answers
    i0b, r = _answer(client, b, pid, "pos")
    assert i0a["id"] == i0b["id"] and r["status"] == "agreed"

    i1a, _ = _answer(client, a, pid, "pos")
    i1b, r = _answer(client, b, pid, "neg")
    assert i1a["id"] == i1b["id"] and r["status"] == "conflict"

    # Annotators only ever see what the queue handed them.
    other = client.get(f"{API}/labeling/projects/{pid}/review?status=open", headers=rv).json()["items"][0]["id"]
    assert client.get(f"{API}/labeling/projects/{pid}/items/{other}", headers=a).status_code == 404
    assert client.get(f"{API}/labeling/projects/{pid}/items/{i0a['id']}", headers=a).status_code == 200
    # ... cannot review, see the dashboard or manage.
    assert client.get(f"{API}/labeling/projects/{pid}/review", headers=a).json()["code"] == "labeling_reviewer_only"
    assert client.get(f"{API}/labeling/projects/{pid}/progress", headers=a).json()["code"] == "labeling_reviewer_only"
    assert client.patch(f"{API}/labeling/projects/{pid}", headers=a, json={"status": "paused"}).json()["code"] == "labeling_manager_only"
    assert client.get(f"{API}/labeling/projects/{pid}/members", headers=a).status_code == 403

    # The reviewer sees both answers and decides.
    rev = client.get(f"{API}/labeling/projects/{pid}/review?status=conflict", headers=rv).json()
    assert rev["total"] == 1 and {x["label"] for x in rev["items"][0]["annotations"]} == {"pos", "neg"}
    bad = client.post(
        f"{API}/labeling/projects/{pid}/items/{i1a['id']}/adjudicate", headers=rv, json={"label": "maybe"}
    )
    assert bad.status_code == 422 and bad.json()["code"] == "labeling_label_not_allowed"
    ok = client.post(
        f"{API}/labeling/projects/{pid}/items/{i1a['id']}/adjudicate",
        headers=rv,
        json={"label": "neg", "note": "the second one is right"},
    )
    assert ok.status_code == 200 and ok.json()["status"] == "adjudicated" and ok.json()["final_source"] == "adjudicated"
    # Annotators cannot adjudicate.
    assert client.post(
        f"{API}/labeling/projects/{pid}/items/{i1a['id']}/adjudicate", headers=a, json={"label": "pos"}
    ).json()["code"] == "labeling_reviewer_only"
    # An adjudicated item is closed to further answers.
    late = client.post(f"{API}/labeling/projects/{pid}/items/{i1a['id']}/answer", headers=a, json={"label": "pos"})
    assert late.status_code == 409 and late.json()["code"] == "labeling_item_decided"

    prog = client.get(f"{API}/labeling/projects/{pid}/progress", headers=h).json()
    assert prog["counts"]["agreed"] == 1 and prog["counts"]["adjudicated"] == 1 and prog["counts"]["conflict"] == 0
    assert prog["labeled"] == 2 and prog["percent_done"] == pytest.approx(33.3, abs=0.1)
    assert prog["agreement"]["items_compared"] == 2 and prog["agreement"]["percent_agreement"] == 0.5
    assert len(prog["annotators"]) == 2 and any(x["avg_seconds"] == 3.5 for x in prog["annotators"])
    assert prog["label_distribution"] == {"pos": 1, "neg": 1}
    assert len(prog["daily"]) == 14 and sum(d["answers"] for d in prog["daily"]) == 4


def test_skip_edit_and_membership(client):
    h, ws, ds = _setup(client)
    pid = _project(client, h, ws, ds, annotators_per_item=1)["id"]
    a, _b, _rv = _team(client, h, ws, pid)
    first = client.get(f"{API}/labeling/projects/{pid}/next", headers=a).json()["item"]
    r = client.post(f"{API}/labeling/projects/{pid}/items/{first['id']}/answer", headers=a, json={"skip": True})
    assert r.status_code == 200
    second = client.get(f"{API}/labeling/projects/{pid}/next", headers=a).json()["item"]
    assert second["id"] != first["id"]
    done = client.post(f"{API}/labeling/projects/{pid}/items/{second['id']}/answer", headers=a, json={"label": "pos"})
    assert done.json()["status"] == "agreed"
    # Changing your mind while nobody decided is allowed.
    again = client.post(f"{API}/labeling/projects/{pid}/items/{second['id']}/answer", headers=a, json={"label": "neg"})
    assert again.status_code == 200
    got = client.get(f"{API}/labeling/projects/{pid}/items/{second['id']}", headers=a).json()
    assert got["my_label"] == "neg"
    # Outsiders and non-members.
    _uid, ws_user = _user("plain@example.com", ws, "annotator")
    assert client.get(f"{API}/labeling/projects/{pid}", headers=ws_user).status_code == 404
    assert client.get(f"{API}/workspaces/{ws}/labeling/projects", headers=ws_user).json() == []
    assert client.get(f"{API}/labeling/projects/{pid}/next", headers=ws_user).status_code == 404
    assert len(client.get(f"{API}/workspaces/{ws}/labeling/projects", headers=a).json()) == 1
    assert client.get(f"{API}/labeling/projects/{pid}", headers=a).json()["my_role"] == "annotator"
    # A paused project hands out nothing.
    assert client.patch(f"{API}/labeling/projects/{pid}", headers=h, json={"status": "paused"}).json()["status"] == "paused"
    assert client.get(f"{API}/labeling/projects/{pid}/next", headers=a).json()["code"] == "labeling_project_not_active"
    # Removing a person takes them out of the queue.
    uid = [m for m in client.get(f"{API}/labeling/projects/{pid}/members", headers=h).json() if m["email"] == "ann-a@example.com"][0]["user_id"]
    assert client.delete(f"{API}/labeling/projects/{pid}/members/{uid}", headers=h).status_code == 204
    assert client.delete(f"{API}/labeling/projects/{pid}/members/{uid}", headers=h).json()["code"] == "labeling_member_not_found"
    bad = client.put(f"{API}/labeling/projects/{pid}/members/not-a-user", headers=h, json={"role": "annotator"})
    assert bad.json()["code"] == "labeling_member_not_in_workspace"


def test_annotator_cannot_create_projects_and_strangers_see_nothing(client):
    h, ws, ds = _setup(client)
    _uid, a = _user("lonely@example.com", ws, "annotator")
    r = client.post(
        f"{API}/workspaces/{ws}/labeling/projects",
        headers=a,
        json={"name": "x", "data_source_id": ds, "modality": "text", "task": "classification",
              "text_column": "text", "schema": {"labels": ["a", "b"]}},
    )
    assert r.status_code == 403
    pid = _project(client, h, ws, ds)["id"]
    _other_ws, other = _user("tenant@example.com")
    assert client.get(f"{API}/labeling/projects/{pid}", headers=other).status_code == 404
    assert client.get(f"{API}/labeling/projects/{pid}/progress", headers=other).status_code == 404


@pytest.fixture
def small_cap(monkeypatch):
    monkeypatch.setenv("PYCARET_LABELING_MAX_ITEMS", "3")


def test_item_cap_per_project(small_cap, client):
    h, ws, ds = _setup(client, n=6)
    url = f"{API}/workspaces/{ws}/labeling/projects"
    base = {"name": "capped", "data_source_id": ds, "modality": "text", "task": "classification",
            "text_column": "text", "schema": {"labels": ["a", "b"]}}
    r = client.post(url, headers=h, json=base)
    assert r.status_code == 409 and r.json()["code"] == "labeling_item_limit" and r.json()["params"]["max"] == 3
    ok = client.post(url, headers=h, json={**base, "max_items": 3})
    assert ok.status_code == 201 and ok.json()["item_count"] == 3
    assert client.get(f"{API}/workspaces/{ws}/labeling/options", headers=h).json()["limits"]["max_items"] == 3


def test_prelabels_suggest_accept_and_provenance(client):
    h, ws, ds = _setup(client, n=6)
    pid = _project(client, h, ws, ds, annotators_per_item=1)["id"]
    me = _me(client, h)
    assert client.put(f"{API}/labeling/projects/{pid}/members/{me}", headers=h, json={"role": "annotator"}).status_code == 200
    rows = [{"ordinal": i, "label": "pos" if i % 2 == 0 else "neg", "confidence": 0.95 if i < 4 else 0.4} for i in range(6)]
    rows.append({"ordinal": 2, "label": "nonsense", "confidence": 0.9})  # later row for the same item: refused label
    r = client.put(f"{API}/labeling/projects/{pid}/prelabels", headers=h, json={"kind": "import", "rows": rows})
    assert r.status_code == 200, r.text
    assert r.json()["applied"] == 5 and r.json()["skipped"] == 1
    # The annotator sees the suggestion, marked with where it came from.
    item = client.get(f"{API}/labeling/projects/{pid}/next", headers=h).json()["item"]
    assert item["suggestion"]["source"] == "import" and item["suggestion"]["label"] == "pos"
    client.post(f"{API}/labeling/projects/{pid}/items/{item['id']}/answer", headers=h, json={"label": "pos"})
    # A manager accepts the confident ones (items 1 and 3; 4 and 5 are below 0.9, 2 was refused).
    acc = client.post(f"{API}/labeling/projects/{pid}/prelabels/accept", headers=h, json={"min_confidence": 0.9})
    assert acc.json()["accepted"] == 2
    prog = client.get(f"{API}/labeling/projects/{pid}/progress", headers=h).json()
    assert prog["suggestion_accept_rate"] == 1.0
    assert prog["prelabel"]["kind"] == "import"
    # Export keeps who decided and the pre-label that was shown.
    ex = client.post(f"{API}/labeling/projects/{pid}/export", headers=h, json={"column": "mood"})
    assert ex.status_code == 200, ex.text
    assert ex.json()["columns"][0] == "mood" and ex.json()["version"] >= 2 and ex.json()["rows"] == ex.json()["labeled"]
    cols = {c["name"] for c in client.get(f"{API}/data-sources/{ds}/ask/schema", headers=h).json()["columns"]}
    assert {"text", "id", "mood", "mood_source", "mood_by", "mood_at", "mood_prelabel", "mood_annotators"} <= cols
    # Suggestions can be removed.
    assert client.delete(f"{API}/labeling/projects/{pid}/prelabels", headers=h).status_code == 204
    nxt = client.get(f"{API}/labeling/projects/{pid}/next", headers=h).json()["item"]
    assert nxt is None or nxt["suggestion"] is None
    # A second export is a new version again, and the first one stays.
    ex2 = client.post(f"{API}/labeling/projects/{pid}/export", headers=h, json={"column": "mood2"})
    assert ex2.status_code == 200, ex2.text
    assert ex2.json()["version"] > ex.json()["version"]


def test_export_needs_labels_and_hides_suggestions_when_asked(client):
    h, ws, ds = _setup(client, n=4)
    pid = _project(client, h, ws, ds, annotators_per_item=1, show_suggestions=False)["id"]
    assert client.post(f"{API}/labeling/projects/{pid}/export", headers=h, json={}).json()["code"] == "labeling_nothing_to_export"
    me = _me(client, h)
    client.put(f"{API}/labeling/projects/{pid}/members/{me}", headers=h, json={"role": "annotator"})
    client.put(f"{API}/labeling/projects/{pid}/prelabels", headers=h,
               json={"kind": "import", "rows": [{"ordinal": 0, "label": "pos", "confidence": 0.5}]})
    item = client.get(f"{API}/labeling/projects/{pid}/next", headers=h).json()["item"]
    assert item["suggestion"] is None
    bad = client.put(f"{API}/labeling/projects/{pid}/prelabels", headers=h, json={"kind": "model"})
    assert bad.json()["code"] == "labeling_prelabel_source_needed"
    gone = client.put(f"{API}/labeling/projects/{pid}/prelabels", headers=h, json={"kind": "model", "deployment_id": "nope"})
    assert gone.status_code == 404


def test_active_learning_ranks_the_queue_and_the_hook_retrains(client):
    h, ws, ds = _setup(client, n=40)
    pid = _project(client, h, ws, ds, annotators_per_item=1)["id"]
    me = _me(client, h)
    client.put(f"{API}/labeling/projects/{pid}/members/{me}", headers=h, json={"role": "annotator"})
    early = client.post(f"{API}/labeling/projects/{pid}/active-learning/run", headers=h, json={})
    assert early.status_code == 409 and early.json()["code"] == "labeling_al_not_enough_labels"
    cfg = client.put(f"{API}/labeling/projects/{pid}/active-learning", headers=h,
                     json={"enabled": True, "every": 5, "measure": "margin"})
    assert cfg.json()["enabled"] is True and cfg.json()["strategy"] == "model" and cfg.json()["retrain_due"] is False
    retrained = []
    for _ in range(24):
        item = client.get(f"{API}/labeling/projects/{pid}/next", headers=h).json()["item"]
        label = "pos" if "good" in item["payload"]["text"] else "neg"
        r = client.post(f"{API}/labeling/projects/{pid}/items/{item['id']}/answer", headers=h, json={"label": label})
        retrained.append(r.json()["retrained"])
    assert any(retrained), "the loop re-ranked once enough labels arrived"
    state = client.get(f"{API}/labeling/projects/{pid}/active-learning", headers=h).json()
    assert state["last_run_at"] and state["info"]["trained_on"] >= 20 and state["labeled"] == 24
    run = client.post(f"{API}/labeling/projects/{pid}/active-learning/run", headers=h, json={"measure": "entropy"})
    assert run.status_code == 200 and run.json()["measure"] == "entropy"
    open_items = client.get(f"{API}/labeling/projects/{pid}/review?status=open&limit=100", headers=h).json()["items"]
    assert open_items and all(0.0 <= i["priority"] <= 1.0 for i in open_items)
    best = max(open_items, key=lambda i: (i["priority"], -i["ordinal"]))
    nxt = client.get(f"{API}/labeling/projects/{pid}/next", headers=h).json()["item"]
    assert nxt["ordinal"] == best["ordinal"]


def test_active_learning_by_prelabel_confidence(client):
    h, ws, ds = _setup(client, n=6)
    pid = _project(client, h, ws, ds, annotators_per_item=1)["id"]
    me = _me(client, h)
    client.put(f"{API}/labeling/projects/{pid}/members/{me}", headers=h, json={"role": "annotator"})
    no = client.post(f"{API}/labeling/projects/{pid}/active-learning/run", headers=h, json={"strategy": "prelabel_confidence"})
    assert no.json()["code"] == "labeling_al_needs_prelabels"
    rows = [{"ordinal": i, "label": "pos", "confidence": c} for i, c in enumerate([0.99, 0.6, 0.51, 0.9, 0.97, 0.8])]
    client.put(f"{API}/labeling/projects/{pid}/prelabels", headers=h, json={"kind": "import", "rows": rows})
    ok = client.post(f"{API}/labeling/projects/{pid}/active-learning/run", headers=h, json={"strategy": "prelabel_confidence"})
    assert ok.status_code == 200, ok.text
    assert client.get(f"{API}/labeling/projects/{pid}/next", headers=h).json()["item"]["ordinal"] == 2


def test_delete_project_removes_everything(client):
    h, ws, ds = _setup(client)
    pid = _project(client, h, ws, ds, annotators_per_item=1)["id"]
    me = _me(client, h)
    client.put(f"{API}/labeling/projects/{pid}/members/{me}", headers=h, json={"role": "annotator"})
    _answer(client, h, pid, "pos")
    assert client.delete(f"{API}/labeling/projects/{pid}", headers=h).status_code == 204
    assert client.get(f"{API}/labeling/projects/{pid}", headers=h).status_code == 404
    assert client.get(f"{API}/workspaces/{ws}/labeling/projects", headers=h).json() == []


# ------------------------------------------------- the annotator role is walled in


def _authenticated_routes():
    import re

    from fastapi.routing import APIRoute

    from pycaret_server.app import create_app
    from pycaret_server.auth.deps import (
        get_current_user,
        get_current_user_allow_unverified,
        get_current_user_bearer_key,
        get_optional_user,
    )

    auth_deps = (
        get_current_user,
        get_current_user_allow_unverified,
        get_current_user_bearer_key,
        get_optional_user,
    )

    def uses_auth(dependant) -> bool:
        return any(d.call in auth_deps or uses_auth(d) for d in dependant.dependencies)

    out = []
    for route in create_app().routes:
        if isinstance(route, APIRoute) and route.path.startswith(API) and uses_auth(route.dependant):
            url = re.sub(r"\{[^}]+\}", "00000000-0000-4000-8000-000000000000", route.path)
            for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
                out.append((method, route.path, url))
    return out


def test_annotator_policy_allow_list_is_small():
    from pycaret_server.auth import annotator_policy as ap

    assert ap.ALLOWED_PREFIXES == ("/api/v1/labeling/", "/api/v1/auth/")
    assert ap.is_allowed("GET", "/api/v1/workspaces")
    assert not ap.is_allowed("POST", "/api/v1/workspaces")
    assert ap.is_allowed("GET", "/api/v1/workspaces/{workspace_id}/labeling/projects")
    assert not ap.is_allowed("POST", "/api/v1/workspaces/{workspace_id}/labeling/projects")
    assert not ap.is_allowed("GET", "/api/v1/workspaces/{workspace_id}/members")
    assert not ap.is_allowed("GET", "/api/v1/data-sources/{data_source_id}")


def test_annotator_gets_403_on_every_route_outside_the_allow_list(client):
    from pycaret_server.auth import annotator_policy as ap

    h = _admin(client)
    ws = _ws(client, h)
    _uid, a = _user("walled@example.com", ws, "annotator")
    routes = _authenticated_routes()
    assert len(routes) > 100, "the route walk found almost nothing"
    checked, leaked = 0, []
    for method, template, url in routes:
        if ap.is_allowed(method, template):
            continue
        r = client.request(method, url, headers=a)
        checked += 1
        if r.status_code != 403 or "annotator_access_only" not in r.text:
            leaked.append((method, template, r.status_code))
    assert checked > 100
    assert not leaked, f"an annotator got past the wall on: {leaked[:15]}"
    # Workspace routes by their own workspace id too (not only the dummy one).
    for path in (f"/workspaces/{ws}/members", f"/workspaces/{ws}/data-sources", f"/workspaces/{ws}/projects"):
        r = client.get(f"{API}{path}", headers=a)
        assert r.status_code == 403 and r.json()["code"] == "annotator_access_only", path


def test_annotator_still_reaches_labeling_and_own_account(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = client.post(
        f"{API}/workspaces/{ws}/data-sources/upload", headers=h, data={"name": "r"},
        files={"file": ("r.csv", io.BytesIO(_csv(4)), "text/csv")},
    ).json()["id"]
    pid = _project(client, h, ws, ds, annotators_per_item=1)["id"]
    uid, a = _user("ann@example.com", ws, "annotator")
    client.put(f"{API}/labeling/projects/{pid}/members/{uid}", headers=h, json={"role": "annotator"})
    assert client.get(f"{API}/auth/me", headers=a).status_code == 200
    assert client.get(f"{API}/workspaces", headers=a).status_code == 200
    assert len(client.get(f"{API}/workspaces/{ws}/labeling/projects", headers=a).json()) == 1
    assert client.get(f"{API}/labeling/projects/{pid}/next", headers=a).json()["item"] is not None


def test_annotator_in_one_workspace_keeps_access_to_another(client):
    h = _admin(client)
    ws = _ws(client, h)
    uid, a = _user("mixed@example.com", ws, "annotator")
    r = client.post(f"{API}/workspaces", headers=a, json={"name": "mine"})
    # Creating a workspace is an account route the allow-list does not open for an
    # annotator-only account...
    assert r.status_code == 403
    from pycaret_server.db import Workspace, WorkspaceMember
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        w = Workspace(name="elsewhere", created_by=uid)
        db.add(w)
        db.flush()
        db.add(WorkspaceMember(workspace_id=w.id, user_id=uid, role="admin"))
        db.commit()
        other_ws = w.id
    # ...but once they are an admin elsewhere, that workspace works and this one stays walled.
    assert client.get(f"{API}/workspaces/{other_ws}/members", headers=a).status_code == 200
    denied = client.get(f"{API}/workspaces/{ws}/members", headers=a)
    assert denied.status_code == 403 and denied.json()["code"] == "annotator_access_only"
