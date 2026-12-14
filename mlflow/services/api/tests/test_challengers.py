"""Challengers on a deployment: shadow, A/B split, comparison, promotion, limits."""

from __future__ import annotations

import json
import time
from collections import Counter

import pytest
from _project_world import World, client, make_world  # noqa: F401

CH = "/api/v1/deployments/{dep}/challengers"
PREDICT = "/api/v1/deployments/{slug}/predict"
CHAMP, CHALL, CHALL2, BADCOLS = (
    "file:///champ.pkl",
    "file:///chall.pkl",
    "file:///chall2.pkl",
    "file:///badcols.pkl",
)


@pytest.fixture
def world(client) -> World:  # noqa: F811
    from pycaret_server import challengers

    challengers.reset_dispatcher()
    challengers.seed_rng(1234)
    yield make_world(client)
    challengers.reset_dispatcher()


class FakeModels:
    """Stands in for the loaded pipelines: path -> (columns, answer, delay)."""

    def __init__(self) -> None:
        self.cols: dict[str, list[str] | None] = {
            CHAMP: ["x"],
            CHALL: ["x"],
            CHALL2: ["x"],
            BADCOLS: ["x", "z"],
        }
        self.answer = {CHAMP: lambda r: "champ", CHALL: lambda r: "chall", CHALL2: lambda r: "c2"}
        self.delay: dict[str, float] = {}
        self.fail: set[str] = set()


@pytest.fixture
def fake(monkeypatch) -> FakeModels:
    from pycaret_server import serving

    f = FakeModels()

    def predict(self, slug, path, rows):  # noqa: ARG001
        if path in f.fail:
            raise RuntimeError("boom")
        time.sleep(f.delay.get(path, 0))
        fn = f.answer.get(path, lambda r: "?")
        return [{"index": i, "prediction": fn(r)} for i, r in enumerate(rows)], 1.0

    def input_columns(self, slug, path):  # noqa: ARG001
        return f.cols.get(path)

    monkeypatch.setattr(serving.DeploymentRegistry, "predict", predict)
    monkeypatch.setattr(serving.DeploymentRegistry, "input_columns", input_columns)
    return f


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _pipeline(w: World, name: str, path: str) -> str:
    from pycaret_server.db import Pipeline

    with _session() as db:
        p = Pipeline(workspace_id=w.ws, name=name, stored_path=path, created_by=w.ids["admin"])
        db.add(p)
        db.commit()
        return p.id


def _deployment(w: World, slug: str = "dep-a", auth: str = "workspace") -> tuple[str, str]:
    """``(deployment id, champion pipeline id)``."""
    from pycaret_server.db import Deployment

    pid = _pipeline(w, "champion", CHAMP)
    with _session() as db:
        d = Deployment(
            workspace_id=w.ws,
            pipeline_id=pid,
            endpoint_slug=slug,
            status="active",
            auth_mode=auth,
            created_by=w.ids["admin"],
        )
        db.add(d)
        db.commit()
        return d.id, pid


def _add(w: World, dep: str, path: str, who: str = "editor", **body):
    pid = _pipeline(w, f"p-{path[-9:]}", path)
    r = w.client.post(CH.format(dep=dep), json={"pipeline_id": pid, **body}, headers=w.h(who))
    return r, pid


def _predict(w: World, slug: str, x=1, who: str = "editor", headers=None, **extra):
    h = {**w.h(who), **(headers or {})}
    return w.client.post(PREDICT.format(slug=slug), json={"rows": [{"x": x}], **extra}, headers=h)


def _drain() -> None:
    from pycaret_server import challengers

    challengers.get_dispatcher().drain()


# ----------------------------------------------------------------- adding


def test_add_shadow_and_list(world: World, fake: FakeModels) -> None:
    dep, _ = _deployment(world)
    r, pid = _add(world, dep, CHALL, label="lr v2")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["mode"] == "shadow" and body["split_percent"] == 0 and body["label"] == "lr v2"
    r = world.client.get(CH.format(dep=dep), headers=world.h("viewer"))
    assert r.status_code == 200
    items = r.json()["items"]
    assert [i["pipeline_id"] for i in items] == [pid]
    assert r.json()["limits"]["challengers"] == 1


def test_schema_mismatch_is_refused_with_a_code(world: World, fake: FakeModels) -> None:
    dep, _ = _deployment(world)
    r, _ = _add(world, dep, BADCOLS)
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "challenger_schema_mismatch"
    assert r.json()["params"]["extra"] == "z"
    # A model that records no schema cannot be matched against one that does.
    fake.cols[CHALL] = None
    r, _ = _add(world, dep, CHALL)
    assert r.status_code == 422 and r.json()["code"] == "challenger_schema_mismatch"
    # Nothing was stored.
    assert world.client.get(CH.format(dep=dep), headers=world.h("editor")).json()["items"] == []


def test_same_model_and_duplicates_are_refused(world: World, fake: FakeModels) -> None:
    dep, champ = _deployment(world)
    r = world.client.post(
        CH.format(dep=dep), json={"pipeline_id": champ}, headers=world.h("editor")
    )
    assert r.status_code == 400 and r.json()["code"] == "challenger_is_the_champion"
    r, pid = _add(world, dep, CHALL)
    assert r.status_code == 201
    r = world.client.post(CH.format(dep=dep), json={"pipeline_id": pid}, headers=world.h("editor"))
    assert r.status_code == 409 and r.json()["code"] == "challenger_already_added"
    r = world.client.post(CH.format(dep=dep), json={}, headers=world.h("editor"))
    assert r.status_code == 400 and r.json()["code"] == "challenger_model_required"
    r = world.client.post(
        CH.format(dep=dep), json={"pipeline_id": pid, "mode": "bogus"}, headers=world.h("editor")
    )
    assert r.status_code == 400


# ---------------------------------------------------------------- routing


def test_split_percentages_with_a_fixed_seed(world: World, fake: FakeModels) -> None:
    from pycaret_server import challengers
    from pycaret_server.db import Deployment

    dep, _ = _deployment(world)
    r, _ = _add(world, dep, CHALL, mode="split", split_percent=30)
    assert r.status_code == 201, r.text
    r2, _ = _add(world, dep, CHALL2, mode="split", split_percent=10)
    assert r2.status_code == 201
    challengers.seed_rng(7)
    seen: Counter[str] = Counter()
    with _session() as db:
        d = db.get(Deployment, dep)
        for _ in range(8000):
            c = challengers.pick_route(db, d, None)
            seen[c.pipeline_id if c else "champion"] += 1
    shares = sorted(v / 8000 for v in seen.values())
    # 60% champion, 30% and 10% challengers, within 2 points.
    for got, want in zip(shares, [0.10, 0.30, 0.60], strict=True):
        assert abs(got - want) < 0.02, (shares, seen)
    # The same seed gives the same sequence.
    challengers.seed_rng(7)
    with _session() as db:
        d = db.get(Deployment, dep)
        again = Counter(
            (c.pipeline_id if (c := challengers.pick_route(db, d, None)) else "champion")
            for _ in range(8000)
        )
    assert again == seen


def test_a_split_answers_through_the_endpoint_and_names_the_model(
    world: World, fake: FakeModels
) -> None:
    dep, _ = _deployment(world)
    _add(world, dep, CHALL, mode="split", split_percent=100)
    r = _predict(world, "dep-a")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["predictions"][0]["prediction"] == "chall"
    assert body["model"]["role"] == "challenger"
    assert body["model"]["challenger_id"]
    # The deployment's own block says which model is the champion.
    assert world.client.get(
        f"/api/v1/deployments/{dep}", headers=world.h("editor")
    ).json()["model"]["name"] == "champion"


def test_split_is_sticky_by_routing_key(world: World, fake: FakeModels) -> None:
    dep, _ = _deployment(world)
    _add(world, dep, CHALL, mode="split", split_percent=50)
    first: dict[str, str] = {}
    for i in range(40):
        for _ in range(2):
            r = _predict(world, "dep-a", headers={"X-Routing-Key": f"cust-{i}"})
            role = r.json()["model"]["role"]
            assert first.setdefault(f"cust-{i}", role) == role
    assert set(first.values()) == {"champion", "challenger"}
    # The key may also travel in the body.
    r1 = _predict(world, "dep-a", routing_key="cust-3").json()["model"]["role"]
    assert r1 == first["cust-3"]


def test_without_a_key_requests_are_drawn_at_random(world: World, fake: FakeModels) -> None:
    dep, _ = _deployment(world)
    _add(world, dep, CHALL, mode="split", split_percent=50)
    roles = {_predict(world, "dep-a").json()["model"]["role"] for _ in range(30)}
    assert roles == {"champion", "challenger"}


def test_a_failing_challenger_never_fails_the_request(world: World, fake: FakeModels) -> None:
    from pycaret_server.db import ChallengerLog

    dep, _ = _deployment(world)
    _add(world, dep, CHALL, mode="split", split_percent=100)
    fake.fail.add(CHALL)
    r = _predict(world, "dep-a")
    assert r.status_code == 200, r.text
    assert r.json()["predictions"][0]["prediction"] == "champ"
    assert r.json()["model"]["role"] == "champion"
    with _session() as db:
        logs = db.query(ChallengerLog).all()
    assert len(logs) == 1 and logs[0].status == "error" and logs[0].served


# ----------------------------------------------------------------- shadow


def test_shadow_is_scored_off_the_request_and_never_returned(
    world: World, fake: FakeModels
) -> None:
    from pycaret_server.db import ChallengerLog

    dep, _ = _deployment(world)
    _add(world, dep, CHALL, mode="shadow")
    fake.delay[CHALL] = 0.8  # a slow challenger must not slow the caller
    t0 = time.perf_counter()
    r = _predict(world, "dep-a")
    elapsed = time.perf_counter() - t0
    assert r.status_code == 200
    assert elapsed < 0.6, elapsed
    body = r.json()
    assert body["predictions"][0]["prediction"] == "champ"
    assert body["model"]["role"] == "champion"
    assert '"chall"' not in json.dumps(body)
    _drain()
    with _session() as db:
        logs = db.query(ChallengerLog).all()
    assert len(logs) == 1 and not logs[0].served
    assert logs[0].predictions == ["chall"] and logs[0].request_id == body["request_id"]


def test_a_full_queue_drops_copies_and_counts_them(
    world: World, fake: FakeModels, monkeypatch
) -> None:
    from pycaret_server import challengers
    from pycaret_server.config import get_settings
    from pycaret_server.db import DeploymentChallenger

    monkeypatch.setenv("PYCARET_CHALLENGER_SHADOW_QUEUE_SIZE", "1")
    monkeypatch.setenv("PYCARET_CHALLENGER_SHADOW_WORKERS", "1")
    get_settings.cache_clear()
    challengers.reset_dispatcher()
    dep, _ = _deployment(world)
    _add(world, dep, CHALL, mode="shadow")
    fake.delay[CHALL] = 0.4
    for _ in range(6):
        assert _predict(world, "dep-a").status_code == 200
    _drain()
    disp = challengers.get_dispatcher()
    assert disp.dropped_total >= 1
    with _session() as db:
        stored = db.query(DeploymentChallenger).one().dropped_count
    assert stored == disp.dropped_total


def test_paused_challengers_receive_nothing(world: World, fake: FakeModels) -> None:
    from pycaret_server.db import ChallengerLog

    dep, _ = _deployment(world)
    r, _ = _add(world, dep, CHALL, mode="shadow")
    cid = r.json()["id"]
    r = world.client.patch(
        CH.format(dep=dep) + f"/{cid}", json={"mode": "paused"}, headers=world.h("editor")
    )
    assert r.status_code == 200 and r.json()["mode"] == "paused"
    _predict(world, "dep-a")
    _drain()
    with _session() as db:
        assert db.query(ChallengerLog).count() == 0


# ------------------------------------------------------------- comparison


def test_comparison_with_actuals(world: World, fake: FakeModels) -> None:
    dep, _ = _deployment(world)
    fake.answer[CHAMP] = lambda r: 0
    fake.answer[CHALL] = lambda r: r["x"] % 2
    _add(world, dep, CHALL, mode="shadow")
    records = []
    for i in range(40):
        body = _predict(world, "dep-a", x=i).json()
        records.append({"request_id": body["request_id"], "actual": i % 2})
    _drain()
    r = world.client.post(
        f"/api/v1/deployments/{dep}/actuals", json={"records": records}, headers=world.h("editor")
    )
    assert r.status_code == 200, r.text
    assert r.json()["updated"] == 40 and r.json()["not_found"] == []
    r = world.client.get(CH.format(dep=dep) + "/comparison", headers=world.h("viewer"))
    assert r.status_code == 200, r.text
    cmp = r.json()
    assert cmp["metric"] == "accuracy"
    c = cmp["challengers"][0]
    assert c["requests"] == 40 and c["error_rate"] == 0
    assert c["agreement_rate"] == pytest.approx(0.5)
    assert c["with_actuals"] == {"n": 40, "value": 1.0}
    assert c["champion_same_requests"]["value"] == pytest.approx(0.5)
    assert c["delta"] == pytest.approx(0.5) and c["enough_actuals"] is True
    assert c["challenger_same_requests"] == {"n": 40, "value": 1.0}
    assert c["verdict"] == "better" and cmp["verdict_margin"] == pytest.approx(0.01)
    assert cmp["champion"]["with_actuals"] == {"n": 40, "value": pytest.approx(0.5)}
    assert cmp["champion"]["requests"] == 40


def test_verdict_needs_the_same_requests_and_more_than_noise() -> None:
    """Audit H5: a challenger is "better" only on the same rows, by more than 1 %."""
    from pycaret_server.challengers import MIN_ACTUALS, verdict

    n = MIN_ACTUALS
    acc = {"higher_is_better": True}
    assert verdict({"n": n, "value": 0.91}, {"n": n, "value": 0.80}, **acc) == "better"
    assert verdict({"n": n, "value": 0.70}, {"n": n, "value": 0.80}, **acc) == "worse"
    # +0.005 on 0.80 is under 1 % of it: no clear difference.
    tiny = verdict({"n": n, "value": 0.805}, {"n": n, "value": 0.80}, **acc)
    assert tiny == "no_clear_difference"
    few = verdict({"n": n - 1, "value": 1.0}, {"n": n - 1, "value": 0.5}, **acc)
    assert few == "not_enough_data"
    assert verdict({"n": n, "value": None}, {"n": n, "value": 0.5}, **acc) == "not_enough_data"
    # Mean absolute error: lower is better.
    mae = {"higher_is_better": False}
    assert verdict({"n": n, "value": 9.0}, {"n": n, "value": 10.0}, **mae) == "better"
    close = verdict({"n": n, "value": 10.05}, {"n": n, "value": 10.0}, **mae)
    assert close == "no_clear_difference"


def test_actuals_validation(world: World, fake: FakeModels) -> None:
    dep, _ = _deployment(world)
    body = _predict(world, "dep-a").json()
    url = f"/api/v1/deployments/{dep}/actuals"
    r = world.client.post(url, json={"records": []}, headers=world.h("editor"))
    assert r.status_code == 400 and r.json()["code"] == "actuals_records_required"
    r = world.client.post(
        url,
        json={
            "records": [
                {"request_id": body["request_id"], "actual": "a", "index": 0},
                {"request_id": "nope", "actual": 1},
                {"request_id": body["request_id"]},
                {"request_id": body["request_id"], "actual": [1]},
            ]
        },
        headers=world.h("editor"),
    )
    assert r.status_code == 200
    assert r.json() == {"updated": 1, "not_found": ["nope"], "rejected": 2}


# -------------------------------------------------------- promote/rollback


def _dep_row(dep: str):
    from pycaret_server.db import Deployment

    with _session() as db:
        return db.get(Deployment, dep)


def test_admin_promotes_directly_and_rolls_back(world: World, fake: FakeModels) -> None:
    dep, champ = _deployment(world)
    r, new = _add(world, dep, CHALL, mode="split", split_percent=20)
    cid = r.json()["id"]
    r = world.client.post(
        CH.format(dep=dep) + f"/{cid}/promote", json={}, headers=world.h("wsadmin")
    )
    assert r.status_code == 200, r.text
    assert r.json()["promoted"] is True
    assert _dep_row(dep).pipeline_id == new
    assert _predict(world, "dep-a").json()["predictions"][0]["prediction"] == "chall"
    items = world.client.get(CH.format(dep=dep), headers=world.h("editor")).json()["items"]
    assert len(items) == 1
    old = items[0]
    assert old["former_champion"] and old["mode"] == "paused" and old["pipeline_id"] == champ
    # Rolling back is promoting the former champion again ...
    r = world.client.post(
        CH.format(dep=dep) + f"/{old['id']}/promote", json={}, headers=world.h("wsadmin")
    )
    assert r.status_code == 200 and _dep_row(dep).pipeline_id == champ
    assert _predict(world, "dep-a").json()["predictions"][0]["prediction"] == "champ"
    # ... or the existing rollback route, which accepts a model of another family.
    again = world.client.get(CH.format(dep=dep), headers=world.h("editor")).json()["items"][0]
    r = world.client.post(
        f"/api/v1/deployments/{dep}/rollback",
        json={"pipeline_id": again["pipeline_id"]},
        headers=world.h("wsadmin"),
    )
    assert r.status_code == 200, r.text
    assert _dep_row(dep).pipeline_id == new
    assert world.client.get(CH.format(dep=dep), headers=world.h("editor")).json()["items"] == []


def test_an_editor_needs_an_approval_to_promote(world: World, fake: FakeModels) -> None:
    dep, champ = _deployment(world)
    r, new = _add(world, dep, CHALL)
    cid = r.json()["id"]
    url = CH.format(dep=dep) + f"/{cid}/promote"
    r = world.client.post(url, json={"comment": "looks better"}, headers=world.h("editor"))
    assert r.status_code == 200, r.text
    assert r.json()["promoted"] is False
    approval = r.json()["approval"]["id"]
    assert _dep_row(dep).pipeline_id == champ
    r = world.client.post(url, json={}, headers=world.h("editor"))
    assert r.status_code == 409 and r.json()["code"] == "challenger_promotion_already_requested"
    # The requester cannot sign it; an admin can; then it can be executed.
    r = world.client.post(
        f"/api/v1/approvals/{approval}/approve", json={}, headers=world.h("editor")
    )
    assert r.status_code == 403
    r = world.client.post(
        f"/api/v1/approvals/{approval}/approve", json={}, headers=world.h("wsadmin")
    )
    assert r.status_code == 200 and r.json()["status"] == "approved", r.text
    r = world.client.post(
        f"/api/v1/approvals/{approval}/execute", json={}, headers=world.h("editor")
    )
    assert r.status_code == 200, r.text
    assert _dep_row(dep).pipeline_id == new


# -------------------------------------------------------------- permissions


def test_permissions(world: World, fake: FakeModels) -> None:
    dep, _ = _deployment(world)
    url = CH.format(dep=dep)
    r, _ = _add(world, dep, CHALL)
    cid = r.json()["id"]
    # Read-only members and strangers.
    pid = _pipeline(world, "other", CHALL2)
    assert (
        world.client.post(url, json={"pipeline_id": pid}, headers=world.h("wsviewer")).status_code
        == 403
    )
    assert world.client.get(url, headers=world.h("wsviewer")).status_code == 200
    for method, u in (
        ("patch", url + f"/{cid}"),
        ("delete", url + f"/{cid}"),
        ("post", url + f"/{cid}/promote"),
        ("post", f"/api/v1/deployments/{dep}/actuals"),
    ):
        r = getattr(world.client, method)(u, headers=world.h("wsviewer"), **(
            {} if method == "delete" else {"json": {"mode": "paused", "records": []}}
        ))
        assert r.status_code == 403, (method, u, r.text)
    assert world.client.get(url, headers=world.h("outsider")).status_code in (403, 404)
    assert world.client.get(url + "/comparison", headers=world.h("outsider")).status_code in (
        403,
        404,
    )
    assert world.client.get(url).status_code == 401
    # An editor may remove a challenger.
    assert world.client.delete(url + f"/{cid}", headers=world.h("editor")).status_code == 204
    assert world.client.get(url, headers=world.h("editor")).json()["items"] == []


# ------------------------------------------------------------------- limits


def _hosted(monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_LEGACY_PLANS", "true")  # the retired Free plan caps
    monkeypatch.setenv("PYCARET_ONVO_SECRET_KEY", "onvo_test_secret_key_x")
    monkeypatch.setenv("PYCARET_ONVO_PUBLISHABLE_KEY", "onvo_test_publishable_key_x")
    monkeypatch.setenv("PYCARET_ONVO_PRICE_ID_PRO", "cmpricepro0001")
    get_settings.cache_clear()
    assert get_settings().billing_enabled


def test_plan_limits(world: World, fake: FakeModels, monkeypatch) -> None:
    _hosted(monkeypatch)  # the free plan: 1 challenger, at most 20% of the traffic
    dep, _ = _deployment(world)
    r, _ = _add(world, dep, CHALL, mode="split", split_percent=25)
    assert r.status_code == 402 and r.json()["code"] == "challenger_split_limit", r.text
    assert r.json()["params"]["max"] == 20
    r, _ = _add(world, dep, CHALL, mode="split", split_percent=20)
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    r, _ = _add(world, dep, CHALL2)
    assert r.status_code == 402 and r.json()["code"] == "challenger_limit_reached"
    r = world.client.patch(
        CH.format(dep=dep) + f"/{cid}",
        json={"split_percent": 21},
        headers=world.h("editor"),
    )
    assert r.status_code == 402 and r.json()["code"] == "challenger_split_limit"
    body = world.client.get(CH.format(dep=dep), headers=world.h("editor")).json()
    assert body["limits"] == {
        "max_challengers": 1,
        "max_split_percent": 20,
        "challengers": 1,
        "split_used": 20,
    }


def test_split_total_never_passes_100(world: World, fake: FakeModels) -> None:
    dep, _ = _deployment(world)
    r, _ = _add(world, dep, CHALL, mode="split", split_percent=70)
    assert r.status_code == 201
    r, _ = _add(world, dep, CHALL2, mode="split", split_percent=40)
    assert r.status_code == 402 and r.json()["code"] == "challenger_split_limit"
    r, _ = _add(world, dep, CHALL2, mode="split", split_percent=0)
    assert r.status_code == 400
