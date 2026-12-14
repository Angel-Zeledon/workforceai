"""Evidence-based confidence of zero-shot labeling: checks, second reading, human review."""

from __future__ import annotations

import csv
import io
import json

import pytest
from test_llm_extract import (  # noqa: F401 - fixtures
    PREVIEW,
    Smart,
    _classify,
    _setup,
    _wait,
    client,
    provider,
)

from pycaret_server.llm_extract import core

R = core.RowResult


def _classify_spec():
    return core.normalize_spec(
        {"mode": "classify", "text_column": "review", "labels": ["positive", "negative"]},
        ["review", "id"],
    )


def _extract_spec():
    return core.normalize_spec(
        {
            "mode": "extract",
            "text_column": "review",
            "fields": [
                {"name": "who", "type": "text"},
                {"name": "amount", "type": "number"},
                {"name": "day", "type": "date"},
            ],
        },
        ["review", "id"],
    )


# ------------------------------------------------------------------ pure rules


def test_band_comes_from_evidence_not_from_the_models_number():
    assert R({"label": "a"}, 0.99, False).band == "medium"  # checks passed, not cross-checked
    assert R({"label": "a"}, 0.99, False, agree=True).band == "high"
    assert R({"label": "a"}, 0.99, False, agree=False, reasons=[core.DISAGREE]).band == "low"
    assert R({"label": "a"}, 0.99, False, reasons=["model_hesitant"]).band == "low"
    assert R({"label": None}, 0.99, True, "no_label").band == "low"
    assert core.empty_row(_classify_spec()).band == "none"
    # A model that says 100% sure never reaches High without a second reading.
    assert R({"label": "a"}, 1.0, False).band != "high"


def test_result_survives_the_checkpoint_and_old_checkpoints_load():
    r = R({"label": "a"}, 0.7, False, agree=True)
    assert core.RowResult.from_json(r.as_json()).band == "high"
    old = {"v": {"label": None}, "c": 0.0, "u": True, "r": "no_label"}
    assert core.RowResult.from_json(old).reasons == ["no_label"]


def test_extracted_values_must_be_in_the_text():
    spec = _extract_spec()
    text = "Invoice from Acme Corp for 1,250.50 EUR due 03/02/2025"
    good = {"who": "acme corp", "amount": 1250.5, "day": "2025-02-03"}
    assert core.source_text_reasons(spec, good, text) == []
    bad = {"who": "Globex", "amount": 99, "day": "2024-07-15"}
    assert core.source_text_reasons(spec, bad, text) == [
        "not_in_text:who", "not_in_text:amount", "not_in_text:day",
    ]
    assert core.source_text_reasons(spec, {"who": None, "amount": None, "day": None}, text) == []
    # European decimal comma
    assert core.source_text_reasons(spec, {"who": None, "amount": 1250.5, "day": None}, "total 1.250,50") == []


def test_type_failures_are_reasons_and_texts_enable_the_source_check():
    spec = _extract_spec()
    cfg = {"results": [{"id": 0, "fields": {"who": "Globex", "amount": "lots", "day": None}, "confidence": 0.9}]}
    row = core.validate_batch(spec, [0], cfg, {0: "Acme paid"})[0]
    assert set(row.reasons) == {"invalid_value:amount", "not_in_text:who"} and row.band == "low"
    # without the text the source check is skipped (unit use), the type check is not
    row = core.validate_batch(spec, [0], cfg)[0]
    assert row.reasons == ["invalid_value:amount"]


def test_agreement_rules():
    spec = _classify_spec()
    a, b = R({"label": "positive"}, 0.9, False), R({"label": "positive"}, 0.5, False)
    core.apply_agreement(spec, a, b)
    assert a.agree is True and a.band == "high"
    c = R({"label": "positive"}, 0.9, False)
    core.apply_agreement(spec, c, R({"label": "negative"}, 0.9, False))
    assert c.agree is False and c.reasons == [core.DISAGREE] and c.band == "low"
    d = R({"label": "positive"}, 0.9, False)
    core.apply_agreement(spec, d, core.undetermined(spec, "no_answer"))  # provider gave nothing
    assert d.agree is None and d.band == "medium"
    e = R({"label": "positive"}, 0.9, False)
    core.apply_agreement(spec, e, R({"label": None}, 0.9, True, "no_label"))
    assert e.agree is False
    ex = _extract_spec()
    assert core.agrees(ex, R({"who": "A", "amount": 2, "day": None}, 1, False),
                       R({"who": " a ", "amount": 2.0, "day": None}, 1, False))
    assert not core.agrees(ex, R({"who": "A", "amount": 2, "day": None}, 1, False),
                           R({"who": "A", "amount": 3, "day": None}, 1, False))


def test_second_pass_is_a_different_reading():
    spec = core.normalize_spec(
        {"mode": "classify", "text_column": "review", "labels": ["positive", "negative", "neutral"]},
        ["review"],
    )
    items = [(0, "one"), (1, "two")]
    sa, ua = core.build_prompts(spec, items, "a")
    sb, ub = core.build_prompts(spec, items, "b")
    assert sa != sb and "from scratch" in sb
    da, db = json.loads(ua), json.loads(ub)
    assert da["task"]["labels"] == list(reversed(db["task"]["labels"]))
    assert [i["id"] for i in da["items"]] == [i["id"] for i in reversed(db["items"])]


def test_agreement_sample_is_stable_and_sized():
    rows = list(range(100))
    a = core.pick_for_agreement("job-1", rows, 0.2)
    assert len(a) == 20 and a == core.pick_for_agreement("job-1", rows, 0.2)
    assert a != core.pick_for_agreement("job-2", rows, 0.2)
    assert core.pick_for_agreement("job-1", rows, 1) == rows
    assert core.pick_for_agreement("job-1", rows, 0) == []
    assert len(core.pick_for_agreement("job-1", [5], 0.01)) == 1
    res = {0: R({"label": "a"}, 1, False), 1: R({"label": "a"}, 1, False, reasons=["x"]),
           2: R({"label": None}, 0, True, "no_label"), 3: R({"label": "a"}, 1, False, reasons=[core.DISAGREE])}
    assert core.agreement_candidates(res) == [0, 3]


def test_review_pool_and_calibration_math():
    results = {}
    for i in range(200):
        results[i] = R({"label": "a"}, 1, False, agree=True)  # high
    for i in range(200, 260):
        results[i] = R({"label": "a"}, 1, False)  # medium
    for i in range(260, 270):
        results[i] = R({"label": None}, 0, True, "no_label")  # low
    results[270] = core.empty_row(_classify_spec())
    pool = core.review_pool("j", results, 50)
    assert sum(1 for k in pool.values() if k == "low") == 10
    assert sum(1 for i, k in pool.items() if k == "sample" and results[i].band == "high") == 50
    assert sum(1 for i, k in pool.items() if k == "sample" and results[i].band == "medium") == 50
    assert 270 not in pool and pool == core.review_pool("j", results, 50)
    reviews = {i: {"verdict": "correct"} for i in range(0, 47)}
    reviews.update({i: {"verdict": "incorrect"} for i in range(47, 50)})
    cal = core.calibration(results, reviews)
    high = cal["bands"]["high"]
    assert (high["rows"], high["reviewed"], high["correct"], high["accuracy"]) == (200, 50, 47, 0.94)
    assert high["low"] < 0.94 < high["high"]
    assert cal["bands"]["medium"]["accuracy"] is None and cal["reviewed"] == 50
    lo, hi = core.wilson(0, 0)
    assert (lo, hi) == (0.0, 1.0)


def test_check_review():
    spec = _classify_spec()
    assert core.check_review(spec, "correct", None) == ("correct", None)
    assert core.check_review(spec, "incorrect", {"label": "NEGATIVE"}) == ("incorrect", {"label": "negative"})
    assert core.check_review(spec, "incorrect", {"label": ""}) == ("incorrect", {"label": None})
    for bad in (("maybe", None), ("incorrect", None), ("incorrect", {"label": "spam"})):
        with pytest.raises(core.SpecError):
            core.check_review(spec, *bad)
    ex = _extract_spec()
    assert core.check_review(ex, "incorrect", {"who": "Acme", "amount": "12", "day": "2025-01-02"})[1] == {
        "who": "Acme", "amount": 12, "day": "2025-01-02",
    }
    with pytest.raises(core.SpecError):
        core.check_review(ex, "incorrect", {"who": "x", "amount": "lots"})


# ------------------------------------------------------------------------ API


class TwoReadings(Smart):
    """First reading from ``fn``; the second one (agreement pass) from ``second``."""

    def __init__(self, fn, second) -> None:
        super().__init__(fn)
        self.second = second
        self.second_calls = 0

    def complete(self, *, system, user, output_schema, max_tokens=1024, temperature=0.2):
        if "from scratch" in system:
            self.second_calls += 1
            self.fn, keep = self.second, self.fn
            try:
                return super().complete(system=system, user=user, output_schema=output_schema)
            finally:
                self.fn = keep
        return super().complete(system=system, user=user, output_schema=output_schema)


def _second(text: str) -> dict:
    out = dict(_classify(text))
    if "product 4" in text:  # the second reading disagrees on this one row
        out["label"] = "negative" if out["label"] == "positive" else "positive"
    return out


@pytest.fixture
def two(monkeypatch):
    from pycaret_server.llm import providers
    from pycaret_server.llm.router import reset_router

    def install(fn=_classify, second=_second) -> TwoReadings:
        p = TwoReadings(fn, second)
        monkeypatch.setitem(providers._FACTORIES, "anthropic", lambda **_kw: p)
        reset_router()
        return p

    yield install
    reset_router()


def _run(client, h, ds, **start):
    job = client.post(f"/api/v1/llm/data-sources/{ds}/extract/preview", headers=h, json=PREVIEW).json()
    body = {"budget_tokens": 1_000_000, "confirm_privacy": True, **start}
    r = client.post(f"/api/v1/llm/extract-jobs/{job['id']}/start", headers=h, json=body)
    assert r.status_code == 200, r.text
    return _wait(client, h, job["id"], {"succeeded", "failed", "paused"})


def _export(client, h, job_id):
    r = client.get(f"/api/v1/extract-jobs/{job_id}/export.csv", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    return list(csv.DictReader(io.StringIO(r.text)))


def test_preview_never_shows_the_models_own_number_and_prices_the_second_pass(client, provider):
    provider()
    h, _w, ds = _setup(client)
    job = client.post(f"/api/v1/llm/data-sources/{ds}/extract/preview", headers=h, json=PREVIEW).json()
    rows = job["preview"]["rows"]
    assert all("confidence" not in r and r["band"] in ("medium", "low") for r in rows)
    est = job["preview"]["estimate"]
    assert est["agreement_tokens_full"] > 0 and est["agreement_default_fraction"] == 1.0  # small data: all rows
    assert "confidence" not in json.dumps(job).replace("confidence_band", "")


def test_hallucinated_extraction_is_flagged_in_the_preview(client, provider):
    provider(lambda text: {"fields": {"who": "Acme", "amount": 12}, "confidence": 0.99})
    h, _w, ds = _setup(client, n=8)
    spec = {"mode": "extract", "text_column": "review",
            "fields": [{"name": "who", "type": "text"}, {"name": "amount", "type": "number"}]}
    j = client.post(f"/api/v1/llm/data-sources/{ds}/extract/preview", headers=h, json=spec).json()
    rows = j["preview"]["rows"]
    assert rows and all(r["band"] == "low" and "not_in_text:who" in r["reasons"] for r in rows)


def test_second_reading_marks_disagreement_and_high_needs_it(client, two):
    p = two()
    h, _w, ds = _setup(client)
    done = _run(client, h, ds)
    assert done["status"] == "succeeded" and done["agreement_fraction"] == 1.0
    assert p.second_calls == 3  # 29 determined rows in batches of 10
    rows = _export(client, h, done["id"])
    by_id = {r["id"]: r for r in rows}
    assert by_id["004"]["review_confidence_band"] == "low"
    assert by_id["004"]["review_reasons"] == "second_pass_disagrees"
    assert by_id["002"]["review_confidence_band"] == "high" and by_id["002"]["review_reasons"] == ""
    assert by_id["003"]["review_confidence_band"] == "low"  # the injected cell: label refused
    assert by_id["blank"]["review_confidence_band"] == ""  # no text, nothing to rate
    assert all(r["review_reviewed"] == "false" for r in rows)
    assert not any("review_confidence" == k for k in rows[0])  # no bare "confidence" column


def test_without_a_second_reading_nothing_is_high_and_it_costs_nothing(client, two):
    p = two()
    h, _w, ds = _setup(client)
    done = _run(client, h, ds, agreement_fraction=0)
    assert done["status"] == "succeeded" and p.second_calls == 0
    bands = {r["review_confidence_band"] for r in _export(client, h, done["id"])}
    assert "high" not in bands and "medium" in bands


def test_a_share_of_rows_gets_the_second_reading(client, two):
    p = two()
    h, _w, ds = _setup(client)
    done = _run(client, h, ds, agreement_fraction=0.3)
    assert done["status"] == "succeeded"
    bands = [r["review_confidence_band"] for r in _export(client, h, done["id"])]
    assert bands.count("high") + bands.count("low") - 1 == 9 and bands.count("medium") == 20
    assert p.second_calls == 1


def test_second_pass_counts_against_the_budget(client, two):
    p = two()
    h, _w, ds = _setup(client)
    job = client.post(f"/api/v1/llm/data-sources/{ds}/extract/preview", headers=h, json=PREVIEW).json()
    one_pass = job["preview"]["estimate"]["tokens_total"]
    r = client.post(f"/api/v1/llm/extract-jobs/{job['id']}/start", headers=h,
                    json={"budget_tokens": int(one_pass * 1.3), "confirm_privacy": True, "agreement_fraction": 1})
    assert r.status_code == 200
    paused = _wait(client, h, job["id"], {"paused", "succeeded", "failed"})
    assert paused["status"] == "paused" and paused["stop_reason"] == "budget"
    assert p.second_calls < 3
    # Continuing with room finishes and does not repeat the readings already done.
    calls = len(p.calls)
    client.post(f"/api/v1/llm/extract-jobs/{job['id']}/resume", headers=h,
                json={"budget_tokens": one_pass * 5, "confirm_privacy": True})
    done = _wait(client, h, job["id"], {"succeeded", "failed", "paused"})
    assert done["status"] == "succeeded" and p.second_calls == 3
    assert len(p.calls) - calls <= 3 + 1


def test_review_queue_calibration_and_export(client, two):
    two()
    h, _w, ds = _setup(client)
    done = _run(client, h, ds)
    jid = done["id"]
    assert done["calibration"]["reviewed"] == 0
    q = client.get(f"/api/v1/extract-jobs/{jid}/review", headers=h).json()
    assert q["pool_total"] == 30 and q["pool_low"] == 2 and q["pool_reviewed"] == 0
    assert len(q["items"]) == 10 and all(i["text"] for i in q["items"])
    seen = 0
    for _ in range(10):
        q = client.get(f"/api/v1/extract-jobs/{jid}/review", headers=h).json()
        if not q["items"]:
            break
        for it in q["items"]:
            seen += 1
            right = "positive" if "good" in it["text"] else "negative"
            if it["band"] == "low":  # reviewer corrects every low row
                r = client.post(f"/api/v1/llm/extract-jobs/{jid}/review", headers=h,
                                json={"row": it["row"], "verdict": "incorrect", "values": {"label": right}})
            else:
                r = client.post(f"/api/v1/llm/extract-jobs/{jid}/review", headers=h,
                                json={"row": it["row"], "verdict": "correct"})
            assert r.status_code == 200, r.text
    assert seen == 30
    cal = client.get(f"/api/v1/extract-jobs/{jid}", headers=h).json()["calibration"]["bands"]
    assert cal["high"]["rows"] == 28 and cal["high"]["reviewed"] == 28 and cal["high"]["accuracy"] == 1.0
    assert cal["low"]["reviewed"] == 2 and cal["low"]["accuracy"] == 0.0
    assert cal["medium"]["reviewed"] == 0 and cal["medium"]["accuracy"] is None
    rows = {r["id"]: r for r in _export(client, h, jid)}
    assert rows["004"]["review_label"] == "positive"  # corrected by a person
    assert rows["004"]["review_reviewed"] == "true" and rows["004"]["review_confidence_band"] == "low"
    assert rows["003"]["review_label"] == "negative" and rows["003"]["review_undetermined"] == "false"
    assert rows["blank"]["review_reviewed"] == "false"
    # Undo one review
    r = client.delete(f"/api/v1/llm/extract-jobs/{jid}/review/5", headers=h)
    assert r.status_code == 200 and r.json()["reviewed_total"] == 29


def test_review_rules(client, two):
    two()
    h, ws, ds = _setup(client)
    done = _run(client, h, ds)
    jid = done["id"]
    url = f"/api/v1/llm/extract-jobs/{jid}/review"
    q = client.get(f"/api/v1/extract-jobs/{jid}/review", headers=h).json()
    # A row can only be reviewed from the queue (a random sample keeps the accuracy honest).
    r = client.post(url, headers=h, json={"row": 31, "verdict": "correct"})  # the blank row
    assert r.status_code == 422 and r.json()["code"] == "extract_review_row_invalid"
    first = q["items"][0]["row"]
    r = client.post(url, headers=h, json={"row": first, "verdict": "incorrect", "values": {"label": "spam"}})
    assert r.status_code == 422 and r.json()["code"] == "extract_review_invalid"
    r = client.post(url, headers=h, json={"row": first, "verdict": "maybe"})
    assert r.status_code == 422 and r.json()["code"] == "extract_review_invalid"
    from test_security_datasources import _user

    _uid, hm = _user("mate@example.com", ws, "member")
    assert client.get(f"/api/v1/extract-jobs/{jid}/review", headers=hm).status_code == 404
    assert client.get(f"/api/v1/extract-jobs/{jid}/export.csv", headers=hm).status_code == 404


def test_review_needs_a_finished_job(client, provider):
    provider()
    h, _w, ds = _setup(client)
    job = client.post(f"/api/v1/llm/data-sources/{ds}/extract/preview", headers=h, json=PREVIEW).json()
    r = client.get(f"/api/v1/extract-jobs/{job['id']}/review", headers=h)
    assert r.status_code == 409 and r.json()["code"] == "extract_review_not_ready"
