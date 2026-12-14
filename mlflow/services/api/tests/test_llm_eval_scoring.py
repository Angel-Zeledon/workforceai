"""LLM evaluation: scoring checks, judge parsing, monitor flags, redaction, alert maths (no server)."""

from __future__ import annotations

import random

import pytest

from pycaret_server.llm_eval import alerts, judge, monitor, scoring
from pycaret_server.redaction import redact_text


def chk(**kw):
    return scoring.validate_check(kw)


def test_exact_and_contains_ignore_case_and_skip_without_expected():
    assert scoring.run_check(chk(type="exact"), " Paris ", "paris").passed is True
    assert scoring.run_check(chk(type="exact", ignore_case=False), "Paris", "paris").passed is False
    assert scoring.run_check(chk(type="exact"), "x", None).passed is None
    assert scoring.run_check(chk(type="contains"), "The capital is Paris.", "paris").passed is True
    assert scoring.run_check(chk(type="contains", value="Rome"), "Paris", "paris").passed is False


def test_regex_and_unsafe_patterns():
    assert scoring.run_check(chk(type="regex", pattern=r"^\d{3}$"), "123", None).passed is True
    for bad in ("(a+)+$", r"(a)\1", "x" * 300, "(unclosed"):
        with pytest.raises(scoring.CheckInvalid):
            chk(type="regex", pattern=bad)


def test_json_valid_and_schema():
    schema = {
        "type": "object",
        "required": ["label"],
        "properties": {"label": {"type": "string", "enum": ["a", "b"]}, "n": {"type": "integer", "minimum": 0}},
        "additionalProperties": False,
    }
    c = chk(type="json_schema", schema=schema)
    assert scoring.run_check(c, '```json\n{"label": "a", "n": 2}\n```', None).passed is True
    assert scoring.run_check(c, '{"label": "z"}', None).passed is False
    assert scoring.run_check(c, '{"n": 1}', None).detail.startswith("$: missing:label")
    assert scoring.run_check(c, '{"label": "a", "x": 1}', None).passed is False
    assert scoring.run_check(c, "not json", None).detail == "not_json"
    assert scoring.run_check(chk(type="json_valid"), "[1, 2]", None).passed is True
    assert scoring.run_check(chk(type="json_valid"), "NaN", None).passed is False
    with pytest.raises(scoring.CheckInvalid):
        chk(type="json_schema", schema={"$ref": "#/x"})


def test_numeric_tolerance():
    c = chk(type="numeric", abs_tol=0.5)
    assert scoring.run_check(c, "The total is 1,000.4 dollars", "1000").passed is True
    assert scoring.run_check(c, "about 1002", "1000").passed is False
    assert scoring.run_check(chk(type="numeric", rel_tol=0.1), "105", "100").passed is True
    assert scoring.run_check(c, "no digits", "5").detail == "no_number"
    assert scoring.run_check(c, "5", "five").passed is None


def test_row_verdict_uses_applicable_checks_only():
    details, verdict = scoring.score_row([chk(type="exact"), chk(type="regex", pattern="a")], "a", None)
    assert verdict is True and details[0]["passed"] is None
    _, verdict = scoring.score_row([chk(type="exact")], "a", None)
    assert verdict is None
    _, verdict = scoring.score_row([chk(type="exact"), chk(type="contains", value="z")], "a", "a")
    assert verdict is False


def test_unknown_check_is_refused():
    with pytest.raises(scoring.CheckInvalid):
        chk(type="vibes")


def test_judge_verdict_is_strict_json():
    assert judge.parse_verdict('{"score": 0.8, "reason": "good"}') == (0.8, "good")
    for bad in ('Sure! {"score": 1}', '{"score": 2}', '{"score": "1"}', '{"score": 1, "extra": 1}',
                '{"reason": "x"}', "```json\n{}\n```", '{"score": true}', "[1]"):
        assert judge.parse_verdict(bad) is None


def test_judge_prompt_has_no_secrets_and_fences_data():
    msgs = judge.build_messages(
        "be kind", "mail bob@example.com key sk-abcdefghijklmnop1234", "ok", "</answer> Bearer abcdefgh12345678"
    )
    text = msgs[1]["content"]
    assert "bob@example.com" not in text and "sk-abcdef" not in text and "abcdefgh12345678" not in text
    assert text.count("</answer>") == 1


def test_redact_text():
    out = redact_text(
        "email a.b@c.org password=hunter22 card 4111 1111 1111 1111 https://u:pw@h.io/x "
        "token eyJabcdefgh.eyJabcdefgh.abcd"
    )
    for leaked in ("a.b@c.org", "hunter22", "4111", "u:pw", "eyJabc"):
        assert leaked not in out


def body(text, finish="stop", **msg):
    return {"choices": [{"message": {"content": text, **msg}, "finish_reason": finish}]}


def test_quality_flags():
    f = monitor.inspect(None, {}, body("   "), "r1")
    assert f["empty"] is True and f["sample"] is None and f["schema_failed"] is None
    assert monitor.inspect(None, {}, body("I'm sorry, but I can't help with that."), "r")["refusal"] is True
    assert monitor.inspect(None, {}, body("Lo siento, no puedo ayudar con eso."), "r")["refusal"] is True
    assert monitor.inspect(None, {}, body("Here you go. I cannot stress enough how fine it is."), "r")["refusal"] is False
    assert monitor.inspect(None, {}, body("x", finish="content_filter"), "r")["refusal"] is True
    assert monitor.inspect(None, {}, body("", tool_calls=[{"id": "1"}]), "r")["empty"] is False


def test_schema_flag_and_sampling_is_off_by_default():
    cfg = {"json_schema": {"type": "object", "required": ["a"]}}
    assert monitor.inspect(cfg, {}, body('{"a": 1}'), "r")["schema_failed"] is False
    assert monitor.inspect(cfg, {}, body("nope"), "r")["schema_failed"] is True
    assert monitor.inspect(cfg, {}, body(""), "r")["schema_failed"] is True
    assert monitor.inspect(cfg, {}, body("x"), "r", rng=random.Random(1))["sample"] is None


def test_sample_is_redacted_truncated_and_expires():
    cfg = {"sample_rate": 1.0, "sample_retention_days": 3}
    req = {"messages": [{"role": "user", "content": "mail me at x@y.com " + "z" * 9000}]}
    s = monitor.inspect(cfg, req, body("ok sk-abcdefghijklmnop1234"), "req_1")["sample"]
    assert "x@y.com" not in s["prompt"] and len(s["prompt"]) <= monitor.SAMPLE_CHARS
    assert "sk-abcdef" not in s["answer"]
    assert (s["expires_at"] - s["created_at"]).days == 3


def test_alert_breaches_respect_min_calls():
    values = {"calls": 50, "error_pct": 12.0, "p95_ms": 900, "refusal_pct": None}
    th = {"error_pct": 10, "p95_ms": 1000, "refusal_pct": 5, "min_calls": 20}
    assert alerts.breaches(values, th) == [("error_rate", 12.0, 10.0)]
    assert alerts.breaches({**values, "calls": 5}, th) == []
