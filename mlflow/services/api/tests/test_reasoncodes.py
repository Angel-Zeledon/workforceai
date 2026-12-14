"""Adverse-action reason codes: table, contributions, selection, stability, notice, API and outputs."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_model_report import _setup

from pycaret_server.errors import ApiError
from pycaret_server.reasoncodes import engine as eng
from pycaret_server.reasoncodes import notice as notice_mod
from pycaret_server.reasoncodes import select as sel
from pycaret_server.reasoncodes import service as svc
from pycaret_server.reasoncodes import stability as stab
from pycaret_server.reasoncodes import table as tbl

# --------------------------------------------------------------------------- table


def test_tokens_split_names_and_protected_words_are_whole_tokens() -> None:
    assert tbl.tokens("debtRatio") == ["debt", "ratio"]
    assert tbl.tokens("monthly_income_2") == ["monthly", "income", "2"]
    assert tbl.looks_protected("age") and tbl.looks_protected("Edad_titular")
    assert tbl.looks_protected("zip_code") and tbl.looks_protected("sex")
    # Substrings are not words: mortgage, usage and percentage are fine.
    assert not tbl.looks_protected("mortgage_balance")
    assert not tbl.looks_protected("card_usage")
    assert not tbl.looks_protected("percentage_late")
    # The age of an account is not the age of a person.
    assert not tbl.looks_protected("account_age_months")
    assert tbl.looks_protected("customer_age")


def test_suggestions_are_deterministic_grouped_and_flag_protected_inputs() -> None:
    feats = ["monthly_income", "debt_ratio", "sex", "income", "shoe_size", "zip"]
    a = tbl.suggest_entries(feats, {"debt_ratio": 0.9})
    b = tbl.suggest_entries(list(reversed(feats)), {"debt_ratio": 0.9})
    assert a == b
    by_feat = {f: e for e in a for f in e["features"]}
    assert by_feat["debt_ratio"]["code"] == "R01"  # most important input first
    assert by_feat["debt_ratio"]["text"]["en"] == "Debt is high relative to income"
    assert "deuda" in by_feat["debt_ratio"]["text"]["es"].lower()
    # Two inputs about income share one code.
    assert by_feat["income"] is by_feat["monthly_income"]
    assert (
        by_feat["shoe_size"]["generic"] is True
        and "shoe size" in by_feat["shoe_size"]["text"]["en"]
    )
    for f in ("sex", "zip"):
        assert by_feat[f]["allowed"] is False and by_feat[f]["code"].startswith("X")
    assert tbl.normalize_entries(a, feats)  # a suggestion is a valid table


def _entry(code: str, feats: list[str], en: str = "x", es: str = "y", allowed: bool = True) -> dict:
    return {"code": code, "features": feats, "allowed": allowed, "text": {"en": en, "es": es}}


def test_normalize_rejects_bad_tables_with_a_coded_error() -> None:
    feats = ["a", "b"]
    ok = tbl.normalize_entries([_entry("R01", ["a"]), _entry("R02", ["b"])], feats)
    assert [e["code"] for e in ok] == ["R01", "R02"]
    for bad in (
        [_entry("R01", ["a"]), _entry("r01", ["b"])],  # same code twice
        [_entry("R01", ["a"]), _entry("R02", ["a"])],  # an input in two codes
        [_entry("R 1", ["a"])],  # not a valid code
        [_entry("R01", ["a"], es="")],  # allowed, but no Spanish text
        [_entry("R01", [])],  # no inputs
        [_entry("R01", ["a"], en="x" * 300)],
    ):
        with pytest.raises(ApiError) as exc:
            tbl.normalize_entries(bad, feats)
        assert exc.value.code == "reasoncodes_bad_table" and exc.value.status_code == 422
    with pytest.raises(ApiError) as exc:
        tbl.normalize_entries([_entry("R01", ["nope"])], feats)
    assert exc.value.code == "reasoncodes_feature_unknown"
    # A not-allowed code needs no text.
    assert tbl.normalize_entries([_entry("X01", ["a"], "", "", allowed=False)], feats)


def test_warnings_flag_forbidden_inputs_the_model_uses_and_unmapped_ones() -> None:
    entries = [
        _entry("R01", ["a"]),
        _entry("X01", ["b"], "", "", allowed=False),
        _entry("R09", ["age"]),
    ]
    kinds = {w["kind"]: w for w in tbl.table_warnings(entries, ["a", "b", "c", "age"])}
    assert kinds["forbidden_used"]["features"] == ["b"]
    assert kinds["unmapped"]["features"] == ["c"]
    assert kinds["protected_looking_allowed"]["features"] == ["age"]
    assert tbl.table_warnings([_entry("R01", ["a"])], ["a"]) == []


# --------------------------------------------------------------------------- contributions


def _model(n: int = 600, seed: int = 0):
    from sklearn.linear_model import LogisticRegression

    rng = np.random.RandomState(seed)
    X = pd.DataFrame({"x1": rng.normal(size=n), "x2": rng.normal(size=n), "x3": rng.normal(size=n)})
    y = (2.5 * X["x1"] + 0.6 * X["x2"] + rng.normal(scale=0.5, size=n) > 0).astype(int)
    return LogisticRegression().fit(X, y), X


def _ref(pipe, X: pd.DataFrame, n: int = 60) -> eng.Reference:
    r = X.head(n).reset_index(drop=True)
    return eng.Reference(X=r, scores=eng.adverse_score(pipe, r, "1", "yes"), info={"rows": n})


def _budget() -> eng.Budget:
    return eng.Budget(10**8, 120)


def test_shapley_adds_up_exactly_against_a_single_reference_row() -> None:
    pipe, X = _model()
    one = X.head(1)
    ref = eng.Reference(
        X=pd.concat([one] * 4, ignore_index=True),
        scores=np.repeat(eng.adverse_score(pipe, one, "1", "yes"), 4),
        info={},
    )
    rows = X.iloc[100:110]
    c, f_x = eng.contributions(
        pipe, rows, ref, positive="1", adverse="yes", method="shapley", budget=_budget()
    )
    assert c.shape == (10, 3)
    assert np.allclose(c.sum(axis=1), f_x - ref.scores[0], atol=1e-9)


@pytest.mark.parametrize("method", eng.METHODS)
def test_the_driving_input_is_the_biggest_contributor_toward_denial(method: str) -> None:
    pipe, X = _model()
    ref = _ref(pipe, X)
    row = pd.DataFrame({"x1": [3.0], "x2": [0.0], "x3": [0.0]})
    c, f_x = eng.contributions(
        pipe, row, ref, positive="1", adverse="yes", method=method, budget=_budget()
    )
    assert f_x[0] > 0.9
    assert c[0].argmax() == 0 and c[0, 0] > 0.1
    # The other side: the same row as an adverse "no" has the opposite sign for x1.
    c2, _ = eng.contributions(
        pipe, row, ref, positive="1", adverse="no", method=method, budget=_budget()
    )
    assert c2[0, 0] < 0


def test_a_row_gets_the_same_answer_alone_or_in_a_batch() -> None:
    pipe, X = _model()
    ref = _ref(pipe, X)
    rows = X.iloc[200:230]
    batch, _ = eng.contributions(
        pipe, rows, ref, positive="1", adverse="yes", method="shapley", budget=_budget()
    )
    alone, _ = eng.contributions(
        pipe, rows.iloc[[7]], ref, positive="1", adverse="yes", method="shapley", budget=_budget()
    )
    assert np.allclose(batch[7], alone[0])
    again, _ = eng.contributions(
        pipe, rows, ref, positive="1", adverse="yes", method="shapley", budget=_budget()
    )
    assert np.array_equal(batch, again)


def test_caps_stop_with_a_coded_error() -> None:
    pipe, X = _model()
    ref = _ref(pipe, X)
    with pytest.raises(ApiError) as exc:
        eng.contributions(
            pipe,
            X.head(300),
            ref,
            positive="1",
            adverse="yes",
            method="shapley",
            budget=eng.Budget(1000, 60),
        )
    assert exc.value.code == "reasoncodes_too_costly" and exc.value.status_code == 422
    with pytest.raises(ApiError) as exc:
        eng.contributions(
            pipe,
            X.head(50),
            ref,
            positive="1",
            adverse="yes",
            method="shapley",
            budget=eng.Budget(10**8, 1e-9),
        )
    assert exc.value.code == "reasoncodes_timeout" and exc.value.status_code == 504
    assert eng.estimate_evals("shapley", 100, 11, 50) == 100 * 8 * 10 + 100
    with pytest.raises(ApiError) as exc:
        eng.adverse_score(pipe, X.head(2), "nope", "yes")
    assert exc.value.code == "reasoncodes_needs_probabilities"


# --------------------------------------------------------------------------- selection


def test_pick_ranks_pushes_toward_denial_and_never_returns_forbidden_or_unmapped() -> None:
    feats = ["a", "b", "c", "d", "e"]
    entries = [
        _entry("R02", ["b"]),
        _entry("R01", ["a"]),
        _entry("R03", ["c", "d"]),
        _entry("X01", ["e"], "", "", allowed=False),
    ]
    #                    a      b      c      d     e
    contrib = np.array([[0.10, 0.10, 0.05, 0.04, 0.50], [-0.2, 0.0005, -0.01, 0.0, 0.1]])
    rows = sel.pick(contrib, feats, entries, top_n=4, min_contribution=0.001)
    # a and b tie: the code breaks it. c and d are summed. e is never a reason.
    assert [r["code"] for r in rows[0]] == ["R01", "R02", "R03"]
    assert rows[0][2]["impact"] == pytest.approx(0.09) and rows[0][2]["features"] == ["c", "d"]
    assert [r["rank"] for r in rows[0]] == [1, 2, 3]
    assert rows[1] == []  # nothing allowed pushed toward denial: no reason, not a made-up one
    assert [
        r["code"] for r in sel.pick(contrib, feats, entries, top_n=2, min_contribution=0.001)[0]
    ] == ["R01", "R02"]
    texts = sel.with_texts(rows[0], entries, "es")
    assert texts[0]["text"] == "y" and texts[0]["text_en"] == "x"
    assert (
        sel.exclusion_of(entries, "e") == "not_allowed"
        and sel.exclusion_of(entries, "zzz") == "unmapped"
    )
    shown = sel.top_features(contrib[0], {"e": 1}, feats, entries, limit=2)
    assert shown[0]["feature"] == "e" and shown[0]["excluded"] == "not_allowed"


def test_flatten_gives_the_file_columns_and_the_crm_hook() -> None:
    rs = [{"code": "R01", "text": "One"}, {"code": "R05", "text": "Five"}]
    flat = svc.flatten(rs, 3)
    assert flat == {
        "reason_1_code": "R01",
        "reason_1_text": "One",
        "reason_2_code": "R05",
        "reason_2_text": "Five",
        "reason_3_code": "",
        "reason_3_text": "",
        "reason_codes": "R01|R05",
    }
    assert svc.crm_fields is svc.flatten


# --------------------------------------------------------------------------- stability


def _ctx(entries: list[dict]) -> tuple[svc.Ctx, dict]:
    pipe, X = _model()
    hold = X.iloc[300:].reset_index(drop=True)
    p = eng.adverse_score(pipe, hold, "1", "yes")
    ref = _ref(pipe, X, 60)
    ctx = svc.Ctx(
        pipe=pipe,
        uri="u",
        features=list(X.columns),
        holdout=hold,
        p_pos=p,
        ref=ref,
        positive="1",
        threshold=0.5,
    )
    return ctx, {**svc.default_cfg(entries), "enabled": True, "language": "en", "top_n": 4}


def test_stability_warns_when_one_reason_covers_most_denials() -> None:
    ctx, cfg = _ctx([_entry("R01", ["x1"]), _entry("R02", ["x2"]), _entry("R03", ["x3"])])
    report = stab.run_check(ctx, cfg, _budget(), features=ctx.features)
    assert report["denials"] > 20 and report["no_reason_rate"] < 0.1
    codes = {c["code"]: c for c in report["codes"]}
    assert codes["R01"]["share"] > 0.8
    dominant = [w["code"] for w in report["warnings"] if w["kind"] == "dominant_reason"]
    assert "R01" in dominant
    # Near-identical rows keep their first reason.
    assert report["stability"]["pairs"] > 10 and report["stability"]["top1_agreement"] >= 0.8
    assert not [w for w in report["warnings"] if w["kind"] == "unstable"]


def test_stability_flags_a_forbidden_input_that_drives_denials() -> None:
    entries = [
        _entry("X01", ["x1"], "", "", allowed=False),
        _entry("R02", ["x2"]),
        _entry("R03", ["x3"]),
    ]
    ctx, cfg = _ctx(entries)
    report = stab.run_check(ctx, cfg, _budget(), features=ctx.features)
    assert report["excluded_drivers"][0]["feature"] == "x1"
    assert report["excluded_drivers"][0]["excluded"] == "not_allowed"
    kinds = {w["kind"] for w in report["warnings"]}
    assert "protected_driving" in kinds and "forbidden_used" in kinds
    assert "R01" not in {c["code"] for c in report["codes"]}


def test_twins_move_floats_a_little_and_leave_text_alone() -> None:
    X = pd.DataFrame({"f": np.linspace(0, 100, 50), "n": range(50), "s": ["a"] * 50})
    t = stab.twins(X, X)
    spread = X["f"].std()
    assert np.abs(t["f"] - X["f"]).max() <= 0.01 * spread + 1e-9 and (t["f"] != X["f"]).any()
    assert t["n"].tolist() == X["n"].tolist() and t["s"].tolist() == X["s"].tolist()
    assert t.equals(stab.twins(X, X))


# --------------------------------------------------------------------------- notice


def test_notice_is_escaped_bilingual_and_has_no_script() -> None:
    html = notice_mod.render(
        language="es",
        kind="denial",
        reasons=[{"code": "R01", "text": "La deuda es alta <b>"}],
        organization="Banco <script>alert(1)</script>",
        applicant_name='Ana "X" & Co',
        reference="REF-1",
        decision_date="2026-12-09",
        contact="ayuda@example.com",
        footer_text="Texto legal del banco",
    )
    assert "Aviso de los motivos" in html and "R01" in html and "REF-1" in html
    assert "<script" not in html.lower() and "&lt;script&gt;" in html and "&lt;b&gt;" in html
    assert "Ana &quot;X&quot; &amp; Co" in html and "Texto legal del banco" in html
    en = notice_mod.render(language="en", kind="hold", reasons=[])
    assert "Notice of the reasons" in en and "put your operation on hold" in en
    assert "No specific reason" in en
    assert notice_mod.clean_date("2026-01-02") == "2026-01-02"
    with pytest.raises(ApiError) as exc:
        notice_mod.clean_date("02/01/2026")
    assert exc.value.code == "reasoncodes_notice_bad_input"
    with pytest.raises(ApiError):
        notice_mod.clean("organization", "x" * 500)


# --------------------------------------------------------------------------- API


@pytest.fixture
def world(client) -> World:  # noqa: F811
    w = make_world(client)
    _setup(w, "classification")
    return w


RULE = {"positive_class": "yes", "threshold": 0.5, "mode": "recommended"}


def _deployment(w: World, *, rule: bool = True, slug: str = "rc-dep") -> str:
    from pycaret_server.db import Deployment, Pipeline, Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        stored = db.get(Trial, w.trial).stored_path
        p = Pipeline(workspace_id=w.ws, name=slug, stored_path=stored, created_by=w.ids["admin"])
        db.add(p)
        db.flush()
        d = Deployment(
            workspace_id=w.ws,
            pipeline_id=p.id,
            trial_id=w.trial,
            run_id=w.run,
            endpoint_slug=slug,
            status="active",
            auth_mode="workspace",
            created_by=w.ids["admin"],
            decision_rule={"trial_id": w.trial, **RULE} if rule else None,
        )
        db.add(d)
        db.commit()
        return d.id


def _url(dep: str, tail: str = "") -> str:
    return f"/api/v1/deployments/{dep}/reason-codes{tail}"


def _table(a_allowed: bool = True) -> list[dict]:
    return [
        {
            "code": "R01",
            "features": ["a"],
            "allowed": a_allowed,
            "text": {"en": "A is high", "es": "A es alto"},
        },
        {
            "code": "R02",
            "features": ["b"],
            "allowed": True,
            "text": {"en": "B is high", "es": "B es alto"},
        },
        {
            "code": "R03",
            "features": ["seg"],
            "allowed": True,
            "text": {"en": "Segment", "es": "Segmento"},
        },
    ]


def _save(w: World, dep: str, who: str = "editor", **over):
    body = {"enabled": True, "entries": _table(), **over}
    return w.client.put(_url(dep), json=body, headers=w.h(who))


def test_get_suggests_a_draft_until_something_is_saved(world: World) -> None:
    w = world
    dep = _deployment(w)
    r = w.client.get(_url(dep), headers=w.h("viewer"))
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["saved"] is False and b["enabled"] is False and b["top_n"] == 4
    assert sorted(b["features"]) == ["a", "b", "seg"]
    assert {f for e in b["entries"] for f in e["features"]} == {"a", "b", "seg"}
    assert b["decision_rule"] == {"positive_class": "yes", "threshold": 0.5}
    assert w.client.get(_url(dep)).status_code == 401
    s = w.client.post(_url(dep, "/suggest"), headers=w.h("viewer")).json()
    assert s["entries"] == b["entries"] and s["advisory"] is False


def test_saving_needs_a_writer_a_valid_table_and_the_decision_rule(world: World) -> None:
    w = world
    dep = _deployment(w, rule=False)
    assert _save(w, dep, who="wsviewer").status_code == 403
    off = _save(w, dep, enabled=False)
    assert off.status_code == 200, off.text
    on = _save(w, dep)
    assert on.status_code == 409 and on.json()["code"] == "reasoncodes_needs_decision_rule"
    bad = _save(
        w,
        dep,
        enabled=False,
        entries=[{"code": "R01", "features": ["nope"], "text": {"en": "x", "es": "y"}}],
    )
    assert bad.status_code == 422 and bad.json()["code"] == "reasoncodes_feature_unknown"
    dup = _save(
        w, dep, enabled=False, entries=[*_table(), {"code": "R01", "features": [], "text": {}}]
    )
    assert dup.status_code == 422
    assert (
        w.client.put(
            _url(dep), json={"enabled": False, "entries": [], "extra": 1}, headers=w.h("editor")
        ).status_code
        == 422
    )


def test_the_version_goes_up_only_when_the_table_or_method_changes(world: World) -> None:
    w = world
    dep = _deployment(w)
    v1 = _save(w, dep).json()
    assert v1["saved"] and v1["table_version"] == 1 and v1["enabled"]
    same = _save(w, dep, enabled=False).json()
    assert same["table_version"] == 1 and same["enabled"] is False
    changed = _save(w, dep, method="occlusion", top_n=2).json()
    assert (
        changed["table_version"] == 2 and changed["method"] == "occlusion" and changed["top_n"] == 2
    )
    assert w.client.delete(_url(dep), headers=w.h("editor")).status_code == 204
    assert w.client.get(_url(dep), headers=w.h("viewer")).json()["saved"] is False


def _predict(w: World, rows: list[dict]):
    return w.client.post(
        "/api/v1/deployments/rc-dep/predict", json={"rows": rows}, headers=w.h("editor")
    )


DENIED = {"a": 3.0, "b": 0.0, "seg": "north"}
APPROVED = {"a": -3.0, "b": 0.0, "seg": "north"}


def test_online_predictions_carry_reasons_only_for_denials(world: World) -> None:
    w = world
    dep = _deployment(w)
    assert "reasons" not in _predict(w, [DENIED]).json()["predictions"][0]  # off until saved and on
    assert _save(w, dep, top_n=3).status_code == 200
    r = _predict(w, [DENIED, APPROVED, DENIED])
    assert r.status_code == 200, r.text
    body = r.json()
    p = body["predictions"]
    assert [x["decision"] for x in p] == ["yes", "no", "yes"]
    assert "reasons" not in p[1]
    assert p[0]["reasons"][0]["code"] == "R01" and p[0]["reasons"][0]["rank"] == 1
    assert (
        p[0]["reasons"][0]["text"] == "A is high" and p[0]["reasons"][0]["text_es"] == "A es alto"
    )
    assert len(p[0]["reasons"]) <= 3 and p[0]["reasons"] == p[2]["reasons"]
    info = body["reason_codes"]
    assert (
        info["top_n"] == 3
        and info["method"] == "shapley"
        and info["baseline"] in ("approved", "all")
    )
    assert info["table_version"] == 1 and info["adverse_rows"] == 2 and "error" not in info


def test_a_not_allowed_input_is_never_given_as_a_reason(world: World) -> None:
    w = world
    dep = _deployment(w)
    assert _save(w, dep, entries=_table(a_allowed=False)).status_code == 200
    body = _predict(w, [DENIED]).json()
    codes = [x["code"] for x in body["predictions"][0].get("reasons", [])]
    assert "R01" not in codes
    chk = w.client.post(_url(dep, "/check"), json={}, headers=w.h("editor"))
    assert chk.status_code == 200, chk.text
    assert chk.json()["excluded_drivers"][0]["feature"] == "a"
    assert "forbidden_used" in {
        x["kind"] for x in w.client.get(_url(dep), headers=w.h("viewer")).json()["warnings"]
    }


def test_a_failure_is_reported_in_the_response_not_hidden(world: World, monkeypatch) -> None:
    w = world
    dep = _deployment(w)
    assert _save(w, dep).status_code == 200
    monkeypatch.setenv("PYCARET_REASONCODES_MAX_EVALS", "1000")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    try:
        body = _predict(w, [DENIED] * 60).json()
    finally:
        monkeypatch.delenv("PYCARET_REASONCODES_MAX_EVALS")
        get_settings.cache_clear()
    assert [x["decision"] for x in body["predictions"]] == [
        "yes"
    ] * 60  # predictions still come back
    assert body["reason_codes"]["error"]["code"] == "reasoncodes_too_costly"
    assert "reasons" not in body["predictions"][0]


def test_preview_shows_reasons_inputs_and_why_one_was_left_out(world: World) -> None:
    w = world
    dep = _deployment(w)
    r = w.client.post(
        _url(dep, "/preview"),
        json={"sample": 6, "entries": _table(a_allowed=False)},
        headers=w.h("viewer"),
    )
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["source"] == "holdout" and len(b["rows"]) == 6 and b["baseline"]["rows"] > 0
    first = b["rows"][0]
    assert first["adverse"] and first["decision"] == "yes"
    assert all(x["code"] != "R01" for x in first["reasons"])
    assert any(
        t["feature"] == "a" and t["excluded"] == "not_allowed"
        for r_ in b["rows"]
        if r_["adverse"]
        for t in r_["top_inputs"]
    )
    mine = w.client.post(
        _url(dep, "/preview"), json={"rows": [DENIED, APPROVED]}, headers=w.h("viewer")
    ).json()
    assert [x["adverse"] for x in mine["rows"]] == [True, False] and mine["source"] == "sent"
    assert mine["rows"][0]["reasons"][0]["code"]  # the suggested table is used when none is saved
    too_many = w.client.post(
        _url(dep, "/preview"), json={"rows": [DENIED] * 40}, headers=w.h("viewer")
    )
    assert too_many.status_code == 413 and too_many.json()["code"] == "reasoncodes_too_many_rows"
    missing = w.client.post(_url(dep, "/preview"), json={"rows": [{"a": 1}]}, headers=w.h("viewer"))
    assert missing.status_code == 422
    nodec = _deployment(w, rule=False, slug="rc-norule")
    gone = w.client.post(_url(nodec, "/preview"), json={"sample": 2}, headers=w.h("viewer"))
    assert gone.status_code == 409 and gone.json()["code"] == "reasoncodes_needs_decision_rule"


def test_check_is_stored_with_the_table_and_read_back(world: World) -> None:
    w = world
    dep = _deployment(w)
    assert _save(w, dep).status_code == 200
    assert w.client.post(_url(dep, "/check"), json={}, headers=w.h("wsviewer")).status_code == 403
    r = w.client.post(_url(dep, "/check"), json={}, headers=w.h("editor"))
    assert r.status_code == 200, r.text
    rep = r.json()
    assert (
        rep["denials"] > 0 and rep["codes"][0]["code"] == "R01" and rep["stability"]["pairs"] >= 1
    )
    got = w.client.get(_url(dep), headers=w.h("viewer")).json()
    assert got["last_check"]["denials"] == rep["denials"] and got["last_check_at"]


def test_notice_from_codes_or_from_a_row_and_nothing_of_the_person_is_kept(world: World) -> None:
    w = world
    dep = _deployment(w)
    base = {
        "language": "es",
        "organization": "Caja <Sur>",
        "applicant_name": "Marta Pérez",
        "reference": "SOL-77",
    }
    nothing = w.client.post(
        _url(dep, "/notice"), json={**base, "codes": ["R01"]}, headers=w.h("viewer")
    )
    assert nothing.status_code == 409 and nothing.json()["code"] == "reasoncodes_not_configured"
    assert _save(w, dep).status_code == 200
    r = w.client.post(
        _url(dep, "/notice"), json={**base, "codes": ["R01", "R02"]}, headers=w.h("viewer")
    )
    assert r.status_code == 200, r.text
    assert (
        r.headers["content-type"].startswith("text/html")
        and "default-src 'none'" in r.headers["content-security-policy"]
    )
    assert (
        "A es alto" in r.text
        and "Marta P" in r.text
        and "Caja &lt;Sur&gt;" in r.text
        and "SOL-77" in r.text
    )
    row = w.client.post(
        _url(dep, "/notice"), json={**base, "language": "en", "row": DENIED}, headers=w.h("viewer")
    )
    assert row.status_code == 200 and "A is high" in row.text
    fine = w.client.post(
        _url(dep, "/notice"), json={**base, "row": APPROVED}, headers=w.h("viewer")
    )
    assert fine.status_code == 409 and fine.json()["code"] == "reasoncodes_not_adverse"
    both = w.client.post(
        _url(dep, "/notice"), json={**base, "row": DENIED, "codes": ["R01"]}, headers=w.h("viewer")
    )
    assert both.status_code == 422 and both.json()["code"] == "reasoncodes_notice_bad_input"
    unknown = w.client.post(
        _url(dep, "/notice"), json={**base, "codes": ["ZZ"]}, headers=w.h("viewer")
    )
    assert unknown.status_code == 422 and unknown.json()["code"] == "reasoncodes_unknown_code"
    from pycaret_server.db import AuditLog
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        logged = " ".join(str(a.payload) for a in db.query(AuditLog).all() if a.payload)
    assert "Marta" not in logged and "SOL-77" not in logged and "Caja" not in logged


# --------------------------------------------------------------------------- files


def _scored(w: World, rows: list[dict]):
    """A scored table like the batch and scheduled runs build, with the action rule applied."""
    from pycaret_server.api.decision import apply_rule_frame
    from pycaret_server.db import Deployment
    from pycaret_server.db import session as sess_mod
    from pycaret_server.serving import get_registry

    with sess_mod.session_factory() as db:
        d = db.query(Deployment).filter_by(endpoint_slug="rc-dep").one()
        uri = svc._artifact(db, d)
        df = pd.DataFrame(rows)
        preds, _ = get_registry().predict_frame(d.endpoint_slug, uri, df)
        cols = apply_rule_frame(d, preds)
        return df, preds, cols


def test_batch_and_scheduled_tables_get_reason_columns(world: World, monkeypatch) -> None:
    from pycaret_server.db import Deployment
    from pycaret_server.db import session as sess_mod

    w = world
    dep = _deployment(w)
    assert _save(w, dep, top_n=2).status_code == 200
    df, preds, cols = _scored(w, [DENIED, APPROVED, DENIED])
    with sess_mod.session_factory() as db:
        d = db.get(Deployment, dep)
        made, info = svc.frame_columns(db, d, df, preds, cols["decision"])
        assert list(made.columns) == [
            "reason_1_code",
            "reason_1_text",
            "reason_2_code",
            "reason_2_text",
            "reason_codes",
        ]
        assert made["reason_1_code"].tolist() == ["R01", "", "R01"]
        assert made["reason_codes"].iloc[1] == "" and info["adverse_rows"] == 2
        out = df.copy()
        out["reason_1_code"] = "mine"
        names = svc.add_columns(out, made)
        assert names["reason_1_code"] == "reason_1_code_predicted"  # the data's own column is kept
        # Off: nothing is added and nothing is computed.
        d.decision_rule = None
        assert svc.frame_columns(db, d, df, preds, cols["decision"]) is None
        d.decision_rule = {"trial_id": w.trial, **RULE}
        # A cap makes the run fail with the code (a denial list without its reasons would be wrong).
        monkeypatch.setenv("PYCARET_REASONCODES_MAX_EVALS", "1000")
        from pycaret_server.config import get_settings

        get_settings.cache_clear()
        try:
            big = pd.concat([df] * 100, ignore_index=True)
            big_preds = pd.concat([preds] * 100, ignore_index=True)
            with pytest.raises(ApiError) as exc:
                svc.frame_columns(db, d, big, big_preds, cols["decision"])
            assert exc.value.code == "reasoncodes_too_costly"
        finally:
            monkeypatch.delenv("PYCARET_REASONCODES_MAX_EVALS")
            get_settings.cache_clear()
