"""Supervised runner for the Studio combination bug-bash (opt-in, never in the default suite).

    python services/api/tests/bugbash/run_bugbash.py --groups frames_cls,steps_cls \
        --out bugbash_results.jsonl [--only substr] [--limit N] [--combo-timeout 240]
    python services/api/tests/bugbash/run_bugbash.py --list
    python services/api/tests/bugbash/run_bugbash.py --summary bugbash_results.jsonl

Runs ONE worker process at a time (low-memory friendly). The worker appends one JSON
line per combo; if it stops producing lines for ``--combo-timeout`` seconds the
supervisor kills it, records the stuck combo as HANG and restarts on the rest. Combos
already present in ``--out`` are skipped, so a run can be resumed.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import subprocess
import sys
import time
import warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
warnings.filterwarnings("ignore")
os.environ.setdefault("PYTHONWARNINGS", "ignore")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("LOKY_MAX_CPU_COUNT", "1")


def _read(out: Path) -> list[dict]:
    if not out.exists():
        return []
    rows = []
    for line in out.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return rows


def worker(ids_file: Path, out: Path) -> None:
    import combos
    import harness

    wanted = json.loads(ids_file.read_text())
    by_id = {c.id: c for c in combos.build_all()}
    world = harness.World()
    for cid in wanted:
        res = harness.run_combo(world, by_id[cid])
        with out.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(res, default=str) + "\n")
            fh.flush()
    os._exit(0)  # do not wait for loky / joblib pools


def kill_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.kill()


def supervise(ids: list[str], out: Path, timeout: float, chunk: int = 150) -> None:
    done = {r["id"] for r in _read(out)}
    todo = [i for i in ids if i not in done]
    print(f"{len(todo)} combos to run ({len(done)} already done)", flush=True)
    while todo:
        batch = todo[:chunk]
        idf = out.with_suffix(".ids.json")
        idf.write_text(json.dumps(batch))
        proc = subprocess.Popen(
            [sys.executable, str(Path(__file__)), "--worker", str(idf), "--out", str(out)],
            stdout=subprocess.DEVNULL, stderr=open(out.with_suffix(".stderr.log"), "ab"),
        )  # fmt: skip
        last_progress = time.time()
        seen = sum(1 for _ in out.open('rb')) if out.exists() else 0
        while proc.poll() is None:
            time.sleep(2)
            n = sum(1 for _ in out.open("rb")) if out.exists() else 0
            if n != seen:
                seen, last_progress = n, time.time()
                if n % 25 == 0:
                    print(f"  ... {n} results", flush=True)
            if time.time() - last_progress > timeout:
                kill_tree(proc)
                done_now = {r["id"] for r in _read(out)}
                stuck = next((i for i in batch if i not in done_now), None)
                if stuck:
                    import combos

                    c = {x.id: x for x in combos.build_all()}[stuck]
                    rec = {
                        "id": stuck, "group": c.group, "task": c.task, "outcome": "HANG",
                        "stage": "timeout", "exc_type": "", "message": f"no result after {timeout}s",
                        "frame": "", "inner_frame": "", "has_code": False, "ui_validate": "",
                        "notes": [], "combo": c.to_json(), "secs": timeout,
                    }  # fmt: skip
                    with out.open("a", encoding="utf-8") as fh:
                        fh.write(json.dumps(rec, default=str) + "\n")
                    print(f"  HANG: {stuck}", flush=True)
                break
        proc.wait()
        done = {r["id"] for r in _read(out)}
        new_todo = [i for i in todo if i not in done]
        if len(new_todo) == len(todo):  # worker died without progress: skip the head
            head = new_todo[0]
            import combos

            c = {x.id: x for x in combos.build_all()}[head]
            rec = {"id": head, "group": c.group, "task": c.task, "outcome": "HANG",
                   "stage": "worker-died", "exc_type": "", "message": f"worker exit {proc.returncode}",
                   "frame": "", "inner_frame": "", "has_code": False, "ui_validate": "",
                   "notes": [], "combo": c.to_json(), "secs": 0}  # fmt: skip
            with out.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, default=str) + "\n")
            new_todo = new_todo[1:]
        todo = new_todo


def summary(rows: list[dict]) -> None:
    tot = collections.Counter(r["outcome"] for r in rows)
    print(f"combos={len(rows)} " + " ".join(f"{k}={v}" for k, v in sorted(tot.items())))
    by_group: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for r in rows:
        by_group[r["group"]][r["outcome"]] += 1
    for g, c in by_group.items():
        print(f"  {g:14s} " + " ".join(f"{k}={v}" for k, v in sorted(c.items())))
    bad = collections.Counter(
        (r["exc_type"], r["frame"] or r["inner_frame"]) for r in rows if r["outcome"] in ("CRASH", "WRONG", "HANG")
    )  # fmt: skip
    print("top failure signatures:")
    for (e, f), n in bad.most_common(15):
        print(f"  {n:4d}  {e or '-':28s} {f}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--groups")
    ap.add_argument("--only", help="substring filter on combo id")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--every", type=int, default=1, help="every Nth combo of each group")
    ap.add_argument("--out", default="bugbash_results.jsonl")
    ap.add_argument("--combo-timeout", type=float, default=240)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--summary")
    ap.add_argument("--worker")
    a = ap.parse_args()
    if a.summary:
        return summary(_read(Path(a.summary)))
    if a.worker:
        return worker(Path(a.worker), Path(a.out))
    import combos

    cs = combos.build_all(a.groups.split(",") if a.groups else None)
    if a.only:
        cs = [c for c in cs if a.only in c.id]
    if a.every > 1:  # a compact pass: every Nth combo of each group
        seen: collections.Counter = collections.Counter()
        kept = []
        for c in cs:
            if seen[c.group] % a.every == 0 or c.group == "careless":
                kept.append(c)
            seen[c.group] += 1
        cs = kept
    if a.limit:
        cs = cs[: a.limit]
    if a.list:
        for g, n in collections.Counter(c.group for c in cs).items():
            print(g, n)
        print("total", len(cs))
        return
    out = Path(a.out).resolve()
    supervise([c.id for c in cs], out, a.combo_timeout)
    summary(_read(out))


if __name__ == "__main__":
    main()
