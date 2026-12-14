#!/usr/bin/env python3
"""Spread quiz correct answers across option positions 0..3.

Lesson quizzes live in the frontmatter of content/lessons/<locale>/<topic>/<slug>.mdx
as a list of {q, options, answer, explain}; `answer` is the 0-based index of the
correct option (see components/lesson/Quiz.tsx).

For each question this script picks a target position from a hash of
"<slug>#<question index>" and moves the correct option there. The other options
keep their relative order. Because the target depends only on the slug and the
question index, the same algorithm run on the es files gives the same target
position for the same question, so en and es stay aligned.

The operation is idempotent: running it twice changes nothing the second time.
Only the quiz option lines and the answer line are rewritten; every other
frontmatter or body line is copied byte for byte.

Usage (from apps/learn):
    python scripts/shuffle_quiz_answers.py              # en, write files
    python scripts/shuffle_quiz_answers.py --dry-run    # en, report only
    python scripts/shuffle_quiz_answers.py --locale es  # es (not run yet)
"""

from __future__ import annotations

import argparse
import hashlib
import pathlib
import re
import sys

import yaml

LEARN_DIR = pathlib.Path(__file__).resolve().parent.parent
N_POSITIONS = 4

FM_RE = re.compile(r"\A---\n(.*?\n)---\n", re.S)
ANSWER_RE = re.compile(r"    answer: (\d+)")


def target_position(slug: str, qi: int, n: int = N_POSITIONS) -> int:
    """Deterministic target position for question `qi` of lesson `slug`."""
    digest = hashlib.sha256(f"{slug}#{qi}".encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % n


def permute(items: list, answer: int, target: int) -> list:
    """Move items[answer] to index `target`; the other items keep their order."""
    others = [x for i, x in enumerate(items) if i != answer]
    return others[:target] + [items[answer]] + others[target:]


def rewrite_quiz(fm: list[str], slug: str) -> tuple[list[str], int]:
    """Rewrite the quiz block inside frontmatter lines. Returns (lines, questions)."""
    if "quiz:" not in fm:
        return fm, 0
    start = fm.index("quiz:")
    out = fm[: start + 1]
    i = start + 1
    qi = 0
    while i < len(fm) and fm[i].startswith(" "):
        q_line = fm[i]
        if not q_line.startswith("  - q: "):
            raise ValueError(f"unexpected quiz line {q_line!r}")
        i += 1
        if fm[i] != "    options:":
            raise ValueError(f"expected options header, got {fm[i]!r}")
        opt_hdr = fm[i]
        i += 1
        opts: list[str] = []
        while fm[i].startswith("      - "):
            opts.append(fm[i])
            i += 1
        if len(opts) != N_POSITIONS:
            raise ValueError(f"{slug} q{qi}: expected {N_POSITIONS} single-line options, got {len(opts)}")
        m = ANSWER_RE.fullmatch(fm[i])
        if not m:
            raise ValueError(f"{slug} q{qi}: expected answer line, got {fm[i]!r}")
        answer = int(m.group(1))
        if not 0 <= answer < N_POSITIONS:
            raise ValueError(f"{slug} q{qi}: answer {answer} out of range")
        i += 1
        rest: list[str] = []
        while i < len(fm) and fm[i].startswith("    ") and not fm[i].startswith("  - "):
            rest.append(fm[i])
            i += 1
        target = target_position(slug, qi)
        out += [q_line, opt_hdr] + permute(opts, answer, target) + [f"    answer: {target}"] + rest
        qi += 1
    out += fm[i:]
    return out, qi


def quiz_summary(text: str) -> list[dict]:
    m = FM_RE.match(text)
    if not m:
        return []
    data = yaml.safe_load(m.group(1)) or {}
    return data.get("quiz") or []


def process_file(path: pathlib.Path, slug: str, write: bool) -> tuple[int, bool]:
    text = path.read_text(encoding="utf-8")
    m = FM_RE.match(text)
    if not m:
        return 0, False
    fm = m.group(1).split("\n")[:-1]
    new_fm, count = rewrite_quiz(fm, slug)
    if count == 0:
        return 0, False
    new_text = "---\n" + "\n".join(new_fm) + "\n---\n" + text[m.end():]

    # Self-check: same questions, same texts, option lists are permutations, answer moved to target.
    old_qs = quiz_summary(text)
    new_qs = quiz_summary(new_text)
    if len(old_qs) != len(new_qs):
        raise RuntimeError(f"{slug}: question count changed")
    for qi, (old, new) in enumerate(zip(old_qs, new_qs)):
        if old["q"] != new["q"] or old.get("explain") != new.get("explain"):
            raise RuntimeError(f"{slug} q{qi}: question or explanation changed")
        if old["options"][old["answer"]] != new["options"][new["answer"]]:
            raise RuntimeError(f"{slug} q{qi}: correct answer text changed")
        if sorted(old["options"]) != sorted(new["options"]):
            raise RuntimeError(f"{slug} q{qi}: options are not a permutation")
        if new["answer"] != target_position(slug, qi):
            raise RuntimeError(f"{slug} q{qi}: answer not at target position")

    changed = new_text != text
    if changed and write:
        with path.open("w", encoding="utf-8", newline="") as f:
            f.write(new_text)
    return count, changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--locale", default="en", choices=["en", "es"])
    parser.add_argument("--dry-run", action="store_true", help="report only, do not write")
    args = parser.parse_args()

    root = LEARN_DIR / "content" / "lessons" / args.locale
    files = sorted(root.rglob("*.mdx"))
    total_q = total_files = 0
    for path in files:
        slug = path.relative_to(root).with_suffix("").as_posix()
        count, changed = process_file(path, slug, write=not args.dry_run)
        total_q += count
        total_files += changed
    verb = "would change" if args.dry_run else "changed"
    print(f"{args.locale}: {len(files)} lesson files, {total_q} quiz questions, {verb} {total_files} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
