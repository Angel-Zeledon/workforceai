"""LLM vs classic end to end: execute a pipeline with LLM candidates, read one ranking."""

from __future__ import annotations

from _llmvs_kit import (
    execute,
    make_df,
    preview,
    request_text,
    smart_provider,
    spec_with_llm,
    usage_rows,
    wait_comparison,
)
from _project_world import client as _pw_client  # noqa: F401, F811
from _timeouts import scaled
from test_llm_endpoints import Ctx, ctx, ok  # noqa: F401

from pycaret_server.llm_vs import prompt
from pycaret_server.llm_vs.data import engine_split

def test_one_ranking_with_classic_and_llm_rows_end_to_end(ctx):
    df = make_df(200, seed=5, specials={})
    p = ctx.provider()
    ctx.endpoint(p["id"], "support")
    ctx.fake.default = smart_provider
    cands = [
        {"alias": "support", "mode": "zero_shot"},
        {"alias": "support", "mode": "few_shot", "k": 3},
    ]
    spec = spec_with_llm(ctx, cands, max_rows=40, text_column="body")
    est = preview(ctx, spec, df)["estimates"]
    assert len(est) == 2
    total = preview(ctx, spec, df)["total_cost_usd"]
    r = execute(ctx, spec, df, llm_confirm_usd=total)
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=scaled(60))
    out = wait_comparison(ctx, run_id)
    rows = out["rows"]
    llm = [x for x in rows if x["kind"] == "llm"]
    classic = [x for x in rows if x["kind"] == "classic"]
    assert len(llm) == 2 and classic, rows
    for x in llm:
        assert x["status"] == "succeeded", x
        assert x["accuracy"] > 0.9 and x["invalid"] == 0 and x["failed"] == 0
        assert x["latency_ms"] > 0 and x["cost_per_1k_usd"] > 0
        assert x["deployable"] is False and x["cost_kind"] == "usage"
        assert x["rows_planned"] == 40
    for x in classic:
        assert x["status"] == "scored", x
        assert x["latency_ms"] >= 0
        assert x["cost_per_1k_usd"] == 0 and x["cost_kind"] == "self_hosted"
        assert x["deployable"] is True
        assert x["accuracy"] is not None and x["f1_macro"] is not None
    # One ranking, best first, every row has a rank.
    ranks = [x["rank"] for x in rows]
    assert ranks == list(range(1, len(rows) + 1))
    scores = [x["f1_macro"] for x in rows]
    assert scores == sorted(scores, reverse=True)
    # Calls were made by the gateway for this workspace: 80 usage rows.
    assert len(usage_rows("support")) == 80
    assert out["text_column"] == "body" and out["max_rows"] == 40
    assert out["template"]["system"] == prompt.SYSTEM_PROMPT


def test_scored_rows_of_llm_and_classic_are_the_same_rows(ctx):
    """The classic models are scored on the rows the LLM was asked about, nothing else."""
    df = make_df(200, seed=12)
    p = ctx.provider()
    ctx.endpoint(p["id"], "support")
    ctx.fake.default = smart_provider
    spec = spec_with_llm(ctx, [{"alias": "support", "mode": "zero_shot"}], max_rows=25)
    total = preview(ctx, spec, df)["total_cost_usd"]
    r = execute(ctx, spec, df, llm_confirm_usd=total)
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=scaled(60))
    wait_comparison(ctx, run_id)
    from pycaret_server.llm_vs.models import LlmVsClassic
    from pycaret_server.llm_endpoints.core import session_factory

    with session_factory()() as db:
        scored = [c.result["rows"] for c in db.query(LlmVsClassic).filter_by(run_id=run_id)]
    assert scored and all(n == 25 for n in scored)
    # What the LLM saw is the sample of the engine holdout only.
    seen = {request_text(q) for q in ctx.fake.requests}
    assert len(seen) == 25
    train, test, *_ = engine_split(df, "y", {})
    assert seen <= set(test["body"])
    assert not seen & set(train["body"])


