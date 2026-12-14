"""Import of runs: a fake source server (httpx.MockTransport + hand-written JSON) and W&B files."""

from __future__ import annotations

import json
from collections.abc import Callable, Generator
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

API = "/api/v1"
PW = "supersecret-pass"
FIX = Path(__file__).parent / "fixtures" / "mlflow_protocol"
URL = "https://tracker.example.test"
TOKEN = "sekret-token-123"


def _make_client(tmp_path, monkeypatch, **env: str) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    base = {
        "PYCARET_DATABASE_URL": f"sqlite:///{db_file}",
        "PYCARET_JWT_SECRET": "test-secret-only-please",
        "PYCARET_ARTIFACT_DIR": str(tmp_path / "artifacts"),
        "PYCARET_ALLOW_PUBLIC_SIGNUP": "true",
        "PYCARET_DEMO_ENABLED": "true",
        "PYCARET_RATE_LIMIT_DEMO_IP": "0",
        "PYCARET_RATE_LIMIT_API_KEY": "0",
        "PYCARET_RATE_LIMIT_TRACKING_WRITES": "0",
        "PYCARET_RATE_LIMIT_TRACKING_RUNS": "0",
        "PYCARET_TRACKING_MAX_FILE_BYTES": "1024",
    }
    for k, v in {**base, **env}.items():
        monkeypatch.setenv(k, v)
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _record):  # noqa: ANN001
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    sess_mod.engine = engine
    sess_mod.session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(engine)
    try:
        with TestClient(create_app()) as c:
            yield c
    finally:
        get_settings.cache_clear()


@pytest.fixture
def make(tmp_path, monkeypatch) -> Callable[..., TestClient]:
    gens: list[Generator[TestClient]] = []

    def build(**env: str) -> TestClient:
        gen = _make_client(tmp_path, monkeypatch, **env)
        gens.append(gen)
        return next(gen)

    yield build
    for g in gens:
        g.close()


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class World:
    def __init__(self, client: TestClient) -> None:
        self.c = client
        r = client.post(
            f"{API}/setup/bootstrap",
            json={"email": "admin@example.com", "password": PW, "workspace_name": "ws"},
        )
        assert r.status_code == 201, r.text
        self.admin = _h(r.json()["access_token"])
        self.ws = client.get(f"{API}/workspaces", headers=self.admin).json()[0]["id"]
        r = client.post(f"{API}/workspaces/{self.ws}/projects", json={"name": "proj"}, headers=self.admin)
        assert r.status_code == 201, r.text
        self.project = r.json()["id"]
        self.base = f"{API}/workspaces/{self.ws}/tracking/imports"

    def user(self, email: str, role: str = "member") -> dict[str, str]:
        r = self.c.post(f"{API}/auth/signup", json={"email": email, "password": PW, "accept_terms": True})
        assert r.status_code in (200, 201), r.text
        h = _h(r.json()["access_token"])
        uid = self.c.get(f"{API}/auth/me", headers=h).json()["id"]
        r = self.c.post(
            f"{API}/workspaces/{self.ws}/members",
            json={"user_id": uid, "email": email, "role": role},
            headers=self.admin,
        )
        assert r.status_code in (200, 201), r.text
        return h

    def server(self, h=None, **body):  # noqa: ANN201
        payload = {"url": URL, "project_id": self.project, "max_runs": 100, **body}
        return self.c.post(f"{self.base}/mlflow", json=payload, headers=h or self.admin)

    def search(self) -> list[dict]:
        r = self.c.post(
            f"{API}/tracking/runs/search",
            json={"project_id": self.project, "include": ["params", "tags", "metrics"], "max_results": 100},
            headers=self.admin,
        )
        assert r.status_code == 200, r.text
        return r.json()["runs"]


def _fx(name: str) -> dict:
    return json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))


ARTIFACT_BYTES = {
    "notes.txt": b"hello notes\n",
    "plots/curve.csv": b"x,y\n1,2\n",
    "huge.bin": b"h" * 5000,
    "unknown.bin": b"u" * 3000,
}


class Fake:
    """A hand-written source server. ``calls`` records (method, path, params, authorization)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict, str | None]] = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        params = dict(req.url.params)
        self.calls.append((req.method, req.url.path, params, req.headers.get("authorization")))
        p = req.url.path
        if p.endswith("/experiments/search"):
            return httpx.Response(200, json=_fx("import_experiments"))
        if p.endswith("/runs/search"):
            body = json.loads(req.content)
            return httpx.Response(200, json=_fx(f"import_runs_{body['experiment_ids'][0]}"))
        if p.endswith("/metrics/get-history"):
            run, key = params["run_id"], params["metric_key"]
            if run == "r-parent" and key == "loss":
                name = "import_history_r-parent_loss_2" if params.get("page_token") == "t2" else "import_history_r-parent_loss_1"
                return httpx.Response(200, json=_fx(name))
            if run == "r-parent" and key == "acc":
                return httpx.Response(200, json=_fx("import_history_r-parent_acc"))
            return httpx.Response(200, json={"metrics": []})
        if p.endswith("/artifacts/list"):
            if params.get("run_id") != "r-parent":
                return httpx.Response(200, json={"files": []})
            return httpx.Response(200, json=_fx("import_artifacts_plots" if params.get("path") == "plots" else "import_artifacts_root"))
        if p == "/get-artifact":
            return httpx.Response(200, content=ARTIFACT_BYTES[params["path"]])
        if p.endswith("/registered-models/search"):
            return httpx.Response(200, json=_fx("import_registered_models"))
        if p.endswith("/model-versions/search"):
            return httpx.Response(200, json=_fx("import_model_versions"))
        return httpx.Response(404, json={"error_code": "RESOURCE_DOES_NOT_EXIST"})


@pytest.fixture
def fake(monkeypatch) -> Fake:
    from pycaret_server.security import egress
    from pycaret_server.tracking import importer

    f = Fake()
    monkeypatch.setattr(importer, "RUN_INLINE", True)
    monkeypatch.setattr(
        importer,
        "client_factory",
        lambda timeout: httpx.Client(transport=httpx.MockTransport(f.handler), timeout=timeout),
    )
    # Names resolve to a public address, so no real DNS is needed.
    monkeypatch.setattr(egress, "_getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0))])
    return f


@pytest.fixture
def w(make, fake) -> World:  # noqa: ARG001
    return World(make())


# ----------------------------------------------------------------- protocol import


def test_import_two_experiments_with_nested_runs(w: World, fake: Fake) -> None:
    r = w.server(token=TOKEN)
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["kind"] == "mlflow" and job["status"] == "succeeded", job
    assert job["source"] == URL
    c = job["counts"]
    assert (c["experiments"], c["runs"], c["failed"]) == (2, 3, 0)
    # loss: 3 history points (two pages), acc: 2 points, child loss: 1 point, solo: none
    assert c["metrics"] == 3 + 2 + 1
    assert c["params"] == 2 + 1 + 1

    runs = {x["name"]: x for x in w.search()}
    assert set(runs) == {"sweep", "fold-1", "solo"}
    parent, child, solo = runs["sweep"], runs["fold-1"], runs["solo"]
    assert parent["status"] == "succeeded" and child["status"] == "failed"
    assert solo["status"] == "failed"  # still running at the source
    assert child["parent_run_id"] == parent["id"]
    assert parent["params"]["lr"] == "0.01"
    assert parent["tags"]["team"] == "ml"
    assert "mlflow.runName" not in parent["tags"]
    assert parent["metrics"]["loss"] == pytest.approx(0.2)

    full = w.c.get(f"{API}/tracking/runs/{parent['id']}", headers=w.admin).json()
    assert full["notes"] == "best sweep so far"
    assert full["children"] == 1
    hist = w.c.get(f"{API}/tracking/runs/{parent['id']}/metrics", params={"key": "loss"}, headers=w.admin).json()
    pts = hist["metrics"]["loss"]
    assert [p["step"] for p in pts] == [0, 1, 2]
    assert pts[0]["timestamp"] == 1700000001000 and pts[0]["value"] == pytest.approx(0.9)
    assert full["started_at"].startswith("2023-11-14T22:13:20")

    solo_full = w.c.get(f"{API}/tracking/runs/{solo['id']}", headers=w.admin).json()
    assert "had not finished" in solo_full["notes"]
    assert solo_full["inputs"][0]["name"] == "customers"
    assert solo_full["inputs"][0]["dataset_id"] is None and solo_full["inputs"][0]["context"] == "training"

    sent = {a for *_x, a in fake.calls}
    assert sent == {f"Bearer {TOKEN}"}


def test_the_token_is_never_stored(w: World, fake: Fake) -> None:  # noqa: ARG001
    from pycaret_server.db import TrackingImport
    from pycaret_server.db import session as sess_mod

    job = w.server(token=TOKEN, username="bob", password="pw-9876").json()
    assert TOKEN not in json.dumps(job, default=str)
    listing = w.c.get(w.base, headers=w.admin).json()
    one = w.c.get(f"{API}/tracking/imports/{job['id']}", headers=w.admin).json()
    assert TOKEN not in json.dumps([listing, one], default=str)
    with sess_mod.session_factory() as db:
        for row in db.scalars(select(TrackingImport)):
            dump = json.dumps(
                [row.source, row.options, row.counts, row.error, row.kind, row.status], default=str
            )
            assert TOKEN not in dump and "pw-9876" not in dump
    assert "options" in job and "token" not in job["options"]


def test_a_same_name_experiment_is_reused(w: World) -> None:
    r = w.c.post(f"{API}/tracking/experiments", json={"project_id": w.project, "name": "alpha"}, headers=w.admin)
    eid = r.json()["id"]
    assert w.server().json()["status"] == "succeeded"
    exps = w.c.get(f"{API}/tracking/projects/{w.project}/experiments", headers=w.admin).json()
    assert sorted(e["name"] for e in exps) == ["alpha", "beta"]
    alpha = next(e for e in exps if e["name"] == "alpha")
    assert alpha["id"] == eid and alpha["runs"] == 2


def test_experiment_names_filter(w: World) -> None:
    job = w.server(experiment_names=["beta"]).json()
    assert job["counts"]["experiments"] == 1 and job["counts"]["runs"] == 1


def test_artifacts_with_one_file_over_the_cap_skipped(w: World) -> None:
    job = w.server(include_artifacts=True).json()
    assert job["status"] == "succeeded", job
    c = job["counts"]
    assert c["files"] == 2 and c["skipped"] == 2  # huge.bin (listed size) and unknown.bin (streamed)
    assert c["artifact_bytes"] == len(ARTIFACT_BYTES["notes.txt"]) + len(ARTIFACT_BYTES["plots/curve.csv"])
    parent = next(x for x in w.search() if x["name"] == "sweep")
    files = w.c.get(f"{API}/tracking/runs/{parent['id']}/files", headers=w.admin).json()
    assert sorted(f["name"] for f in files) == ["notes.txt", "plots/curve.csv"]
    dl = w.c.get(f"{API}/tracking/runs/{parent['id']}/files/notes.txt", headers=w.admin)
    assert dl.content == ARTIFACT_BYTES["notes.txt"]


def test_no_artifacts_unless_asked(w: World, fake: Fake) -> None:
    w.server()
    assert not [p for _m, p, _q, _a in fake.calls if "artifacts" in p or p == "/get-artifact"]


def test_models_are_recorded_and_never_deployable(w: World) -> None:
    from pycaret_server.db import RegisteredModel, RegisteredModelVersion
    from pycaret_server.db import session as sess_mod

    job = w.server(include_models=True).json()
    assert job["status"] == "succeeded", job
    assert job["counts"]["models"] == 2
    with sess_mod.session_factory() as db:
        rm = db.scalar(select(RegisteredModel).where(RegisteredModel.name == "churn-model"))
        assert rm is not None
        versions = list(
            db.scalars(
                select(RegisteredModelVersion)
                .where(RegisteredModelVersion.registered_model_id == rm.id)
                .order_by(RegisteredModelVersion.version)
            )
        )
        assert len(versions) == 2
        assert all(v.deployable is False for v in versions)
        assert all(v.stored_path.startswith("tracking-model:") for v in versions)
        assert "mlflow-artifacts:/1/r-parent/artifacts/model" in (versions[0].source or "")
        assert versions[0].run_id is not None  # linked to the imported run
        assert versions[1].run_id is None


def test_models_follow_the_experiment_filter(w: World) -> None:
    job = w.server(include_models=True, experiment_names=["alpha"]).json()
    assert job["counts"]["models"] == 1  # version 2 belongs to a run that was not imported


def test_max_runs_stops_with_partial(w: World) -> None:
    job = w.server(max_runs=2).json()
    assert job["status"] == "partial", job
    assert job["counts"]["runs"] == 2
    assert "limit of 2 runs" in (job["error"] or "")
    assert len(w.search()) == 2


def test_exactly_max_runs_is_not_partial(w: World) -> None:
    job = w.server(max_runs=3).json()
    assert job["status"] == "succeeded" and job["counts"]["runs"] == 3


def test_the_server_cap_applies(make, fake) -> None:  # noqa: ARG001
    w = World(make(PYCARET_TRACKING_IMPORT_MAX_RUNS="1"))
    job = w.server(max_runs=50).json()
    assert job["status"] == "partial" and job["counts"]["runs"] == 1


def test_a_workspace_run_limit_stops_with_partial(make, fake) -> None:  # noqa: ARG001
    w = World(make(PYCARET_TRACKING_MAX_RUNS_PER_WORKSPACE="2"))
    job = w.server().json()
    assert job["status"] == "partial" and job["counts"]["runs"] == 2


def test_per_day_limit(make, fake) -> None:  # noqa: ARG001
    w = World(make(PYCARET_TRACKING_MAX_IMPORTS_PER_DAY="1"))
    assert w.server().status_code == 201
    r = w.server()
    assert r.status_code == 429 and r.json()["code"] == "tracking_import_limit_per_day"


def test_evaluation_cap_of_five_imports_a_day(make, fake, monkeypatch) -> None:
    from pycaret_server.billing import plans

    # The usage item is listed only when the hosted limits apply (billing_enabled).
    w = World(make(PYCARET_EVALUATION_MODE="true"))
    from pycaret_server.config import PlanLimits

    limits = PlanLimits(max_tracking_imports_per_day=2)
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, ws: ("evaluation", limits))
    assert w.server().status_code == 201
    assert w.server().status_code == 201
    r = w.server()
    assert r.status_code == 429 and r.json()["code"] == "tracking_import_limit_per_day"
    assert r.json()["params"]["max"] == 2
    assert "2" in r.json()["detail"]
    usage = w.c.get(f"{API}/workspaces/{w.ws}/billing", headers=w.admin).json()["usage"]
    item = next(u for u in usage if u["key"] == "tracking_imports")
    assert item["current"] == 2 and item["max"] == 2


def test_evaluation_import_cap_default_is_five() -> None:
    from pycaret_server.config import DEFAULT_PLAN_LIMITS

    assert DEFAULT_PLAN_LIMITS["evaluation"]["max_tracking_imports_per_day"] == 5


def test_without_an_evaluation_limit_the_install_setting_rules(w: World) -> None:
    # No PlanLimits override: the per-day install setting (20) is the only cap.
    for _ in range(3):
        assert w.server().status_code == 201


def test_an_unreachable_or_refusing_source_fails_the_job(w: World, monkeypatch) -> None:
    from pycaret_server.tracking import importer

    def deny(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "nope secret detail"})

    monkeypatch.setattr(
        importer, "client_factory", lambda timeout: httpx.Client(transport=httpx.MockTransport(deny), timeout=timeout)
    )
    job = w.server(token="x").json()
    assert job["status"] == "failed"
    assert "refused the credentials" in job["error"] and "secret detail" not in job["error"]


def test_a_redirect_is_not_followed(w: World, monkeypatch) -> None:
    from pycaret_server.tracking import importer

    def redirect(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://127.0.0.1/x"})

    monkeypatch.setattr(
        importer, "client_factory", lambda timeout: httpx.Client(transport=httpx.MockTransport(redirect), timeout=timeout)
    )
    job = w.server().json()
    assert job["status"] == "failed" and "redirect" in job["error"]


def test_not_a_tracking_server(w: World, monkeypatch) -> None:
    from pycaret_server.tracking import importer

    def html(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>hi</html>")

    monkeypatch.setattr(
        importer, "client_factory", lambda timeout: httpx.Client(transport=httpx.MockTransport(html), timeout=timeout)
    )
    assert w.server().json()["status"] == "failed"


def test_one_job_at_a_time(w: World) -> None:
    from pycaret_server.db import TrackingImport
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        uid = db.scalar(select(TrackingImport.created_by)) or w.c.get(f"{API}/auth/me", headers=w.admin).json()["id"]
        db.add(TrackingImport(workspace_id=w.ws, project_id=w.project, kind="mlflow", source=URL, status="running", created_by=uid))
        db.commit()
    r = w.server()
    assert r.status_code == 409 and r.json()["code"] == "tracking_import_busy"


# ------------------------------------------------------------------------- SSRF


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1:5000", "https://10.1.2.3", "http://169.254.169.254/latest", "http://localhost:5000", "http://[::1]:5000"],
)
def test_private_addresses_are_refused(w: World, url: str, fake: Fake) -> None:
    r = w.server(url=url)
    assert r.status_code == 422 and r.json()["code"] == "tracking_import_url_blocked", r.text
    assert not fake.calls
    assert w.c.get(w.base, headers=w.admin).json() == []


def test_allow_private_opens_internal_but_not_metadata(make, fake) -> None:  # noqa: ARG001
    w = World(make(PYCARET_TRACKING_IMPORT_ALLOW_PRIVATE="true"))
    r = w.server(url="http://127.0.0.1:5000")
    assert r.status_code == 201 and r.json()["status"] == "succeeded", r.text
    r = w.server(url="http://10.0.0.7")
    assert r.status_code == 201
    r = w.server(url="http://169.254.169.254/latest")
    assert r.status_code == 422 and r.json()["code"] == "tracking_import_url_blocked"


@pytest.mark.parametrize(
    "url",
    ["ftp://tracker.example.test", "file:///etc/passwd", "tracker.example.test", "https://user:pw@tracker.example.test", "https://"],
)
def test_bad_urls_are_refused(w: World, url: str) -> None:
    r = w.server(url=url)
    assert r.status_code == 422 and r.json()["code"] == "tracking_import_url_invalid", r.text


def test_the_shown_source_has_no_credentials_or_query(w: World) -> None:
    job = w.server(url=f"{URL}/mlflow/?token=abc#frag").json()
    assert job["source"] == f"{URL}/mlflow"


def test_a_name_that_resolves_to_a_private_address_is_refused(w: World, monkeypatch) -> None:
    from pycaret_server.security import egress

    monkeypatch.setattr(egress, "_getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("10.0.0.9", 0))])
    r = w.server(url="https://rebind.example.test")
    assert r.status_code == 422 and r.json()["code"] == "tracking_import_url_blocked"


# ------------------------------------------------------------------ access


def test_viewers_cannot_import_and_strangers_see_nothing(w: World) -> None:
    viewer = w.user("viewer@example.com", role="viewer")
    assert w.server(h=viewer).status_code == 403
    assert w.c.get(w.base, headers=viewer).status_code == 200
    job = w.server().json()
    assert w.c.get(f"{API}/tracking/imports/{job['id']}", headers=viewer).status_code == 200
    r = w.c.post(f"{API}/auth/signup", json={"email": "out@example.com", "password": PW, "accept_terms": True})
    stranger = _h(r.json()["access_token"])
    assert w.c.get(f"{API}/tracking/imports/{job['id']}", headers=stranger).status_code == 404
    assert w.c.get(w.base, headers=stranger).status_code == 403
    assert w.server(h=stranger).status_code in (403, 404)


def test_a_project_of_another_workspace_is_refused(w: World) -> None:
    r = w.c.post(f"{API}/auth/signup", json={"email": "other@example.com", "password": PW, "accept_terms": True})
    other = _h(r.json()["access_token"])
    ws2 = w.c.get(f"{API}/workspaces", headers=other).json()[0]["id"]
    p2 = w.c.post(f"{API}/workspaces/{ws2}/projects", json={"name": "p2"}, headers=other).json()["id"]
    r = w.c.post(f"{w.base}/mlflow", json={"url": URL, "project_id": p2, "max_runs": 5}, headers=w.admin)
    assert r.status_code in (403, 404)


def test_a_logging_key_cannot_import(w: World) -> None:
    r = w.c.post(f"{API}/auth/api-keys", json={"name": "k", "scopes": ["track"]}, headers=w.admin)
    key = {"X-API-Key": r.json()["token"]}
    assert w.server(h=key).status_code == 403


def test_demo_accounts_are_blocked(make, fake) -> None:  # noqa: ARG001
    c = make()
    r = c.post(f"{API}/auth/demo", json={"accept_terms": True})
    assert r.status_code == 201, r.text
    h = _h(r.json()["access_token"])
    ws = c.get(f"{API}/workspaces", headers=h).json()[0]["id"]
    project = c.get(f"{API}/workspaces/{ws}/projects", headers=h).json()[0]["id"]
    r = c.post(f"{API}/workspaces/{ws}/tracking/imports/mlflow", json={"url": URL, "project_id": project}, headers=h)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "demo_restricted"
    r = c.post(
        f"{API}/workspaces/{ws}/tracking/imports/wandb",
        data={"project_id": project},
        files={"runs_csv": ("runs.csv", b"Name\nr1\n", "text/csv")},
        headers=h,
    )
    assert r.status_code == 403


def test_the_listing_is_newest_first_and_bounded(w: World) -> None:
    ids = [w.server(experiment_names=["beta"]).json()["id"] for _ in range(3)]
    listing = w.c.get(w.base, headers=w.admin).json()
    assert [j["id"] for j in listing] == ids[::-1]
    assert w.c.get(f"{API}/tracking/imports/nope", headers=w.admin).status_code == 404


# -------------------------------------------------------------------------- W&B

RUNS_CSV = (
    "Name,State,Created,Runtime,Notes,Tags,User,lr,optimizer,val_acc,loss\n"
    "alpha-1,finished,2024-03-01T10:00:00Z,120,first try,\"a,b\",ann,0.01,adam,0.91,0.30\n"
    "alpha-2,crashed,2024-03-01T11:00:00Z,30,,,ann,0.1,sgd,0.50,\n"
    "alpha-3,running,2024-03-01T12:00:00Z,5,,,ann,0.1,sgd,,\n"
    "alpha-4,killed,2024-03-01T13:00:00Z,5,,,ann,0.2,sgd,0.2,0.9\n"
)


def _wandb(w: World, csv: bytes | None, hist: list[tuple[str, bytes]] | None = None, h=None):  # noqa: ANN202
    files: list = []
    if csv is not None:
        files.append(("runs_csv", ("runs.csv", csv, "text/csv")))
    for name, data in hist or []:
        files.append(("history", (name, data, "application/json")))
    return w.c.post(f"{w.base}/wandb", data={"project_id": w.project}, files=files or None, headers=h or w.admin)


def test_wandb_csv_and_history(w: World) -> None:
    hist = json.dumps(
        [
            {"_step": 0, "_timestamp": 1709287200.5, "loss": 1.0, "note": "text"},
            {"_step": 1, "_timestamp": 1709287260.5, "loss": 0.5, "acc": 0.6},
        ]
    ).encode()
    r = _wandb(w, RUNS_CSV.encode(), [("alpha-1.json", hist)])
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["kind"] == "wandb" and job["status"] == "succeeded", job
    assert job["source"] == "runs.csv, alpha-1.json"
    assert job["counts"]["runs"] == 4
    runs = {x["name"]: x for x in w.search()}
    assert set(runs) == {"alpha-1", "alpha-2", "alpha-3", "alpha-4"}
    a1 = runs["alpha-1"]
    assert a1["status"] == "succeeded" and runs["alpha-2"]["status"] == "failed"
    assert runs["alpha-3"]["status"] == "failed" and runs["alpha-4"]["status"] == "cancelled"
    # numeric columns are metrics, the others params; empty cells are skipped
    assert a1["params"] == {"optimizer": "adam"}
    assert set(a1["metrics"]) >= {"lr", "val_acc", "loss", "acc"}
    assert a1["tags"]["wandb.tags"] == "a,b" and a1["tags"]["wandb.user"] == "ann"
    assert "val_acc" not in runs["alpha-3"]["metrics"]
    full = w.c.get(f"{API}/tracking/runs/{a1['id']}", headers=w.admin).json()
    assert full["notes"] == "first try"
    assert full["started_at"].startswith("2024-03-01T10:00:00")
    pts = w.c.get(f"{API}/tracking/runs/{a1['id']}/metrics", params={"key": "loss"}, headers=w.admin).json()["metrics"]["loss"]
    assert [p["step"] for p in pts] == [0, 0, 1]  # summary point at 0, then the history rows
    assert 1709287200500 in [p["timestamp"] for p in pts]


def test_wandb_history_alone_with_json_lines_and_run_field(w: World) -> None:
    lines = (
        b'{"_step": 0, "run": "x1", "loss": 2.0}\n'
        b'{"_step": 1, "run": "x1", "loss": 1.0}\n'
        b'{"_step": 0, "run": "x2", "loss": 3.0}\n'
    )
    job = _wandb(w, None, [("anything.jsonl", lines)]).json()
    assert job["status"] == "succeeded" and job["counts"]["runs"] == 2
    assert {x["name"] for x in w.search()} == {"x1", "x2"}


def test_wandb_history_named_by_file(w: World) -> None:
    data = json.dumps({"history": [{"_step": 3, "loss": 0.1}]}).encode()
    job = _wandb(w, None, [("my-run.json", data)]).json()
    assert job["counts"]["runs"] == 1 and w.search()[0]["name"] == "my-run"


def test_wandb_max_runs_partial(make, fake) -> None:  # noqa: ARG001
    w = World(make(PYCARET_TRACKING_IMPORT_MAX_RUNS="2"))
    job = _wandb(w, RUNS_CSV.encode()).json()
    assert job["status"] == "partial" and job["counts"]["runs"] == 2


def _code(r) -> str:
    return r.json()["code"]


def test_bad_files_are_coded_errors(w: World) -> None:
    r = _wandb(w, None)
    assert r.status_code == 422 and _code(r) == "tracking_import_files_required"
    r = _wandb(w, b"state,lr\nfinished,1\n")
    assert r.status_code == 422 and _code(r) == "tracking_import_csv_invalid"
    r = _wandb(w, b"\xff\xfe\x00bad")
    assert r.status_code == 422 and _code(r) == "tracking_import_csv_invalid"
    r = _wandb(w, b"")
    assert r.status_code == 422 and _code(r) == "tracking_import_csv_invalid"
    r = _wandb(w, b"Name,lr\n")
    assert r.status_code == 422 and _code(r) == "tracking_import_csv_invalid"
    r = _wandb(w, None, [("h.json", b"not json at all")])
    assert r.status_code == 422 and _code(r) == "tracking_import_history_invalid"
    r = _wandb(w, None, [("h.json", b"[1, 2, 3]")])
    assert r.status_code == 422 and _code(r) == "tracking_import_history_invalid"
    r = _wandb(w, None, [("h.json", b'[{"_step": 0, "note": "x"}]')])
    assert r.status_code == 422 and _code(r) == "tracking_import_history_invalid"
    assert w.c.get(w.base, headers=w.admin).json() == []


def test_upload_size_cap(make, fake) -> None:  # noqa: ARG001
    w = World(make(PYCARET_TRACKING_IMPORT_UPLOAD_BYTES="1024"))
    big = b"Name,lr\n" + b"r,1\n" * 1000
    r = _wandb(w, big)
    assert r.status_code == 413 and _code(r) == "tracking_import_file_too_large"


def test_wandb_roles(w: World) -> None:
    viewer = w.user("v@example.com", role="viewer")
    assert _wandb(w, RUNS_CSV.encode(), h=viewer).status_code == 403


# ------------------------------------------------------------------ unit: parsers


def test_csv_heuristic_unit() -> None:
    from pycaret_server.tracking import import_wandb as iw

    runs = iw.parse_runs_csv(b"Name,x,y,flag\nr,1,abc,True\nr,2.5,,False\n", max_rows=10)
    assert [r.name for r in runs] == ["r", "r (2)"]
    assert runs[0].summary == {"x": 1.0} and runs[0].params == {"y": "abc", "flag": "True"}
    assert runs[1].summary == {"x": 2.5} and runs[1].params == {"flag": "False"}
    # a column with any non-number is a param everywhere
    runs = iw.parse_runs_csv(b"Name,v\na,1\nb,n/a\n", max_rows=10)
    assert runs[0].params == {"v": "1"} and not runs[0].summary
    # nan and inf are not numbers
    assert iw.number("nan") is None and iw.number("inf") is None and iw.number(True) is None
    assert iw.number(" 3 ") == 3.0


def test_the_source_url_helper_strips_known_suffix(w: World, monkeypatch) -> None:  # noqa: ARG001
    from pycaret_server.security import egress
    from pycaret_server.tracking import importer

    monkeypatch.setattr(egress, "_getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0))])
    base, shown = importer.clean_source_url("https://tracker.example.test/prefix/api/2.0/mlflow/")
    assert base == shown == "https://tracker.example.test/prefix"
