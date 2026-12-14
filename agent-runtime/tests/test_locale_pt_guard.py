"""Guard: every runtime module that chooses between Spanish and English text must also handle Portuguese (pt).

A module that has an es/en locale choice (`== "en"`, an "en" dict key, an _EN table) but no "pt" anywhere would answer
Brazilian users in Spanish. Add the pt text, or list the module in ALLOWED_WITHOUT_PT with the reason.
"""
import re
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "app"

CHOICE = re.compile(r'==\s*"en"|"en"\s*:|\b_EN[A-Z_]*\b|locale in \("es", "en"\)')

# module -> reason it may keep an es/en choice without pt
ALLOWED_WITHOUT_PT: dict[str, str] = {}

# the English content bundle itself (its pt mirror is checked below)
SKIP = {"sim_content_en.py"}


def _modules():
    return sorted(p for p in APP.glob("*.py") if p.name not in SKIP)


@pytest.mark.parametrize("path", _modules(), ids=lambda p: p.name)
def test_es_en_choice_has_pt(path):
    src = path.read_text(encoding="utf-8")
    if not CHOICE.search(src) or path.name in ALLOWED_WITHOUT_PT:
        return
    assert '"pt"' in src, f"{path.name} chooses between es and en text but never handles pt"


def test_pt_bundle_mirrors_english_bundle():
    from app import sim_content_en as en
    from app import sim_content_pt as pt

    def missing(a, b, where=""):
        out = []
        if isinstance(a, dict):
            for k, v in a.items():
                if k not in b:
                    out.append(f"{where}/{k}")
                else:
                    out += missing(v, b[k], f"{where}/{k}")
        return out

    for name in ("PLANS", "CONTENT", "TEXTS", "CHAT", "ROLE_CONTENT", "ROLE_NAMES", "ROLE_REASONS",
                 "TASK_REASONS", "CONSULT_ANSWERS"):
        assert not missing(getattr(en, name), getattr(pt, name), name), name
