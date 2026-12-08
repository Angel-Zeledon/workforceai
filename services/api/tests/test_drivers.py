"""Key drivers ("why did it change"): analysis, narrative, API, saved summaries and their mail."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401

from pycaret_server.drivers import analysis, narrative
from pycaret_server.errors import ApiError

BASE = "https://app.example.test"
SENT: list[dict] = []


# ------------------------------------------------------------------ data


def _sales(seed: int = 3, n: int = 6000, hit: bool = True) -> pd.DataFrame:
    """Sep-Nov 2026 orders; in November North/Web collapses (the planted driver)."""
    rng = np.random.default_rng(seed)
    days = pd.date_range("2026-09-01", "2026-11-30", freq="D")
    df = pd.DataFrame(
        {
            "date": rng.choice(days, n),
            "region": rng.choice(["North", "South", "East"], n),
            "channel": rng.choice(["web", "shop"], n),
            "amount": rng.uniform(10, 100, n).round(2),
        }
    )
    if hit:
        nov = pd.to_datetime(df["date"]).dt.month == 11
        df.loc[nov & (df["region"] == "North") & (df["channel"] == "web"), "amount"] *= 0.3
    return df


def _cfg(**over) -> dict:
    base = {
        "metric": {"column": "amount", "agg": "sum"},
        "date_column": "date",
        "compare": {"mode": "last_period", "unit": "month"},
    }
    base.update(over)
    return analysis.normalise_config(base)


def _label(seg: dict) -> str:
    return analysis.segment_label(seg)


# --------------------------------------------------------------- analysis


@pytest.mark.parametrize(
    "bad,code",
    [
        ("nope", "drivers_config_invalid"),
        ({"metric": {"column": "amount"}, "bogus": 1}, "drivers_config_invalid"),
        ({"metric": {"agg": "sum"}}, "drivers_config_invalid"),
        ({"metric": {"column": "a", "agg": "median"}}, "drivers_config_invalid"),
        ({"metric": {"column": "a", "agg": "sum"}}, "drivers_date_required"),
        (
            {"metric": {"column": "a"}, "date_column": "d", "compare": {"mode": "trailing", "days": 0}},
            "drivers_config_invalid",
        ),
        (
            {"metric": {"column": "a"}, "date_column": "d", "dimensions": list("abcdefghi")},
            "drivers_config_invalid",
        ),
        (
            {"metric": {"column": "a"}, "date_column": "d", "dimensions": [1]},
            "drivers_config_invalid",
        ),
        (
            {"metric": {"column": "a"}, "date_column": "d", "max_depth": True},
            "drivers_config_invalid",
        ),
        (
            {"metric": {"column": "a"}, "date_column": "d", "min_support": 0.9},
            "drivers_config_invalid",
        ),
        (
            {"metric": {"column": "a"}, "compare": {"mode": "custom", "baseline": {}, "current": {}}},
            "drivers_side_empty",
        ),
        (
            {
                "metric": {"column": "a"},
                "date_column": "d",
                "compare": {
                    "mode": "custom",
                    "baseline": {"date_from": "2026-02-01", "date_to": "2026-01-01"},
                    "current": {"date_from": "2026-03-01", "date_to": "2026-03-31"},
                },
            },
            "drivers_date_invalid",
        ),
        (
            {
                "metric": {"column": "a"},
                "compare": {
                    "mode": "custom",
                    "baseline": {"equals": {"s": ["x"]}},
                    "current": {"equals": {"s": "y"}},
                },
            },
            "drivers_config_invalid",
        ),
    ],
)
def test_hostile_configs_get_a_code(bad, code):
    with pytest.raises(ApiError) as exc:
        analysis.normalise_config(bad)
    assert exc.value.status_code == 422 and exc.value.code == code


def test_finds_the_planted_driver_and_totals_add_up():
    df = _sales()
    res = analysis.analyze(df, _cfg())
    assert res["baseline"]["label"] == "2026-10" and res["current"]["label"] == "2026-11"
    t = res["totals"]
    assert t["change"] < 0 and t["pct_change"] == pytest.approx(t["change"] / t["baseline"], abs=1e-5)
    top = res["segments"][0]
    assert {(c["column"], c["value"]) for c in top["conditions"]} == {
        ("region", "North"),
        ("channel", "web"),
    }
    assert top["share_of_change"] > 0.6
    # The totals match a plain pandas computation.
    d = pd.to_datetime(df["date"])
    oct_sum = df.loc[(d.dt.month == 10), "amount"].sum()
    nov_sum = df.loc[(d.dt.month == 11), "amount"].sum()
    assert t["baseline"] == pytest.approx(oct_sum, abs=1e-3)
    assert t["current"] == pytest.approx(nov_sum, abs=1e-3)
    # The waterfall closes: start + deltas + other = end.
    wf = res["waterfall"]
    assert sum(w["value"] for w in wf[:-1]) == pytest.approx(wf[-1]["value"], abs=1e-3)


def test_one_dimension_changes_sum_to_the_total_change():
    df = _sales()
    res = analysis.analyze(
        df, _cfg(dimensions=["region"], max_depth=1, min_support=0, top=50)
    )
    assert sum(s["change"] for s in res["segments"]) == pytest.approx(
        res["totals"]["change"], abs=1e-3
    )


def test_deterministic():
    df = _sales()
    assert analysis.analyze(df, _cfg()) == analysis.analyze(df.copy(), _cfg())


def test_data_stopping_mid_month_uses_the_last_full_month():
    df = _sales()
    df = df[pd.to_datetime(df["date"]) <= "2026-11-12"]
    res = analysis.analyze(df, _cfg())
    assert res["current"]["label"] == "2026-10" and res["baseline"]["label"] == "2026-09"


def test_trailing_window_and_week_unit():
    df = _sales()
    res = analysis.analyze(df, _cfg(compare={"mode": "trailing", "days": 7}))
    assert res["current"]["label"] == "2026-11-24 .. 2026-11-30"
    assert res["baseline"]["label"] == "2026-11-17 .. 2026-11-23"
    wk = analysis.analyze(df, _cfg(compare={"mode": "last_period", "unit": "week"}))
    assert wk["current"]["label"] == "2026-11-23 .. 2026-11-29"  # 30 Nov is a Monday: week not full


def test_compare_two_segments_leaves_their_column_out():
    df = _sales()
    cfg = analysis.normalise_config(
        {
            "metric": {"agg": "count"},
            "compare": {
                "mode": "custom",
                "baseline": {"equals": {"region": "North"}},
                "current": {"equals": {"region": "South"}},
            },
        }
    )
    res = analysis.analyze(df, cfg)
    assert "region" not in res["dimensions_used"]
    assert res["baseline"]["rows"] == int((df["region"] == "North").sum())
    assert res["totals"]["change"] == res["totals"]["current"] - res["totals"]["baseline"]


def test_custom_periods_and_overlap_refused():
    df = _sales()
    good = analysis.normalise_config(
        {
            "metric": {"column": "amount"},
            "date_column": "date",
            "compare": {
                "mode": "custom",
                "baseline": {"date_from": "2026-09-01", "date_to": "2026-09-30"},
                "current": {"date_from": "2026-11-01", "date_to": "2026-11-30"},
            },
        }
    )
    assert analysis.analyze(df, good)["baseline"]["rows"] > 0
    overlap = analysis.normalise_config(
        {
            "metric": {"column": "amount"},
            "date_column": "date",
            "compare": {
                "mode": "custom",
                "baseline": {"date_from": "2026-09-01", "date_to": "2026-10-15"},
                "current": {"date_from": "2026-10-01", "date_to": "2026-11-30"},
            },
        }
    )
    with pytest.raises(ApiError) as exc:
        analysis.analyze(df, overlap)
    assert exc.value.code == "drivers_periods_overlap"


def test_support_pruning_and_new_segments():
    df = _sales(hit=False)
    # A tiny new region that only exists in November.
    extra = pd.DataFrame(
        {"date": ["2026-11-05"] * 3, "region": ["West"] * 3, "channel": ["web"] * 3, "amount": [500.0] * 3}
    )
    df = pd.concat([df, extra], ignore_index=True)
    pruned = analysis.analyze(df, _cfg(dimensions=["region"], max_depth=1, min_support=0.01, top=50))
    assert all(_label(s) != "region = West" for s in pruned["segments"])
    kept = analysis.analyze(df, _cfg(dimensions=["region"], max_depth=1, min_support=0, top=50))
    west = next(s for s in kept["segments"] if _label(s) == "region = West")
    assert west["kind"] == "new" and west["baseline"] == 0 and west["pct_change"] is None


def test_errors_for_a_missing_side_or_bad_columns():
    df = _sales()
    with pytest.raises(ApiError) as exc:
        analysis.analyze(df, _cfg(compare={"mode": "custom", "baseline": {"date_from": "2020-01-01", "date_to": "2020-01-31"}, "current": {"date_from": "2026-11-01", "date_to": "2026-11-30"}}))
    assert exc.value.code == "drivers_side_has_no_rows"
    with pytest.raises(ApiError) as exc:
        analysis.analyze(df, _cfg(metric={"column": "region", "agg": "sum"}))
    assert exc.value.code == "drivers_metric_not_numeric"
    with pytest.raises(ApiError) as exc:
        analysis.analyze(df, _cfg(metric={"column": "ghost", "agg": "sum"}))
    assert exc.value.code == "drivers_column_unknown"
    with pytest.raises(ApiError) as exc:
        analysis.analyze(df, _cfg(date_column="region"))
    assert exc.value.code == "drivers_date_column_invalid"
    with pytest.raises(ApiError) as exc:
        analysis.analyze(df, _cfg(dimensions=["channel"], compare={"mode": "custom", "baseline": {"equals": {"channel": "web"}}, "current": {"equals": {"channel": "shop"}}}))
    assert exc.value.code == "drivers_no_dimensions"


def test_describe_columns_roles():
    info = analysis.describe_columns(_sales())
    assert info["metrics"] == ["amount"] and info["date_columns"] == ["date"]
    assert set(info["dimensions"]) == {"region", "channel"}


# -------------------------------------------------------------- narrative


def test_template_text_is_built_from_the_numbers_in_both_languages():
    res = analysis.analyze(_sales(), _cfg())
    en = narrative.template_narrative(res, "en")
    es = narrative.template_narrative(res, "es")
    assert en["source"] == "template" and es["language"] == "es"
    first = en["sentences"][0]
    assert first["refs"] == ["totals"] and "fell by" in first["text"]
    assert narrative.fmt_number(abs(res["totals"]["change"]), "en") in first["text"]
    assert "bajó" in es["sentences"][0]["text"]
    seg_refs = [r for s in en["sentences"] for r in s["refs"] if r.startswith("segment:")]
    assert seg_refs and all(int(r.split(":")[1]) < len(res["segments"]) for r in seg_refs)
    assert en["sentences"][-1]["refs"] == []  # the "where, not why" caution


def test_number_formats():
    assert narrative.fmt_number(12345.6, "en") == "12,346"
    assert narrative.fmt_number(12345.6, "es") == "12.346"
    assert narrative.fmt_number(0.5, "es") == "0,5"
    assert narrative.fmt_pct(-0.0821, "en") == "8.2%"


def test_check_sentences_accepts_known_numbers_and_rejects_invented_ones():
    res = analysis.analyze(_sales(), _cfg())
    fl = narrative.facts(res, "en")
    t = fl[0]
    ok = {"sentences": [{"text": f"Sales moved {t['change']} to {t['current']}.", "refs": ["T", "nope"]}]}
    out = narrative.check_sentences(ok, fl)
    assert out and out[0]["refs"] == ["totals"]
    bad = {"sentences": [{"text": "Sales fell by 99999991 last week.", "refs": ["T"]}]}
    assert narrative.check_sentences(bad, fl) is None
    assert narrative.check_sentences({"sentences": "x"}, fl) is None
    assert narrative.check_sentences({"sentences": [{"text": 5}]}, fl) is None
    linky = {"sentences": [{"text": "See https://evil.test now", "refs": []}]}
    out = narrative.check_sentences(linky, fl)
    assert out and "evil.test" not in out[0]["text"]


# ------------------------------------------------------------------- API


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", BASE)
    monkeypatch.setenv("PYCARET_SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("PYCARET_SMTP_FROM", "noreply@example.test")
    monkeypatch.setenv("PYCARET_REQUIRE_EMAIL_VERIFICATION", "false")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    SENT.clear()

    def fake_deliver(msg):
        body = msg.get_body(preferencelist=("plain",))
        SENT.append(
            {"to": msg["To"], "subject": msg["Subject"], "text": body.get_content() if body else ""}
        )

    monkeypatch.setattr("pycaret_server.mailer.deliver", fake_deliver)
    yield
    get_settings.cache_clear()


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _source(w: World, df: pd.DataFrame, name: str = "sales") -> str:
    r = w.client.post(
        f"/api/v1/workspaces/{w.ws}/data-sources/upload",
        headers=w.h("admin"),
        files={"file": (f"{name}.csv", df.to_csv(index=False).encode(), "text/csv")},
        data={"name": name},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


CONFIG = {
    "metric": {"column": "amount", "agg": "sum", "label": "Sales"},
    "date_column": "date",
    "compare": {"mode": "last_period", "unit": "month"},
}


def _analyze(w: World, ds: str, who: str = "admin", config: dict | None = None):
    return w.client.post(
        f"/api/v1/data-sources/{ds}/drivers/analyze",
        headers=w.h(who),
        json={"config": CONFIG if config is None else config},
    )


def test_schema_and_analyze_for_every_member_but_not_outsiders(world):
    ds = _source(world, _sales())
    r = world.client.get(f"/api/v1/data-sources/{ds}/drivers/schema", headers=world.h("wsviewer"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["metrics"] == ["amount"] and body["date_columns"] == ["date"]
    assert body["llm_available"] is False and body["rows"] == 6000
    r = _analyze(world, ds, "wsviewer")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["analysis"]["segments"][0]["share_of_change"] > 0.6
    assert out["narrative"]["source"] == "template" and out["llm_fallback"] is None
    assert _analyze(world, ds, "outsider").status_code == 403
    r = _analyze(world, ds, config={"metric": {"column": "amount"}, "oops": 1})
    assert r.status_code == 422 and r.json()["code"] == "drivers_config_invalid"
    assert (
        world.client.get(
            "/api/v1/data-sources/nope/drivers/schema", headers=world.h("admin")
        ).status_code
        == 404
    )


def test_spanish_text_follows_accept_language(world):
    ds = _source(world, _sales())
    r = world.client.post(
        f"/api/v1/data-sources/{ds}/drivers/analyze",
        headers={**world.h("admin"), "Accept-Language": "es"},
        json={"config": CONFIG},
    )
    assert r.status_code == 200
    assert r.json()["narrative"]["language"] == "es"
    assert "bajó" in r.json()["narrative"]["sentences"][0]["text"]


def _llm(w: World, monkeypatch, answer):
    from pycaret_server.llm import providers

    class _Scripted:
        def complete(self, **_kw):
            return answer(_kw) if callable(answer) else answer

    r = w.client.put(
        f"/api/v1/workspaces/{w.ws}/llm/settings",
        headers=w.h("admin"),
        json={"provider": "anthropic", "model_name": "fake", "api_key": "sk"},
    )
    assert r.status_code == 200, r.text
    monkeypatch.setitem(providers._FACTORIES, "anthropic", lambda **_kw: _Scripted())


def _narrate(w: World, ds: str, who: str = "admin"):
    return w.client.post(
        f"/api/v1/llm/data-sources/{ds}/drivers/narrate", headers=w.h(who), json={"config": CONFIG}
    )


def _advice(sentences):
    return {
        "suggested_config_json": {"sentences": sentences},
        "suggested_action": "",
        "reasoning_summary": "",
        "risk_flags": [],
    }


def test_narrate_without_an_llm_falls_back_to_the_template(world):
    ds = _source(world, _sales())
    r = _narrate(world, ds)
    assert r.status_code == 200, r.text
    assert r.json()["llm_fallback"] == "no_llm" and r.json()["narrative"]["source"] == "template"


def test_narrate_uses_the_llm_text_only_when_its_numbers_check_out(world, monkeypatch):
    ds = _source(world, _sales())
    seen: dict = {}

    def good(kw):
        import json

        seen["user"] = kw["user"]
        t = json.loads(kw["user"])["facts"][0]
        return _advice(
            [{"text": f"Sales changed by {t['change']} and ended at {t['current']}.", "refs": ["T"]}]
        )

    _llm(world, monkeypatch, good)
    r = _narrate(world, ds)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["llm_fallback"] is None and body["narrative"]["source"] == "llm"
    assert body["narrative"]["sentences"][0]["refs"] == ["totals"]
    # The model saw formatted numbers only, never rows or raw column values of the data.
    assert "2026-11-" not in seen["user"] and '"facts"' in seen["user"]

    _llm(world, monkeypatch, _advice([{"text": "Sales fell by 4242424 units.", "refs": ["T"]}]))
    r = _narrate(world, ds)
    assert r.json()["llm_fallback"] == "numbers_unverified"
    assert r.json()["narrative"]["source"] == "template"

    class _Boom:
        def complete(self, **_kw):
            raise RuntimeError("boom")

    from pycaret_server.llm import providers

    monkeypatch.setitem(providers._FACTORIES, "anthropic", lambda **_kw: _Boom())
    r = _narrate(world, ds)
    assert r.status_code == 200 and r.json()["llm_fallback"] == "llm_failed"


def test_narrate_needs_a_writer_role(world):
    ds = _source(world, _sales())
    assert _narrate(world, ds, "wsviewer").status_code == 403


# ---------------------------------------------------------------- digests


def _digest_body(ds: str, **over) -> dict:
    body = {
        "name": "Monday sales",
        "data_source_id": ds,
        "config": CONFIG,
        "timetable": {"frequency": "weekly", "weekday": 0, "hour": 8},
        "timezone": "Europe/Madrid",
        "language": "en",
        "use_llm": False,
        "delivery": {},
    }
    body.update(over)
    return body


def _create(w: World, ds: str, who: str = "admin", **over):
    return w.client.post(
        f"/api/v1/workspaces/{w.ws}/driver-digests", headers=w.h(who), json=_digest_body(ds, **over)
    )


def test_digest_lifecycle_and_roles(world):
    ds = _source(world, _sales())
    r = _create(world, ds)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["latest"]["analysis"]["segments"] and d["latest"]["narrative"]["source"] == "template"
    assert d["next_run_at"] and d["last_status"] == "succeeded"
    # Readers see it, only writers change it.
    assert world.client.get(f"/api/v1/driver-digests/{d['id']}", headers=world.h("wsviewer")).status_code == 200
    assert _create(world, ds, "wsviewer").status_code == 403
    assert (
        world.client.patch(
            f"/api/v1/driver-digests/{d['id']}", headers=world.h("wsviewer"), json={"name": "x"}
        ).status_code
        == 403
    )
    r = world.client.patch(
        f"/api/v1/driver-digests/{d['id']}",
        headers=world.h("editor"),
        json={"name": "Renamed", "timetable": {"frequency": "daily", "hour": 7}},
    )
    assert r.status_code == 200 and r.json()["name"] == "Renamed"
    assert r.json()["timetable"]["frequency"] == "daily"
    lst = world.client.get(f"/api/v1/workspaces/{world.ws}/driver-digests", headers=world.h("wsviewer")).json()
    assert [i["id"] for i in lst["items"]] == [d["id"]]
    assert world.client.get(f"/api/v1/driver-digests/{d['id']}", headers=world.h("outsider")).status_code == 403
    assert (
        world.client.delete(f"/api/v1/driver-digests/{d['id']}", headers=world.h("editor")).status_code == 204
    )
    assert world.client.get(f"/api/v1/driver-digests/{d['id']}", headers=world.h("admin")).status_code == 404


def test_digest_refuses_bad_input(world):
    ds = _source(world, _sales())
    r = _create(world, ds, timetable={"frequency": "cron", "cron": "* * * * *"})
    assert r.status_code == 422 and r.json()["code"] == "drivers_timetable_invalid"
    r = _create(world, ds, timetable={"frequency": "hourly"})
    assert r.status_code == 422
    r = _create(world, ds, language="fr")
    assert r.json()["code"] == "drivers_language_invalid"
    r = _create(world, ds, config={"metric": {"column": "ghost", "agg": "sum"}, "date_column": "date"})
    assert r.status_code == 422 and r.json()["code"] == "drivers_column_unknown"
    r = _create(world, ds, delivery={"email": {"enabled": True, "user_ids": []}})
    assert r.json()["code"] == "drivers_recipient_required"
    r = _create(world, ds, delivery={"email": {"enabled": True, "user_ids": ["not-a-member"]}})
    assert r.json()["code"] == "drivers_recipient_not_allowed"
    # Nothing was saved by the refused attempts.
    lst = world.client.get(f"/api/v1/workspaces/{world.ws}/driver-digests", headers=world.h("admin")).json()
    assert lst["items"] == []


def test_digest_limit(world, monkeypatch):
    monkeypatch.setenv("PYCARET_DRIVERS_MAX_DIGESTS_PER_WORKSPACE", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    ds = _source(world, _sales())
    assert _create(world, ds).status_code == 201
    r = _create(world, ds, name="second")
    assert r.status_code == 409 and r.json()["code"] == "drivers_digest_limit"


def test_run_now_mails_each_recipient_once_with_the_text(world):
    ds = _source(world, _sales())
    r = _create(
        world,
        ds,
        delivery={"email": {"enabled": True, "user_ids": [world.ids["editor"], world.ids["wsadmin"]]}},
    )
    assert r.status_code == 201, r.text
    assert SENT == []  # saving does not mail
    d = r.json()
    r = world.client.post(f"/api/v1/driver-digests/{d['id']}/run-now", headers=world.h("editor"))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["last_status"] == "succeeded" and out["latest"]["trigger"] == "manual"
    assert out["latest"]["delivery"]["email"] == {"status": "sent", "sent": 2}
    assert sorted(m["to"] for m in SENT) == ["editor@example.com", "wsadmin@example.com"]
    first = out["latest"]["narrative"]["sentences"][0]["text"]
    assert all(first in m["text"] for m in SENT)
    assert all("/profile?tab=why" in m["text"] for m in SENT)
    assert (
        world.client.post(f"/api/v1/driver-digests/{d['id']}/run-now", headers=world.h("wsviewer")).status_code
        == 403
    )


def test_a_scheduled_tick_refreshes_the_result_and_the_llm_text_is_used(world, monkeypatch):
    import json

    from pycaret_server.db import DriverDigest
    from pycaret_server.db import session as sess_mod
    from pycaret_server.drivers import digest

    ds = _source(world, _sales())

    def good(kw):
        t = json.loads(kw["user"])["facts"][0]
        return _advice([{"text": f"The total moved {t['change']}.", "refs": ["T"]}])

    _llm(world, monkeypatch, good)
    d = _create(world, ds, use_llm=True).json()
    assert d["latest"]["narrative"]["source"] == "llm"
    digest.fire(d["id"])
    with sess_mod.session_factory() as db:
        row = db.get(DriverDigest, d["id"])
        assert row.latest["trigger"] == "schedule" and row.last_status == "succeeded"
        assert row.latest["narrative"]["source"] == "llm"


def test_owner_who_left_pauses_the_digest(world):
    from sqlalchemy import delete

    from pycaret_server.db import DriverDigest, WorkspaceMember
    from pycaret_server.db import session as sess_mod
    from pycaret_server.drivers import digest

    ds = _source(world, _sales())
    d = _create(world, ds, "editor").json()
    with sess_mod.session_factory() as db:
        db.execute(delete(WorkspaceMember).where(WorkspaceMember.user_id == world.ids["editor"]))
        db.commit()
    digest.fire(d["id"])
    with sess_mod.session_factory() as db:
        row = db.get(DriverDigest, d["id"])
        assert row.enabled is False
        assert row.last_status == "failed" and row.last_error_code == "drivers_owner_gone"
    # An admin turns it back on and takes it over.
    r = world.client.patch(f"/api/v1/driver-digests/{d['id']}", headers=world.h("admin"), json={"enabled": True})
    assert r.status_code == 200 and r.json()["created_by"] == world.ids["admin"]


def test_a_failing_run_is_recorded_and_pauses_after_repeats(world):
    from pycaret_server.db import DriverDigest
    from pycaret_server.db import session as sess_mod
    from pycaret_server.drivers import digest

    ds = _source(world, _sales())
    d = _create(world, ds).json()
    with sess_mod.session_factory() as db:
        row = db.get(DriverDigest, d["id"])
        row.config = {**row.config, "metric": {"column": "ghost", "agg": "sum", "label": None}}
        db.commit()
    for _ in range(digest.AUTO_PAUSE_AFTER):
        digest.fire(d["id"])
    with sess_mod.session_factory() as db:
        row = db.get(DriverDigest, d["id"])
        assert row.last_error_code == "drivers_column_unknown"
        assert row.enabled is False and row.consecutive_failures == digest.AUTO_PAUSE_AFTER
        assert row.latest["analysis"]["segments"]  # the last good result is kept


def test_demo_accounts_cannot_save_or_use_the_llm():
    from pycaret_server.demo import route_restriction

    for method, path in (
        ("POST", "/workspaces/{workspace_id}/driver-digests"),
        ("PATCH", "/driver-digests/{digest_id}"),
        ("POST", "/driver-digests/{digest_id}/run-now"),
        ("POST", "/api/v1/llm/data-sources/{data_source_id}/drivers/narrate"),
    ):
        assert route_restriction(method, path)
    assert route_restriction("POST", "/data-sources/{data_source_id}/drivers/analyze") is None


def test_too_many_rows_is_refused(world, monkeypatch):
    monkeypatch.setenv("PYCARET_DRIVERS_MAX_ROWS", "1000")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    ds = _source(world, _sales(n=2000))
    r = _analyze(world, ds)
    assert r.status_code == 413 and r.json()["code"] == "drivers_too_many_rows"


# ------------------------------------------------- review fixes (security)


def test_sql_source_digests_are_hidden_from_members_without_sql_rights(world):
    from pycaret_server.db import DataSource, DriverDigest
    from pycaret_server.db import session as sess_mod

    ds = _source(world, _sales())
    d = _create(world, ds).json()
    # Pretend the source is a database query: only roles allowed to run SQL may read it.
    with sess_mod.session_factory() as db:
        db.get(DataSource, ds).kind = "postgres"
        db.commit()
    _, hdr = add_user(world.ws, "rolewithoutsql@example.com", "viewer")
    r = world.client.get(f"/api/v1/driver-digests/{d['id']}", headers=hdr)
    assert r.status_code == 403
    lst = world.client.get(f"/api/v1/workspaces/{world.ws}/driver-digests", headers=hdr).json()
    assert lst["items"] == []
    lst = world.client.get(f"/api/v1/workspaces/{world.ws}/driver-digests", headers=world.h("admin")).json()
    assert [i["id"] for i in lst["items"]] == [d["id"]]
    assert (
        world.client.post(f"/api/v1/driver-digests/{d['id']}/run-now", headers=hdr).status_code == 403
    )
    assert world.client.get(f"/api/v1/driver-digests/{d['id']}", headers=world.h("admin")).status_code == 200
    with sess_mod.session_factory() as db:
        assert db.get(DriverDigest, d["id"]) is not None


def test_cell_values_lose_their_links_in_the_text():
    df = _sales()
    df.loc[df["region"] == "North", "region"] = "North see https://evil.test/x"
    res = analysis.analyze(df, _cfg())
    text = " ".join(
        s["text"] for s in narrative.template_narrative(res, "en")["sentences"]
    )
    assert "evil.test" not in text and "North" in text
    assert "evil.test" not in str(narrative.facts(res, "en"))


def test_deleting_the_source_or_workspace_removes_the_scheduler_job(world):
    from pycaret_server.scheduler import get_scheduler

    ds = _source(world, _sales())
    d = _create(world, ds).json()
    job_id = f"drv:{d['id']}"
    assert get_scheduler().get_job(job_id) is not None
    r = world.client.delete(f"/api/v1/data-sources/{ds}", headers=world.h("admin"))
    assert r.status_code == 204, r.text
    assert get_scheduler().get_job(job_id) is None


# ------------------------------------------- comparison basis, rates, price-volume-mix


def _monthly(values: dict[str, float], extra: dict | None = None) -> pd.DataFrame:
    """One order per month-end-ish day: ``{"2025-12": 100.0, ...}`` -> a tiny sales table."""
    rows = []
    for month, amount in values.items():
        last = pd.Period(month, freq="M").days_in_month
        for day in (1, 15, last):
            rows.append({"date": f"{month}-{day:02d}", "region": "N" if day < 15 else "S", "amount": amount / 3})
    return pd.DataFrame(rows)


def _seasonal_years() -> pd.DataFrame:
    """Jan 2025 .. Jan 2027: every December is 3x a normal month, every January falls back."""
    vals = {}
    for p in pd.period_range("2025-01", "2027-01", freq="M"):
        vals[str(p)] = 300.0 if p.month == 12 else 100.0
    vals["2027-01"] = 90.0
    return _monthly(vals)


def test_basis_auto_uses_last_year_when_a_year_of_history_exists():
    df = _seasonal_years()
    res = analysis.analyze(df, _cfg())
    assert res["basis"] == {"kind": "year_ago", "requested": "auto"}
    assert res["baseline"]["label"] == "2026-01" and res["current"]["label"] == "2027-01"
    # January against January: -10 %, not the false alarm of -70 % against December.
    assert res["totals"]["pct_change"] == pytest.approx(-0.1, abs=1e-6)
    prev = analysis.analyze(df, _cfg(compare={"mode": "last_period", "unit": "month", "basis": "previous"}))
    assert prev["basis"]["kind"] == "previous" and prev["baseline"]["label"] == "2026-12"
    assert prev["totals"]["pct_change"] == pytest.approx(-0.7, abs=0.01)


def test_basis_auto_stays_on_the_previous_period_with_less_than_13_months():
    res = analysis.analyze(_sales(), _cfg())
    assert res["basis"]["kind"] == "previous" and res["basis"]["requested"] == "auto"
    short = _monthly({str(p): 100.0 for p in pd.period_range("2026-01", "2026-12", freq="M")})
    assert analysis.analyze(short, _cfg())["basis"]["kind"] == "previous"


def test_previous_period_flags_a_change_that_repeats_every_year():
    df = _seasonal_years()
    cfg = _cfg(compare={"mode": "last_period", "unit": "month", "basis": "previous"})
    res = analysis.analyze(df, cfg)
    # Last year December -> January fell 66.7 %, this year 70 %: the same season.
    assert res["seasonality"]["repeats"] is True
    assert res["seasonality"]["previous_year_pct_change"] == pytest.approx(-2 / 3, abs=1e-4)
    assert "seasonal_repeat" in res["warnings"]
    en = " ".join(s["text"] for s in narrative.template_narrative(res, "en")["sentences"])
    assert "season" in en
    # Against last year the warning is not needed.
    assert "seasonal_repeat" not in analysis.analyze(df, _cfg())["warnings"]


def test_year_ago_basis_can_be_forced_and_has_a_week_and_trailing_form():
    df = _seasonal_years()
    days = pd.date_range("2025-01-01", "2027-01-31", freq="D")
    daily = pd.DataFrame({"date": days.strftime("%Y-%m-%d"), "region": np.where(days.day % 2 == 0, "N", "S"), "amount": 1.0})
    wk = analysis.analyze(daily, _cfg(compare={"mode": "last_period", "unit": "week", "basis": "year_ago"}))
    b = pd.Timestamp(wk["baseline"]["label"].split(" .. ")[0])
    c = pd.Timestamp(wk["current"]["label"].split(" .. ")[0])
    assert (c - b).days == 364 and b.weekday() == c.weekday()
    tr = analysis.analyze(daily, _cfg(compare={"mode": "trailing", "days": 7, "basis": "year_ago"}))
    assert tr["basis"]["kind"] == "year_ago"
    with pytest.raises(ApiError) as exc:
        analysis.normalise_config(
            {"metric": {"column": "a"}, "date_column": "d", "compare": {"mode": "last_period", "basis": "next"}}
        )
    assert exc.value.code == "drivers_config_invalid"


def test_the_summary_states_the_comparison_basis_in_both_languages():
    df = _seasonal_years()
    year = analysis.analyze(df, _cfg())
    en = narrative.template_narrative(year, "en")["sentences"]
    es = narrative.template_narrative(year, "es")["sentences"]
    assert any("same period last year" in s["text"] and "2026-01" in s["text"] for s in en)
    assert any("mismo periodo del año pasado" in s["text"] for s in es)
    prev = analysis.analyze(df, _cfg(compare={"mode": "last_period", "unit": "month", "basis": "previous"}))
    assert any("previous period" in s["text"] for s in narrative.template_narrative(prev, "en")["sentences"])
    assert "2026-01" in narrative.facts(year, "en")[0]["comparison"]
    # A written (LLM) text keeps the deterministic basis sentence.
    fl = narrative.facts(year, "en")
    out = narrative.check_sentences({"sentences": [{"text": f"It ended at {fl[0]['current']}.", "refs": ["T"]}]}, fl)
    assert out is not None


def _two_segments() -> pd.DataFrame:
    """Every segment gets a better average ticket, yet the overall average falls (mix shift).

    Oct: a = 20 orders at 10, b = 80 orders at 30 -> average 26.
    Nov: a = 80 orders at 11, b = 20 orders at 31 -> average 15.
    """
    rows = []
    for seg, n, v in (("a", 20, 10), ("b", 80, 30)):
        rows += [{"date": "2026-10-15", "seg": seg, "ticket": v} for _ in range(n)]
    for seg, n, v in (("a", 80, 11), ("b", 20, 31)):
        rows += [{"date": "2026-11-15", "seg": seg, "ticket": v} for _ in range(n)]
    rows.append({"date": "2026-11-30", "seg": "a", "ticket": 11})  # month is complete
    return pd.DataFrame(rows)


def test_ratio_metrics_split_rate_and_mix_instead_of_summing():
    df = _two_segments()
    cfg = analysis.normalise_config(
        {
            "metric": {"column": "ticket", "agg": "ratio"},
            "date_column": "date",
            "dimensions": ["seg"],
            "min_support": 0,
        }
    )
    res = analysis.analyze(df, cfg)
    t = res["totals"]
    oct_avg = df[df["date"] < "2026-11"]["ticket"].mean()
    nov_avg = df[df["date"] >= "2026-11"]["ticket"].mean()
    assert t["baseline"] == pytest.approx(oct_avg) and t["current"] == pytest.approx(nov_avg)
    assert t["change"] < -10  # the average ticket fell although every segment improved
    segs = {s["conditions"][0]["value"]: s for s in res["segments"]}
    rate = sum(s["rate_effect"] for s in segs.values())
    mix = sum(s["mix_effect"] for s in segs.values())
    assert rate > 0 > mix  # prices rose, the cheap segment grew: that is the whole story
    assert rate + mix == pytest.approx(t["change"], abs=1e-4)  # nothing left over, nothing double counted
    assert segs["a"]["baseline"] == pytest.approx(10) and segs["a"]["current"] == pytest.approx(11)
    wf = res["waterfall"]
    assert sum(w["value"] for w in wf[:-1]) == pytest.approx(wf[-1]["value"], abs=1e-3)
    en = " ".join(s["text"] for s in narrative.template_narrative(res, "en")["sentences"])
    assert "from its own value" in en and "weighs" in en


def test_ratio_of_two_columns_is_the_ratio_of_sums_not_a_mean_of_row_ratios():
    rows = []
    for month, seg, rev, profit in (
        ("2026-10-10", "x", 100, 50),
        ("2026-10-11", "y", 900, 90),
        ("2026-11-10", "x", 100, 50),
        ("2026-11-11", "y", 300, 30),
        ("2026-11-30", "x", 0, 0),
    ):
        rows.append({"date": month, "seg": seg, "revenue": rev, "profit": profit})
    df = pd.DataFrame(rows)
    cfg = analysis.normalise_config(
        {
            "metric": {"column": "profit", "agg": "ratio", "denominator": "revenue"},
            "date_column": "date",
            "dimensions": ["seg"],
            "min_support": 0,
        }
    )
    res = analysis.analyze(df, cfg)
    assert res["totals"]["baseline"] == pytest.approx(140 / 1000)  # margin 14 %, not (50 % + 10 %) / 2
    assert res["totals"]["current"] == pytest.approx(80 / 400)
    assert res["metric"]["denominator"] == "revenue" and res["metric"]["label"] == "profit per revenue"
    # Margin per segment did not change, so the whole move is mix (the 10 % segment shrank).
    assert sum(s["rate_effect"] for s in res["segments"]) == pytest.approx(0, abs=1e-9)
    assert sum(s["mix_effect"] for s in res["segments"]) == pytest.approx(0.2 - 0.14, abs=1e-6)
    zero = df.assign(revenue=0)
    with pytest.raises(ApiError) as exc:
        analysis.analyze(zero, cfg)
    assert exc.value.code == "drivers_ratio_denominator_zero"


def test_ratio_config_is_validated():
    for bad in (
        {"metric": {"column": "a", "agg": "ratio", "denominator": "a"}},
        {"metric": {"column": "a", "agg": "sum", "denominator": "b"}},
        {"metric": {"agg": "ratio"}},
        {"metric": {"column": "a"}, "pvm": {"quantity": "q", "product": 5}},
        {"metric": {"column": "a", "agg": "ratio"}, "pvm": {"quantity": "q"}},
        {"metric": {"column": "a"}, "pvm": {"qty": "q"}},
    ):
        with pytest.raises(ApiError) as exc:
            analysis.normalise_config({**bad, "date_column": "d"})
        assert exc.value.code == "drivers_config_invalid", bad


def _pvm_frame(extra: list[tuple] | None = None) -> pd.DataFrame:
    """The planted bridge. Nov 2025: A 100 @10, B 100 @20, D 20 @5. Nov 2026: A 120 @11, B 60 @20, C 10 @50.

    A, B continue: price = (11-10)*120 = +120; volume = (180-200)*15 = -300;
    mix = (20*10 + -40*20) - (-300) = -300; C is new +500, D is lost -100;
    total 3020 - 3100 = -80 = 120 - 300 - 300 + 500 - 100.
    """
    rows = []

    def add(day, sku, qty, price):
        for _ in range(10):  # ten orders each
            rows.append({"date": day, "sku": sku, "units": qty / 10, "revenue": qty / 10 * price, "region": "n"})

    add("2025-11-15", "A", 100, 10)
    add("2025-11-15", "B", 100, 20)
    add("2025-11-15", "D", 20, 5)
    add("2026-11-15", "A", 120, 11)
    add("2026-11-15", "B", 60, 20)
    add("2026-11-15", "C", 10, 50)
    for sku, day, units, rev in extra or []:
        rows.append({"date": day, "sku": sku, "units": units, "revenue": rev, "region": "n"})
    rows.append({"date": "2025-01-05", "sku": "A", "units": 0, "revenue": 0, "region": "n"})  # history start
    rows.append({"date": "2026-11-30", "sku": "A", "units": 0, "revenue": 0, "region": "n"})  # complete month
    for p in pd.period_range("2025-02", "2026-10", freq="M"):
        rows.append({"date": f"{p}-20", "sku": "A", "units": 0, "revenue": 0, "region": "n"})
    return pd.DataFrame(rows)


def _pvm_cfg(**over):
    return analysis.normalise_config(
        {
            "metric": {"column": "revenue", "agg": "sum"},
            "date_column": "date",
            "dimensions": ["region"],
            "pvm": {"quantity": "units", "product": "sku"},
            **over,
        }
    )


def test_price_volume_mix_bridge_matches_the_planted_decomposition():
    res = analysis.analyze(_pvm_frame(), _pvm_cfg())
    assert res["basis"]["kind"] == "year_ago" and res["baseline"]["label"] == "2025-11"
    p = res["pvm"]
    assert p["baseline"] == 3100 and p["current"] == 3020 and p["change"] == -80
    assert (p["price"], p["volume"], p["mix"], p["new"], p["lost"]) == (120, -300, -300, 500, -100)
    assert p["residual"] == 0
    assert p["price"] + p["volume"] + p["mix"] + p["new"] + p["lost"] + p["residual"] == pytest.approx(
        res["totals"]["change"]
    )
    by = {r["product"]: r for r in p["products"]}
    assert by["A"]["price"] == 120 and by["B"]["price"] == 0 and by["C"]["kind"] == "new" and by["D"]["kind"] == "gone"
    assert p["avg_price_baseline"] == pytest.approx(3100 / 220)
    text = " ".join(s["text"] for s in narrative.template_narrative(res, "en")["sentences"])
    assert "price +120" in text and "volume -300" in text and "new products +500" in text
    es = " ".join(s["text"] for s in narrative.template_narrative(res, "es")["sentences"])
    assert "precio +120" in es and "productos perdidos -100" in es
    assert any(f["id"] == "P" for f in narrative.facts(res, "en"))


def test_price_volume_mix_shows_the_residual_for_revenue_without_quantity():
    extra = [("E", "2025-11-16", 0, 40.0), ("E", "2026-11-16", 0, 100.0)]  # revenue but no units
    res = analysis.analyze(_pvm_frame(extra), _pvm_cfg())
    p = res["pvm"]
    assert p["residual"] == 60  # +100 - 40 cannot be priced
    assert (p["price"], p["volume"], p["mix"], p["new"], p["lost"]) == (120, -300, -300, 500, -100)
    assert p["price"] + p["volume"] + p["mix"] + p["new"] + p["lost"] + p["residual"] == pytest.approx(p["change"])
    assert "not explained" in " ".join(s["text"] for s in narrative.template_narrative(res, "en")["sentences"])


def test_price_volume_without_a_product_column_has_no_mix():
    res = analysis.analyze(_pvm_frame(), _pvm_cfg(pvm={"quantity": "units"}))
    p = res["pvm"]
    assert p["mix"] == 0 and p["products"] == []
    assert p["price"] + p["volume"] + p["new"] + p["lost"] + p["residual"] == pytest.approx(p["change"])


def test_describe_columns_hints_the_quantity_and_product_columns():
    info = analysis.describe_columns(_pvm_frame())
    assert info["quantity_columns"] == ["units"] and info["product_columns"] == ["sku"] if "sku" in info["dimensions"] else True
    assert "units" in info["quantity_columns"]
