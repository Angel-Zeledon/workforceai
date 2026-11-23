"""Course catalog: structure, exam rules and question banks (server-side only).

Each course lives in ``academy/courses/<id>/`` as ``course.yaml`` (modules,
steps, exam rules) and ``questions.yaml`` (the bank). Both are validated
when first loaded; a broken bank raises :class:`CatalogError` instead of
serving an exam that cannot be graded. The format is documented in
``docs/superpowers/specs/2026-11-22-academy-design.md`` section 7.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

COURSES_DIR = Path(__file__).parent / "courses"
LOCALES = ("en", "es")
KINDS = ("app", "concept")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


class CatalogError(ValueError):
    """A course or question file breaks the format."""


@dataclass(frozen=True)
class Option:
    text: dict[str, str]
    correct: bool


@dataclass(frozen=True)
class Question:
    id: str
    module: str
    kind: str
    type: str
    prompt: dict[str, str]
    options: tuple[Option, ...]
    review_steps: tuple[str, ...]
    review_lessons: tuple[str, ...]

    @property
    def correct_indexes(self) -> frozenset[int]:
        return frozenset(i for i, o in enumerate(self.options) if o.correct)


@dataclass(frozen=True)
class ExamRules:
    draw: dict[str, int]
    pass_score: float
    time_limit_minutes: int
    max_attempts: int
    attempt_window_hours: int

    @property
    def questions(self) -> int:
        return sum(self.draw.values())


@dataclass(frozen=True)
class Module:
    id: str
    steps: tuple[str, ...]


@dataclass(frozen=True)
class Course:
    id: str
    version: int
    title: dict[str, str]
    modules: tuple[Module, ...]
    exam: ExamRules
    questions: tuple[Question, ...]

    @property
    def step_keys(self) -> frozenset[str]:
        """Every step as ``"<module>/<step>"``."""
        return frozenset(f"{m.id}/{s}" for m in self.modules for s in m.steps)

    def question(self, qid: str) -> Question | None:
        return next((q for q in self.questions if q.id == qid), None)


def _locales(value: Any, where: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise CatalogError(f"{where}: expected a mapping with {', '.join(LOCALES)}")
    out = {}
    for loc in LOCALES:
        text = value.get(loc)
        if not isinstance(text, str) or not text.strip():
            raise CatalogError(f"{where}: missing '{loc}' text")
        out[loc] = text.strip()
    return out


def _slug(value: Any, where: str) -> str:
    if not isinstance(value, str) or not _SLUG.match(value):
        raise CatalogError(f"{where}: invalid id {value!r}")
    return value


def _load_yaml(path: Path) -> Any:
    try:
        with path.open(encoding="utf-8") as fh:
            return yaml.safe_load(fh)
    except (OSError, yaml.YAMLError) as exc:
        raise CatalogError(f"{path.name}: {exc}") from exc


def _parse_question(raw: Any, modules: dict[str, Module], steps: frozenset[str]) -> Question:
    if not isinstance(raw, dict):
        raise CatalogError("questions.yaml: every entry must be a mapping")
    qid = _slug(raw.get("id"), "question")
    where = f"question {qid}"
    module = raw.get("module")
    if module not in modules:
        raise CatalogError(f"{where}: unknown module {module!r}")
    kind = raw.get("kind")
    if kind not in KINDS:
        raise CatalogError(f"{where}: kind must be one of {KINDS}")
    qtype = raw.get("type", "single")
    if qtype not in ("single", "multiple"):
        raise CatalogError(f"{where}: type must be single or multiple")
    raw_opts = raw.get("options")
    if not isinstance(raw_opts, list) or not 3 <= len(raw_opts) <= 5:
        raise CatalogError(f"{where}: needs 3 to 5 options")
    options = []
    for i, o in enumerate(raw_opts):
        if not isinstance(o, dict):
            raise CatalogError(f"{where}: option {i + 1} must be a mapping")
        correct = o.get("correct", False)
        if not isinstance(correct, bool):
            raise CatalogError(f"{where}: option {i + 1} 'correct' must be true or false")
        options.append(Option(text=_locales(o, f"{where} option {i + 1}"), correct=correct))
    n_correct = sum(o.correct for o in options)
    if qtype == "single" and n_correct != 1:
        raise CatalogError(f"{where}: a single-answer question needs exactly one correct option")
    if qtype == "multiple" and n_correct < 2:
        raise CatalogError(f"{where}: a multiple-answer question needs two or more correct options")
    review = raw.get("review") or {}
    if not isinstance(review, dict):
        raise CatalogError(f"{where}: review must be a mapping")
    review_steps = tuple(str(s) for s in review.get("steps") or [])
    for s in review_steps:
        if s not in steps:
            raise CatalogError(f"{where}: review step {s!r} is not in the course")
    review_lessons = tuple(str(s) for s in review.get("lessons") or [])
    for s in review_lessons:
        parts = s.split("/")
        if len(parts) != 2 or not all(_SLUG.match(p) for p in parts):
            raise CatalogError(f"{where}: review lesson {s!r} must be '<module>/<lesson>'")
    return Question(
        id=qid,
        module=module,
        kind=kind,
        type=qtype,
        prompt=_locales(raw.get("prompt"), f"{where} prompt"),
        options=tuple(options),
        review_steps=review_steps,
        review_lessons=review_lessons,
    )


def load_course(directory: Path) -> Course:
    """Parse and validate one course directory."""
    raw = _load_yaml(directory / "course.yaml")
    if not isinstance(raw, dict):
        raise CatalogError(f"{directory.name}/course.yaml: expected a mapping")
    cid = _slug(raw.get("id"), "course")
    if cid != directory.name:
        raise CatalogError(f"course id {cid!r} must match its directory {directory.name!r}")
    version = raw.get("version", 1)
    if not isinstance(version, int) or version < 1:
        raise CatalogError(f"{cid}: version must be a positive integer")
    modules: dict[str, Module] = {}
    for m in raw.get("modules") or []:
        mid = _slug((m or {}).get("id"), f"{cid} module")
        if mid in modules:
            raise CatalogError(f"{cid}: duplicate module {mid!r}")
        step_ids = [_slug(s, f"{cid}/{mid} step") for s in (m.get("steps") or [])]
        if not step_ids or len(set(step_ids)) != len(step_ids):
            raise CatalogError(f"{cid}/{mid}: steps must be non-empty and unique")
        modules[mid] = Module(id=mid, steps=tuple(step_ids))
    if not modules:
        raise CatalogError(f"{cid}: no modules")
    exam_raw = raw.get("exam") or {}
    draw = exam_raw.get("draw") or {}
    if set(draw) - set(KINDS) or not all(isinstance(v, int) and v >= 0 for v in draw.values()):
        raise CatalogError(f"{cid}: exam.draw must map app/concept to counts")
    rules = ExamRules(
        draw={k: int(draw.get(k, 0)) for k in KINDS},
        pass_score=float(exam_raw.get("pass_score", 0.8)),
        time_limit_minutes=int(exam_raw.get("time_limit_minutes", 40)),
        max_attempts=int(exam_raw.get("max_attempts", 3)),
        attempt_window_hours=int(exam_raw.get("attempt_window_hours", 24)),
    )
    if rules.questions < 1 or not 0 < rules.pass_score <= 1:
        raise CatalogError(f"{cid}: exam needs questions and a pass_score in (0, 1]")
    if rules.time_limit_minutes < 1 or rules.max_attempts < 1 or rules.attempt_window_hours < 1:
        raise CatalogError(f"{cid}: exam limits must be positive")
    steps = frozenset(f"{m.id}/{s}" for m in modules.values() for s in m.steps)
    bank_raw = _load_yaml(directory / "questions.yaml")
    if not isinstance(bank_raw, list):
        raise CatalogError(f"{cid}/questions.yaml: expected a list")
    questions = tuple(_parse_question(q, modules, steps) for q in bank_raw)
    ids = [q.id for q in questions]
    if len(set(ids)) != len(ids):
        raise CatalogError(f"{cid}: duplicate question ids")
    for kind, n in rules.draw.items():
        have = sum(q.kind == kind for q in questions)
        if have < n:
            raise CatalogError(f"{cid}: {have} {kind} questions, the draw needs {n}")
    return Course(
        id=cid,
        version=version,
        title=_locales(raw.get("title"), f"{cid} title"),
        modules=tuple(modules.values()),
        exam=rules,
        questions=questions,
    )


@lru_cache(maxsize=1)
def courses() -> dict[str, Course]:
    """Every course, in directory order (loaded and validated once)."""
    out: dict[str, Course] = {}
    if COURSES_DIR.is_dir():
        for d in sorted(p for p in COURSES_DIR.iterdir() if p.is_dir()):
            if (d / "course.yaml").is_file():
                out[d.name] = load_course(d)
    return out


def get_course(course_id: str) -> Course | None:
    return courses().get(course_id)
