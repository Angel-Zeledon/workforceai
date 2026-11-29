"""Shared data, fake provider and helpers of the LLM-vs-classic tests."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx
import numpy as np
import pandas as pd
import pytest
from _timeouts import scaled
from test_llm_endpoints import Ctx, ok

API = "/api/v1"
LABELS = ["negative", "positive"]
GOOD = ("great", "love", "excellent", "fast", "happy")
BAD_WORDS = ("slow", "broken", "awful", "rude", "late")


def make_df(n: int = 200, seed: int = 0, specials: dict[int, str] | None = None) -> pd.DataFrame:
    """Review-like data: unique text per row, a numeric feature, a two-class target."""
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n):
        positive = bool(rng.integers(0, 2))
        word = rng.choice(GOOD if positive else BAD_WORDS)
        text = f"ticket {i}: the service was {word} and the whole team answered, order {i}"
        if specials and i in specials:
            text += " " + specials[i]
        rows.append(
            {
                "n1": float(rng.normal(1.0 if positive else -1.0, 1.0)),
                "body": text,
                "y": "positive" if positive else "negative",
            }
        )
    return pd.DataFrame(rows)


def label_of(text: str) -> str:
    return "positive" if any(w in text for w in GOOD) else "negative"


def request_text(req: httpx.Request) -> str:
    """The text a prompt asks to classify (the last <text> block)."""
    user = json.loads(req.content)["messages"][-1]["content"]
    return user.rsplit("<text>", 1)[1].split("</text>")[0].strip()


def smart_provider(req: httpx.Request, *, pin: int = 120, pout: int = 12) -> httpx.Response:
    """Answers with the right label, except for rows marked BAD / BOOM / SLOW."""
    text = request_text(req)
    if "BOOM" in text:
        return httpx.Response(500, json={"error": "boom"})
    if "SLOW" in text:
        raise httpx.ReadTimeout("slow")
    if "BAD" in text:
        return ok("I think this one is probably positive.", pin, pout)
    return ok(json.dumps({"label": label_of(text)}), pin, pout)



def admin_id() -> str:
    from pycaret_server.db import User
    from pycaret_server.llm_endpoints.core import session_factory

    with session_factory()() as db:
        return db.query(User).filter(User.email == "admin@example.com").one().id


def usage_rows(ep_name: str) -> list[Any]:
    from pycaret_server.llm_endpoints.core import session_factory
    from pycaret_server.llm_endpoints.models import LlmUsage

    with session_factory()() as db:
        return list(db.query(LlmUsage).filter(LlmUsage.endpoint_name == ep_name))


def evaluate(ctx_: Ctx, app: Any, h: Any, mode: str = "zero_shot", k: int = 0, alias="support"):
    from pycaret_server.llm_vs.runner import evaluate_rows

    return asyncio.run(evaluate_rows(app, admin_id(), ctx_.w.ws, alias, h, mode, k))



def spec_with_llm(ctx: Ctx, candidates: list[dict], **extra) -> str:
    sel = {"mode": "single", "model_id": "lr", "llm": {"candidates": candidates, **extra}}
    r = ctx.c.patch(
        f"{API}/pipeline-specs/{ctx.w.spec}", json={"model_selection": sel}, headers=ctx.w.h("admin")
    )
    assert r.status_code in (200, 201), r.text  # saving makes a new version
    return r.json()["id"]


def rows(df: pd.DataFrame) -> list[dict]:
    return json.loads(df.to_json(orient="records"))


def execute(ctx: Ctx, spec_id: str, df: pd.DataFrame, **body):
    return ctx.c.post(
        f"{API}/pipeline-specs/{spec_id}/execute",
        json={"data_inline": rows(df), **body},
        headers=ctx.w.h("admin"),
    )


def preview(ctx: Ctx, spec_id: str, df: pd.DataFrame, **body):
    r = ctx.c.post(
        f"{API}/pipeline-specs/{spec_id}/llm-vs/preview",
        json={"data_inline": rows(df), **body},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 200, r.text
    return r.json()



def wait_comparison(ctx: Ctx, run_id: str) -> dict:
    deadline = time.monotonic() + scaled(30)
    last: dict = {}
    while time.monotonic() < deadline:
        r = ctx.c.get(f"{API}/runs/{run_id}/llm-vs", headers=ctx.w.h("admin"))
        assert r.status_code == 200, r.text
        last = r.json()
        if last["status"] == "done" and last["classic_status"] == "done":
            return last
        time.sleep(0.5)
    pytest.fail(f"comparison never finished: {json.dumps(last)[:1500]}")


