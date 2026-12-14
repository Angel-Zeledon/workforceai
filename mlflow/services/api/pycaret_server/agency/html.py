"""White-label fragments for the public pages (share links, public forms, client pages).

The pages allow one constant stylesheet by its hash. A branded page serves that
stylesheet plus a small override built from a validated ``#rrggbb`` colour, so
its policy carries the hash of exactly what is served: no inline styles, no
scripts, nothing the client's data can inject.
"""

from __future__ import annotations

import base64
import hashlib
import re
from html import escape

from pycaret_server.agency.core import DEFAULT_ACCENT, Brand

_COLOR = re.compile(r"^#[0-9a-f]{6}$")

LOGO_CSS = (
    ".blogo{display:block;max-height:36px;max-width:160px;object-fit:contain}"
    ".bname{display:flex;align-items:center;gap:10px;font-weight:700;font-size:16px;color:var(--ink)}"
    ".prep{margin-top:32px;padding-top:14px;border-top:1px solid var(--line);display:flex;"
    "align-items:center;gap:10px;color:var(--mute);font-size:13px}"
    ".prep img{display:block;max-height:24px;max-width:110px;object-fit:contain}"
)


def css_extra(color: str | None) -> str:
    """The override appended to a page's stylesheet (accent colour and the logo classes)."""
    c = (color or "").lower()
    if not _COLOR.match(c):
        c = DEFAULT_ACCENT
    return (
        f":root{{--acc:{c};--accsoft:color-mix(in srgb,{c} 12%,#fff)}}"
        "@media (prefers-color-scheme:dark){"
        f":root{{--acc:color-mix(in srgb,{c} 55%,#fff);--accsoft:color-mix(in srgb,{c} 35%,#000)}}}}"
        + LOGO_CSS
    )


def csp_for(base_csp: str, base_hash: str, css: str) -> str:
    """``base_csp`` with its stylesheet hash replaced by the hash of the served ``css``."""
    digest = "sha256-" + base64.b64encode(hashlib.sha256(css.encode()).digest()).decode()
    return base_csp.replace(f"'{base_hash}'", f"'{digest}'")


def brand_mark(brand: Brand, logo_url: str | None) -> str:
    """The client's logo and name (escaped); the name alone when there is no logo."""
    img = f'<img class="blogo" src="{escape(logo_url, quote=True)}" alt="">' if logo_url else ""
    return f'<span class="bname">{img}<span>{escape(brand.client_name)}</span></span>'


def prepared_by(brand: Brand, text: str, agency_logo_url: str | None) -> str:
    """The "Prepared by <agency>" footer, empty when the agency does not want it shown."""
    if not brand.prepared_by or not brand.agency_name:
        return ""
    img = (
        f'<img src="{escape(agency_logo_url, quote=True)}" alt="">' if agency_logo_url else ""
    )
    return f'<div class="prep">{img}<span>{escape(text)}</span></div>'
