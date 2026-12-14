#!/usr/bin/env python3
"""Verify quiz answer shuffling in content/lessons/<locale>/**/*.mdx.

Checks, per question:
  - 4 options, answer index in range, option texts unique (one correct answer).
  - Against the baseline git revision: same question and explanation text, same
    option set, the correct option text unchanged, and the other options keep
    their relative order.
  - The answer sits at target_position(slug, qi), so the result is reproducible.
Prints the distribution of correct-answer positions. Exits 1 on any failure or
if one position holds under 15% or over 35% of the questions.

Usage (from apps/learn):
    python scripts/check_quiz_positions.py --baseline <pre-shuffle sha>
"""

from __future__ import annotations

import argparse
import collections
import pathlib
import re
import subprocess
import sys

import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from shuffle_quiz_answers import FM_RE, LEARN_DIR, N_POSITIONS, target_position  # noqa: E402

POSITION_REF = re.compile(r"\b(option|choice)\s+([A-Da-d]|[1-4])\b|\((A|B|C|D)\)")


def load_quiz(text: str) -> list[dict]:
    m = FM_RE.match(text)
    if not m:
        raise ValueError("missing frontmatter")
    return (yaml.safe_load(m.group(1)) or {}).get("quiz") or []


def baseline_text(rev: str, rel: str) -> str | None:
    repo = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], cwd=LEARN_DIR, capture_output=True, text=True, check=True
    ).stdout.strip()
    repo_rel = (LEARN_DIR / "content" / "lessons" / rel).resolve().relative_to(pathlib.Path(repo)).as_posix()
    res = subprocess.run(["git", "show", f"{rev}:{repo_rel}"], cwd=repo, capture_output=True, text=True, encoding="utf-8")
    return res.stdout if res.returncode == 0 else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--locale", default="en", choices=["en", "es"])
    parser.add_argument("--baseline", default="HEAD", help="git revision holding the pre-shuffle files")
    args = parser.parse_args()

    root = LEARN_DIR / "content" / "lessons" / args.locale
    failures: list[str] = []
    dist: collections.Counter[int] = collections.Counter()
    total = 0

    for path in sorted(root.rglob("*.mdx")):
        rel = path.relative_to(root).as_posix()
        slug = path.relative_to(root).with_suffix("").as_posix()
        qs = load_quiz(path.read_text(encoding="utf-8"))
        if not qs:
            continue
        base_src = baseline_text(args.baseline, f"{args.locale}/{rel}")
        base_qs = load_quiz(base_src) if base_src is not None else None
        if base_qs is not None and len(base_qs) != len(qs):
            failures.append(f"{rel}: question count changed")
            continue

        for qi, q in enumerate(qs):
            total += 1
            opts = q["options"]
            ans = q["answer"]
            tag = f"{rel} q{qi}"
            if len(opts) != N_POSITIONS or not isinstance(ans, int) or not 0 <= ans < len(opts):
                failures.append(f"{tag}: bad option count or answer index")
                continue
            if len(set(opts)) != len(opts):
                failures.append(f"{tag}: duplicate option text")
            dist[ans] += 1
            if ans != target_position(slug, qi):
                failures.append(f"{tag}: answer at {ans}, expected target {target_position(slug, qi)}")
            for o in opts:
                if POSITION_REF.search(o):
                    failures.append(f"{tag}: option refers to a position: {o[:60]!r}")
            if POSITION_REF.search(q.get("explain") or ""):
                failures.append(f"{tag}: explanation refers to an option position")

            if base_qs is not None:
                b = base_qs[qi]
                if b["q"] != q["q"] or b.get("explain") != q.get("explain"):
                    failures.append(f"{tag}: question or explanation text changed")
                if sorted(b["options"]) != sorted(opts):
                    failures.append(f"{tag}: option set changed")
                if b["options"][b["answer"]] != opts[ans]:
                    failures.append(f"{tag}: correct answer text changed")
                others_old = [o for i, o in enumerate(b["options"]) if i != b["answer"]]
                others_new = [o for i, o in enumerate(opts) if i != ans]
                if others_old != others_new:
                    failures.append(f"{tag}: distractor order changed")

    print(f"{args.locale}: {total} questions")
    for pos in range(N_POSITIONS):
        share = dist[pos] / total if total else 0
        print(f"  position {pos}: {dist[pos]:4d} ({share:.1%})")
        if total and not 0.15 <= share <= 0.35:
            failures.append(f"position {pos} share {share:.1%} outside 15-35%")

    for f in failures:
        print("FAIL", f)
    print("OK" if not failures else f"{len(failures)} failure(s)")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
