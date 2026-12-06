"""Public prediction forms: tokens, rate limits, validation, hidden fields, explanation, lifecycle."""

from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401

from pycaret_server.pubform import explain, schema

BASE = "https://app.example.test"
CLASSES = ["approve", "reject"]


def _image(w: int = 8, h: int = 8, fmt: str = "PNG", **save) -> bytes:
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(out, fmt, **save)
    return out.getvalue()


PNG = _image()


def _ordinal(X):  # a module-level function: the pickled model finds it again
    return pd.DataFrame(
        {"joined": pd.to_datetime(X["joined"]).map(pd.Timestamp.toordinal).astype(float)}
    )


def _frame(n: int = 240) -> pd.DataFrame:
    rng = np.random.RandomState(0)
    df = pd.DataFrame(
        {
            "age": rng.randint(18, 80, n),
            "income": rng.normal(30000, 8000, n).round(2),
            "city": rng.choice(["madrid", "lima", "quito"], n),
            "member": rng.choice([True, False], n),
            "joined": pd.to_datetime("2020-01-01") + pd.to_timedelta(rng.randint(0, 900, n), "D"),
        }
    )
    df["joined"] = df["joined"].dt.strftime("%Y-%m-%d")
    score = (df["age"] - 45) / 20 + (df["income"] - 30000) / 8000 + (df["city"] == "lima") * 1.5
    df["y"] = np.where(score + rng.normal(0, 0.3, n) > 0, "approve", "reject")
    return df


def _model(df: pd.DataFrame):
    from sklearn.compose import ColumnTransformer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

    pre = ColumnTransformer(
        [
            ("num", StandardScaler(), ["age", "income"]),
            ("cat", OneHotEncoder(handle_unknown="ignore"), ["city", "member"]),
            ("date", FunctionTransformer(_ordinal), ["joined"]),
        ]
    )
    X = df.drop(columns=["y"])
    return Pipeline([("pre", pre), ("est", LogisticRegression(max_iter=500))]).fit(X, df["y"])


@pytest.fixture(autouse=True)
def setup_env(monkeypatch):
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", BASE)
    monkeypatch.setenv("PYCARET_RATE_LIMIT_FORM_MANAGE", "1000")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_FORM_PREDICT_IP", "1000")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_FORM_PREDICT_FORM", "1000")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_FORM_VIEW_IP", "1000")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_FORM_PREDICT_IP_GLOBAL", "1000")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_FORM_PREDICT_IP_DAY", "1000")
    monkeypatch.setenv("PYCARET_FORM_DAILY_CAP", "1000")


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _prepare(w: World, *, status: str = "active") -> str:
    """A fitted model, the run it came from and a deployment; returns the deployment id."""
    import cloudpickle

    from pycaret_server.db import Deployment, Pipeline, Run
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage import get_object_store

    df = _frame()
    model = _model(df)
    uri = get_object_store().put_bytes("pipelines/form.pkl", cloudpickle.dumps(model))
    with sess_mod.session_factory() as db:
        run = db.get(Run, w.run)
        run.snapshot = {
            "task": "classification",
            "target": "y",
            "data_inline": json.loads(df.to_json(orient="records")),
        }
        pipe = Pipeline(
            workspace_id=w.ws,
            name="Loan model",
            model_id="lr",
            origin_run_id=w.run,
            stored_path=uri,
            sha256="a" * 64,
            tags=[],
            created_by=w.ids["admin"],
        )
        db.add(pipe)
        db.flush()
        dep = Deployment(
            workspace_id=w.ws,
            pipeline_id=pipe.id,
            endpoint_slug="loan-model-v1",
            status=status,
            auth_mode="workspace",
            created_by=w.ids["admin"],
        )
        db.add(dep)
        db.commit()
        return dep.id


def _form_url(dep: str) -> str:
    return f"/api/v1/deployments/{dep}/form"


def _create(w: World, dep: str, who: str = "editor", **body):
    return w.client.post(_form_url(dep), json=body, headers=w.h(who))


def _make(
    w: World, dep: str | None = None, who: str = "editor", *, publish: bool = True, **body
) -> dict:
    """Create a form and (by default) publish it: a new form is not public until then."""
    dep = dep or _prepare(w)
    r = _create(w, dep, who, **body)
    assert r.status_code == 201, r.text
    out = {**r.json(), "dep": dep}
    if publish:
        p = _patch(w, dep, who, enabled=True)
        assert p.status_code == 200, p.text
        out["enabled"] = True
    return out


def _patch(w: World, dep: str, who: str = "editor", **body):
    return w.client.patch(_form_url(dep), json=body, headers=w.h(who))


def _fields(f: dict) -> dict[str, dict]:
    return {x["column"]: x for x in f["fields"]}


GOOD = {"age": 52, "income": 41000, "city": "lima", "member": "true", "joined": "2021-06-01"}


def _answers(f: dict, **over) -> dict:
    by = _fields(f)
    vals = {**GOOD, **over}
    return {by[c]["key"]: v for c, v in vals.items() if c in by and v is not None}


def _predict(w: World, token: str, values: dict, **kw):
    return w.client.post(f"/api/v1/public/forms/{token}/predict", json={"values": values}, **kw)


# ------------------------------------------------------------------ schema


def test_schema_types_come_from_the_training_data(world: World) -> None:
    f = _make(world)
    by = _fields(f)
    assert by["age"]["kind"] == "number" and by["age"]["integer"] is True
    assert by["income"]["kind"] == "number" and by["income"]["integer"] is False
    assert by["city"]["kind"] == "choice" and sorted(by["city"]["options"]) == [
        "lima",
        "madrid",
        "quito",
    ]
    assert by["member"]["kind"] == "yesno"
    assert by["joined"]["kind"] == "date"
    assert by["age"]["label"] == "Age" and f["task"] == "classification"
    assert f["classes"] == CLASSES
    for x in f["fields"]:  # nothing internal in the editor's view either
        assert "baseline" not in x and "lo" not in x and "hi" not in x


def test_many_distinct_strings_become_free_text_without_suggestions() -> None:
    df = pd.DataFrame({"name": [f"person {i}" for i in range(200)], "n": range(200)})
    fields = schema.build_fields(df, ["name", "n"])
    assert fields[0]["kind"] == "text" and "options" not in fields[0]
    assert fields[0]["baseline"] is None and fields[0]["default"] is None
    assert schema.public_view(fields)[0].get("options") is None


def test_coercion_rules() -> None:
    df = pd.DataFrame({"n": [1.0, 2.0, 3.0], "i": [1, 2, 3]})
    n, i = schema.build_fields(df, ["n", "i"])
    assert schema.coerce(n, "1,5") == 1.5  # a decimal comma
    assert schema.coerce(i, "3") == 3
    for bad, code in (("x", "number"), ("nan", "number"), ("1e99", "range")):
        with pytest.raises(schema.FieldError) as exc:
            schema.coerce(n, bad)
        assert exc.value.code == code
    with pytest.raises(schema.FieldError) as exc:
        schema.coerce(i, "2.5")
    assert exc.value.code == "integer"
    with pytest.raises(schema.FieldError):
        schema.coerce(n, True)


# ---------------------------------------------------------- token handling


def test_the_link_is_shown_once_and_only_its_hash_is_stored(world: World) -> None:
    from pycaret_server.db import PublicForm
    from pycaret_server.db import session as sess_mod

    f = _make(world)
    token = f["token"]
    assert len(token) >= 43 and f["path"] == f"/f/{token}" and f["url"] == f"{BASE}/f/{token}"
    got = world.client.get(_form_url(f["dep"]), headers=world.h("editor")).json()
    assert token not in json.dumps(got) and "token" not in got["form"]
    with sess_mod.session_factory() as db:
        row = db.query(PublicForm).one()
        assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
        dump = json.dumps([row.title, row.description, row.fields, row.meta, row.decision])
        assert token not in dump


def test_unknown_malformed_and_disabled_links_answer_the_same_404(world: World) -> None:
    f = _make(world)
    token = f["token"]
    bodies = []
    for t in ("short", "a" * 43, "a" * 300, "x-y_z" * 9):
        r = world.client.get(f"/api/v1/public/forms/{t}")
        assert r.status_code == 404
        bodies.append(r.text)
    _patch(world, f["dep"], enabled=False)
    r = world.client.get(f"/api/v1/public/forms/{token}")
    assert r.status_code == 404
    bodies.append(r.text)
    assert len(set(bodies)) == 1
    page = world.client.get(f"/f/{token}")
    assert page.status_code == 404 and page.headers["cache-control"] == "no-store"
    assert _predict(world, token, _answers(f)).status_code == 404
    assert world.client.post(f"/f/{token}", data=_answers(f)).status_code == 404


def test_rotating_kills_the_old_link_and_starts_the_new(world: World) -> None:
    f = _make(world)
    old = f["token"]
    assert world.client.get(f"/f/{old}").status_code == 200
    r = world.client.post(_form_url(f["dep"]) + "/rotate", headers=world.h("editor"))
    assert r.status_code == 200, r.text
    new = r.json()["token"]
    assert new != old and r.json()["token_rotated_at"]
    assert world.client.get(f"/f/{old}").status_code == 404
    assert _predict(world, old, _answers(f)).status_code == 404
    assert world.client.get(f"/f/{new}").status_code == 200
    assert _predict(world, new, _answers(f)).status_code == 200


def test_disable_and_enable_and_delete(world: World) -> None:
    f = _make(world)
    token = f["token"]
    assert _patch(world, f["dep"], enabled=False).json()["enabled"] is False
    assert world.client.get(f"/f/{token}").status_code == 404
    assert _patch(world, f["dep"], enabled=True).json()["enabled"] is True
    assert world.client.get(f"/f/{token}").status_code == 200
    d = world.client.delete(_form_url(f["dep"]), headers=world.h("editor"))
    assert d.status_code == 204
    assert world.client.get(f"/f/{token}").status_code == 404
    assert world.client.get(_form_url(f["dep"]), headers=world.h("editor")).json()["form"] is None


def test_turning_public_sharing_off_closes_forms_for_good(world: World) -> None:
    f = _make(world)
    r = world.client.put(
        f"/api/v1/workspaces/{world.ws}/share-settings",
        json={"public_sharing_enabled": False},
        headers=world.h("admin"),
    )
    assert r.status_code == 200
    assert world.client.get(f"/f/{f['token']}").status_code == 404
    world.client.put(
        f"/api/v1/workspaces/{world.ws}/share-settings",
        json={"public_sharing_enabled": True},
        headers=world.h("admin"),
    )
    assert world.client.get(f"/f/{f['token']}").status_code == 404  # not revived
    assert _create(world, f["dep"]).status_code == 409  # the (disabled) form still exists


def test_no_public_address_means_no_form(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    f = _make(world)
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", "")
    get_settings.cache_clear()
    assert world.client.get(f"/f/{f['token']}").status_code == 404


# ------------------------------------------------------------ permissions


def test_only_editors_manage_forms(world: World) -> None:
    dep = _prepare(world)
    assert _create(world, dep, "wsviewer").status_code == 403
    assert _create(world, dep, "outsider").status_code == 404
    r = world.client.post(_form_url(dep), json={})  # no credentials
    assert r.status_code in (401, 403)
    f = _make(world, dep, "editor")
    viewer = world.client.get(_form_url(dep), headers=world.h("wsviewer"))
    assert viewer.status_code == 200 and viewer.json()["form"]["id"] == f["id"]
    assert _patch(world, dep, "wsviewer", title="x").status_code == 403
    assert world.client.delete(_form_url(dep), headers=world.h("wsviewer")).status_code == 403
    assert world.client.get(_form_url(dep), headers=world.h("outsider")).status_code == 404


def test_one_form_per_deployment_and_the_deployment_must_be_active(world: World) -> None:
    dep = _prepare(world)
    _make(world, dep)
    again = _create(world, dep)
    assert again.status_code == 409 and again.json()["code"] == "form_exists"


def test_a_paused_deployment_cannot_get_a_form(world: World) -> None:
    dep = _prepare(world, status="paused")
    r = _create(world, dep)
    assert r.status_code == 409 and r.json()["code"] == "form_deployment_not_active"


def test_an_api_key_cannot_mint_a_link(world: World) -> None:
    from pycaret_server.auth.scopes import ROUTE_SCOPE_OVERRIDES, SESSION_ONLY

    only = frozenset({SESSION_ONLY})
    form = "/api/v1/deployments/{deployment_id}/form"
    for method, path in (
        ("POST", form),
        ("POST", form + "/rotate"),
        ("PATCH", form),
        ("DELETE", form),
        ("PUT", form + "/logo"),
        ("DELETE", form + "/logo"),
    ):
        assert ROUTE_SCOPE_OVERRIDES[(method, path)] == only, (method, path)


# --------------------------------------------------------------- the page


def test_the_page_is_strict_script_free_and_has_no_cors(world: World) -> None:
    f = _make(world, title="Loan check", description="Answer six questions.")
    r = world.client.get(f"/f/{f['token']}", headers={"Origin": "https://evil.example"})
    assert "Report this form" in r.text
    assert r.status_code == 200
    csp = r.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "script" not in csp and "frame-ancestors 'none'" in csp
    assert "form-action 'self'" in csp
    assert "noindex" in r.headers["x-robots-tag"]
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}
    html = r.text
    assert "<script" not in html.lower() and "javascript:" not in html.lower()
    assert "Loan check" in html and "Answer six questions." in html
    assert "Made with mlflow" in html and ">Predict<" in html
    assert 'type="date"' in html and 'type="number"' in html and "<select" in html
    assert "madrid" in html  # the training categories are the choices
    for secret in ("loan-model-v1", w_id(world), "Loan model", f["dep"], "admin@example.com", "age_in_years"):
        assert secret not in html
    pre = world.client.options(
        f"/api/v1/public/forms/{f['token']}/predict",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in {k.lower() for k in pre.headers}
    j = world.client.get(f"/api/v1/public/forms/{f['token']}", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in {k.lower() for k in j.headers}


def w_id(world: World) -> str:
    return world.ws


def test_the_page_speaks_spanish_and_never_prefills_training_values(world: World) -> None:
    f = _make(world)
    es = world.client.get(f"/f/{f['token']}?lang=es")
    assert ">Predecir<" in es.text and "Hecho con mlflow" in es.text and 'lang="es"' in es.text
    by_accept = world.client.get(f"/f/{f['token']}", headers={"Accept-Language": "es-ES,es;q=0.9"})
    assert ">Predecir<" in by_accept.text
    assert 'value=""' in es.text and 'selected' not in es.text


def test_submitting_the_page_shows_the_result_in_plain_words_and_the_reasons(world: World) -> None:
    f = _make(world)
    body = _answers(f)
    r = world.client.post(f"/f/{f['token']}?lang=en", data=body)
    assert r.status_code == 200, r.text
    assert "The model predicts" in r.text and "What pushed this result" in r.text
    assert "sure" in r.text and "<progress" in r.text
    assert "approve" in r.text or "reject" in r.text
    assert 'value="52"' in r.text  # the answers stay in the form
    es = world.client.post(f"/f/{f['token']}?lang=es", data=body)
    assert "El modelo predice" in es.text and "Qué empujó este resultado" in es.text


def test_a_bad_page_answer_shows_the_message_next_to_the_field(world: World) -> None:
    f = _make(world)
    body = _answers(f, age="abc", city="paris")
    r = world.client.post(f"/f/{f['token']}?lang=en", data=body)
    assert r.status_code == 422
    assert "Enter a number." in r.text and "Choose one of the options." in r.text
    assert "Some answers need your attention." in r.text
    assert 'value="abc"' in r.text and "The model predicts" not in r.text


def test_oversized_page_posts_are_refused(world: World) -> None:
    f = _make(world)
    r = world.client.post(f"/f/{f['token']}", content=b"a=" + b"x" * 40_000,
                          headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 413 and r.json()["code"] == "form_body_too_large"


# ------------------------------------------------------------- predictions


def test_json_prediction_with_plain_result_and_top_reasons(world: World) -> None:
    f = _make(world)
    r = _predict(world, f["token"], _answers(f))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["prediction"] in CLASSES and 0.5 <= out["confidence"] <= 1
    assert out["decision"] is None
    reasons = out["reasons"]
    assert 1 <= len(reasons) <= 5
    assert {x["direction"] for x in reasons} <= {"up", "down"}
    assert all(0 < x["strength"] <= 1 and "effect" not in x for x in reasons)
    assert reasons[0]["strength"] == 1.0
    labels = {x["label"] for x in f["fields"]}
    assert {x["label"] for x in reasons} <= labels


def test_the_explanation_names_the_feature_that_drove_the_result(world: World) -> None:
    f = _make(world)
    # lima adds a lot to approval in the training rule: it must lead the reasons
    r = _predict(world, f["token"], _answers(f, city="lima", age=45, income=30000))
    first = r.json()["reasons"][0]
    assert first["label"] == "City" and first["value"] == "lima" and first["direction"] == "up"
    r2 = _predict(world, f["token"], _answers(f, city="lima", age=19, income=15000))
    assert r2.json()["prediction"] == "reject" or r2.json()["confidence"] > 0.5


def test_explanation_unit_regression_and_directions() -> None:
    from sklearn.linear_model import LinearRegression

    rng = np.random.RandomState(1)
    X = pd.DataFrame({"a": rng.normal(size=200), "b": rng.normal(size=200), "c": rng.normal(size=200)})
    y = 5 * X["a"] - 2 * X["b"] + 0.0 * X["c"]
    model = LinearRegression().fit(X, y)
    fields = schema.build_fields(X, ["a", "b", "c"])
    for f in fields:
        f["baseline"] = 0.0
    out = explain.predict_with_reasons(model, fields, {"a": 2.0, "b": 3.0, "c": 1.0}, None)
    assert out["confidence"] is None and out["decision"] is None
    by = {r["key"]: r for r in out["reasons"]}
    assert by["f0"]["direction"] == "up" and by["f1"]["direction"] == "down"
    assert "f2" not in by  # a feature with no effect is not listed
    assert out["reasons"][0]["key"] == "f0" and out["reasons"][0]["strength"] == 1.0
    assert abs(by["f0"]["effect"] - 10.0) < 1e-6 and abs(by["f1"]["effect"] + 6.0) < 1e-6


def test_hidden_fields_are_never_explained_and_use_their_fixed_value() -> None:
    from sklearn.linear_model import LinearRegression

    X = pd.DataFrame({"a": [0.0, 1.0, 2.0, 3.0], "b": [0.0, 1.0, 0.0, 1.0]})
    model = LinearRegression().fit(X, X["a"] * 2 + X["b"])
    fields = schema.build_fields(X, ["a", "b"])
    fields[1]["hidden"], fields[1]["default"] = True, 1.0
    row, errors = schema.validate_input(fields, {"f0": "2"})
    assert errors == {} and row == {"a": 2.0, "b": 1.0}
    out = explain.predict_with_reasons(model, fields, row, None)
    assert [r["key"] for r in out["reasons"]] == ["f0"]
    assert abs(out["prediction"] - 5.0) < 1e-6


def test_decision_at_the_editors_threshold(world: World) -> None:
    f = _make(world)
    r = _patch(
        world,
        f["dep"],
        decision={"positive_class": "approve", "threshold": 0.8, "yes_text": "Approved", "no_text": "Review"},
    )
    assert r.status_code == 200 and r.json()["decision"]["threshold"] == 0.8
    sure = _predict(world, f["token"], _answers(f, city="lima", age=75, income=50000)).json()
    assert sure["decision"]["positive"] is True and sure["decision"]["text"] == "Approved"
    unsure = _predict(world, f["token"], _answers(f, city="quito", age=20, income=20000)).json()
    assert unsure["decision"]["positive"] is False and unsure["decision"]["text"] == "Review"
    page = world.client.post(f"/f/{f['token']}?lang=en", data=_answers(f, city="lima", age=75, income=50000))
    assert "Approved" in page.text and "against a limit of 80" in page.text
    assert _patch(world, f["dep"], decision=None).json()["decision"] is None
    assert _predict(world, f["token"], _answers(f)).json()["decision"] is None


def test_a_decision_needs_two_known_classes(world: World) -> None:
    f = _make(world)
    for dec in (
        {"positive_class": "maybe", "threshold": 0.5, "yes_text": "Y", "no_text": "N"},
        {"positive_class": "approve", "threshold": 1.5, "yes_text": "Y", "no_text": "N"},
    ):
        assert _patch(world, f["dep"], decision=dec).status_code in (400, 422)


# -------------------------------------------------------------- validation


@pytest.mark.parametrize(
    ("over", "field", "code"),
    [
        ({"age": "abc"}, "age", "number"),
        ({"age": 41.5}, "age", "integer"),
        ({"age": 10_000_000}, "age", "range"),
        ({"age": True}, "age", "number"),
        ({"income": "1e999"}, "income", "number"),
        ({"city": "paris"}, "city", "choice"),
        ({"city": ["lima"]}, "city", "choice"),
        ({"member": "maybe"}, "member", "choice"),
        ({"joined": "01/06/2021"}, "joined", "date"),
        ({"joined": "3021-01-01"}, "joined", "date"),
        ({"joined": "2021-02-31"}, "joined", "date"),
        ({"age": ""}, "age", "required"),
        ({"city": None}, "city", "required"),
    ],
)
def test_answers_are_validated_against_the_schema(world: World, over, field, code) -> None:
    f = _make(world)
    values = _answers(f, **over)
    key = _fields(f)[field]["key"]
    if over.get(field, "x") is None:
        values.pop(key, None)
    r = _predict(world, f["token"], values)
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == "form_invalid_input" and body["params"]["errors"][key] == code


def test_unknown_keys_and_column_names_are_refused(world: World) -> None:
    f = _make(world)
    values = {**_answers(f), "age": 30, "extra": 1}
    r = _predict(world, f["token"], values)
    assert r.status_code == 422 and r.json()["params"]["errors"] == {"age": "unknown", "extra": "unknown"}
    r = world.client.post(f"/api/v1/public/forms/{f['token']}/predict", json={"values": {}, "other": 1})
    assert r.status_code == 400 and r.json()["code"] == "form_body_invalid"


def test_every_error_code_has_a_page_message() -> None:
    from pycaret_server.pubform import page

    for lang in page.LANGS:
        for code in schema.ERROR_CODES:
            assert page.T[lang]["e_" + code]
    assert set(page.T["en"]) == set(page.T["es"])


# ---------------------------------------------------- hiding and renaming


def test_hidden_fields_leave_the_page_and_take_the_fixed_value(world: World, monkeypatch) -> None:
    f = _make(world)
    by = _fields(f)
    city = by["city"]["key"]
    r = _patch(world, f["dep"], fields=[{"key": city, "hidden": True, "default": "quito"}])
    assert r.status_code == 200, r.text
    assert _fields(r.json())["city"]["hidden"] is True and _fields(r.json())["city"]["default"] == "quito"
    public = world.client.get(f"/api/v1/public/forms/{f['token']}").json()
    assert city not in {x["key"] for x in public["fields"]} and len(public["fields"]) == 4
    html = world.client.get(f"/f/{f['token']}").text
    assert 'name="%s"' % city not in html and "quito" not in html and "madrid" not in html
    seen: dict = {}
    real = explain.predict_with_reasons

    def spy(pipe, fields, row, decision):
        seen.update(row)
        return real(pipe, fields, row, decision)

    monkeypatch.setattr("pycaret_server.api.public_forms.explain.predict_with_reasons", spy)
    ok = _predict(world, f["token"], _answers(f, city=None))
    assert ok.status_code == 200, ok.text
    assert seen["city"] == "quito"
    assert city not in {x["key"] for x in ok.json()["reasons"]}
    override = _predict(world, f["token"], _answers(f, city="lima"))  # a stranger cannot override it
    assert override.status_code == 422 and override.json()["params"]["errors"] == {city: "unknown"}


def test_a_hidden_default_must_fit_the_field(world: World) -> None:
    f = _make(world)
    by = _fields(f)
    for edit in (
        {"key": by["city"]["key"], "hidden": True, "default": "paris"},
        {"key": by["age"]["key"], "hidden": True, "default": "abc"},
        {"key": by["age"]["key"], "hidden": True, "default": None},
        {"key": "f99", "hidden": True},
    ):
        r = _patch(world, f["dep"], fields=[edit])
        assert r.status_code == 422 and r.json()["code"] == "form_field_invalid", edit
    assert _fields(world.client.get(_form_url(f["dep"]), headers=world.h("editor")).json()["form"])["city"][
        "hidden"
    ] is False


def test_at_least_one_field_stays_visible(world: World) -> None:
    f = _make(world)
    edits = [{"key": x["key"], "hidden": True, "default": x["default"]} for x in f["fields"]]
    r = _patch(world, f["dep"], fields=edits)
    assert r.status_code == 422 and r.json()["code"] == "form_needs_visible_field"


def test_labels_and_help_are_renamed_and_cleaned(world: World) -> None:
    f = _make(world)
    age = _fields(f)["age"]["key"]
    r = _patch(
        world,
        f["dep"],
        title="  Credit‮ check  ",
        description="Hola",
        fields=[{"key": age, "label": "Your age", "help": "In years​, not months"}],
    )
    assert r.status_code == 200
    assert r.json()["title"] == "Credit check"
    html = world.client.get(f"/f/{f['token']}").text
    assert "Your age" in html and "In years, not months" in html and "Credit check" in html
    pub = {x["key"]: x for x in world.client.get(f"/api/v1/public/forms/{f['token']}").json()["fields"]}
    assert pub[age]["label"] == "Your age" and pub[age]["help"] == "In years, not months"
    assert set(pub[age]) == {"key", "kind", "label", "help", "integer"}  # nothing else leaks


def test_script_in_texts_is_escaped(world: World) -> None:
    f = _make(world)
    age = _fields(f)["age"]["key"]
    _patch(world, f["dep"], title="<script>alert(1)</script>",
           fields=[{"key": age, "label": "<img src=x onerror=1>"}])
    html = world.client.get(f"/f/{f['token']}").text
    assert "<script>alert" not in html and "<img src=x" not in html and "&lt;script&gt;" in html


# ----------------------------------------------------------------- logo


def _logo(w: World, dep: str, data: bytes, ctype: str, who: str = "editor"):
    return w.client.put(_form_url(dep) + "/logo", content=data, headers={**w.h(who), "content-type": ctype})


def test_logo_upload_type_and_size_caps(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    f = _make(world)
    assert world.client.get(f"/f/{f['token']}/logo").status_code == 404
    assert 'class="logo"' not in world.client.get(f"/f/{f['token']}").text
    assert _logo(world, f["dep"], PNG, "image/png").json()["has_logo"] is True
    page = world.client.get(f"/f/{f['token']}").text
    assert f'src="/f/{f["token"]}/logo?v=' in page
    img = world.client.get(f"/f/{f['token']}/logo")
    assert img.status_code == 200 and img.content.startswith(b"\x89PNG")
    assert img.headers["content-type"] == "image/png"
    assert img.headers["x-content-type-options"] == "nosniff"
    svg = _logo(world, f["dep"], b"<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>", "image/svg+xml")
    assert svg.status_code == 415 and svg.json()["code"] == "form_logo_type"
    assert _logo(world, f["dep"], b"GIF89a" + b"0" * 64, "image/png").status_code == 415  # lies about its type
    assert _logo(world, f["dep"], b"x" * 10, "image/png").status_code == 415
    assert _logo(world, f["dep"], _image(fmt="JPEG"), "image/png").status_code == 415  # jpeg named png
    assert _logo(world, f["dep"], PNG[:40], "image/png").status_code == 415  # cut short
    monkeypatch.setenv("PYCARET_FORM_LOGO_MAX_BYTES", "2000")
    get_settings.cache_clear()
    big = _logo(world, f["dep"], PNG + b"0" * 3000, "image/png")
    assert big.status_code == 413 and big.json()["code"] == "form_logo_too_large"
    assert _logo(world, f["dep"], PNG, "image/png", who="wsviewer").status_code == 403
    assert world.client.delete(_form_url(f["dep"]) + "/logo", headers=world.h("editor")).status_code == 204
    assert world.client.get(f"/f/{f['token']}/logo").status_code == 404


# --------------------------------------------------------------- limits


def test_per_ip_rate_limit_on_predictions(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    f = _make(world)
    monkeypatch.setenv("PYCARET_RATE_LIMIT_FORM_PREDICT_IP", "2")
    get_settings.cache_clear()
    codes = [_predict(world, f["token"], _answers(f)).status_code for _ in range(4)]
    assert codes == [200, 200, 429, 429]
    page = world.client.post(f"/f/{f['token']}?lang=en", data=_answers(f))
    assert page.status_code == 429 and "Too many tries" in page.text and "Retry-After" in page.headers
    assert world.client.get(f"/f/{f['token']}").status_code == 200  # reading is a separate budget


def test_per_form_rate_limit_covers_every_address(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    f = _make(world)
    monkeypatch.setenv("PYCARET_RATE_LIMIT_FORM_PREDICT_FORM", "3")
    get_settings.cache_clear()
    codes = [_predict(world, f["token"], _answers(f), headers={"X-Forwarded-For": f"10.0.0.{i}"}).status_code for i in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3:] == [429, 429]


def test_view_and_guess_limits(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    f = _make(world)
    monkeypatch.setenv("PYCARET_RATE_LIMIT_FORM_MISS_IP", "2")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_FORM_VIEW_IP", "50")
    get_settings.cache_clear()
    codes = [world.client.get(f"/f/{'a' * 43}{i}").status_code for i in range(3)]
    assert codes[:2] == [404, 404] and codes[2] == 429
    assert world.client.get(f"/f/{f['token']}").status_code == 200  # a real link still opens
    monkeypatch.setenv("PYCARET_RATE_LIMIT_FORM_VIEW_IP", "2")
    get_settings.cache_clear()
    assert [world.client.get(f"/f/{f['token']}").status_code for _ in range(3)][-1] == 429


def test_invalid_answers_still_count_against_the_rate_limit(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    f = _make(world)
    monkeypatch.setenv("PYCARET_RATE_LIMIT_FORM_PREDICT_IP", "2")
    get_settings.cache_clear()
    codes = [_predict(world, f["token"], {}).status_code for _ in range(3)]
    assert codes == [422, 422, 429]


def test_monthly_cap_by_plan_counts_only_good_predictions(world: World, monkeypatch) -> None:
    from pycaret_server.api import public_forms as pf

    f = _make(world)
    monkeypatch.setattr(pf, "month_cap", lambda db, ws: 2)
    assert _predict(world, f["token"], {}).status_code == 422  # invalid: not counted
    assert _predict(world, f["token"], _answers(f)).status_code == 200
    assert _predict(world, f["token"], _answers(f)).status_code == 200
    r = _predict(world, f["token"], _answers(f))
    assert r.status_code == 429 and r.json()["code"] == "form_monthly_cap_reached" and r.json()["params"]["max"] == 2
    page = world.client.post(f"/f/{f['token']}?lang=en", data=_answers(f))
    assert page.status_code == 429 and "monthly limit" in page.text
    got = world.client.get(_form_url(f["dep"]), headers=world.h("editor")).json()["form"]
    assert got["predictions_total"] == 2 and got["predictions_month"] == 2 and got["last_used_at"]
    # deleting and recreating the form does not give the month back
    world.client.delete(_form_url(f["dep"]), headers=world.h("editor"))
    g = _create(world, f["dep"]).json()
    assert _patch(world, f["dep"], enabled=True).status_code == 200
    assert g["predictions_total"] == 0 and g["predictions_month"] == 2
    assert _predict(world, g["token"], _answers(g)).status_code == 429


def test_plan_caps_exist_and_self_hosted_is_unlimited(world: World) -> None:
    from pycaret_server.api.public_forms import month_cap
    from pycaret_server.config import DEFAULT_PLAN_LIMITS
    from pycaret_server.db import session as sess_mod

    caps = [DEFAULT_PLAN_LIMITS[p]["max_form_predictions_per_month"] for p in ("free", "pro", "team")]
    assert caps == sorted(caps) and caps[0] > 0
    with sess_mod.session_factory() as db:
        assert month_cap(db, world.ws) is None


def test_forms_per_workspace_are_capped(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_FORM_MAX_PER_WORKSPACE", "1")
    get_settings.cache_clear()
    _make(world)
    from pycaret_server.db import Deployment, Pipeline
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        p = db.query(Pipeline).one()
        d = Deployment(workspace_id=world.ws, pipeline_id=p.id, endpoint_slug="second-one", status="active",
                       auth_mode="workspace", created_by=world.ids["admin"])
        db.add(d)
        db.commit()
        dep2 = d.id
    r = _create(world, dep2)
    assert r.status_code == 409 and r.json()["code"] == "form_limit_reached"


def test_a_paused_deployment_makes_the_form_unavailable(world: World) -> None:
    from pycaret_server.db import Deployment
    from pycaret_server.db import session as sess_mod

    f = _make(world)
    with sess_mod.session_factory() as db:
        db.get(Deployment, f["dep"]).status = "paused"
        db.commit()
    r = _predict(world, f["token"], _answers(f))
    assert r.status_code == 503 and r.json()["code"] == "form_unavailable"
    page = world.client.post(f"/f/{f['token']}?lang=en", data=_answers(f))
    assert page.status_code == 503 and "temporarily unavailable" in page.text


def test_a_model_that_fails_gives_a_generic_error_and_no_count(world: World, monkeypatch) -> None:
    f = _make(world)

    def boom(*_a, **_k):
        raise RuntimeError("secret internals /srv/models/x.pkl")

    monkeypatch.setattr("pycaret_server.api.public_forms.explain.predict_with_reasons", boom)
    r = _predict(world, f["token"], _answers(f))
    assert r.status_code == 400 and r.json()["code"] == "form_prediction_failed"
    assert "secret" not in r.text and "pkl" not in r.text
    got = world.client.get(_form_url(f["dep"]), headers=world.h("editor")).json()["form"]
    assert got["predictions_total"] == 0


# ------------------------------------------------- logs and the audit trail


def test_tokens_are_redacted_in_logs_and_not_audited(world: World) -> None:
    from pycaret_server.db import AuditLog
    from pycaret_server.db import session as sess_mod
    from pycaret_server.sharing.redact import redact_path

    f = _make(world)
    token = f["token"]
    for raw in (f"/f/{token}", f"/f/{token}/logo", f"/api/v1/public/forms/{token}/predict"):
        assert token not in redact_path(f'POST {raw} HTTP/1.1')
    assert "<redacted>" in redact_path(f"/f/{token}")
    _predict(world, token, _answers(f))
    world.client.post(f"/f/{token}", data=_answers(f))
    with sess_mod.session_factory() as db:
        paths = [r.path for r in db.query(AuditLog).all()]
    assert not [p for p in paths if token in p or p.startswith("/f/")]
    assert not [p for p in paths if "/public/forms" in p]
    assert any(p.endswith("/form") for p in paths)  # the editor's own changes are audited
    with sess_mod.session_factory() as db:
        dumped = json.dumps([r.payload for r in db.query(AuditLog).all()], default=str)
    assert token not in dumped


def test_form_predictions_do_not_touch_the_deployments_own_logs(world: World) -> None:
    from pycaret_server.db import Deployment, PredictionLog
    from pycaret_server.db import session as sess_mod

    f = _make(world)
    assert _predict(world, f["token"], _answers(f)).status_code == 200
    with sess_mod.session_factory() as db:
        assert db.query(PredictionLog).count() == 0
        assert db.get(Deployment, f["dep"]).inference_count == 0


def test_the_deployments_own_auth_does_not_decide(world: World) -> None:
    """A workspace-only deployment still answers the form; the deployment route still refuses strangers."""
    f = _make(world)
    assert _predict(world, f["token"], _answers(f)).status_code == 200
    direct = world.client.post("/api/v1/deployments/loan-model-v1/predict", json={"rows": [{"age": 1}]})
    assert direct.status_code in (401, 403, 404)


def test_migration_is_the_single_head_and_reversible() -> None:
    import re
    from pathlib import Path

    versions = Path(__file__).resolve().parents[1] / "pycaret_server" / "migrations" / "versions"
    revs, downs = {}, set()
    for p in versions.glob("*.py"):
        s = p.read_text(encoding="utf8")
        r = re.search(r"^revision(?:: str)?\s*=\s*[\"'](\w+)[\"']", s, re.M).group(1)
        revs[r] = s
        down = re.search(r"^down_revision[^=]*=\s*(.*)$", s, re.M).group(1)
        downs |= set(re.findall(r"[\"'](\w+)[\"']", down))
    heads = [r for r in revs if r not in downs]
    # Later migrations (compute agents) chain on top of this one: one head, and it descends from ours.
    assert len(heads) == 1, heads
    chain, cur = set(), heads[0]
    while cur in revs:
        chain.add(cur)
        down = re.search(r"^down_revision[^=]*=\s*[\"'](\w+)[\"']", revs[cur], re.M)
        cur = down.group(1) if down else None
    assert "c5f1a8d3e7b9" in chain
    assert "def downgrade" in revs["c5f1a8d3e7b9"] and "drop_table(\"public_forms\")" in revs["c5f1a8d3e7b9"]


# ============================================================ review round
# M1: the body is capped and read after the guard and the token lookup


def _post_json(w: World, token: str, body, **kw):
    return w.client.post(
        f"/api/v1/public/forms/{token}/predict",
        content=body,
        headers={"content-type": "application/json"},
        **kw,
    )


def test_json_predict_body_is_capped_after_the_token_lookup(world: World) -> None:
    f = _make(world)
    big = json.dumps({"values": {"f0": "x" * 100_000}})
    r = _post_json(world, f["token"], big)
    assert r.status_code == 413 and r.json()["code"] == "form_body_too_large"
    # an unknown token never gets its body read: 404 whatever it sends
    assert _post_json(world, "a" * 43, big).status_code == 404

    def chunks():
        for _ in range(50):
            yield b" " * 2000

    assert _post_json(world, f["token"], chunks()).status_code == 413  # no length declared


def test_the_guard_runs_before_the_body_is_parsed(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    f = _make(world)
    monkeypatch.setenv("PYCARET_RATE_LIMIT_FORM_VIEW_IP", "1")
    get_settings.cache_clear()
    assert _predict(world, f["token"], _answers(f)).status_code == 200
    assert _post_json(world, f["token"], b"{not json").status_code == 429  # limited before the body


@pytest.mark.parametrize(
    "body",
    [
        b"{not json",
        b"[]",
        b'{"values": 3}',
        b'{"values": {"f0": NaN}}',
        b'{"values": {"f0": Infinity}}',
        b'{"values": {"f0": "\\u0000"}}',
        b'{"values": {"f0": "\\ud800"}}',
        b"\xff\xfe\x00",
        b'{"values": ' + b"[" * 15_000 + b"]" * 15_000 + b"}",
        b'{"values": ' + b"[" * 100_000 + b"]" * 100_000 + b"}",
        b'{"values": {"f0": ' + b"9" * 5000 + b"}}",
    ],
)
def test_hostile_json_bodies_never_reach_a_500(world: World, body: bytes) -> None:
    f = _make(world)
    r = _post_json(world, f["token"], body)
    assert r.status_code in (400, 413, 422), (r.status_code, r.text[:200])


def test_the_page_post_checks_the_token_before_reading_the_body(world: World) -> None:
    r = world.client.post(f"/f/{'a' * 43}", content=b"x=" + b"y" * 20_000)
    assert r.status_code == 404


def test_nginx_caps_the_public_api_bodies() -> None:
    import re
    from pathlib import Path

    conf = (Path(__file__).resolve().parents[3] / "infra" / "docker" / "nginx.ui.conf").read_text(
        encoding="utf8"
    )
    blocks = {
        m.group(1).strip(): m.group(2) for m in re.finditer(r"location\s+([^{]+)\{(.*?)\n  \}", conf, re.S)
    }
    for loc in ("/f/", "~ ^/api/v1/public/(shares|forms)/"):
        assert "client_max_body_size 64k;" in blocks[loc], loc


# S1: categories


def test_rare_and_mostly_distinct_categories_are_not_published() -> None:
    df = pd.DataFrame(
        {
            "city": ["zeta"] * 40 + ["alpha"] * 20 + ["rare"] * 2,
            "name": [f"person {i}" for i in range(62)],
            "mixed": (["a"] * 30 + ["b"] * 20 + [f"u{i}" for i in range(12)]),
        }
    )
    city, name, mixed = schema.build_fields(df, ["city", "name", "mixed"])
    assert city["kind"] == "choice" and city["options"] == ["alpha", "zeta"]  # alphabetical, no 'rare'
    assert city["baseline"] == "zeta"
    assert name["kind"] == "text" and "options" not in name
    assert mixed["kind"] == "choice" and mixed["options"] == ["a", "b"]  # singletons suppressed
    only_rare = schema.build_fields(pd.DataFrame({"c": ["x", "y", "z"] * 2}), ["c"])[0]
    assert only_rare["kind"] == "text"  # nothing left to offer
    assert "rare" in schema.build_fields(df, ["city"], min_count=1)[0]["options"]


def test_the_threshold_of_rare_categories_is_configurable(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_FORM_MIN_CATEGORY_COUNT", "100000")
    get_settings.cache_clear()
    f = _make(world)
    assert _fields(f)["city"]["kind"] == "text"
    assert "madrid" not in world.client.get(f"/f/{f['token']}").text


def test_a_new_form_is_not_public_until_it_is_published(world: World) -> None:
    f = _make(world, publish=False)
    assert f["enabled"] is False
    assert world.client.get(f"/f/{f['token']}").status_code == 404
    assert _predict(world, f["token"], _answers(f)).status_code == 404
    assert _patch(world, f["dep"], enabled=True).status_code == 200
    html = world.client.get(f"/f/{f['token']}").text
    assert html.index("lima") < html.index("madrid") < html.index("quito")  # alphabetical


def test_publishing_needs_the_workspace_switch_on(world: World) -> None:
    f = _make(world, publish=False)
    world.client.put(
        f"/api/v1/workspaces/{world.ws}/share-settings",
        json={"public_sharing_enabled": False},
        headers=world.h("admin"),
    )
    r = _patch(world, f["dep"], enabled=True)
    assert r.status_code == 403 and r.json()["code"] == "public_sharing_disabled"


# S2 / S4: limits


def test_the_per_ip_limit_also_counts_across_forms(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings
    from pycaret_server.db import Deployment, Pipeline
    from pycaret_server.db import session as sess_mod

    f1 = _make(world)
    with sess_mod.session_factory() as db:
        p = db.query(Pipeline).one()
        d = Deployment(
            workspace_id=world.ws, pipeline_id=p.id, endpoint_slug="second-one", status="active",
            auth_mode="workspace", created_by=world.ids["admin"],
        )
        db.add(d)
        db.commit()
        dep2 = d.id
    f2 = _make(world, dep2)
    monkeypatch.setenv("PYCARET_RATE_LIMIT_FORM_PREDICT_IP_GLOBAL", "3")
    get_settings.cache_clear()
    codes = [_predict(world, f["token"], _answers(f)).status_code for f in (f1, f2, f1, f2, f1)]
    assert codes == [200, 200, 200, 429, 429]


def test_the_per_ip_daily_budget(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    f = _make(world)
    monkeypatch.setenv("PYCARET_RATE_LIMIT_FORM_PREDICT_IP_DAY", "2")
    get_settings.cache_clear()
    assert [_predict(world, f["token"], _answers(f)).status_code for _ in range(3)] == [200, 200, 429]


def test_the_form_daily_cap_stops_a_form_for_everybody(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    f = _make(world)
    monkeypatch.setenv("PYCARET_FORM_DAILY_CAP", "2")
    get_settings.cache_clear()
    codes = [_predict(world, f["token"], _answers(f)).status_code for _ in range(4)]
    assert codes == [200, 200, 429, 429]


def test_the_monthly_budget_is_taken_atomically(world: World) -> None:
    from pycaret_server.api import public_forms as pf
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as a, sess_mod.session_factory() as b:
        assert [pf._reserve_usage(a, world.ws, 2), pf._reserve_usage(b, world.ws, 2)] == [True, True]
        assert pf._reserve_usage(a, world.ws, 2) is False
        assert pf._reserve_usage(b, world.ws, 2) is False
        assert pf.month_usage(a, world.ws) == 2  # never past the cap
        pf._release_usage(b, world.ws)
        assert pf._reserve_usage(a, world.ws, 2) is True
        assert pf._reserve_usage(a, world.ws, None) is True  # unlimited plans just count
        assert pf.month_usage(b, world.ws) == 3
    with sess_mod.session_factory() as c:
        assert pf._reserve_usage(c, world.ws, 0) is False


def test_a_failed_prediction_gives_the_slot_back(world: World, monkeypatch) -> None:
    from pycaret_server.api import public_forms as pf
    from pycaret_server.db import session as sess_mod

    f = _make(world)
    monkeypatch.setattr(pf, "month_cap", lambda db, ws: 1)
    real = explain.predict_with_reasons

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(pf.explain, "predict_with_reasons", boom)
    assert _predict(world, f["token"], _answers(f)).status_code == 400
    with sess_mod.session_factory() as db:
        assert pf.month_usage(db, world.ws) == 0
    monkeypatch.setattr(pf.explain, "predict_with_reasons", real)
    assert _predict(world, f["token"], _answers(f)).status_code == 200  # the one slot was still there
    assert _predict(world, f["token"], _answers(f)).status_code == 429


# S3: no 500 whatever the number

WEIRD = [
    10**400, -(10**400), 10**16, 1e308, -1e308, 5e-324, "9" * 400, "1e999", "-1e999", "nan", "inf",
    "0x10", "123", "1,2,3", "1.2.3", " ", "\t", "\x00", "a" * 5000, [], {}, [1], {"a": 1},
    True, False, None, 0, -1, 2**63, 2**64, float(2**70), "2021-13-45", "0000-00-00", "9999-99-99",
]


def test_coercion_only_ever_raises_a_field_error() -> None:
    df = pd.DataFrame(
        {
            "n": np.linspace(0, 10, 12),
            "i": np.arange(12),
            "c": ["a"] * 6 + ["b"] * 6,
            "y": [True, False] * 6,
            "d": pd.date_range("2021-01-01", periods=12).strftime("%Y-%m-%d"),
            "t": [f"name {k}" for k in range(12)],
        }
    )
    fields = schema.build_fields(df, list(df.columns))
    assert [f["kind"] for f in fields] == ["number", "number", "choice", "yesno", "date", "text"]
    for field in fields:
        for raw in WEIRD:
            try:
                schema.coerce(field, raw)
            except schema.FieldError as exc:
                assert exc.code in schema.ERROR_CODES
    row, errors = schema.validate_input(fields, {f["key"]: 10**400 for f in fields})
    assert set(errors) <= {f["key"] for f in fields}


def test_huge_numbers_over_the_wire_are_coded_not_500(world: World) -> None:
    f = _make(world)
    age = _fields(f)["age"]["key"]
    for literal in ("1" * 400, "-" + "9" * 300, '"1e999"', '"' + "1" * 4000 + '"', "1" * 4000):
        r = _post_json(world, f["token"], '{"values": {"%s": %s}}' % (age, literal))
        assert r.status_code in (400, 422), (literal[:20], r.status_code, r.text[:120])
    page = world.client.post(f"/f/{f['token']}?lang=en", data={age: "9" * 300})
    assert page.status_code == 422


def test_the_editor_cannot_save_a_huge_default_either(world: World) -> None:
    f = _make(world)
    age = _fields(f)["age"]["key"]
    r = world.client.patch(
        _form_url(f["dep"]),
        content='{"fields": [{"key": "%s", "hidden": true, "default": %s}]}' % (age, "9" * 300),
        headers={**world.h("editor"), "content-type": "application/json"},
    )
    assert r.status_code == 422 and r.json()["code"] == "form_field_invalid"


# S9: defaults


def test_defaults_do_not_leak_internal_names(world: World) -> None:
    f = _make(world)
    assert f["title"] == "Prediction form" and "Loan" not in f["title"]
    labels = {x["column"]: x["label"] for x in f["fields"]}
    assert labels == {
        "age": "Age", "income": "Income", "city": "City", "member": "Member", "joined": "Joined"
    }
    html = world.client.get(f"/f/{f['token']}").text
    for raw in ("loan-model-v1", "Loan model"):
        assert raw not in html


def test_range_errors_are_generic_and_the_range_is_wide(world: World) -> None:
    f = _make(world)
    assert _predict(world, f["token"], _answers(f, age=1000)).status_code == 200  # far outside the data
    r = world.client.post(f"/f/{f['token']}?lang=en", data=_answers(f, age="99999999"))
    assert r.status_code == 422 and "outside the allowed range" in r.text
    message = r.text.split('class="err"')[1].split("</div>")[0].split(">")[-1]  # the text, not the id
    assert not any(ch.isdigit() for ch in message)  # no limit is named
    by = _fields(f)
    assert "lo" not in by["age"] and "hi" not in by["age"]


# S6: report link and operator kill switch


def test_the_page_has_a_report_link_with_the_form_id_not_the_token(world: World) -> None:
    f = _make(world)
    html = world.client.get(f"/f/{f['token']}?lang=es").text
    assert "mailto:contacto@mymlflow.com?subject=Report%20form%20" + f["id"] in html
    assert "Denunciar este formulario" in html
    mail = html.split("mailto:")[1].split('"')[0]
    assert f["token"] not in mail


def test_the_operator_can_kill_a_form_by_id(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    f = _make(world)
    assert world.client.get(f"/f/{f['token']}").status_code == 200
    monkeypatch.setenv("PYCARET_FORM_DISABLED_IDS", f"other-id, {f['id']}")
    get_settings.cache_clear()
    assert world.client.get(f"/f/{f['token']}").status_code == 404
    assert world.client.get(f"/f/{f['token']}/logo").status_code == 404
    assert world.client.get(f"/api/v1/public/forms/{f['token']}").status_code == 404
    assert _predict(world, f["token"], _answers(f)).status_code == 404
    still = world.client.get(_form_url(f["dep"]), headers=world.h("editor")).json()["form"]
    assert still["enabled"] is True  # the editor's own settings are untouched
    monkeypatch.setenv("PYCARET_FORM_DISABLED_IDS", "")
    get_settings.cache_clear()
    assert world.client.get(f"/f/{f['token']}").status_code == 200


# S7 / S8: the logo


def test_the_logo_is_decoded_shrunk_and_stripped(world: World) -> None:
    import io

    from PIL import Image
    from PIL.PngImagePlugin import PngInfo

    f = _make(world)
    info = PngInfo()
    info.add_text("Author", "secret-author-name")
    out = io.BytesIO()
    Image.new("RGB", (900, 700), (10, 20, 30)).save(out, "PNG", pnginfo=info)
    assert b"secret-author-name" in out.getvalue()
    assert _logo(world, f["dep"], out.getvalue(), "image/png").status_code == 200
    got = world.client.get(f"/f/{f['token']}/logo")
    assert b"secret-author-name" not in got.content
    img = Image.open(io.BytesIO(got.content))
    assert img.format == "PNG" and max(img.size) <= 400 and not img.info.get("Author")
    exif = Image.Exif()
    exif[0x010E] = "gps-and-camera-info"
    jpg = io.BytesIO()
    Image.new("RGB", (50, 50), (1, 2, 3)).save(jpg, "JPEG", exif=exif)
    assert b"gps-and-camera-info" in jpg.getvalue()
    assert _logo(world, f["dep"], jpg.getvalue(), "image/jpeg").status_code == 200
    got = world.client.get(f"/f/{f['token']}/logo")
    assert got.headers["content-type"] == "image/png" and b"gps-and-camera-info" not in got.content
    assert _logo(world, f["dep"], _image(30, 30, "WEBP"), "image/webp").status_code == 200


def test_a_logo_with_too_many_pixels_is_refused_before_it_is_decoded(world: World, monkeypatch) -> None:
    import struct
    import zlib

    from pycaret_server.config import get_settings

    f = _make(world)
    r = _logo(world, f["dep"], _image(2000, 1000, "PNG", optimize=True), "image/png")
    assert r.status_code == 413 and r.json()["code"] == "form_logo_dimensions"  # 2 MP > 1 MP
    assert _logo(world, f["dep"], _image(1000, 1000), "image/png").status_code == 200
    # a small file that declares 60000 x 60000 pixels
    raw = bytearray(PNG)
    ihdr = struct.pack(">IIBBBBB", 60000, 60000, 8, 2, 0, 0, 0)
    raw[16:29] = ihdr
    raw[29:33] = struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))
    bomb = _logo(world, f["dep"], bytes(raw), "image/png")
    assert bomb.status_code == 413 and bomb.json()["code"] == "form_logo_dimensions"
    monkeypatch.setenv("PYCARET_FORM_LOGO_MAX_PIXELS", "10000")
    get_settings.cache_clear()
    assert _logo(world, f["dep"], _image(200, 200), "image/png").status_code == 413


def test_the_logo_route_caches_by_version_and_the_page_never_loads_the_blob(world: World) -> None:
    import sqlalchemy as sa

    from pycaret_server.api import public_forms as pf
    from pycaret_server.db import session as sess_mod

    f = _make(world)
    _logo(world, f["dep"], _image(40, 40), "image/png")
    page = world.client.get(f"/f/{f['token']}").text
    version = page.split("logo?v=")[1].split('"')[0]
    assert len(version) == 16
    first = world.client.get(f"/f/{f['token']}/logo?v={version}")
    assert first.headers["etag"] == f'"{version}"'
    cache = first.headers["cache-control"]
    assert "immutable" in cache and "max-age=31536000" in cache
    again = world.client.get(
        f"/f/{f['token']}/logo?v={version}", headers={"If-None-Match": first.headers["etag"]}
    )
    assert again.status_code == 304 and not again.content
    stale = world.client.get(f"/f/{f['token']}/logo?v=old")
    assert stale.status_code == 200 and "immutable" not in stale.headers["cache-control"]
    _logo(world, f["dep"], _image(41, 41), "image/png")  # a new version, a new URL
    assert f"logo?v={version}" not in world.client.get(f"/f/{f['token']}").text
    with sess_mod.session_factory() as db:
        form = pf.find_live_form(db, f["token"])
        assert form is not None and "logo" in sa.inspect(form).unloaded  # a page never reads the blob


# S10


def test_field_keys_are_escaped_in_ids() -> None:
    from pycaret_server.pubform import page

    field = {"key": 'f0"><script>', "kind": "text", "label": "L", "help": "H"}
    html = page.render_page(
        {"id": "x", "title": "T", "description": "", "has_logo": False, "fields": [field], "meta": {}},
        lang="en", token="t" * 43, base_url="https://x.test",
    )
    assert "<script>" not in html and 'id="in-f0&quot;&gt;&lt;script&gt;"' in html


def test_the_logo_body_is_read_after_the_person_is_known(world: World) -> None:
    f = _make(world)
    huge = b"x" * 500_000
    assert _logo(world, f["dep"], huge, "image/png", who="wsviewer").status_code == 403
    assert _logo(world, f["dep"], huge, "image/png").status_code == 413
    anon = world.client.put(
        _form_url(f["dep"]) + "/logo", content=huge, headers={"content-type": "image/png"}
    )
    assert anon.status_code in (401, 403)


def test_another_workspaces_deployment_looks_like_a_missing_one(world: World) -> None:
    f = _make(world)
    missing = "00000000-0000-0000-0000-000000000000"
    h = world.h("outsider")
    a = world.client.get(_form_url(f["dep"]), headers=h)
    b = world.client.get(_form_url(missing), headers=h)
    assert a.status_code == b.status_code == 404 and a.json() == b.json()
    assert world.client.patch(_form_url(f["dep"]), json={}, headers=h).status_code == 404
    assert world.client.post(_form_url(f["dep"]) + "/rotate", headers=h).status_code == 404
    assert world.client.delete(_form_url(f["dep"]), headers=h).status_code == 404
    put = world.client.put(
        _form_url(f["dep"]) + "/logo", content=PNG, headers={**h, "content-type": "image/png"}
    )
    assert put.status_code == 404


def test_a_form_stops_when_its_owner_leaves_and_a_new_owner_revives_it(world: World) -> None:
    from pycaret_server.db import WorkspaceMember
    from pycaret_server.db import session as sess_mod

    f = _make(world)  # published by "editor"
    assert world.client.get(f"/f/{f['token']}").status_code == 200
    with sess_mod.session_factory() as db:
        db.query(WorkspaceMember).filter_by(workspace_id=world.ws, user_id=world.ids["editor"]).delete()
        db.commit()
    assert world.client.get(f"/f/{f['token']}").status_code == 404
    assert _predict(world, f["token"], _answers(f)).status_code == 404
    assert _patch(world, f["dep"], "wsadmin", enabled=True).status_code == 200  # another editor takes over
    assert world.client.get(f"/f/{f['token']}").status_code == 200


def test_deleting_the_deployment_deletes_its_form(world: World) -> None:
    from pycaret_server.db import PublicForm
    from pycaret_server.db import session as sess_mod

    f = _make(world)
    r = world.client.delete(f"/api/v1/deployments/{f['dep']}", headers=world.h("editor"))
    assert r.status_code == 204, r.text
    with sess_mod.session_factory() as db:
        assert db.query(PublicForm).count() == 0
    assert world.client.get(f"/f/{f['token']}").status_code == 404


# ------------------------------------------------------- second review: small fixes


def test_the_json_route_needs_a_json_content_type(world: World) -> None:
    f = _make(world)
    url = f"/api/v1/public/forms/{f['token']}/predict"
    body = json.dumps({"values": _answers(f)})
    for ctype in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data"):
        r = world.client.post(url, content=body, headers={"content-type": ctype})
        assert r.status_code == 415 and r.json()["code"] == "form_body_type", ctype
    assert world.client.post(url, content=body).status_code == 415  # none at all
    ok = world.client.post(url, content=body, headers={"content-type": "Application/JSON; charset=utf-8"})
    assert ok.status_code == 200
    # an unknown link is still a 404 first: the type is checked after the token
    miss = world.client.post(f"/api/v1/public/forms/{'a' * 43}/predict", content=body,
                             headers={"content-type": "text/plain"})
    assert miss.status_code == 404


def test_too_many_posted_fields_is_a_413_not_a_500(world: World) -> None:
    f = _make(world)
    many = "&".join(f"k{i}=1" for i in range(500))
    r = world.client.post(f"/f/{f['token']}", content=many,
                          headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 413 and r.json()["code"] == "form_body_too_large"
    fine = "&".join(f"{k}={v}" for k, v in _answers(f).items())
    assert world.client.post(f"/f/{f['token']}", content=fine,
                             headers={"content-type": "application/x-www-form-urlencoded"}).status_code == 200


def test_the_logo_is_opened_as_the_declared_format_only(world: World, monkeypatch) -> None:
    from PIL import Image

    f = _make(world)
    seen: list = []
    real = Image.open

    def spy(fp, mode="r", formats=None):
        seen.append(formats)
        return real(fp, mode, formats)

    monkeypatch.setattr(Image, "open", spy)
    assert _logo(world, f["dep"], _image(20, 20, "WEBP"), "image/webp").status_code == 200
    assert _logo(world, f["dep"], _image(20, 20, "GIF"), "image/png").status_code == 415
    assert seen == [["WEBP"], ["PNG"]]


def test_the_pillow_floor_is_11_and_the_installed_version_meets_it() -> None:
    from pathlib import Path

    import PIL

    toml = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf8")
    assert '"pillow>=11"' in toml
    assert int(PIL.__version__.split(".")[0]) >= 11
