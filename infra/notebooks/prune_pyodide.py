"""Keep only the wanted Pyodide packages (and their dependencies) in a site.

Usage: ``prune_pyodide.py <pyodide_dir> <package> [<package> ...]``

Reads ``pyodide-lock.json``, keeps the closure of the named packages over the
``depends`` edges, deletes the other packages' files, rewrites the lock file to
match, and removes developer-only files (type stubs, source maps). Exits
non-zero when a named package is not in the lock, so a typo fails the build
instead of shipping a notebook that cannot ``import pandas``.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

# Never shipped: only useful when building against Pyodide.
_DROP_SUFFIXES = (".d.ts", ".map")


def _norm(name: str) -> str:
    """PEP 503 name: the lock says ``prompt-toolkit``, ipython ``prompt_toolkit``."""
    return re.sub(r"[-_.]+", "-", name).lower()


def closure(packages: dict[str, dict], roots: list[str]) -> set[str]:
    """Names reachable from ``roots`` through ``depends`` (normalised names)."""
    by_key = {_norm(k): k for k in packages}
    missing = [r for r in roots if _norm(r) not in by_key]
    if missing:
        raise SystemExit(f"not in pyodide-lock.json: {', '.join(missing)}")
    keep: set[str] = set()
    todo = [by_key[_norm(r)] for r in roots]
    while todo:
        name = todo.pop()
        if name in keep:
            continue
        keep.add(name)
        for dep in packages[name].get("depends", []):
            if _norm(dep) not in by_key:
                raise SystemExit(f"{name} depends on {dep}, which is not in the lock")
            todo.append(by_key[_norm(dep)])
    return keep


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    root = Path(argv[1])
    lock_path = root / "pyodide-lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    packages: dict[str, dict] = lock["packages"]
    keep = closure(packages, argv[2:])

    removed = 0
    for name in set(packages) - keep:
        f = root / packages[name]["file_name"]
        if f.exists():
            f.unlink()
            removed += 1
    lock["packages"] = {k: v for k, v in packages.items() if k in keep}
    lock_path.write_text(json.dumps(lock, separators=(",", ":")), encoding="utf-8")

    for path in root.rglob("*"):
        if path.is_file() and path.name.endswith(_DROP_SUFFIXES):
            path.unlink()

    total = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    print(f"kept {len(keep)} packages, removed {removed} files, {total / 1e6:.0f} MB left")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
