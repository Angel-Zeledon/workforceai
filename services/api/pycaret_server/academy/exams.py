"""Exam draw and grading. Pure functions over the catalog; no database.

An attempt stores its ``plan``: for each drawn question, the bank id and the
order its options were shown in. Everything the learner sees is derived
from that plan with positional ids (``q1``, option ``a``), so no bank id,
correct flag, module or kind ever reaches the browser.
"""

from __future__ import annotations

import secrets
import string
from collections.abc import Mapping, Sequence
from typing import Any

from pycaret_server.academy.catalog import KINDS, Course, Question

_rng = secrets.SystemRandom()
OPTION_IDS = string.ascii_lowercase


def draw_plan(course: Course, rng: Any = None) -> list[dict[str, Any]]:
    """Pick the questions of one attempt and shuffle their options.

    Per kind, modules are visited round-robin in a random order, taking a
    random unused question from each, so every attempt covers the course
    instead of clustering in one module. The final order is shuffled.
    """
    rng = rng or _rng
    picked: list[Question] = []
    for kind in KINDS:
        need = course.exam.draw.get(kind, 0)
        pools: dict[str, list[Question]] = {}
        for q in course.questions:
            if q.kind == kind:
                pools.setdefault(q.module, []).append(q)
        for pool in pools.values():
            rng.shuffle(pool)
        order = list(pools)
        rng.shuffle(order)
        taken = 0
        while taken < need:
            progressed = False
            for module in order:
                if taken >= need:
                    break
                if pools[module]:
                    picked.append(pools[module].pop())
                    taken += 1
                    progressed = True
            if not progressed:  # bank smaller than the draw (catalog validation prevents it)
                break
    rng.shuffle(picked)
    plan = []
    for q in picked:
        perm = list(range(len(q.options)))
        rng.shuffle(perm)
        plan.append({"qid": q.id, "perm": perm})
    return plan


def public_questions(course: Course, plan: Sequence[Mapping[str, Any]], locale: str) -> list[dict]:
    """The questions as the learner sees them: prompt and option texts only."""
    out = []
    for n, item in enumerate(plan, start=1):
        q = course.question(item["qid"])
        if q is None:  # bank edited under an open attempt: skip, graded as wrong
            continue
        out.append(
            {
                "id": f"q{n}",
                "type": q.type,
                "prompt": q.prompt[locale],
                "options": [
                    {"id": OPTION_IDS[pos], "text": q.options[orig].text[locale]}
                    for pos, orig in enumerate(item["perm"])
                ],
            }
        )
    return out


def grade(
    course: Course, plan: Sequence[Mapping[str, Any]], answers: Mapping[str, Sequence[str]]
) -> dict[str, Any]:
    """Score ``answers`` (``{"q1": ["b"], ...}``) against the stored plan.

    Returns the full result dict (score, per-module and per-kind tallies and
    review refs of the missed questions) without any per-question verdict.
    """
    by_module: dict[str, list[int]] = {m.id: [0, 0] for m in course.modules}
    by_kind: dict[str, list[int]] = {k: [0, 0] for k in KINDS}
    review_steps: list[str] = []
    review_lessons: list[str] = []
    correct = 0
    total = len(plan)
    for n, item in enumerate(plan, start=1):
        q = course.question(item["qid"])
        if q is None:
            continue
        perm = item["perm"]
        chosen_raw = answers.get(f"q{n}") or []
        chosen: set[int] = set()
        for letter in chosen_raw:
            pos = OPTION_IDS.find(letter) if isinstance(letter, str) and len(letter) == 1 else -1
            if 0 <= pos < len(perm):
                chosen.add(perm[pos])
        if q.type == "single" and len(chosen) != 1:
            ok = False
        else:
            ok = chosen == set(q.correct_indexes)
        by_module.setdefault(q.module, [0, 0])
        by_module[q.module][1] += 1
        by_kind[q.kind][1] += 1
        if ok:
            correct += 1
            by_module[q.module][0] += 1
            by_kind[q.kind][0] += 1
        else:
            review_steps.extend(s for s in q.review_steps if s not in review_steps)
            review_lessons.extend(s for s in q.review_lessons if s not in review_lessons)
    score = correct / total if total else 0.0
    return {
        "score": round(score, 4),
        "correct": correct,
        "total": total,
        "pass_score": course.exam.pass_score,
        "passed": total > 0 and score + 1e-9 >= course.exam.pass_score,
        "by_module": [
            {"module": m, "correct": c, "total": t} for m, (c, t) in by_module.items() if t
        ],
        "by_kind": [{"kind": k, "correct": c, "total": t} for k, (c, t) in by_kind.items() if t],
        "review": {"steps": review_steps, "lessons": review_lessons},
    }
