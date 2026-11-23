"""Academy course format: loader rules, bank shape, and parity with the learning site."""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

import pytest
import yaml

from pycaret_server.academy import catalog, exams
from pycaret_server.academy.catalog import CatalogError, courses, load_course

REPO = Path(__file__).resolve().parents[3]
SITE_COURSES = REPO / "apps" / "learn" / "content" / "courses"
LESSONS = REPO / "apps" / "learn" / "content" / "lessons" / "en"


def _site_course(cid: str) -> dict:
    return json.loads((SITE_COURSES / cid / "course.json").read_text(encoding="utf-8"))


def test_every_course_loads_and_has_a_balanced_bank() -> None:
    all_courses = courses()
    assert "foundations" in all_courses
    for course in all_courses.values():
        kinds = {k: sum(q.kind == k for q in course.questions) for k in catalog.KINDS}
        for kind, n in course.exam.draw.items():
            assert kinds[kind] >= n, f"{course.id}: not enough {kind} questions"
        modules = {q.module for q in course.questions}
        assert modules == {m.id for m in course.modules}, f"{course.id}: a module has no questions"


def test_foundations_matches_the_brief() -> None:
    c = courses()["foundations"]
    assert len(c.modules) == 6 and all(len(m.steps) == 4 for m in c.modules)
    assert len(c.questions) >= 63
    app = sum(q.kind == "app" for q in c.questions)
    assert 0.55 <= app / len(c.questions) <= 0.65
    assert c.exam.questions == 30 and c.exam.draw == {"app": 18, "concept": 12}
    assert c.exam.pass_score == 0.8 and c.exam.max_attempts == 1


@pytest.mark.skipif(not SITE_COURSES.is_dir(), reason="learning site not in this checkout")
def test_site_and_server_list_the_same_courses_modules_and_steps() -> None:
    index = json.loads((SITE_COURSES / "index.json").read_text(encoding="utf-8"))
    assert set(index) == set(courses())
    for cid, course in courses().items():
        site = _site_course(cid)
        assert site["id"] == cid
        assert site["title"] == course.title
        assert [(m["id"], m["steps"]) for m in site["modules"]] == [
            (m.id, list(m.steps)) for m in course.modules
        ]


@pytest.mark.skipif(not SITE_COURSES.is_dir(), reason="learning site not in this checkout")
def test_every_step_has_english_and_spanish_lessons() -> None:
    for cid, course in courses().items():
        for key in sorted(course.step_keys):
            for loc in ("en", "es"):
                path = SITE_COURSES / cid / loc / f"{key}.mdx"
                assert path.is_file(), f"missing {path}"
                head = path.read_text(encoding="utf-8").split("---")[1]
                fm = yaml.safe_load(head)
                assert fm["kind"] in ("app", "concept") and fm["title"]


@pytest.mark.skipif(not LESSONS.is_dir(), reason="learning site not in this checkout")
def test_review_lessons_exist() -> None:
    for course in courses().values():
        for q in course.questions:
            for slug in q.review_lessons:
                assert (LESSONS / f"{slug}.mdx").is_file(), f"{q.id}: no lesson {slug}"


@pytest.mark.skipif(not LESSONS.is_dir(), reason="learning site not in this checkout")
def test_exam_questions_are_not_copied_from_public_lesson_quizzes() -> None:
    """Lesson quizzes ship their answers to the browser; the exam must not reuse them."""
    norm = lambda s: re.sub(r"\W+", " ", s).strip().lower()  # noqa: E731
    public = set()
    for f in LESSONS.rglob("*.mdx"):
        fm = yaml.safe_load(f.read_text(encoding="utf-8").split("---")[1]) or {}
        public |= {norm(q.get("q", "")) for q in fm.get("quiz") or []}
    for course in courses().values():
        for q in course.questions:
            assert norm(q.prompt["en"]) not in public, f"{q.id} is a public quiz question"


def _write(tmp: Path, course: dict, questions: list) -> Path:
    d = tmp / course["id"]
    d.mkdir()
    (d / "course.yaml").write_text(yaml.safe_dump(course), encoding="utf-8")
    (d / "questions.yaml").write_text(
        yaml.safe_dump(questions, allow_unicode=True), encoding="utf-8"
    )
    return d


def _q(qid: str, **over) -> dict:
    q = {
        "id": qid,
        "module": "m1",
        "kind": "app",
        "type": "single",
        "prompt": {"en": "Q?", "es": "¿P?"},
        "options": [
            {"correct": True, "en": "A", "es": "A"},
            {"en": "B", "es": "B"},
            {"en": "C", "es": "C"},
        ],
        "review": {"steps": ["m1/s1"]},
    }
    q.update(over)
    return q


_COURSE = {
    "id": "demo-course",
    "version": 1,
    "title": {"en": "T", "es": "T"},
    "modules": [{"id": "m1", "steps": ["s1"]}],
    "exam": {"draw": {"app": 1, "concept": 0}},
}


def test_a_valid_minimal_course_loads(tmp_path) -> None:
    c = load_course(_write(tmp_path, _COURSE, [_q("a-1")]))
    assert c.exam.questions == 1


@pytest.mark.parametrize(
    "bad, message",
    [
        ([_q("a-1"), _q("a-1")], "duplicate"),
        ([_q("a-1", module="nope")], "unknown module"),
        ([_q("a-1", kind="trivia")], "kind"),
        ([_q("a-1", options=[{"correct": True, "en": "A", "es": "A"}])], "3 to 5"),
        (
            [
                _q(
                    "a-1",
                    options=[
                        {"correct": True, "en": "A", "es": "A"},
                        {"correct": True, "en": "B", "es": "B"},
                        {"en": "C", "es": "C"},
                    ],
                )
            ],
            "exactly one",
        ),
        ([_q("a-1", type="multiple")], "two or more"),
        ([_q("a-1", prompt={"en": "only english"})], "'es'"),
        ([_q("a-1", review={"steps": ["m1/ghost"]})], "review step"),
        ([_q("a-1", kind="concept")], "the draw needs"),
    ],
)
def test_loader_rejects_broken_banks(tmp_path, bad, message) -> None:
    with pytest.raises(CatalogError, match=message):
        load_course(_write(tmp_path, _COURSE, bad))


def test_draw_takes_the_configured_mix_spread_over_modules() -> None:
    course = courses()["foundations"]
    for seed in range(20):
        plan = exams.draw_plan(course, random.Random(seed))
        qs = [course.question(p["qid"]) for p in plan]
        assert len(qs) == 30 and len({q.id for q in qs}) == 30
        assert sum(q.kind == "app" for q in qs) == 18
        assert {q.module for q in qs} == {m.id for m in course.modules}
        for p, q in zip(plan, qs, strict=True):
            assert sorted(p["perm"]) == list(range(len(q.options)))


def test_draws_differ_between_attempts() -> None:
    course = courses()["foundations"]
    a = [p["qid"] for p in exams.draw_plan(course, random.Random(1))]
    b = [p["qid"] for p in exams.draw_plan(course, random.Random(2))]
    assert a != b


def test_public_questions_carry_no_answers_or_bank_ids() -> None:
    course = courses()["foundations"]
    plan = exams.draw_plan(course, random.Random(3))
    shown = exams.public_questions(course, plan, "es")
    blob = json.dumps(shown, ensure_ascii=False)
    assert '"correct"' not in blob and '"kind"' not in blob and '"module"' not in blob
    for q in course.questions:
        assert f'"{q.id}"' not in blob
    assert [q["id"] for q in shown] == [f"q{i}" for i in range(1, 31)]
    assert all(set(q) == {"id", "type", "prompt", "options"} for q in shown)


def _right_answers(course, plan) -> dict[str, list[str]]:
    out = {}
    for n, item in enumerate(plan, start=1):
        q = course.question(item["qid"])
        out[f"q{n}"] = [
            exams.OPTION_IDS[pos]
            for pos, orig in enumerate(item["perm"])
            if q.options[orig].correct
        ]
    return out


def test_grading_full_marks_and_shuffle_aware() -> None:
    course = courses()["foundations"]
    plan = exams.draw_plan(course, random.Random(4))
    result = exams.grade(course, plan, _right_answers(course, plan))
    assert result["correct"] == 30 and result["score"] == 1.0 and result["passed"]
    assert result["review"] == {"steps": [], "lessons": []}
    assert sum(m["total"] for m in result["by_module"]) == 30


def test_grading_partial_reports_areas_not_questions() -> None:
    course = courses()["foundations"]
    plan = exams.draw_plan(course, random.Random(5))
    answers = _right_answers(course, plan)
    for k in ("q1", "q2", "q3", "q4", "q5", "q6", "q7"):
        answers[k] = []  # 23 / 30 = 0.77 < 0.8
    result = exams.grade(course, plan, answers)
    assert result["correct"] == 23 and not result["passed"]
    assert result["review"]["steps"]
    assert set(result) == {
        "score",
        "correct",
        "total",
        "pass_score",
        "passed",
        "by_module",
        "by_kind",
        "review",
    }


def test_multiple_answer_needs_the_exact_set_and_single_needs_one() -> None:
    course = courses()["foundations"]
    plan = exams.draw_plan(course, random.Random(6))
    answers = _right_answers(course, plan)
    for n, item in enumerate(plan, start=1):
        q = course.question(item["qid"])
        key = f"q{n}"
        if q.type == "multiple":
            answers[key] = answers[key][:1]  # partial set
        else:
            answers[key] = list(exams.OPTION_IDS[: len(q.options)])  # everything ticked
    result = exams.grade(course, plan, answers)
    assert result["correct"] == 0


def test_garbage_answers_score_zero_without_errors() -> None:
    course = courses()["foundations"]
    plan = exams.draw_plan(course, random.Random(7))
    result = exams.grade(course, plan, {"q1": ["zz", "Ω"], "x": ["a"], "q2": ["q"]})
    assert result["correct"] == 0


def test_foundations_bank_is_well_formed() -> None:
    """Distinct prompts, no 'all of the above', correct answers not clustered in one slot."""
    c = courses()["foundations"]
    prompts = [q.prompt["en"].lower() for q in c.questions]
    assert len(set(prompts)) == len(prompts)
    for q in c.questions:
        for o in q.options:
            assert "all of the above" not in o.text["en"].lower(), q.id
            assert "pycaret" not in (o.text["en"] + o.text["es"]).lower(), q.id
        assert "pycaret" not in (q.prompt["en"] + q.prompt["es"]).lower(), q.id
    slots = [
        next(i for i, o in enumerate(q.options) if o.correct)
        for q in c.questions
        if q.type == "single"
    ]
    for slot in range(4):
        share = slots.count(slot) / len(slots)
        assert 0.18 <= share <= 0.32, (
            f"correct answer sits in slot {slot + 1} {share:.0%} of the time"
        )
