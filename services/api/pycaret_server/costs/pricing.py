"""Unit prices per compute target, and the arithmetic that turns usage into money."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import CostPrice

MICRO = 1_000_000
#: Targets an admin may price. ``agent:<id>`` is one compute agent.
FIXED_TARGETS = ("default", "server", "agent", "notebook", "deployment")
MAX_PRICE_UNITS = 100_000.0


@dataclass(frozen=True)
class Price:
    target: str
    cpu_hour_micro: int = 0
    gpu_hour_micro: int = 0
    mem_gb_hour_micro: int = 0
    default_cpu_cores: float = 1.0
    default_mem_gb: float = 1.0
    currency: str = "USD"
    configured: bool = False


def to_micro(units: float) -> int:
    return int(round(float(units) * MICRO))


def from_micro(micro: int | None) -> float:
    return round((micro or 0) / MICRO, 6)


def valid_target(target: str) -> bool:
    if target in FIXED_TARGETS:
        return True
    return target.startswith("agent:") and 8 <= len(target) <= 60


def _view(row: CostPrice, *, target: str) -> Price:
    return Price(
        target=target,
        cpu_hour_micro=row.cpu_hour_micro,
        gpu_hour_micro=row.gpu_hour_micro,
        mem_gb_hour_micro=row.mem_gb_hour_micro,
        default_cpu_cores=row.default_cpu_cores,
        default_mem_gb=row.default_mem_gb,
        currency=row.currency,
        configured=True,
    )


def fallback_chain(target: str) -> list[str]:
    """The targets whose price applies, most specific first: ``agent:x`` -> ``agent`` -> ``default``."""
    chain = [target]
    if target.startswith("agent:"):
        chain.append("agent")
    if target != "default":
        chain.append("default")
    return chain


def resolve_price(db: Session, workspace_id: str, target: str) -> Price:
    """The price that applies to ``target`` (an unpriced workspace gets all-zero prices)."""
    rows = {
        r.target: r
        for r in db.scalars(
            select(CostPrice).where(
                CostPrice.workspace_id == workspace_id, CostPrice.target.in_(fallback_chain(target))
            )
        )
    }
    for t in fallback_chain(target):
        if t in rows:
            return _view(rows[t], target=target)
    return Price(target=target)


def cost_micro(price: Price, *, cpu_hours: float, gpu_hours: float, mem_gb_hours: float) -> int:
    return int(
        round(
            cpu_hours * price.cpu_hour_micro
            + gpu_hours * price.gpu_hour_micro
            + mem_gb_hours * price.mem_gb_hour_micro
        )
    )


def price_dict(row: CostPrice) -> dict:
    return {
        "id": row.id,
        "target": row.target,
        "cpu_hour": from_micro(row.cpu_hour_micro),
        "gpu_hour": from_micro(row.gpu_hour_micro),
        "mem_gb_hour": from_micro(row.mem_gb_hour_micro),
        "default_cpu_cores": row.default_cpu_cores,
        "default_mem_gb": row.default_mem_gb,
        "currency": row.currency,
        "updated_at": row.updated_at,
    }
