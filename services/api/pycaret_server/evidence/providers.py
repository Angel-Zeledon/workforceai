"""Pluggable evidence providers.

A provider contributes files to an evidence pack. Register one with the decorator and list its
module in ``pycaret_server.evidence.PROVIDER_MODULES``::

    from pycaret_server.evidence.providers import (
        EvidenceContext, EvidenceFile, ProviderOutput, evidence_provider,
    )

    @evidence_provider("valreport", order=45, title={"en": "Validation report", "es": "Informe de validacion"})
    def provide(ctx: EvidenceContext) -> ProviderOutput:
        pdf = render(ctx.db, ctx.deployment, ctx.lang)
        return ProviderOutput.of(EvidenceFile("validation/validation_report.pdf", pdf, "Independent validation report"))

Rules the builder enforces: paths are relative, use ``/`` and contain no ``..``; one path belongs to
one provider; a file may be at most ``evidence_file_max_mb``. A provider with nothing to say returns
``ProviderOutput.empty("reason_code")`` (the pack lists it with that reason); one that raises is
recorded as ``failed`` and never stops the pack.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class EvidenceContext:
    """Everything a provider may read. ``db`` is read-only by convention."""

    db: Any
    workspace_id: str
    deployment: Any
    pipeline: Any | None
    trial: Any | None
    run: Any | None
    version: Any | None
    period_start: datetime
    period_end: datetime
    lang: str
    user_id: str | None = None
    cache: dict[str, Any] = field(default_factory=dict)

    def t(self, en: str, es: str) -> str:
        return es if self.lang == "es" else en


@dataclass
class EvidenceFile:
    path: str
    content: bytes
    description: str = ""


def json_file(path: str, data: Any, description: str = "") -> EvidenceFile:
    """A JSON file with a stable layout (sorted keys, 2 spaces, UTF-8)."""
    blob = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False, default=str)
    return EvidenceFile(path, blob.encode("utf-8"), description)


@dataclass
class ProviderOutput:
    files: list[EvidenceFile] = field(default_factory=list)
    status: str = "ok"  # ok | empty
    note: str | None = None

    @classmethod
    def of(cls, *files: EvidenceFile, note: str | None = None) -> ProviderOutput:
        return cls(list(files), "ok", note)

    @classmethod
    def empty(cls, reason: str) -> ProviderOutput:
        return cls([], "empty", reason)


ProviderFn = Callable[[EvidenceContext], ProviderOutput]


@dataclass(frozen=True)
class Provider:
    key: str
    order: int
    title: dict[str, str]
    fn: ProviderFn


_REGISTRY: dict[str, Provider] = {}


def evidence_provider(
    key: str, *, order: int = 100, title: dict[str, str] | None = None
) -> Callable[[ProviderFn], ProviderFn]:
    """Register ``fn`` as the provider ``key`` (a later registration of a key replaces it)."""

    def deco(fn: ProviderFn) -> ProviderFn:
        _REGISTRY[key] = Provider(key, order, title or {"en": key, "es": key}, fn)
        return fn

    return deco


def registered() -> list[Provider]:
    from pycaret_server.evidence import load_providers

    load_providers()
    return sorted(_REGISTRY.values(), key=lambda p: (p.order, p.key))


def unregister(key: str) -> None:
    """For tests."""
    _REGISTRY.pop(key, None)
