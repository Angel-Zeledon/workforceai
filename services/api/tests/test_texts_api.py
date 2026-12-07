"""Text classification end to end with the hashing test double (no model, no network)."""

from __future__ import annotations

import io
import json
import random
import time

import pytest
from _project_world import World, client, make_world  # noqa: F401
from _timeouts import scaled, scaled_s

API = "/api/v1"
VOCAB = {
    "billing": "factura cobro reembolso pago tarjeta invoice charge refund payment".split(),
    "envio": "paquete entrega seguimiento mensajero retraso package delivery tracking courier".split(),
    "acceso": "contraseña cuenta bloqueada acceso login password locked reset".split(),
}


def make_csv(n_per_class: int = 20, long_text: bool = True) -> bytes:
    rng = random.Random(7)
    lines = ["ticket,category,owner"]
    for label, words in VOCAB.items():
        for i in range(n_per_class):
            text = " ".join(rng.choices(words, k=5))
            if long_text and label == "billing" and i == 0:
                text = "factura " * 600  # far over the character cap
            lines.append(f'"{text}",{label},bob')
    return ("\n".join(lines) + "\n").encode("utf-8")


@pytest.fixture
def text_env(tmp_path, monkeypatch):
    monkeypatch.setenv("PYCARET_TEXTS_BACKEND", "fake")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "false")
    monkeypatch.setenv("PYCARET_TEXTS_MAX_CHARS", "500")
    from pycaret_server.config import get_settings
    from pycaret_server.texts.deployment import reset_cache

    get_settings.cache_clear()
    reset_cache()
    yield tmp_path
    from pycaret_server.texts import service

    service.predict_service.reset()
    reset_cache()
    get_settings.cache_clear()


@pytest.fixture
def world(text_env, client) -> World:  # noqa: F811
    return make_world(client)


def upload(w: World, name: str = "Tickets", body: bytes | None = None, who: str = "editor") -> str:
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/data-sources/upload",
        files={"file": (f"{name}.csv", body if body is not None else make_csv(), "text/csv")},
        data={"name": name},
        headers=w.h(who),
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def start(w: World, src: str, who: str = "editor", **over):
    body = {"text_column": "ticket", "target_column": "category", **over}
    return w.client.post(f"{API}/data-sources/{src}/text-features", json=body, headers=w.h(who))


def wait_ready(w: World, src: str, who: str = "editor") -> dict:
    end = time.time() + scaled(90)
    while time.time() < end:
        d = w.client.get(f"{API}/data-sources/{src}/text-features", headers=w.h(who)).json()
        p = d["text_features"] or {}
        if p.get("status") in ("ready", "failed"):
            return p
        time.sleep(0.25)
    raise AssertionError("text job did not finish")


# --------------------------------------------------------------- capabilities and access


def test_capabilities_name_the_model_and_the_limits(world: World) -> None:
    r = world.client.get(f"{API}/workspaces/{world.ws}/text-features/capabilities", headers=world.h("viewer"))
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["enabled"] and b["model_available"] and b["languages"] == ["es", "en"]
    assert b["algorithms"] == ["lr", "svm", "knn", "mlp", "lightgbm"]
    assert b["max_chars"] == 500 and b["predict"]["max_rows"] == 32
    out = world.client.get(
        f"{API}/workspaces/{world.ws}/text-features/capabilities", headers=world.h("outsider")
    )
    assert out.status_code in (403, 404)


def test_viewers_and_strangers_cannot_start_and_cannot_see(world: World) -> None:
    src = upload(world)
    assert start(world, src, "wsviewer").status_code == 403
    assert start(world, src, "outsider").status_code == 404
    assert world.client.get(f"{API}/data-sources/{src}/text-features", headers=world.h("outsider")).status_code == 404
    r = world.client.get(f"{API}/data-sources/{src}/text-features", headers=world.h("wsviewer"))
    assert r.status_code == 200 and r.json() == {"text_features": None}
    anon = world.client.post(f"{API}/data-sources/{src}/text-features", json={"text_column": "a", "target_column": "b"})
    assert anon.status_code == 401


def test_demo_accounts_are_blocked_from_writes(world: World, monkeypatch) -> None:
    src = upload(world)
    from pycaret_server import demo

    def refuse(*_a, **_k):
        raise demo.restricted("Demo workspaces cannot do this.")

    monkeypatch.setattr(demo, "check_dataset_quota", refuse)
    r = start(world, src)
    assert r.status_code in (402, 403), r.text


def test_columns_are_validated_with_coded_errors(world: World) -> None:
    src = upload(world)
    r = start(world, src, text_column="nope")
    assert (r.status_code, r.json()["code"]) == (422, "text_column_invalid")
    r = start(world, src, target_column="nope")
    assert (r.status_code, r.json()["code"]) == (422, "text_target_invalid")
    r = start(world, src, target_column="ticket")
    assert (r.status_code, r.json()["code"]) == (422, "text_target_invalid")
    assert start(world, src, text_column="").status_code == 422


# --------------------------------------------------------------- the job


def test_job_writes_a_numeric_table_without_the_raw_text(world: World) -> None:
    src = upload(world)
    r = start(world, src)
    assert r.status_code == 202, r.text
    p = wait_ready(world, src)
    assert p["status"] == "ready", p
    assert p["rows"] == 60 and p["dim"] == 32
    assert p["chars_truncated"] == 1 and p["max_chars"] == 500  # visible note
    assert p["classes"] == {"acceso": 20, "billing": 20, "envio": 20}
    from pycaret_server.datasources.uploads import read_upload_bytes
    from pycaret_server.db import DataSource, get_session

    with get_session() as db:
        feat = db.get(DataSource, p["data_source_id"])
        cfg = feat.config
        blob = read_upload_bytes(cfg, workspace_id=world.ws)
    assert cfg["text_features"]["text_column"] == "ticket" and cfg["text_features"]["dim"] == 32
    assert cfg["columns"][:2] == ["label", "source_row"] and len(cfg["columns"]) == 34
    text = blob.decode()
    assert "factura" not in text and "paquete" not in text  # embeddings only
    # a second preparation refreshes the same table instead of piling up copies
    assert start(world, src).status_code == 202
    p2 = wait_ready(world, src)
    assert p2["data_source_id"] == p["data_source_id"]


def test_the_file_of_a_features_table_cannot_be_prepared_again(world: World) -> None:
    src = upload(world)
    start(world, src)
    feat = wait_ready(world, src)["data_source_id"]
    r = start(world, feat)
    assert (r.status_code, r.json()["code"]) == (422, "text_column_invalid")


def test_one_class_or_tiny_classes_fail_with_a_plain_code(world: World) -> None:
    body = b"ticket,category\n" + b"".join(f"hola {i},a\n".encode() for i in range(12))
    src = upload(world, "One", body)
    assert start(world, src).status_code == 202
    p = wait_ready(world, src)
    assert p["status"] == "failed" and p["error"]["code"] == "text_need_two_classes"
    few = b"ticket,category\n" + b"".join(f"texto {i},{'a' if i % 2 else 'b'}\n".encode() for i in range(6))
    s2 = upload(world, "Few", few)
    start(world, s2)
    # two classes of three texts: enough classes, too few usable texts overall
    assert wait_ready(world, s2)["error"]["code"] == "text_too_few_rows"


def test_too_many_classes(world: World, monkeypatch) -> None:
    monkeypatch.setenv("PYCARET_TEXTS_MAX_CLASSES", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    src = upload(world)
    start(world, src)
    p = wait_ready(world, src)
    assert p["error"]["code"] == "text_too_many_classes"


def test_small_classes_are_dropped_and_counted(world: World) -> None:
    extra = b"".join(f"raro {i},rara\n".encode() for i in range(2))
    src = upload(world, "Mixed", make_csv(8, long_text=False) + extra)
    start(world, src)
    p = wait_ready(world, src)
    assert p["status"] == "ready" and p["dropped_classes"] == 1 and "rara" not in p["classes"]


def test_capacity_is_shared_with_photo_jobs(world: World, monkeypatch) -> None:
    monkeypatch.setenv("PYCARET_IMAGES_EMBED_GLOBAL", "1")
    from pycaret_server.config import get_settings
    from pycaret_server.db import Job, get_session

    get_settings.cache_clear()
    src = upload(world)
    with get_session() as db:
        db.add(Job(kind="image_embed", status="running", payload={}, max_attempts=1))
        db.commit()
    r = start(world, src)
    assert (r.status_code, r.json()["code"]) == (429, "text_embed_busy")


def test_a_model_that_is_not_installed_is_a_503(world: World, monkeypatch) -> None:
    src = upload(world)
    monkeypatch.setenv("PYCARET_TEXTS_BACKEND", "onnx")
    monkeypatch.setenv("PYCARET_TEXTS_MODEL_DIR", "/nonexistent")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = start(world, src)
    assert (r.status_code, r.json()["code"]) == (503, "text_model_unavailable")
    cap = world.client.get(f"{API}/workspaces/{world.ws}/text-features/capabilities", headers=world.h("viewer"))
    assert cap.json()["model_available"] is False


def test_train_before_ready_is_a_409(world: World) -> None:
    src = upload(world)
    r = world.client.post(f"{API}/data-sources/{src}/text-train", headers=world.h("editor"))
    assert (r.status_code, r.json()["code"]) == (409, "text_features_not_ready")


def test_the_texts_never_reach_the_logs_of_the_job(world: World, caplog) -> None:
    src = upload(world)
    start(world, src)
    wait_ready(world, src)
    assert "paquete" not in caplog.text


# --------------------------------------------------------------- train, results, deploy, predict


def run_flow(w: World) -> dict:
    h = w.h("editor")
    src = upload(w)
    assert start(w, src).status_code == 202
    assert wait_ready(w, src)["status"] == "ready"
    t = w.client.post(f"{API}/data-sources/{src}/text-train", headers=h)
    assert t.status_code == 201, t.text
    ids = t.json()
    run = w.client.post(f"{API}/runs/{ids['run_id']}/wait?timeout_s={scaled_s(240)}", headers=h)
    assert run.status_code == 200 and run.json()["status"] == "succeeded", run.text
    trials = w.client.get(f"{API}/runs/{ids['run_id']}/trials", headers=h).json()
    trials = trials["items"] if isinstance(trials, dict) else trials
    good = [x for x in trials if x["status"] == "succeeded"]
    assert len(good) >= 3, [(x["model_id"], x["status"], x.get("error")) for x in trials]
    return {"src": src, "ids": ids, "best": good[0], "h": h}


def deploy(w: World, f: dict, slug: str, auth_mode: str = "workspace") -> None:
    h = f["h"]
    pipe = w.client.post(
        f"{API}/runs/{f['ids']['run_id']}/promote",
        json={"name": slug, "trial_id": f["best"]["id"]},
        headers=h,
    )
    assert pipe.status_code in (200, 201), pipe.text
    dep = w.client.post(
        f"{API}/pipelines/{pipe.json()['id']}/deployments",
        json={"endpoint_slug": slug, "auth_mode": auth_mode},
        headers=w.h("admin") if auth_mode == "public" else h,  # only an admin may publish
    )
    assert dep.status_code in (200, 201), dep.text
    f["dep"] = dep.json()


def predict(w: World, slug: str, rows: list, headers=None):
    return w.client.post(f"{API}/deployments/{slug}/predict", json={"rows": rows}, headers=headers or {})


def test_end_to_end_train_results_deploy_predict(world: World) -> None:
    f = run_flow(world)
    h, ids, best = f["h"], f["ids"], f["best"]
    snap = world.client.get(f"{API}/runs/{ids['run_id']}", headers=h).json()["snapshot"]
    assert snap["text_features"]["source_id"] == f["src"] and snap["text_features"]["text_column"] == "ticket"

    res = world.client.get(f"{API}/runs/{ids['run_id']}/trials/{best['id']}/text-results", headers=h)
    assert res.status_code == 200, res.text
    b = res.json()
    assert b["classes"] == ["acceso", "billing", "envio"] and b["rows"] > 0
    assert sum(map(sum, b["matrix"])) == b["rows"] and b["accuracy"] >= 0.8
    assert b["source_available"] and b["prep"]["chars_truncated"] == 1
    assert b["samples"], b
    for s in b["samples"]:
        assert len(s["top"]) <= 3  # empty for a model without probabilities
        assert not s["top"] or s["top"][0]["p"] >= s["top"][-1]["p"]
        assert s["text"] is None or len(s["text"]) <= 243
    assert any(s["text"] for s in b["samples"])
    out = world.client.get(
        f"{API}/runs/{ids['run_id']}/trials/{best['id']}/text-results", headers=world.h("outsider")
    )
    assert out.status_code in (403, 404)
    tab = world.client.get(f"{API}/runs/{world.run}/trials/{world.trial}/text-results", headers=world.h("admin"))
    assert (tab.status_code, tab.json()["code"]) == (404, "text_run_not_text")

    sup = world.client.get(f"{API}/runs/{ids['run_id']}/trials/{best['id']}/export/onnx/support", headers=h).json()
    assert sup["supported"] is False and sup["code"] == "onnx_texts_not_supported"

    deploy(world, f, "tickets-v1")
    ep = world.client.get(f"{API}/deployments/{f['dep']['id']}/endpoint", headers=h).json()
    assert ep["input_kind"] == "text" and ep["text_column"] == "ticket"
    assert ep["classes"] == ["acceso", "billing", "envio"] and ep["url"].endswith("/predict")
    assert ep["example_request"]["rows"][0].keys() == {"ticket"}
    assert ep["text_limits"]["max_rows"] == 32

    r = predict(
        world,
        "tickets-v1",
        [{"ticket": "mi paquete tiene retraso, necesito el seguimiento"}, {"ticket": "reset password login locked"}, {"ticket": "factura " * 400}],
        h,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert [p["prediction"] for p in body["predictions"]] == ["envio", "acceso", "billing"]
    assert body["text_truncated"] == [False, False, True]
    assert body["model"]["algorithm"]["id"] == best["model_id"]
    # the log keeps embeddings, never the words
    from pycaret_server.db import PredictionLog, get_session

    with get_session() as db:
        dump = json.dumps([x.request_sample for x in db.query(PredictionLog).all()], default=str)
    assert "paquete" not in dump and "emb_0" in dump


def test_predict_validation_and_limits(world: World, monkeypatch) -> None:
    f = run_flow(world)
    deploy(world, f, "tickets-v2")
    h = f["h"]
    for rows in ([{"other": "x"}], [{"ticket": ""}], [{"ticket": 5}], [{"ticket": "   "}], ["just a string"]):
        r = predict(world, "tickets-v2", rows, h)
        assert (r.status_code, r.json()["code"]) in ((422, "text_predict_no_text"), (400, "payload_must_include_a_non_empty_rows")), (rows, r.text)
    r = predict(world, "tickets-v2", [{"ticket": "hola"}] * 33, h)
    assert (r.status_code, r.json()["code"]) == (413, "text_predict_over_limit")
    # control characters and odd unicode are cleaned, not fatal
    ok = predict(world, "tickets-v2", [{"ticket": "paquete\x00\u200b entrega\nretraso"}], h)
    assert ok.status_code == 200 and ok.json()["predictions"][0]["prediction"] == "envio"
    # extra columns are ignored but listed
    extra = predict(world, "tickets-v2", [{"ticket": "login password", "foo": 1}], h)
    assert extra.status_code == 200


def test_a_different_model_or_token_cut_is_a_409_not_a_wrong_answer(world: World, monkeypatch) -> None:
    f = run_flow(world)
    deploy(world, f, "tickets-v3")
    monkeypatch.setenv("PYCARET_TEXTS_MAX_TOKENS", "16")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = predict(world, "tickets-v3", [{"ticket": "hola mundo"}], f["h"])
    assert (r.status_code, r.json()["code"]) == (409, "text_model_mismatch")


def test_public_deployment_accepts_text_and_is_rate_limited_per_ip(world: World) -> None:
    f = run_flow(world)
    deploy(world, f, "tickets-pub", auth_mode="public")
    from fastapi.testclient import TestClient

    anon = TestClient(world.client.app)
    r = anon.post(f"{API}/deployments/tickets-pub/predict", json={"rows": [{"ticket": "reset password locked"}]})
    assert r.status_code == 200, r.text
    assert r.json()["predictions"][0]["prediction"] == "acceso"
    assert "model" in r.json()
    assert world.client.post(f"{API}/deployments/tickets-v9/predict", json={"rows": [{"ticket": "x"}]}).status_code in (401, 404)


def test_members_are_rate_limited_on_text_predict(world: World, monkeypatch) -> None:
    f = run_flow(world)
    deploy(world, f, "tickets-rl")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_TEXT_PREDICT_USER", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    codes = [predict(world, "tickets-rl", [{"ticket": "login"}], f["h"]).status_code for _ in range(4)]
    assert codes.count(429) >= 1 and codes[0] == 200


def test_one_ip_cannot_exhaust_the_text_budget_of_a_public_deployment(world: World, monkeypatch) -> None:
    f = run_flow(world)
    deploy(world, f, "tickets-budget", auth_mode="public")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_TEXT_UNITS_IP", "4")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_TEXT_UNITS_DEPLOYMENT", "1000")
    from fastapi.testclient import TestClient
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    anon = TestClient(world.client.app)
    # 3 long texts = 3 units per call: the 4-unit IP budget lasts one call, far below the 60/min count
    heavy = [{"ticket": "factura " * 400}] * 3
    first = anon.post(f"{API}/deployments/tickets-budget/predict", json={"rows": heavy})
    assert first.status_code == 200, first.text
    codes = [anon.post(f"{API}/deployments/tickets-budget/predict", json={"rows": heavy}) for _ in range(3)]
    refused = [r for r in codes if r.status_code == 429]
    assert refused, [r.status_code for r in codes]
    assert refused[0].json()["code"] == "text_predict_budget_exceeded"
    assert int(refused[0].headers["Retry-After"]) >= 1


def test_the_deployment_budget_is_shared_by_every_caller(world: World, monkeypatch) -> None:
    f = run_flow(world)
    deploy(world, f, "tickets-depbudget", auth_mode="public")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_TEXT_UNITS_IP", "0")  # no per-IP cap
    monkeypatch.setenv("PYCARET_RATE_LIMIT_TEXT_UNITS_DEPLOYMENT", "6")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    one = [{"ticket": "login"}] * 3
    ok = predict(world, "tickets-depbudget", one, f["h"])
    assert ok.status_code == 200, ok.text
    ok2 = predict(world, "tickets-depbudget", one, f["h"])
    assert ok2.status_code == 200
    r = predict(world, "tickets-depbudget", one, f["h"])
    assert (r.status_code, r.json()["code"]) == (429, "text_predict_budget_exceeded")


def test_one_workspace_cannot_hold_every_slot(world: World, monkeypatch) -> None:
    f = run_flow(world)
    deploy(world, f, "tickets-fair")
    monkeypatch.setenv("PYCARET_TEXTS_PREDICT_WORKSPACE_SLOTS", "1")
    from pycaret_server.config import get_settings
    from pycaret_server.texts import service

    get_settings.cache_clear()
    service.predict_service.reset()
    with service.predict_service.admission(world.ws):  # the workspace's only slot is taken
        r = predict(world, "tickets-fair", [{"ticket": "login"}], f["h"])
        assert (r.status_code, r.json()["code"]) == (429, "text_predict_workspace_busy")
        assert int(r.headers["Retry-After"]) >= 1
    again = predict(world, "tickets-fair", [{"ticket": "login"}], f["h"])
    assert again.status_code == 200


def test_busy_child_line_answers_429(world: World, monkeypatch) -> None:
    f = run_flow(world)
    deploy(world, f, "tickets-busy")
    from pycaret_server.texts import service
    from pycaret_server.texts.errors import TextError

    class Full:
        def __enter__(self):
            raise TextError("text_predict_busy", "busy", status=429)

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(service.predict_service, "admission", lambda *_a, **_k: Full())
    r = predict(world, "tickets-busy", [{"ticket": "login"}], f["h"])
    assert (r.status_code, r.json()["code"]) == (429, "text_predict_busy")


def test_batch_and_schedules_refuse_text_deployments(world: World) -> None:
    f = run_flow(world)
    deploy(world, f, "tickets-batch")
    from pycaret_server.batch_predictions import BatchError  # noqa: F401
    from pycaret_server.db import Deployment, get_session
    from pycaret_server.pred_schedules.runner import RunError, _predict

    import pandas as pd

    with get_session() as db:
        d = db.query(Deployment).filter_by(endpoint_slug="tickets-batch").one()
        with pytest.raises(RunError) as e:
            _predict(db, d, pd.DataFrame({"ticket": ["a"]}))
    assert getattr(e.value, "code", None) == "text_batch_unsupported" or "text" in str(e.value)


# --------------------------------------------------------------- public form


def test_public_form_shows_a_textarea_and_predicts_without_reasons(world: World, monkeypatch) -> None:
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", "https://forms.example.test")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    f = run_flow(world)
    deploy(world, f, "tickets-form")
    h = f["h"]
    dep = f["dep"]["id"]
    r = world.client.post(f"{API}/deployments/{dep}/form", json={}, headers=h)
    assert r.status_code == 201, r.text
    form = r.json()
    assert [x["kind"] for x in form["fields"]] == ["longtext"] and form["fields"][0]["column"] == "ticket"
    assert world.client.patch(f"{API}/deployments/{dep}/form", json={"enabled": True}, headers=h).status_code == 200
    token = form["token"]
    page = world.client.get(f"/f/{token}")
    assert page.status_code == 200 and "<textarea" in page.text
    key = form["fields"][0]["key"]
    ok = world.client.post(f"{API}/public/forms/{token}/predict", json={"values": {key: "paquete retraso seguimiento"}})
    assert ok.status_code == 200, ok.text
    assert ok.json()["prediction"] == "envio" and ok.json()["reasons"] == []
    for bad in ({key: ""}, {key: "x" * 2001}, {key: 7}, {"zz": "x"}):
        assert world.client.post(f"{API}/public/forms/{token}/predict", json={"values": bad}).status_code in (400, 422)
    assert io  # keep import
