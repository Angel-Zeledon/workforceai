"""The learning site (apps/learn) and the certification rules of the API agree.

The owner's rule, asked three times: modules are only for studying, and the
certification exam is open to anyone who proves an email, with no progress.
These checks read the site's sources so nothing ties the exam to the modules
again, and every page keeps a way straight to it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from pycaret_server.academy.catalog import courses, get_course

LEARN = Path(__file__).resolve().parents[3] / "apps" / "learn"
pytestmark = pytest.mark.skipif(not LEARN.is_dir(), reason="learning site not in this checkout")

#: Copy or code that would make the exam depend on the modules.
_GATES = re.compile(
    r"unlock|desbloque|bloquead|\blocked\b"
    r"|(complet\w*|finish\w*|termin\w*|acab\w*)\s+(all|every|each|the|todos?|todas?|los|las)\s+"
    r"(the\s+|los\s+|las\s+)?(\w+\s+)?(modules?|steps?|lessons?|m[oó]dulos?|pasos?|lecciones)"
    r"|final exam|examen final|certificate of completion|certificado de finalizaci",
    re.IGNORECASE,
)


def _read(path: str) -> str:
    return (LEARN / path).read_text(encoding="utf-8")


def _sources() -> list[Path]:
    out: list[Path] = []
    for base in ("app", "components/academy", "components/lesson", "lib"):
        out += [p for p in (LEARN / base).rglob("*") if p.suffix in (".ts", ".tsx")]
    return [*out, LEARN / "components" / "LearnChrome.tsx"]


def test_no_page_ties_the_exam_to_the_modules() -> None:
    found = {}
    for path in _sources():
        hits = [m.group(0) for m in _GATES.finditer(path.read_text(encoding="utf-8"))]
        if hits:
            found[str(path.relative_to(LEARN))] = hits
    assert found == {}


def test_lessons_and_bank_do_not_tie_the_exam_to_the_modules() -> None:
    """Course steps and question prompts may not promise an exam behind a lock."""
    exam = re.compile(r"\b(certification|certificate|certificaci\w+|certificado)\b", re.IGNORECASE)
    found = {}
    for path in (LEARN / "content" / "courses").rglob("*.mdx"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if exam.search(line) and _GATES.search(line):
                found[path.name] = line
    assert found == {}


def test_the_exam_page_reads_no_progress() -> None:
    code = re.sub(r"/\*.*?\*/", "", _read("components/academy/ExamClient.tsx"), flags=re.DOTALL)
    assert "useCourseProgress" not in code and "progress" not in code.lower()
    assert "EmailCodeForm" in code  # the form is on the page, not behind a dialog


def test_exam_routes_exist_in_both_languages() -> None:
    links = _read("lib/course-links.ts")
    assert "'/capacitacion/examen/' : '/training/exam/'" in links
    assert 'CertificationPage locale="en"' in _read("app/training/exam/page.tsx")
    assert 'CertificationPage locale="es"' in _read("app/capacitacion/examen/page.tsx")
    # The certificate pages the API links to (``_verify_url``).
    for page in ("app/training/certificate/page.tsx", "app/capacitacion/certificado/page.tsx"):
        assert "VerifyPage" in _read(page)
    # The old address keeps working.
    assert "ExamPage" in _read("app/courses/[course]/exam/page.tsx")


@pytest.mark.parametrize(
    "path, what",
    [
        ("components/LearnChrome.tsx", "certificationHref(locale)"),  # header and footer
        ("components/academy/ProductPages.tsx", "<CertificationBand"),  # Labs area (/labs)
        ("components/academy/CoursePages.tsx", "<CertificationBand"),  # catalog
        ("components/academy/CoursePages.tsx", "examHref(locale, c.id)"),  # course page
        ("components/academy/CourseWidgets.tsx", "examHref(locale, course.id)"),  # step sidebar
        ("components/academy/CertificationBand.tsx", "certificationHref(locale)"),
        ("app/sitemap.ts", "certificationHref"),
    ],
)
def test_every_entry_point_goes_straight_to_the_exam(path, what) -> None:
    assert what in _read(path)


def test_header_label_is_certification_in_both_languages() -> None:
    i18n = _read("lib/i18n.ts")
    assert "certification: 'Certification'" in i18n
    assert "certification: 'Certificación'" in i18n


def test_announced_exam_matches_the_course_rules() -> None:
    m = re.search(
        r"EXAM_FACTS = \{ questions: (\d+), minutes: (\d+), needed: (\d+), hours: (\d+) \}",
        _read("lib/course-links.ts"),
    )
    assert m, "EXAM_FACTS not found"
    index = re.findall(r'"([a-z0-9-]+)"', _read("content/courses/index.json"))
    exam = get_course(index[0]).exam
    assert set(index) == set(courses())
    needed = next(
        n for n in range(exam.questions + 1) if n / exam.questions + 1e-9 >= exam.pass_score
    )
    assert tuple(map(int, m.groups())) == (
        exam.questions,
        exam.time_limit_minutes,
        needed,
        exam.attempt_window_hours,
    )


def test_both_languages_have_every_academy_string() -> None:
    """Same keys and the same ``{placeholders}`` in en and es."""
    src = _read("lib/academy-i18n.ts")
    en, es = src.split("const es: AcademyDict = {")

    def keys(block: str) -> dict[str, set[str]]:
        parts = re.split(r"^  (\w+):", block, flags=re.MULTILINE)[1:]
        return {
            k: set(re.findall(r"\{(\w+)\}", v))
            for k, v in zip(parts[::2], parts[1::2], strict=True)
        }

    assert keys(en) == keys(es.split("const DICT")[0])
