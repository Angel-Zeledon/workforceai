"""Pages the API renders for people without a session are reachable behind the web server.

nginx, the dev server and the service worker each keep their own list of paths; a page missing
from one of them opens the app's 404 screen instead.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def _page_prefixes() -> set[str]:
    from pycaret_server.api import client_portal, dashboards, public_forms, shares

    routers = (client_portal, dashboards, public_forms, shares)
    return {r.path.split("/")[1] for m in routers for r in m.pages_router.routes}


def test_the_list_of_pages_is_the_expected_one() -> None:
    assert _page_prefixes() == {"c", "embed", "f", "s"}


@pytest.mark.parametrize("prefix", ["c", "embed", "f", "s"])
def test_every_public_page_reaches_the_api(prefix: str) -> None:
    nginx = (ROOT / "infra/docker/nginx.ui.conf").read_text(encoding="utf8")
    block = re.search(rf"location /{prefix}/ \{{(.*?)\n  \}}", nginx, re.S)
    assert block, f"nginx has no location for /{prefix}/"
    # The path is a secret: it is not written to any log, and no credentials are forwarded.
    for line in ("proxy_pass http://pycaret_api;", "access_log off;", "error_log /dev/null emerg;", 'proxy_set_header Cookie "";'):
        assert line in block.group(1), line
    vite = (ROOT / "apps/web/vite.config.ts").read_text(encoding="utf8")
    assert f"'^/{prefix}/.*'" in vite
    worker = (ROOT / "apps/web/public/sw.js").read_text(encoding="utf8")
    listed = re.search(r"NETWORK_ONLY = /\^\\/\(([^)]*)\)", worker)
    assert listed and prefix in listed.group(1).split("|")
