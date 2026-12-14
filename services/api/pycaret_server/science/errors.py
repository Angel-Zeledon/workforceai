"""Coded errors of the science tools.

A tool raises :class:`ToolError` with one of the CLOSED codes below plus an English and a
Spanish sentence; the API turns it into an ``ApiError`` (``code`` + ``params``) and the web
shows the sentence in the user's language. Tools never invent codes: pick the closest one
and put the specifics in the sentence.
"""

from __future__ import annotations

from typing import Any

#: code -> HTTP status. The web catalogue (errors.json en/es) carries one sentence per code.
CODES: dict[str, int] = {
    "science_bad_input": 422,  # a parameter is missing, out of range or not understood
    "science_expression_invalid": 422,  # a formula could not be read
    "science_numeric_failure": 422,  # the maths did not converge / is singular / is undefined
    "science_unsupported": 422,  # a valid request this tool cannot do
    "science_missing_dependency": 501,  # an optional library (extra ``science``) is not installed
    "science_too_large": 413,  # input or output over the caps
    # raised by the runner, not by tools
    "science_timeout": 422,
    "science_memory": 422,
    "science_busy": 429,
    "science_tool_failed": 500,
    "science_tool_not_found": 404,
}


class ToolError(Exception):
    """A user-facing failure of a tool. ``en`` / ``es`` are complete sentences (no trailing detail codes)."""

    def __init__(self, code: str, en: str, es: str | None = None, **params: Any) -> None:
        if code not in CODES:
            raise ValueError(f"unknown science error code {code!r}")
        super().__init__(en)
        self.code = code
        self.en = en
        self.es = es or en
        self.params = params


def bad_input(en: str, es: str | None = None, **params: Any) -> ToolError:
    return ToolError("science_bad_input", en, es, **params)


def numeric_failure(en: str, es: str | None = None, **params: Any) -> ToolError:
    return ToolError("science_numeric_failure", en, es, **params)


def unsupported(en: str, es: str | None = None, **params: Any) -> ToolError:
    return ToolError("science_unsupported", en, es, **params)


def missing_dependency(package: str) -> ToolError:
    return ToolError(
        "science_missing_dependency",
        f"The optional library {package!r} is not installed on this server (extra 'science').",
        f"La biblioteca opcional {package!r} no está instalada en este servidor (extra 'science').",
        package=package,
    )
