"""One small sample pack per persona.

Every item is get-or-create by a fixed name, so loading a pack twice (or two people
loading it) never duplicates anything. An item that cannot be made (an evaluation cap, a
name taken by the person's own data) is reported as ``failed`` with its error code; the
other items still go ahead. Packs only ever add: nothing here changes or deletes data.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.db import DataSource, Experiment, PipelineSpec, Project
from pycaret_server.errors import ApiError

#: Languages the descriptive text of a sample can be written in.
LANGS = ("en", "es")


@dataclass
class Item:
    key: str
    kind: str
    name: str
    status: str  # created | existing | failed
    id: str | None = None
    code: str | None = None
    extra: dict[str, str] | None = None

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "key": self.key,
            "kind": self.kind,
            "name": self.name,
            "status": self.status,
            "id": self.id,
        }
        if self.code:
            out["code"] = self.code
        if self.extra:
            out["extra"] = self.extra
        return out


def _pick(names: tuple[str, ...], *, supervised: bool = False):
    """The first bundled sample of ``names`` that is on disk (and has a target when asked)."""
    from pycaret_server.api import sample_data

    catalog = {s.name: s for s in sample_data._read_catalog()}
    for n in names:
        s = catalog.get(n)
        if s is None or not s.available:
            continue
        if supervised and (sample_data._quickstart_task(s.default_task) is None or not s.target_1):
            continue
        return s
    raise ApiError(
        status.HTTP_404_NOT_FOUND,
        "onboarding_sample_unavailable",
        "none of the bundled sample datasets this pack uses is installed",
    )


def _source(db: Session, user_id: str, ws: str, sample) -> Item:
    from pycaret_server.api import sample_data

    ds = db.scalar(select(DataSource).where(DataSource.workspace_id == ws, DataSource.name == sample.name))
    if ds is not None:
        if (ds.config or {}).get("sample_name") != sample.name:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "data_source_name_already_exists_in_this",
                f"data source {sample.name!r} already exists in this workspace",
                name=sample.name,
            )
        return Item("source", "data_source", ds.name, "existing", ds.id)
    ds = sample_data._add_sample_data_source(db, user_id, ws, sample, sample.name)
    db.commit()
    return Item("source", "data_source", ds.name, "created", ds.id)


def _quickstart(db: Session, user_id: str, ws: str, sample) -> list[Item]:
    """Sample project + dataset + pipeline; reused when its project is already there."""
    from pycaret_server.api import sample_data

    base = f"Sample - {sample.name}"
    project = db.scalar(select(Project).where(Project.workspace_id == ws, Project.name == base))
    if project is not None:
        spec = db.scalar(
            select(PipelineSpec)
            .join(Experiment, PipelineSpec.experiment_id == Experiment.id)
            .where(Experiment.project_id == project.id)
            .order_by(PipelineSpec.created_at)
            .limit(1)
        )
        ds = db.scalar(select(DataSource).where(DataSource.workspace_id == ws, DataSource.name == sample.name))
        return [
            Item("source", "data_source", sample.name, "existing", ds.id if ds else None),
            Item("project", "project", project.name, "existing", project.id),
            Item(
                "pipeline",
                "pipeline",
                spec.name if spec else f"{sample.name} baseline",
                "existing" if spec else "failed",
                spec.id if spec else None,
                None if spec else "onboarding_pack_conflict",
                {"project_id": project.id},
            ),
        ]
    task = sample_data._quickstart_task(sample.default_task)
    assert task is not None  # noqa: S101 - _pick(supervised=True)
    res = sample_data._stage_quickstart(db, user_id, ws, sample, task)
    return [
        Item("source", "data_source", sample.name, "created", res.data_source_id),
        Item("project", "project", res.project_name, "created", res.project_id),
        Item("pipeline", "pipeline", f"{sample.name} baseline", "created", res.pipeline_spec_id, None, {"project_id": res.project_id}),
    ]


def _conflict() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "onboarding_pack_conflict",
        "another request is creating the same sample right now; try again",
    )


def _guard(db: Session, out: list[Item], key: str, kind: str, name: str, fn: Callable[[], Item | list[Item]]) -> bool:
    """Run one item; a refusal is recorded as a failed item and the rest of the pack goes on."""
    try:
        res = fn()
    except IntegrityError:
        db.rollback()
        out.append(Item(key, kind, name, "failed", None, _conflict().code))
        return False
    except ApiError as exc:
        db.rollback()
        out.append(Item(key, kind, name, "failed", None, exc.code))
        return False
    out.extend(res if isinstance(res, list) else [res])
    return True


# ------------------------------------------------------------------ per persona

_SUITE = "Titanic basics"
_SUITE_TEXT = {
    "en": "Starter checks: the target exists, passenger ids are unique and fares are not negative.",
    "es": "Comprobaciones de partida: existe la variable objetivo, los ids de pasajero son \u00fanicos y las tarifas no son negativas.",
}


def _sample_columns(name: str) -> set[str]:
    import csv

    from pycaret_server.api import sample_data

    try:
        with (sample_data._datasets_dir() / f"{name}.csv").open(encoding="utf-8-sig", newline="") as f:
            return set(next(csv.reader(f), []))
    except OSError:
        return set()


def _rule_columns(rule: dict[str, Any]) -> set[str]:
    cols = rule.get("columns") or ([rule["column"]] if rule.get("column") else [])
    return set(cols)


def _suite(db: Session, user_id: str, ws: str, lang: str, src: Item) -> Item:
    from pycaret_server.dataval import rules, service
    from pycaret_server.dataval.models import DataSuite

    extra = {"data_source_id": src.id or ""}
    existing = db.scalar(select(DataSuite).where(DataSuite.data_source_id == src.id, DataSuite.name == _SUITE))
    if existing is not None:
        return Item("check", "suite", _SUITE, "existing", existing.id, extra=extra)
    service.check_suite_create(db, ws)
    cols = _sample_columns(src.name)
    wanted = [
        {"type": "column_exists", "column": "Survived", "severity": "fail"},
        {"type": "unique", "columns": ["PassengerId"], "severity": "fail"},
        {"type": "range", "column": "Fare", "min": 0, "severity": "warn"},
    ]
    # A bundled sample other than titanic still gets one real check.
    raw = [r for r in wanted if _rule_columns(r) <= cols] or [{"type": "row_count", "min": 1, "severity": "fail"}]
    suite = DataSuite(
        workspace_id=ws,
        data_source_id=src.id,
        name=_SUITE,
        description=_SUITE_TEXT[lang],
        rules=rules.normalize_rules(raw),
        policy=service.default_policy(),
        enabled=True,
        created_by=user_id,
    )
    db.add(suite)
    db.commit()
    return Item("check", "suite", _SUITE, "created", suite.id, extra=extra)


def _de(db: Session, user_id: str, ws: str, lang: str) -> list[Item]:
    sample = _pick(("titanic", "diabetes", "juice"))
    out: list[Item] = []
    if _guard(db, out, "source", "data_source", sample.name, lambda: _source(db, user_id, ws, sample)):
        _guard(db, out, "check", "suite", _SUITE, lambda: _suite(db, user_id, ws, lang, out[-1]))
    return out


def _ds(db: Session, user_id: str, ws: str, lang: str) -> list[Item]:
    sample = _pick(("diabetes", "juice", "blood", "wine"), supervised=True)
    out: list[Item] = []
    _guard(db, out, "project", "project", f"Sample - {sample.name}", lambda: _quickstart(db, user_id, ws, sample))
    return out


def _mle(db: Session, user_id: str, ws: str, lang: str) -> list[Item]:
    sample = _pick(("juice", "wine", "blood", "diabetes"), supervised=True)
    out: list[Item] = []
    _guard(db, out, "project", "project", f"Sample - {sample.name}", lambda: _quickstart(db, user_id, ws, sample))
    return out


_PIVOT = "Fare by sex and port"
_PIVOT_SPEC = {
    "kind": "pivot",
    "rows": [{"column": "Sex"}],
    "columns": [{"column": "Embarked"}],
    "measures": [{"fn": "mean", "column": "Fare", "as": "Average fare"}],
}


def _pivot(db: Session, user_id: str, ws: str, src: Item) -> Item:
    from pycaret_server.api import pivot as pivot_api
    from pycaret_server.db import User
    from pycaret_server.pivot import service as pivot_service
    from pycaret_server.pivot.models import SavedPivot

    extra = {"data_source_id": src.id or ""}
    taken = db.scalar(
        select(SavedPivot).where(
            SavedPivot.workspace_id == ws, SavedPivot.data_source_id == src.id, SavedPivot.name == _PIVOT
        )
    )
    if taken is not None:
        return Item("pivot", "pivot", _PIVOT, "existing", taken.id, extra=extra)
    cap = pivot_service.saved_cap(db, ws)
    used = pivot_service.saved_count(db, ws)
    if cap is not None and used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "pivot_limit_reached",
            f"this workspace already has {used} of the {cap} saved pivots the evaluation allows",
            used=used,
            limit=cap,
        )
    spec, _catalog = pivot_api._validate(db, db.get(DataSource, src.id), db.get(User, user_id), dict(_PIVOT_SPEC))
    p = SavedPivot(workspace_id=ws, data_source_id=src.id, name=_PIVOT, owner_id=user_id, spec=spec)
    db.add(p)
    db.commit()
    return Item("pivot", "pivot", _PIVOT, "created", p.id, extra=extra)


def _da(db: Session, user_id: str, ws: str, lang: str) -> list[Item]:
    sample = _pick(("titanic",))
    out: list[Item] = []
    if _guard(db, out, "source", "data_source", sample.name, lambda: _source(db, user_id, ws, sample)):
        _guard(db, out, "pivot", "pivot", _PIVOT, lambda: _pivot(db, user_id, ws, out[-1]))
    return out


_PROMPT = "support-triage"
_PROMPT_TEXT = {
    "en": (
        "Sort an incoming support ticket",
        "You triage support tickets. Answer with one line: the category (billing, bug, question or other) and the urgency (low, normal, high).",
    ),
    "es": (
        "Clasifica un ticket de soporte entrante",
        "Clasificas tickets de soporte. Responde en una l\u00ednea: la categor\u00eda (facturaci\u00f3n, error, consulta u otra) y la urgencia (baja, normal, alta).",
    ),
}


def _prompt(db: Session, user_id: str, ws: str, lang: str) -> Item:
    from pycaret_server.genai import prompts
    from pycaret_server.genai.models import GenaiPrompt

    taken = db.scalar(select(GenaiPrompt).where(GenaiPrompt.workspace_id == ws, GenaiPrompt.name == _PROMPT))
    if taken is not None:
        return Item("prompt", "prompt", _PROMPT, "existing", taken.id)
    desc, system = _PROMPT_TEXT[lang]
    content = prompts.normalize_content(
        "chat", None, [{"role": "system", "content": system}, {"role": "user", "content": "Ticket: {{ticket}}"}], None
    )
    p, _v = prompts.create_prompt(
        db, ws, user_id, name=_PROMPT, description=desc, tags={"sample": "true"}, content=content, commit_message="Sample"
    )
    db.commit()
    return Item("prompt", "prompt", _PROMPT, "created", p.id)


def _ae(db: Session, user_id: str, ws: str, lang: str) -> list[Item]:
    out: list[Item] = []
    _guard(db, out, "prompt", "prompt", _PROMPT, lambda: _prompt(db, user_id, ws, lang))
    return out


_BUILDERS: dict[str, Callable[[Session, str, str, str], list[Item]]] = {
    "de": _de,
    "ds": _ds,
    "da": _da,
    "mle": _mle,
    "ae": _ae,
}


def build(db: Session, user_id: str, workspace_id: str, persona: str, lang: str = "en") -> list[dict[str, Any]]:
    """Make the persona's pack; returns its items (created, existing or failed)."""
    lang = lang if lang in LANGS else "en"
    return [i.as_dict() for i in _BUILDERS[persona](db, user_id, workspace_id, lang)]
