"""Prompt registry: versions, aliases, diff, render, load by name, lineage, eval candidates."""

from __future__ import annotations

from pathlib import Path

import pytest
from _project_world import client as _pw_client  # noqa: F401, F811
from test_llm_endpoints import Ctx, ctx, ctx_app, ok  # noqa: F401

API = "/api/v1"


def ws_url(ctx: Ctx, tail: str) -> str:
    return f"{API}/workspaces/{ctx.w.ws}/genai/{tail}"


def create(ctx: Ctx, name: str = "support-reply", who: str = "admin", **body):
    payload = {"name": name, "template": "Hello {{ name }}, answer about {{topic}}.", **body}
    return ctx.c.post(ws_url(ctx, "prompts"), json=payload, headers=ctx.w.h(who))


def new_version(ctx: Ctx, pid: str, **body):
    return ctx.c.post(f"{API}/genai/prompts/{pid}/versions", json=body, headers=ctx.w.h("admin"))


def test_create_version_alias_diff_render_and_load(ctx):
    r = create(ctx, commit_message="first", model_settings={"temperature": 0.2})
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["latest_version"] == 1 and p["aliases"] == {}
    assert p["latest"]["variables"] == ["name", "topic"]
    assert p["latest"]["uri"] == "support-reply@1"
    pid = p["id"]

    same = new_version(
        ctx,
        pid,
        template="Hello {{ name }}, answer about {{topic}}.",
        model_settings={"temperature": 0.2},
    )
    assert same.status_code == 409 and same.json()["code"] == "genai_prompt_unchanged"

    v2 = new_version(
        ctx, pid, template="Hi {{ name }}.\nKeep it short about {{topic}} in {{lang}}.",
        model_settings={"temperature": 0.5}, commit_message="shorter",
    )  # fmt: skip
    assert v2.status_code == 201, v2.text
    assert v2.json()["version"] == 2 and v2.json()["variables"] == ["name", "topic", "lang"]

    # aliases: create, move, reserved name refused, remove
    a = ctx.c.put(
        f"{API}/genai/prompts/{pid}/aliases/production",
        json={"version": 1},
        headers=ctx.w.h("admin"),
    )
    assert a.status_code == 200 and a.json()["aliases"] == {"production": 1}
    bad = ctx.c.put(
        f"{API}/genai/prompts/{pid}/aliases/latest", json={"version": 1}, headers=ctx.w.h("admin")
    )
    assert bad.status_code == 422 and bad.json()["code"] == "genai_alias_invalid"
    missing = ctx.c.put(
        f"{API}/genai/prompts/{pid}/aliases/staging", json={"version": 9}, headers=ctx.w.h("admin")
    )
    assert missing.status_code == 404 and missing.json()["code"] == "genai_prompt_version_not_found"

    # load by name: alias, number, latest; app recorded in the lineage
    by = f"{ws_url(ctx, 'prompts/by-name/support-reply')}"
    prod = ctx.c.get(
        by, params={"alias": "production", "app": "shop-bot"}, headers=ctx.w.h("wsviewer")
    )
    assert (
        prod.status_code == 200
        and prod.json()["version"] == 1
        and prod.json()["aliases"] == ["production"]
    )
    assert ctx.c.get(by, params={"version": 2}, headers=ctx.w.h("admin")).json()["version"] == 2
    assert ctx.c.get(by, headers=ctx.w.h("admin")).json()["is_latest"] is True
    nope = ctx.c.get(by, params={"alias": "canary"}, headers=ctx.w.h("admin"))
    assert nope.status_code == 404 and nope.json()["code"] == "genai_alias_not_found"

    ctx.c.put(
        f"{API}/genai/prompts/{pid}/aliases/production",
        json={"version": 2},
        headers=ctx.w.h("admin"),
    )
    assert (
        ctx.c.get(by, params={"alias": "production"}, headers=ctx.w.h("admin")).json()["version"]
        == 2
    )

    d = ctx.c.get(
        f"{API}/genai/prompts/{pid}/diff", params={"from": 1, "to": 2}, headers=ctx.w.h("wsviewer")
    )
    assert d.status_code == 200, d.text
    body = d.json()
    assert body["variables_added"] == ["lang"] and body["variables_removed"] == []
    assert body["added"] == 2 and body["removed"] == 1
    assert body["model_settings_changes"] == [{"key": "temperature", "before": 0.2, "after": 0.5}]

    rr = ctx.c.post(
        f"{API}/genai/prompts/{pid}/render",
        json={"alias": "production", "variables": {"name": "Ana", "topic": "refunds"}},
        headers=ctx.w.h("wsviewer"),
    )
    assert rr.status_code == 200
    assert rr.json()["text"] == "Hi Ana.\nKeep it short about refunds in {{lang}}." and rr.json()[
        "missing"
    ] == ["lang"]

    lin = ctx.c.get(f"{API}/genai/prompts/{pid}/lineage", headers=ctx.w.h("admin")).json()["items"]
    assert [(x["kind"], x["ref"], x["version"]) for x in lin] == [("app", "shop-bot", 1)]

    detail = ctx.c.get(f"{API}/genai/prompts/{pid}", headers=ctx.w.h("admin")).json()
    assert [v["version"] for v in detail["versions"]] == [2, 1]
    assert detail["versions"][0]["aliases"] == ["production"]

    assert (
        ctx.c.delete(
            f"{API}/genai/prompts/{pid}/aliases/production", headers=ctx.w.h("admin")
        ).status_code
        == 204
    )
    gone = ctx.c.delete(f"{API}/genai/prompts/{pid}/aliases/production", headers=ctx.w.h("admin"))
    assert gone.status_code == 404 and gone.json()["code"] == "genai_alias_not_found"


def test_chat_prompts_validation_and_name_rules(ctx):
    chat = create(
        ctx, "triage", template=None,
        messages=[{"role": "system", "content": "You sort {{ team }} tickets."}, {"role": "user", "content": "{{ ticket }}"}],
    )  # fmt: skip
    assert chat.status_code == 201, chat.text
    assert chat.json()["latest"]["kind"] == "chat" and chat.json()["latest"]["variables"] == [
        "team",
        "ticket",
    ]

    for bad in (
        {"name": "Bad Name"},
        {"name": "x", "template": "   "},
        {"name": "y", "template": None, "messages": [{"role": "robot", "content": "x"}]},
        {"name": "z", "template": "x", "messages": [{"role": "user", "content": "x"}]},
    ):
        r = ctx.c.post(
            ws_url(ctx, "prompts"), json={"template": "t", **bad}, headers=ctx.w.h("admin")
        )
        assert r.status_code == 422, (bad, r.text)
        assert r.json()["code"] == "genai_prompt_invalid", r.text

    dup = create(ctx, "triage")
    assert dup.status_code == 409 and dup.json()["code"] == "genai_prompt_name_taken"
    listed = ctx.c.get(
        ws_url(ctx, "prompts"), params={"q": "tri"}, headers=ctx.w.h("wsviewer")
    ).json()
    assert [p["name"] for p in listed] == ["triage"]


def test_roles_demo_and_kill_switch(ctx, monkeypatch):
    from pycaret_server.config import get_settings

    pid = create(ctx).json()["id"]
    assert create(ctx, "v", who="wsviewer").status_code == 403
    assert ctx.c.get(f"{API}/genai/prompts/{pid}", headers=ctx.w.h("outsider")).status_code == 403
    assert new_version(ctx, pid, template="x").status_code == 201
    viewer_edit = ctx.c.post(
        f"{API}/genai/prompts/{pid}/versions", json={"template": "y"}, headers=ctx.w.h("wsviewer")
    )
    assert viewer_edit.status_code == 403
    patched = ctx.c.patch(
        f"{API}/genai/prompts/{pid}",
        json={"description": "Replies", "tags": {"team": "cx"}},
        headers=ctx.w.h("admin"),
    )
    assert patched.status_code == 200 and patched.json()["tags"] == {"team": "cx"}

    from types import SimpleNamespace

    from pycaret_server.genai import service

    # Only the genai check sees a demo account (the global demo policy stays as it is).
    real_demo = service.demo
    monkeypatch.setattr(service, "demo", SimpleNamespace(is_demo=lambda user: True))
    blocked = new_version(ctx, pid, template="z")
    assert blocked.status_code == 403 and blocked.json()["code"] == "genai_demo_blocked"
    monkeypatch.setattr(service, "demo", real_demo)

    monkeypatch.setenv("PYCARET_GENAI_ENABLED", "false")
    get_settings.cache_clear()
    off = ctx.c.get(ws_url(ctx, "prompts"), headers=ctx.w.h("admin"))
    assert off.status_code == 404 and off.json()["code"] == "genai_disabled"
    monkeypatch.delenv("PYCARET_GENAI_ENABLED")
    get_settings.cache_clear()
    assert ctx.c.delete(f"{API}/genai/prompts/{pid}", headers=ctx.w.h("admin")).status_code == 204
    assert ctx.c.get(f"{API}/genai/prompts/{pid}", headers=ctx.w.h("admin")).status_code == 404


def test_prompt_and_version_caps(ctx, monkeypatch):
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_GENAI_MAX_PROMPTS", "1")
    monkeypatch.setenv("PYCARET_GENAI_MAX_VERSIONS", "2")
    get_settings.cache_clear()
    pid = create(ctx).json()["id"]
    r = create(ctx, "other")
    assert r.status_code == 409 and r.json()["code"] == "genai_too_many_prompts"
    assert r.json()["params"]["max"] == 1
    assert new_version(ctx, pid, template="two").status_code == 201
    r = new_version(ctx, pid, template="three")
    assert r.status_code == 409 and r.json()["code"] == "genai_too_many_versions"


def test_eval_candidate_uses_a_registered_prompt_and_records_lineage(ctx):
    from test_llm_eval import make_set, setup, wait_run

    setup(ctx)
    pid = create(ctx, "shouter", template="shout").json()["id"]
    ctx.c.put(
        f"{API}/genai/prompts/{pid}/aliases/production",
        json={"version": 1},
        headers=ctx.w.h("admin"),
    )
    s = make_set(ctx, [{"input": "hello", "expected": "HELLO"}])
    both = ctx.c.post(
        f"{API}/llm-eval/sets/{s['id']}/runs",
        json={
            "candidates": [
                {"endpoint": "support", "prompt": "shouter:production", "system_prompt": "x"}
            ],
            "checks": [{"type": "exact"}],
        },
        headers=ctx.w.h("admin"),
    )
    assert both.status_code == 422 and both.json()["code"] == "llm_eval_candidates_invalid"
    r = ctx.c.post(
        f"{API}/llm-eval/sets/{s['id']}/runs",
        json={
            "candidates": [{"endpoint": "support", "prompt": "shouter:production"}],
            "checks": [{"type": "exact"}],
        },
        headers=ctx.w.h("admin"),
    )
    assert r.status_code in (200, 201, 202), r.text
    run = wait_run(ctx, r.json()["id"])
    assert run["status"] == "succeeded", run
    lin = ctx.c.get(f"{API}/genai/prompts/{pid}/lineage", headers=ctx.w.h("admin")).json()["items"]
    assert [(x["kind"], x["ref"], x["label"]) for x in lin] == [("eval_run", run["id"], "qa")]
    unknown = ctx.c.post(
        f"{API}/llm-eval/sets/{s['id']}/runs",
        json={
            "candidates": [{"endpoint": "support", "prompt": "nope@1"}],
            "checks": [{"type": "exact"}],
        },
        headers=ctx.w.h("admin"),
    )
    assert unknown.status_code == 404 and unknown.json()["code"] == "genai_prompt_not_found"


def test_migration_is_reversible_and_the_single_head(tmp_path, monkeypatch):
    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    import pycaret_server
    from pycaret_server.db import Base
    from pycaret_server.genai import models  # noqa: F401 - registers the tables

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(pycaret_server.__file__).parent / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1
    parent = script.get_revision("a4d9e2c7f1b8").down_revision
    # Integration re-chains branch migrations: only require a parent on the single chain.
    assert isinstance(parent, str) and script.get_revision(parent) is not None

    url = f"sqlite:///{tmp_path / 'mig.db'}"
    monkeypatch.setenv("ALEMBIC_URL", url)
    engine = sa.create_engine(url)
    mine = {n for n in Base.metadata.tables if n.startswith("genai_")}
    assert len(mine) == 16  # + genai_compat_traces / assessments / tags
    Base.metadata.create_all(
        engine, tables=[t for n, t in Base.metadata.tables.items() if n not in mine]
    )
    command.stamp(cfg, parent)
    command.upgrade(cfg, "a4d9e2c7f1b8")
    assert mine <= set(sa.inspect(engine).get_table_names())
    cols = {c["name"] for c in sa.inspect(engine).get_columns("genai_spans")}
    assert {"trace_pk", "span_id", "start_ns", "prompt_version_id"} <= cols
    command.downgrade(cfg, parent)
    assert not mine & set(sa.inspect(engine).get_table_names())
    command.upgrade(cfg, "a4d9e2c7f1b8")
    assert mine <= set(sa.inspect(engine).get_table_names())
    engine.dispose()


@pytest.mark.parametrize(
    ("ref", "expected"),
    [("a", ("a", None, None)), ("a@3", ("a", None, 3)), ("a:prod", ("a", "prod", None))],
)
def test_parse_ref(ref, expected):
    from pycaret_server.genai.prompts import parse_ref

    assert parse_ref(ref) == expected
