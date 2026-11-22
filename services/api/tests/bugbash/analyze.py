"""Group bug-bash results by root cause and write repro fixtures.

    python analyze.py results.jsonl [--fixtures-dir fixtures] [--markdown out.md]

A root cause is keyed by (exception type, normalised message, innermost repo frame).
For every cluster the smallest combo (fewest steps, smallest n) is saved as
``<fixtures-dir>/<slug>.json`` holding the combo and its data as CSV text, so it can be
replayed with ``python replay.py fixtures/<slug>.json``.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def norm_msg(m: str) -> str:
    m = (m or "").splitlines()[0] if m else ""
    m = re.sub(r"'[^']*'", "'X'", m)
    m = re.sub(r'"[^"]*"', '"X"', m)
    m = re.sub(r"\b\d+(\.\d+)?\b", "N", m)
    m = re.sub(r"\[[^\]]*\]", "[..]", m)
    return m[:110]


def signature(r: dict) -> tuple:
    stage = re.sub(r":[^:]*$", "", r["stage"]) if r["stage"].startswith(("predict", "finalize", "trial", "ensemble")) else r["stage"]
    # keep the predict probe kind (fresh/unseen/nan) but not the model label
    m = re.match(r"(predict:\w+|finalize-predict:\w+|trial|ensemble)", r["stage"])
    stage = m.group(1) if m else r["stage"]
    return (r["exc_type"], norm_msg(r["message"]), r["frame"] or r["inner_frame"], stage)


def size(r: dict) -> tuple:
    c = r["combo"]
    return (len(c.get("steps") or []), c["profile"].get("n", 0), len(c["profile"].get("features") or []))


def slug(i: int, sig: tuple) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", f"{sig[0]}-{sig[3]}".lower()).strip("-")
    return f"rc{i:02d}-{base}"[:60]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--fixtures-dir")
    ap.add_argument("--markdown")
    a = ap.parse_args()
    rows = [json.loads(line) for line in Path(a.results).read_text(encoding="utf-8").splitlines() if line.strip()]
    bad = [r for r in rows if r["outcome"] in ("CRASH", "WRONG", "HANG")]
    clusters: dict[tuple, list[dict]] = collections.defaultdict(list)
    for r in bad:
        clusters[signature(r)].append(r)
    ordered = sorted(clusters.items(), key=lambda kv: -len(kv[1]))
    lines = ["| # | n | outcome | exception | message | frame | stage | smallest repro |", "|---|---|---|---|---|---|---|---|"]
    fx = Path(a.fixtures_dir) if a.fixtures_dir else None
    if fx:
        fx.mkdir(parents=True, exist_ok=True)
    import frames

    for i, (sig, rs) in enumerate(ordered, 1):
        best = min(rs, key=size)
        name = slug(i, sig)
        if fx:
            df = frames.build_frame(best["combo"]["profile"])
            (fx / f"{name}.json").write_text(
                json.dumps({"root_cause": {"exception": sig[0], "message": sig[1], "frame": sig[2], "stage": sig[3],
                                           "observed_message": best["message"], "count": len(rs),
                                           "example_ids": [r["id"] for r in rs[:8]]},
                            "combo": best["combo"], "data_csv": df.to_csv(index=False)}, indent=1),
                encoding="utf-8",
            )
        outcomes = "/".join(sorted({r["outcome"] for r in rs}))
        lines.append(f"| {i} | {len(rs)} | {outcomes} | {sig[0] or '-'} | {sig[1].replace('|', '/')} | `{sig[2]}` | {sig[3]} | `{name}.json` ({best['id']}) |")
    text = "\n".join(lines)
    if a.markdown:
        Path(a.markdown).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
