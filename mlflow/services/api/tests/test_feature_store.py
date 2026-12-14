"""Feature store: definitions, point-in-time joins, online store, lookups, roles, limits."""

from __future__ import annotations

import uuid

import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401

API = "/api/v1"
MONTHS = ["2026-01-01", "2026-02-01", "2026-03-01"]


@pytest.fixture
def w(client) -> World:  # noqa: F811
    return make_world(client)


def _features_table(n: int = 40) -> pd.DataFrame:
    """Monthly snapshots per customer: orders_90d = month number * 10 + customer number."""
    rows = []
    for m, day in enumerate(MONTHS, start=1):
        for i in range(n):
            rows.append(
                {
                    "customer_id": f"C{i}",
                    "as_of": day,
                    "orders_90d": m * 10 + i,
                    "spend_90d": float(m * 100 + i),
                    "segment": "gold" if i % 2 else "silver",
                }
            )
    return pd.DataFrame(rows)


def _labels() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "client": ["C1", "C2", "C3", "C4", "C99"],
            "label_time": ["2026-02-15", "2026-01-01", "2025-12-01", "2026-03-20", "2026-03-20"],
            "churned": [0, 1, 0, 1, 0],
        }
    )


def _upload(w: World, df: pd.DataFrame, name: str) -> str:
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/data-sources/upload",
        files={"file": (f"{name}.csv", df.to_csv(index=False).encode(), "text/csv")},
        data={"name": name},
        headers=w.h("admin"),
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _create(w: World, ds: str, who: str = "admin", **over):
    body = {
        "name": "customer_stats",
        "description": "Orders and spend per customer",
        "tags": ["sales"],
        "data_source_id": ds,
        "entity_keys": ["customer_id"],
        "timestamp_column": "as_of",
        "features": [
            {"name": "orders_90d", "description": "Orders in the last 90 days"},
            {"name": "spend_90d"},
        ],
        **over,
    }
    return w.client.post(f"{API}/workspaces/{w.ws}/feature-views", json=body, headers=w.h(who))


# ---------------------------------------------------------------- offline join (unit)


def test_point_in_time_join_never_uses_future_values():
    from pycaret_server.featstore.offline import ViewInput, point_in_time_join

    feats = _features_table(5)
    view = ViewInput(
        view_id="v1",
        name="customer_stats",
        entity_keys=["customer_id"],
        timestamp_column="as_of",
        ttl_seconds=None,
        frame=feats,
        features=["orders_90d"],
    )
    res = point_in_time_join(
        _labels(), key_map={"customer_id": "client"}, label_time_column="label_time", views=[view]
    )
    got = res.frame["orders_90d"].tolist()
    # C1 on Feb 15 sees the Feb 1 snapshot (21), never March (31).
    assert got[0] == 21
    # C2 exactly on Jan 1 sees the Jan 1 snapshot (same instant counts).
    assert got[1] == 12
    # C3 before any snapshot, C99 unknown: no value.
    assert pd.isna(got[2]) and pd.isna(got[4])
    assert got[3] == 34
    assert res.matched["v1"] == 3

    # A 10-day lookback drops the 14-day-old February value of C1.
    view.ttl_seconds = 10 * 86400
    res = point_in_time_join(
        _labels(), key_map={"customer_id": "client"}, label_time_column="label_time", views=[view]
    )
    assert pd.isna(res.frame["orders_90d"].tolist()[0])
    assert res.frame["orders_90d"].tolist()[1] == 12


def test_static_view_and_name_clashes():
    from pycaret_server.featstore.offline import ViewInput, point_in_time_join

    labels = pd.DataFrame({"customer_id": [1, 2, 3], "segment": ["x", "y", "z"]})
    static = pd.DataFrame({"customer_id": ["1", "2", "2"], "segment": ["a", "b", "c"], "age": [30, 40, 41]})
    view = ViewInput("v", "profile", ["customer_id"], None, None, static, ["segment", "age"])
    res = point_in_time_join(labels, key_map={}, label_time_column=None, views=[view])
    # "1" (text) and 1 (number) are the same key; the last row of a key wins.
    assert res.frame["age"].tolist()[:2] == [30, 41]
    assert res.frame["profile__segment"].tolist()[:2] == ["a", "c"]
    assert res.renamed["v"] == {"segment": "profile__segment"}
    assert pd.isna(res.frame["age"].tolist()[2])


def test_entity_key_is_canonical():
    from pycaret_server.featstore.definition import entity_key

    assert entity_key([7]) == entity_key([7.0]) == entity_key(["7"]) == entity_key([np.int64(7)])
    assert entity_key([None]) is None and entity_key([float("nan")]) is None
    assert entity_key(["a", 1]) == '["a","1"]'


# ------------------------------------------------------------------------ API


def test_create_search_materialize_and_read_online(w):
    ds = _upload(w, _features_table(), "customer_features")
    r = _create(w, ds, materialize=True)
    assert r.status_code == 201, r.text
    fv = r.json()
    assert fv["version"] == 1 and fv["entity_keys"] == ["customer_id"]
    assert [f["name"] for f in fv["features"]] == ["orders_90d", "spend_90d"]
    assert fv["features"][0]["dtype"] == "int" and fv["features"][1]["dtype"] == "float"
    assert fv["materialization"]["status"] == "ok"
    assert fv["materialization"]["rows_read"] == 120 and fv["materialization"]["rows_written"] == 40
    assert fv["freshness"]["state"] == "fresh" and fv["online_row_count"] == 40
    assert fv["freshness"]["newest_event_at"].startswith("2026-03-01")

    # Catalogue + search (by feature description) as a read-only member.
    lst = w.client.get(
        f"{API}/workspaces/{w.ws}/feature-views", params={"q": "90 days"}, headers=w.h("wsviewer")
    )
    assert [v["id"] for v in lst.json()["items"]] == [fv["id"]]
    none = w.client.get(f"{API}/workspaces/{w.ws}/feature-views?q=zzz", headers=w.h("admin"))
    assert none.json()["items"] == []
    assert w.client.get(f"{API}/workspaces/{w.ws}/feature-views?tag=sales", headers=w.h("admin")).json()["items"]

    online = w.client.post(
        f"{API}/feature-views/{fv['id']}/online",
        json={"entities": [{"customer_id": "C5"}, {"customer_id": "nobody"}, {"other": 1}]},
        headers=w.h("wsviewer"),
    )
    assert online.status_code == 200, online.text
    res = online.json()["results"]
    assert res[0]["status"] == "found" and res[0]["values"] == {"orders_90d": 35, "spend_90d": 305.0}
    assert res[1]["status"] == "missing" and res[2]["status"] == "no_key"

    stats = w.client.get(f"{API}/feature-views/{fv['id']}/stats", headers=w.h("admin")).json()
    orders = stats["stats"]["features"]["orders_90d"]
    assert orders["kind"] == "numeric" and orders["min"] == 30 and orders["max"] == 69
    assert stats["drift"] is None and stats["baseline_values"]["orders_90d"] == 40

    runs = w.client.get(f"{API}/feature-views/{fv['id']}/materializations", headers=w.h("admin")).json()
    assert [x["status"] for x in runs["items"]] == ["ok"]


def test_lookback_expires_online_values(w):
    ds = _upload(w, _features_table(), "customer_features")
    fv = _create(w, ds, ttl_seconds=86400, materialize=True).json()
    res = w.client.post(
        f"{API}/feature-views/{fv['id']}/online", json={"entities": [{"customer_id": "C1"}]}, headers=w.h("admin")
    ).json()["results"]
    # The newest value is from March 2026, older than one day: not served.
    assert res[0]["status"] == "expired" and res[0]["values"] is None


def test_definition_change_makes_a_new_version_and_drift_is_measured(w):
    ds = _upload(w, _features_table(), "customer_features")
    v1 = _create(w, ds, materialize=True).json()
    # Metadata only: same version.
    same = w.client.patch(f"{API}/feature-views/{v1['id']}", json={"description": "x"}, headers=w.h("admin"))
    assert same.status_code == 200 and same.json()["version"] == 1 and same.json()["description"] == "x"
    # New feature list: version 2, the old one stays and is no longer the latest.
    v2 = w.client.patch(
        f"{API}/feature-views/{v1['id']}",
        json={"features": [{"name": "orders_90d"}, {"name": "spend_90d"}, {"name": "segment"}]},
        headers=w.h("admin"),
    )
    assert v2.status_code == 200, v2.text
    assert v2.json()["version"] == 2 and v2.json()["features"][2]["dtype"] == "string"
    old = w.client.get(f"{API}/feature-views/{v1['id']}", headers=w.h("admin")).json()
    assert old["is_latest"] is False and old["online_row_count"] == 40
    versions = w.client.get(f"{API}/feature-views/{v1['id']}/versions", headers=w.h("admin")).json()["items"]
    assert [v["version"] for v in versions] == [2, 1]
    stale = w.client.patch(f"{API}/feature-views/{v1['id']}", json={"ttl_seconds": 3600}, headers=w.h("admin"))
    assert stale.status_code == 409 and stale.json()["code"] == "featstore_not_latest"
    lst = w.client.get(f"{API}/workspaces/{w.ws}/feature-views", headers=w.h("admin")).json()["items"]
    assert [v["version"] for v in lst] == [2]

    # Drift: the first refresh is the baseline; shifted values drift.
    vid = v2.json()["id"]
    assert w.client.post(f"{API}/feature-views/{vid}/materialize", headers=w.h("admin")).status_code == 200
    shifted = _features_table()
    shifted["orders_90d"] = shifted["orders_90d"] * 10 + 500
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod
    from pycaret_server.datasources.uploads import upload_key
    from pycaret_server.storage import get_object_store

    blob = shifted.to_csv(index=False).encode()
    with sess_mod.session_factory() as db:
        src = db.get(DataSource, ds)
        cfg = dict(src.config)
        cfg["path"] = get_object_store().put_bytes(upload_key(w.ws, str(uuid.uuid4()), ".csv"), blob)
        src.config = cfg
        db.commit()
    out = w.client.post(f"{API}/feature-views/{vid}/materialize", headers=w.h("admin")).json()
    drift = out["materialization"]["drift"]
    assert drift["features"]["orders_90d"]["drifted"] is True
    assert "spend_90d" not in drift["drifted"]
    assert out["feature_view"]["drifted_features"] == drift["drifted"]


def test_training_set_build_saves_a_dataset_and_lineage(w):
    feats = _upload(w, _features_table(), "customer_features")
    labels = _upload(w, _labels(), "churn_labels")
    fv = _create(w, feats).json()
    body = {
        "name": "churn",
        "label_data_source_id": labels,
        "key_map": {"customer_id": "client"},
        "timestamp_column": "label_time",
        "features": [{"feature_view_id": fv["id"], "features": ["orders_90d"]}],
    }
    prev = w.client.post(f"{API}/workspaces/{w.ws}/training-sets/preview", json=body, headers=w.h("wsviewer"))
    assert prev.status_code == 200, prev.text
    assert prev.json()["columns"] == ["client", "label_time", "churned", "orders_90d"]
    assert prev.json()["rows"][0]["orders_90d"] == 21
    assert prev.json()["summary"]["views"][0]["matched"] == 3

    made = w.client.post(f"{API}/workspaces/{w.ws}/training-sets", json=body, headers=w.h("editor"))
    assert made.status_code == 201, made.text
    ts = made.json()
    assert ts["row_count"] == 5 and ts["features"][0]["version"] == 1
    ds = w.client.get(f"{API}/data-sources/{ts['data_source_id']}", headers=w.h("admin"))
    assert ds.status_code == 200 and ds.json()["kind"] == "csv_upload"
    assert w.client.get(f"{API}/training-sets/{ts['id']}", headers=w.h("admin")).json()["name"] == "churn"
    sets = w.client.get(f"{API}/workspaces/{w.ws}/training-sets", headers=w.h("admin")).json()["items"]
    assert [s["id"] for s in sets] == [ts["id"]]

    lin = w.client.get(f"{API}/feature-views/{fv['id']}/lineage", headers=w.h("admin")).json()
    assert lin["training_sets"][0]["id"] == ts["id"] and lin["training_sets"][0]["features"] == ["orders_90d"]
    assert lin["datasets"][0]["id"] == ts["data_source_id"]

    bad = {**body, "features": [{"feature_view_id": fv["id"], "features": ["nope"]}]}
    r = w.client.post(f"{API}/workspaces/{w.ws}/training-sets/preview", json=bad, headers=w.h("admin"))
    assert r.status_code == 422 and r.json()["code"] == "featstore_feature_unknown"
    nokey = {**body, "key_map": {}}
    r = w.client.post(f"{API}/workspaces/{w.ws}/training-sets/preview", json=nokey, headers=w.h("admin"))
    assert r.status_code == 422 and r.json()["code"] == "featstore_label_keys_missing"


def _make_deployment(ws: str) -> str:
    import cloudpickle
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline

    from pycaret_server.db import Deployment, get_session
    from pycaret_server.db import Pipeline as PipelineRow
    from pycaret_server.storage import get_object_store

    rng = np.random.default_rng(0)
    X = pd.DataFrame({"orders_90d": rng.integers(0, 80, 200), "spend_90d": rng.normal(300, 50, 200)})
    y = (X["orders_90d"] > 40).astype(int)
    model = Pipeline([("impute", SimpleImputer()), ("est", LogisticRegression())]).fit(X, y)
    uri = get_object_store().put_bytes("pipelines/featstore.pkl", cloudpickle.dumps(model))
    s = get_session()
    try:
        admin = s.execute(
            __import__("sqlalchemy").text("SELECT id FROM users WHERE email = 'admin@example.com'")
        ).scalar_one()
        pipe = PipelineRow(
            workspace_id=ws, name="churn", model_id="lr", sha256="b" * 64, stored_path=uri, tags=[], created_by=admin
        )
        s.add(pipe)
        s.flush()
        dep = Deployment(
            workspace_id=ws,
            pipeline_id=pipe.id,
            endpoint_slug="churn-featstore-v1",
            status="active",
            auth_mode="workspace",
            created_by=admin,
        )
        s.add(dep)
        s.commit()
        return dep.id
    finally:
        s.close()


def test_deployment_reads_features_by_entity_key(w):
    ds = _upload(w, _features_table(), "customer_features")
    fv = _create(w, ds, materialize=True).json()
    dep = _make_deployment(w.ws)
    url = f"{API}/deployments/{dep}/feature-lookups"
    r = w.client.put(url, json={"lookups": [{"feature_view_id": fv["id"], "key_map": {"customer_id": "client"}}]},
                     headers=w.h("wsviewer"))
    assert r.status_code == 403
    r = w.client.put(url, json={"lookups": [{"feature_view_id": fv["id"], "key_map": {"customer_id": "client"}}]},
                     headers=w.h("editor"))
    assert r.status_code == 200, r.text
    assert r.json()["items"][0]["features"] == ["orders_90d", "spend_90d"]
    assert w.client.get(url, headers=w.h("wsviewer")).json()["items"][0]["key_map"] == {"customer_id": "client"}

    pred = w.client.post(
        f"{API}/deployments/churn-featstore-v1/predict",
        json={"rows": [{"client": "C5"}, {"client": "nobody"}]},
        headers=w.h("admin"),
    )
    assert pred.status_code == 200, pred.text
    body = pred.json()
    assert body["feature_lookup"]["found"] == 1 and body["feature_lookup"]["missing"] == 1
    assert len(body["predictions"]) == 2

    # Batch tables get the same treatment.
    from pycaret_server.db import Deployment, get_session
    from pycaret_server.featstore.online import enrich_frame

    s = get_session()
    try:
        d = s.get(Deployment, dep)
        out, info = enrich_frame(s, d, pd.DataFrame({"client": ["C7", "C8"], "spend_90d": [1.0, None]}))
    finally:
        s.close()
    assert out["orders_90d"].tolist() == [37, 38]
    # A value the caller sent wins; a missing one is filled.
    assert out["spend_90d"].tolist() == [1.0, 308.0] and info["found"] == 2

    lin = w.client.get(f"{API}/feature-views/{fv['id']}/lineage", headers=w.h("admin")).json()
    assert lin["deployments"][0]["id"] == dep and lin["deployments"][0]["uses"] == ["online_lookup"]
    # A view a deployment reads cannot be deleted.
    r = w.client.delete(f"{API}/feature-views/{fv['id']}", headers=w.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "featstore_view_in_use"
    assert w.client.put(url, json={"lookups": []}, headers=w.h("admin")).json()["items"] == []
    assert w.client.delete(f"{API}/feature-views/{fv['id']}", headers=w.h("admin")).status_code == 204
    r = w.client.get(f"{API}/feature-views/{fv['id']}", headers=w.h("admin"))
    assert r.status_code == 404 and r.json()["code"] == "featstore_view_not_found"


def test_roles_and_project_scope(w):
    ds = _upload(w, _features_table(), "customer_features")
    assert _create(w, ds, who="wsviewer").status_code == 403
    assert _create(w, ds, who="outsider").status_code == 403
    fv = _create(w, ds, who="editor").json()
    r = w.client.get(f"{API}/feature-views/{fv['id']}", headers=w.h("outsider"))
    assert r.status_code == 404 and r.json()["code"] == "featstore_view_not_found"
    r = w.client.post(f"{API}/feature-views/{fv['id']}/materialize", headers=w.h("wsviewer"))
    assert r.status_code == 403 and r.json()["code"] == "featstore_write_forbidden"
    # A project view: the project's viewer reads, cannot change it.
    pv = _create(w, ds, name="project_stats", project_id=w.project).json()
    assert w.client.get(f"{API}/feature-views/{pv['id']}", headers=w.h("viewer")).status_code == 200
    r = w.client.patch(f"{API}/feature-views/{pv['id']}", json={"description": "y"}, headers=w.h("viewer"))
    assert r.status_code == 403
    assert w.client.patch(
        f"{API}/feature-views/{pv['id']}", json={"description": "y"}, headers=w.h("owner")
    ).status_code == 200


def test_refusals(w):
    ds = _upload(w, _features_table(), "customer_features")
    r = _create(w, ds, entity_keys=["nope"])
    assert r.status_code == 422 and r.json()["code"] == "featstore_columns_missing"
    r = _create(w, ds, entity_keys=[])
    assert r.status_code == 422 and r.json()["code"] == "featstore_entity_keys_required"
    r = _create(w, ds, features=[{"name": "customer_id"}])
    assert r.status_code == 422 and r.json()["code"] == "featstore_feature_is_key"
    r = _create(w, ds, name="1bad name")
    assert r.status_code == 422 and r.json()["code"] == "featstore_name_invalid"
    r = _create(w, ds, ttl_seconds=5)
    assert r.status_code == 422 and r.json()["code"] == "featstore_ttl_invalid"
    r = _create(w, ds, schedule={"every_minutes": 1})
    assert r.status_code == 422 and r.json()["code"] == "featstore_schedule_invalid"
    assert _create(w, ds).status_code == 201
    r = _create(w, ds)
    assert r.status_code == 409 and r.json()["code"] == "featstore_name_taken"
    off = _create(w, ds, name="offline_only", online_enabled=False).json()
    r = w.client.post(f"{API}/feature-views/{off['id']}/materialize", headers=w.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "featstore_online_disabled"
    assert off["freshness"]["state"] == "off"


def test_scheduled_materialization(w):
    from pycaret_server.db import ScheduledJob
    from pycaret_server.db import session as sess_mod
    from pycaret_server.scheduler import JOB_HANDLERS

    ds = _upload(w, _features_table(), "customer_features")
    fv = _create(w, ds, schedule={"every_minutes": 60}).json()
    assert fv["schedule"]["every_minutes"] == 60 and fv["freshness"]["state"] == "never"
    assert fv["freshness"]["expected_every_seconds"] == 3600
    JOB_HANDLERS["feature_materialize"](fv["schedule"]["job_id"])
    got = w.client.get(f"{API}/feature-views/{fv['id']}", headers=w.h("admin")).json()
    assert got["freshness"]["state"] == "fresh" and got["online_row_count"] == 40
    with sess_mod.session_factory() as db:
        job = db.get(ScheduledJob, fv["schedule"]["job_id"])
        assert job.last_status == "ok" and job.kind == "feature_materialize"
    # Archiving removes the schedule and the online values.
    arch = w.client.patch(f"{API}/feature-views/{fv['id']}", json={"status": "archived"}, headers=w.h("admin"))
    assert arch.status_code == 200 and arch.json()["schedule"] is None and arch.json()["online_row_count"] == 0
    with sess_mod.session_factory() as db:
        assert db.get(ScheduledJob, fv["schedule"]["job_id"]) is None


def test_evaluation_caps(w, monkeypatch):
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    ds = _upload(w, _features_table(), "customer_features")
    caps = PlanLimits(max_feature_views=1, max_online_feature_rows=30)
    monkeypatch.setattr(plans, "_workspace_limits", lambda *a, **k: ("evaluation", caps))
    fv = _create(w, ds).json()
    r = _create(w, ds, name="second")
    assert r.status_code == 402 and r.json()["code"] == "feature_view_limit_reached"
    assert r.json()["params"] == {"used": 1, "cap": 1}
    r = w.client.post(f"{API}/feature-views/{fv['id']}/materialize", headers=w.h("admin"))
    assert r.status_code == 402 and r.json()["code"] == "online_feature_rows_limit_reached"
    assert r.json()["params"]["rows"] == 40
    runs = w.client.get(f"{API}/feature-views/{fv['id']}/materializations", headers=w.h("admin")).json()
    assert runs["items"][0]["status"] == "error"
    assert runs["items"][0]["error_code"] == "online_feature_rows_limit_reached"
    # The values of the sentence are kept, so the UI never shows bare placeholders.
    assert runs["items"][0]["error_params"] == {"rows": 40, "used": 0, "cap": 30}
    got = w.client.get(f"{API}/feature-views/{fv['id']}", headers=w.h("admin")).json()
    assert got["freshness"]["last_error_code"] == "online_feature_rows_limit_reached"
    assert got["freshness"]["last_error_params"] == {"rows": 40, "used": 0, "cap": 30}
