"""What a candidate costs before it runs, from the endpoint's own prices."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.llm_endpoints.core import period_now
from pycaret_server.llm_endpoints.models import LlmEndpoint, LlmPrice, LlmProvider
from pycaret_server.llm_endpoints.prices import micro_to_usd, price_for
from pycaret_server.llm_endpoints.providers import PRESETS
from pycaret_server.llm_endpoints.upstream import estimate_input_tokens, estimate_tokens
from pycaret_server.llm_vs.data import Holdout, example_pool, examples_for
from pycaret_server.llm_vs.prompt import build_messages


@dataclass
class EndpointInfo:
    """An endpoint alias of the workspace as far as cost is concerned."""

    id: str
    name: str
    model: str
    #: USD per 1M tokens (input, output) of the worse of primary / fallback; ``None`` = unknown.
    price: tuple[float, float] | None
    local: bool
    budget_micro: int | None
    remaining_micro: int | None


def endpoint_info(db: Session, workspace_id: str, alias: str) -> EndpointInfo:
    ep = db.scalar(
        select(LlmEndpoint).where(
            LlmEndpoint.workspace_id == workspace_id,
            LlmEndpoint.name == alias,
            LlmEndpoint.enabled.is_(True),
        )
    )
    if ep is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "llmvs_endpoint_not_found",
            f"no enabled LLM endpoint named {str(alias)[:64]!r} in this workspace",
            name=str(alias)[:64],
        )
    overrides = {
        r.model: (r.input_per_mtok, r.output_per_mtok)
        for r in db.scalars(select(LlmPrice).where(LlmPrice.workspace_id == workspace_id))
    }
    prices: list[tuple[float, float] | None] = []
    local = True
    for pid, model in (
        (ep.primary_provider_id, ep.primary_model),
        (ep.fallback_provider_id, ep.fallback_model),
    ):
        if not pid or not model:
            continue
        prov = db.get(LlmProvider, pid)
        if prov is None or not prov.enabled or prov.workspace_id != workspace_id:
            continue
        preset = PRESETS.get(prov.kind)
        is_local = bool(preset and preset.local)
        local = local and is_local
        prices.append(price_for(model, overrides, local=is_local))
    price: tuple[float, float] | None
    if not prices or any(p is None for p in prices):
        price = None
    else:
        known = [p for p in prices if p is not None]
        price = max(known, key=lambda p: p[0] + p[1])
    remaining = None
    if ep.monthly_budget_micro is not None:
        spent = ep.spent_micro if ep.period_key == period_now() else 0
        reserved = ep.reserved_micro if ep.period_key == period_now() else 0
        remaining = max(ep.monthly_budget_micro - spent - reserved, 0)
    return EndpointInfo(
        ep.id, ep.name, ep.primary_model, price, local, ep.monthly_budget_micro, remaining
    )


def expected_answer_tokens(labels: list[str]) -> int:
    longest = max(labels, key=len, default="x")
    return estimate_tokens('{"label": "' + longest + '"}')


def estimate_candidate(
    h: Holdout, mode: str, k: int, info: EndpointInfo
) -> dict[str, Any]:
    """Rows, tokens and cost of scoring ``h.sample`` with this candidate.

    The prompts are built exactly as the run will build them, so the token count is the
    prompt's, not a guess per row.
    """
    pool = example_pool(h, k) if mode == "few_shot" else []
    tokens_in = 0
    for text in h.sample["__text"].tolist():
        msgs = build_messages(
            h.labels, text, examples_for(pool, k, text) if mode == "few_shot" else None
        )
        tokens_in += estimate_input_tokens({"messages": msgs})
    rows = len(h.sample)
    tokens_out = rows * expected_answer_tokens(h.labels)
    cost_micro: int | None = None
    if info.price is not None:
        cost_micro = int(-(-(info.price[0] * tokens_in + info.price[1] * tokens_out) // 1))
    fits = info.remaining_micro is None or (cost_micro or 0) <= info.remaining_micro
    return {
        "rows": rows,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "price_known": info.price is not None,
        "cost_micro": cost_micro,
        "cost_usd": micro_to_usd(cost_micro) if cost_micro is not None else None,
        "fits_budget": fits,
        "budget_remaining_usd": (
            micro_to_usd(info.remaining_micro) if info.remaining_micro is not None else None
        ),
        "local": info.local,
    }
