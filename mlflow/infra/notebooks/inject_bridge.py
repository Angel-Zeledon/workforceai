"""Add the bridge scripts to JupyterLite's ``lab/index.html``.

Usage: ``inject_bridge.py <path/to/lab/index.html>``. ``config.js`` is a classic
script (runs first and sets the app origin); ``boot.js`` is a module (deferred,
so it runs after the page is parsed). Fails when ``</head>`` is missing so a
JupyterLite layout change breaks the build instead of silently dropping the
bridge.
"""

from __future__ import annotations

import sys
from pathlib import Path

TAGS = (
    '<script src="/bridge/config.js"></script>\n'
    '<script type="module" src="/bridge/boot.js"></script>\n'
)


def inject(html: str) -> str:
    if "/bridge/boot.js" in html:
        return html
    if "</head>" not in html:
        raise SystemExit("no </head> in lab/index.html; JupyterLite layout changed")
    return html.replace("</head>", TAGS + "</head>", 1)


def main(argv: list[str]) -> int:
    path = Path(argv[1])
    path.write_text(inject(path.read_text(encoding="utf-8")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
