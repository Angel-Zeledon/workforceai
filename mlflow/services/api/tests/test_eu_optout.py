"""EU pack: provider/deployer role, dates, and the marketing opt-out list (GDPR Art. 21)."""

from __future__ import annotations

import json

import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_compliance import PREDICT, _deployment, _logs, _seed_logs, fake  # noqa: F401

from pycaret_server.compliance import questionnaire as Q
from pycaret_server.compliance import suppression


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


# ------------------------------------------------------------ role and dates


def test_role_filters_obligations_and_carries_dates():
    every = Q.describe("high", "en")
    assert len(every["items"]) == 10 and any("role" in n.lower() or "created the model" in n for n in every["notes"])
    prov = Q.describe("high", "en", role="provider")
    dep = Q.describe("high", "en", role="deployer")
    assert 0 < len(dep["items"]) < len(prov["items"]) < len(every["items"]) + 1
    assert all("deployer" in i["roles"] for i in dep["items"])
    assert all("provider" in i["roles"] for i in prov["items"])
    assert {i["since"] for i in every["items"]} == {"2027-12-02"}
    ltd = {i["since"] for i in Q.describe("high", "es")["items"]}
    assert ltd == {"2027-12-02"}
    assert {"2025-02-02", "2026-08-02", "2026-12-02"} <= {i["since"] for i in Q.describe("limited", "en")["items"]}


@pytest.mark.parametrize("lang", ["en", "es"])
def test_wording_never_claims_certification_and_mentions_latam(lang):
    info = Q.describe("minimal", lang)
    text = " ".join(info["notes"])
    for law in ("LFPDPPP", "LGPD", "1581", "21.719"):
        assert law in text
    assert "certif" in info["disclaimer"].lower()
    assert any("21" in line for line in info["gdpr_block"])
    assert "omnibus" in {link["id"] for link in info["links"]}


def test_role_endpoint(world: World):
    dep = _deployment(world)
    url = f"/api/v1/deployments/{dep}/compliance/role"
    assert world.client.put(url, json={"role": "provider"}, headers=world.h("wsviewer")).status_code == 403
    bad = world.client.put(url, json={"role": "boss"}, headers=world.h("editor"))
    assert bad.status_code == 422 and bad.json()["code"] == "compliance_bad_role"
    assert world.client.put(url, json={"role": "deployer"}, headers=world.h("editor")).json()["role"] == "deployer"
    risk = world.client.put(
        f"/api/v1/deployments/{dep}/compliance/risk", json={"answers": {"h_employment": "yes"}}, headers=world.h("editor")
    ).json()
    assert risk["role"] == "deployer" and all("deployer" in i["roles"] for i in risk["items"])
    got = world.client.get(f"/api/v1/deployments/{dep}/compliance", headers=world.h("wsviewer")).json()
    assert got["role"] == "deployer" and got["risk"]["role"] == "deployer"
    assert world.client.put(url, json={"role": None}, headers=world.h("editor")).json()["role"] is None


# ------------------------------------------------------------- opt-out list


def test_hash_is_normalised_salted_and_not_the_email():
    a = suppression.hash_key("w1", "  Ana@Shop.com ")
    assert a == suppression.hash_key("w1", "ana@shop.com") and a != suppression.hash_key("w2", "ana@shop.com")
    assert "ana" not in a and suppression.hash_key("w1", "") is None and suppression.hash_key("w1", None) is None


def test_opt_out_endpoints_roles_and_dedupe(world: World):
    url = f"/api/v1/workspaces/{world.ws}/opt-outs"
    r = world.client.post(url, json={"values": ["A@x.com", "a@x.com", "", "C-9"]}, headers=world.h("editor"))
    assert r.status_code == 200, r.text
    assert r.json()["count"] == 2 and r.json()["added"] == 2 and r.json()["ignored"] == 2
    assert world.client.post(url, json={"values": ["z"]}, headers=world.h("wsviewer")).status_code == 403
    assert world.client.get(url, headers=world.h("wsviewer")).json()["count"] == 2
    assert world.client.get(url, headers=world.h("outsider")).status_code == 403
    big = world.client.post(url, json={"values": ["v"] * 5001}, headers=world.h("editor"))
    assert big.status_code == 422 and big.json()["code"] == "opt_out_over_limit"
    assert world.client.post(url + "/remove", json={"values": ["a@x.com"]}, headers=world.h("editor")).status_code == 403
    rm = world.client.post(url + "/remove", json={"values": ["A@X.COM"]}, headers=world.h("wsadmin"))
    assert rm.json()["removed"] == 1 and rm.json()["count"] == 1
    with _db() as db:  # only hashes are stored
        from pycaret_server.db import SuppressionEntry

        assert all(len(e.key_hash) == 64 for e in db.query(SuppressionEntry).all())


def test_filter_frame_excludes_and_audits(world: World):
    with _db() as db:
        suppression.add(db, world.ws, ["gone@x.com", "C-2"])
        db.commit()
        df = pd.DataFrame(
            {"Email": ["ok@x.com", "GONE@x.com", "o2@x.com"], "customer_id": ["C-1", "C-5", "C-2"], "score": [1, 2, 3]}
        )
        out, n = suppression.filter_frame(db, world.ws, df, source="scheduled")
        assert n == 2 and out["score"].tolist() == [1]
        with pytest.raises(suppression.NoIdentityColumn):  # no id column: refused, not sent unchecked
            suppression.filter_frame(db, world.ws, df[["score"]], source="scheduled")
        assert suppression.excluded_total(db, world.ws) == 2
        # A configured mapping replaces name detection.
        renamed = pd.DataFrame({"buyer": ["gone@x.com", "z@x.com"], "score": [1, 2]})
        with pytest.raises(suppression.NoIdentityColumn):
            suppression.filter_frame(db, world.ws, renamed, source="scheduled")
        suppression.set_columns(db, world.ws, ["buyer"])
        db.commit()
        out2, n2 = suppression.filter_frame(db, world.ws, renamed, source="scheduled")
        assert n2 == 1 and out2["score"].tolist() == [2]
    got = world.client.get(f"/api/v1/workspaces/{world.ws}/opt-outs", headers=world.h("wsviewer")).json()
    assert got["excluded_rows"] == 3


def test_empty_list_changes_nothing(world: World):
    with _db() as db:
        df = pd.DataFrame({"email": ["a@x.com"], "s": [1]})
        out, n = suppression.filter_frame(db, world.ws, df, source="batch")
        assert n == 0 and out is df


def test_records_export_leaves_opted_out_people_out(world: World):
    dep = _deployment(world)
    _seed_logs(world, dep, 4)  # every record has email a@b.co
    url = f"/api/v1/deployments/{dep}/records/export?format=jsonl"
    assert len(world.client.get(url, headers=world.h("wsadmin")).text.strip().splitlines()) == 4
    world.client.post(f"/api/v1/workspaces/{world.ws}/opt-outs", json={"values": ["A@B.co"]}, headers=world.h("editor"))
    r = world.client.get(url, headers=world.h("wsadmin"))
    assert r.text.strip() == ""
    assert world.client.get(f"/api/v1/workspaces/{world.ws}/opt-outs", headers=world.h("wsviewer")).json()["excluded_rows"] == 4


def test_sheets_function_blanks_opted_out_rows(world: World, fake):  # noqa: F811
    dep = _deployment(world)
    world.client.post(f"/api/v1/workspaces/{world.ws}/opt-outs", json={"values": ["no@x.com"]}, headers=world.h("editor"))
    body = {"columns": ["email", "x"], "values": [["yes@x.com", 1], ["NO@x.com", 2], ["yes@x.com", 3]]}
    r = world.client.post(PREDICT.format(slug="dep-a"), json=body, headers=world.h("editor"))
    assert r.status_code == 200, r.text
    preds = r.json()["predictions"]
    assert preds[0]["prediction"] == "a" and preds[2]["prediction"] == "a"
    assert preds[1]["prediction"] is None and preds[1]["suppressed"] is True
    assert [p["index"] for p in preds] == [0, 1, 2]
    [log] = _logs(dep)  # the opted-out row was never scored or recorded
    assert log.n_rows == 2
    # Plain JSON rows (online scoring) are not touched.
    r2 = world.client.post(PREDICT.format(slug="dep-a"), json={"rows": [{"email": "no@x.com", "x": 1}]}, headers=world.h("editor"))
    assert r2.json()["predictions"][0]["prediction"] == "a"


def test_migration_is_reversible():
    import importlib.util
    import pathlib

    import pycaret_server

    f = next(pathlib.Path(pycaret_server.__file__).parent.glob("migrations/versions/*f3a9c5e1b7d2*.py"))
    spec = importlib.util.spec_from_file_location("m", f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    # Re-chained on integration (INT20b) after the drivers revision.
    assert mod.down_revision == "d6a4c8e1f3b5" and callable(mod.upgrade) and callable(mod.downgrade)
    assert json.dumps(mod.revision)


def test_sheets_all_rows_opted_out_makes_no_model_call_and_no_record(world: World, fake, monkeypatch):  # noqa: F811
    from pycaret_server import serving

    dep = _deployment(world)
    world.client.post(f"/api/v1/workspaces/{world.ws}/opt-outs", json={"values": ["no@x.com"]}, headers=world.h("editor"))

    def boom(self, slug, path, rows):  # noqa: ARG001
        raise AssertionError("the model must not be called")

    monkeypatch.setattr(serving.DeploymentRegistry, "predict", boom)
    body = {"columns": ["email", "x"], "values": [["no@x.com", 1], ["NO@x.com", 2]]}
    r = world.client.post(PREDICT.format(slug="dep-a"), json=body, headers=world.h("editor"))
    assert r.status_code == 200, r.text
    assert [p["suppressed"] for p in r.json()["predictions"]] == [True, True]
    assert _logs(dep) == []


def test_sheets_without_identity_column_returns_the_coded_error(world: World, fake):  # noqa: F811
    _deployment(world)
    world.client.post(f"/api/v1/workspaces/{world.ws}/opt-outs", json={"values": ["no@x.com"]}, headers=world.h("editor"))
    r = world.client.post(PREDICT.format(slug="dep-a"), json={"columns": ["x"], "values": [[1]]}, headers=world.h("editor"))
    assert r.status_code == 422 and r.json()["code"] == "opt_out_no_identity_column"


def test_records_export_without_identity_column_is_refused(world: World):
    dep = _deployment(world)
    _seed_logs(world, dep, 2)
    world.client.post(f"/api/v1/workspaces/{world.ws}/opt-outs", json={"values": ["no@x.com"]}, headers=world.h("editor"))
    url = f"/api/v1/deployments/{dep}/records/export"
    assert world.client.get(url, headers=world.h("wsadmin")).status_code == 200  # "email" is detected
    put = world.client.put(f"/api/v1/workspaces/{world.ws}/opt-outs/columns", json={"columns": ["buyer"]}, headers=world.h("editor"))
    assert put.status_code == 200 and put.json()["columns"] == ["buyer"]
    r = world.client.get(url, headers=world.h("wsadmin"))
    assert r.status_code == 422 and r.json()["code"] == "opt_out_no_identity_column"
    bad = world.client.put(f"/api/v1/workspaces/{world.ws}/opt-outs/columns", json={"columns": ["a"] * 11}, headers=world.h("editor"))
    assert bad.status_code == 422 and bad.json()["code"] == "opt_out_columns_invalid"
    assert world.client.put(f"/api/v1/workspaces/{world.ws}/opt-outs/columns", json={"columns": []}, headers=world.h("wsviewer")).status_code == 403
