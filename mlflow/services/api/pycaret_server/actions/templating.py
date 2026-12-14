"""The message of a rule: ``{{placeholders}}`` filled with escaped, shortened values."""

from __future__ import annotations

import re
from typing import Any

from fastapi import status

from pycaret_server.actions import catalog
from pycaret_server.errors import ApiError

_FIELD = re.compile(r"\{\{\s*([A-Za-z_]+)\s*\}\}")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u2028\u2029]")
VALUE_CHARS = 200
MESSAGE_CHARS = 1500


def validate(template: str | None) -> str | None:
    """The cleaned template (or ``None``); 422 when too long or with an unknown field."""
    if template is None or not template.strip():
        return None
    template = template.strip()
    if len(template) > catalog.MAX_TEMPLATE_CHARS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "action_template_too_long",
            f"the message can have at most {catalog.MAX_TEMPLATE_CHARS} characters",
            max=catalog.MAX_TEMPLATE_CHARS,
        )
    for name in _FIELD.findall(template):
        if name not in catalog.PLACEHOLDERS:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "action_template_unknown_field",
                f"unknown field {{{{{name}}}}} in the message",
                field=name[:40],
            )
    return template


def clean(value: Any) -> str:
    """A value as safe, short text: no control characters, cut at ``VALUE_CHARS``."""
    text = _CONTROL.sub(" ", "" if value is None else str(value))
    text = " ".join(text.split())
    return text if len(text) <= VALUE_CHARS else text[: VALUE_CHARS - 1] + "\u2026"


def escape_slack(text: str) -> str:
    """Slack only treats ``& < >`` as markup (``<!channel>``, ``<@U1>``, links)."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render(template: str, values: dict[str, Any], *, kind: str) -> str:
    """Fill the template. Values are cleaned and escaped for ``kind``; for Slack the template text is escaped too."""

    def sub(m: re.Match[str]) -> str:
        v = clean(values.get(m.group(1)))
        return escape_slack(v) if kind == "slack" else v

    if kind == "slack":
        # The literal text of the template is escaped too: no <!channel>, <!here> or <@U1> from an editor.
        parts = _FIELD.split(template)  # text, name, text, name, ...
        out: list[str] = []
        for i, part in enumerate(parts):
            if i % 2 == 0:
                out.append(escape_slack(part))
            else:
                out.append(escape_slack(clean(values.get(part))))
        text = "".join(out)
    else:
        text = _FIELD.sub(sub, template)
    text = _CONTROL.sub(" ", text.replace("\r\n", "\n")).strip()
    return text[:MESSAGE_CHARS]
