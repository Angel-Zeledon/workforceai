"""The per-workspace AutoDoc template, stored in ``Workspace.config["autodoc"]``."""

from __future__ import annotations

import base64
import binascii
from typing import Any

from pycaret_server.errors import ApiError

SECTIONS = ("overview", "data", "features", "blueprint", "validation", "limitations")
MAX_TITLE, MAX_HEADER, MAX_FOOTER = 120, 160, 240
MAX_LOGO_BYTES = 150_000
_PNG = b"\x89PNG\r\n\x1a\n"
_KEYS = {"title", "header_text", "footer_text", "sections", "logo_png_b64"}


def default() -> dict[str, Any]:
    return {
        "title": "",
        "header_text": "",
        "footer_text": "",
        "sections": list(SECTIONS),
        "logo_png_b64": None,
    }


def _text(raw: Any, field: str, limit: int) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str) or len(raw.strip()) > limit:
        raise ApiError(
            422, "autodoc_template_invalid", f"{field} must be text of at most {limit} characters",
            field=field,
        )
    return raw.strip()


def _logo(raw: Any, keep: Any) -> str | None:
    """``raw`` is the new value: ``None`` keeps ``keep``, ``""`` removes the logo."""
    if raw is None:
        return keep
    if raw == "":
        return None
    if not isinstance(raw, str):
        raise ApiError(422, "autodoc_logo_invalid", "the logo must be a PNG image")
    try:
        blob = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ApiError(422, "autodoc_logo_invalid", "the logo must be a PNG image") from exc
    if not blob.startswith(_PNG):
        raise ApiError(422, "autodoc_logo_invalid", "the logo must be a PNG image")
    if len(blob) > MAX_LOGO_BYTES:
        raise ApiError(
            422, "autodoc_logo_too_large", f"the logo is larger than {MAX_LOGO_BYTES // 1000} KB",
            max=MAX_LOGO_BYTES // 1000,
        )
    return raw


def normalise(raw: Any, current: dict[str, Any] | None = None) -> dict[str, Any]:
    """The validated template of a PUT body (``current`` supplies the logo to keep)."""
    if not isinstance(raw, dict):
        raise ApiError(422, "autodoc_template_invalid", "the template must be an object", field="template")
    extra = set(raw) - _KEYS
    if extra:
        raise ApiError(
            422, "autodoc_template_invalid", f"unknown setting {sorted(extra)[0]!r}",
            field=sorted(extra)[0],
        )
    sections = raw.get("sections", list(SECTIONS))
    if not isinstance(sections, list) or not sections:
        raise ApiError(
            422, "autodoc_template_invalid", "choose at least one section", field="sections"
        )
    for sec in sections:
        if sec not in SECTIONS:
            raise ApiError(
                422, "autodoc_section_unknown", f"unknown section {sec!r}", section=str(sec)[:40]
            )
    return {
        "title": _text(raw.get("title"), "title", MAX_TITLE),
        "header_text": _text(raw.get("header_text"), "header_text", MAX_HEADER),
        "footer_text": _text(raw.get("footer_text"), "footer_text", MAX_FOOTER),
        "sections": list(dict.fromkeys(sections)),
        "logo_png_b64": _logo(raw.get("logo_png_b64"), (current or {}).get("logo_png_b64")),
    }


def stored(config: dict[str, Any] | None) -> dict[str, Any]:
    """The workspace's template (defaults filled in; a bad stored value falls back to them)."""
    base = default()
    raw = (config or {}).get("autodoc")
    if isinstance(raw, dict):
        try:
            return normalise({**base, **{k: v for k, v in raw.items() if k in _KEYS}})
        except ApiError:
            return base
    return base


def public(template: dict[str, Any]) -> dict[str, Any]:
    """What the API returns: the template with ``has_logo`` (the logo is a preview data URL)."""
    out = dict(template)
    out["has_logo"] = bool(template.get("logo_png_b64"))
    return out
