"""Write the empty server-contents listing JupyterLite asks for at start-up.

JupyterLite's contents drive fetches ``api/contents/all.json`` (the files baked
into the site by ``jupyter lite build --contents``) and merges it with what is
stored in the browser. This site bakes in no files, so the build writes no such
file and the request answers 404; the merge then runs on a missing listing and
throws inside the page (``... .reduce is not a function``). An explicit, valid,
empty directory listing keeps that code on its normal path.

Usage: ``python write_contents_listing.py <site dir>``.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path


def listing(now: datetime | None = None) -> dict:
    """The root directory model with no entries."""
    stamp = (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return {
        "name": "",
        "path": "",
        "last_modified": stamp,
        "created": stamp,
        "format": "json",
        "mimetype": None,
        "size": None,
        "writable": True,
        "type": "directory",
        "content": [],
    }


def write(site: Path) -> Path:
    """Write ``api/contents/all.json`` under ``site`` unless one is already there."""
    target = site / "api" / "contents" / "all.json"
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(listing(), indent=2) + "\n", encoding="utf-8")
    return target


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: write_contents_listing.py <site dir>")
    print(write(Path(sys.argv[1])))
