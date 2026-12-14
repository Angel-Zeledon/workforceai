"""JSON that always renders and that Postgres always stores.

A model metric can be ``NaN`` (R2 on one row, AUC with one class) and Python
writes it as the bare token ``NaN``. Browsers cannot parse it, Starlette refuses
to render it (a 500 on a page that only wanted to show a table) and Postgres
refuses to store it (a run that trained fine and then failed to save). Both
doors go through this module: non-finite numbers become ``null``.
"""

from __future__ import annotations

import json
import math
from typing import Any

from starlette.responses import JSONResponse


def finite(value: Any) -> Any:
    """``value`` with every non-finite float replaced by ``None``."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [finite(v) for v in value]
    return value


def dumps(value: Any) -> str:
    """``json.dumps`` for JSON columns (``create_engine(json_serializer=...)``)."""
    try:
        return json.dumps(value, allow_nan=False)
    except ValueError:
        return json.dumps(finite(value), allow_nan=False)


class SafeJSONResponse(JSONResponse):
    """``JSONResponse`` that renders ``NaN`` as ``null`` and never fails on text."""

    def render(self, content: Any) -> bytes:
        try:
            return super().render(content)
        except UnicodeEncodeError:
            return json.dumps(finite(content), allow_nan=False).encode("ascii")
        except ValueError:
            return json.dumps(
                finite(content), allow_nan=False, ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8", "replace")
