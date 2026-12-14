"""Memory estimates and the out-of-memory guardrail.

Every place that would turn a partitioned dataset into one pandas frame asks
:func:`admit` first: the estimate comes from the Arrow schema (string widths
measured on a sample) times ``scale_pandas_overhead``, and the budget is
``scale_memory_budget_bytes`` or 40 % of the memory this process can use
(cgroup limit first, then physical RAM).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from pycaret_server.scale.errors import ScaleError

#: Bytes per value of fixed-width Arrow types (strings / binary are measured).
_FIXED = {
    "bool": 1,
    "int8": 1,
    "uint8": 1,
    "int16": 2,
    "uint16": 2,
    "int32": 4,
    "uint32": 4,
    "float": 4,
    "int64": 8,
    "uint64": 8,
    "double": 8,
    "date32": 4,
    "date64": 8,
}
#: Python object overhead pandas pays per text cell on top of its characters.
_OBJECT_CELL = 50
_DEFAULT_TEXT = 24


def _settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


def available_memory_bytes() -> int:
    """Memory this process may use: the cgroup limit when set, else physical RAM."""
    for p in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            raw = Path(p).read_text(encoding="ascii").strip()
        except OSError:
            continue
        if raw.isdigit() and 0 < int(raw) < 1 << 50:
            return int(raw)
    try:
        return int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
    except (AttributeError, ValueError, OSError):
        pass
    try:  # Windows (development machines)
        import ctypes

        class _Mem(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        m = _Mem()
        m.dwLength = ctypes.sizeof(_Mem)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):  # type: ignore[attr-defined]
            return int(m.ullTotalPhys)
    except Exception:  # noqa: BLE001
        pass
    return 4 * 1024**3


def budget_bytes() -> int:
    """Bytes one in-memory step may use."""
    configured = int(_settings().scale_memory_budget_bytes or 0)
    return configured if configured > 0 else int(available_memory_bytes() * 0.4)


def arrow_row_bytes(schema: Any, text_widths: dict[str, float] | None = None) -> float:
    """Average in-memory bytes of one row in pandas, from an Arrow schema."""
    widths = text_widths or {}
    total = 0.0
    for field in schema:
        t = str(field.type)
        if t in _FIXED:
            total += _FIXED[t]
        elif t.startswith(("timestamp", "time64", "duration")):
            total += 8
        elif t.startswith("decimal"):
            total += 16 + _OBJECT_CELL
        elif t.startswith("dictionary"):
            total += 4
        else:  # string / large_string / binary / nested: Python objects in pandas
            total += widths.get(field.name, _DEFAULT_TEXT) + _OBJECT_CELL
    return total


def text_widths(table: Any) -> dict[str, float]:
    """Mean characters of each text column of a (sample) Arrow table."""
    import pyarrow as pa
    import pyarrow.compute as pc

    out: dict[str, float] = {}
    for name in table.column_names:
        col = table.column(name)
        if pa.types.is_string(col.type) or pa.types.is_large_string(col.type):
            lengths = pc.utf8_length(col)
            mean = pc.mean(lengths).as_py()
            out[name] = float(mean or 0.0)
    return out


def estimate_frame_bytes(rows: int, row_bytes: float) -> int:
    """pandas bytes for ``rows`` rows of ``row_bytes`` (with the copy overhead)."""
    return int(rows * row_bytes * float(_settings().scale_pandas_overhead))


def describe(rows: int, row_bytes: float) -> dict[str, Any]:
    """The memory facts the UI shows for a dataset."""
    need = estimate_frame_bytes(rows, row_bytes)
    budget = budget_bytes()
    return {
        "estimated_memory_bytes": need,
        "memory_budget_bytes": budget,
        "fits_in_memory": need <= budget,
        "row_bytes": round(row_bytes, 1),
    }


def admit(rows: int, row_bytes: float, *, what: str) -> None:
    """Raise ``scale_would_exceed_memory`` when ``rows`` would not fit the budget."""
    need = estimate_frame_bytes(rows, row_bytes)
    budget = budget_bytes()
    if need > budget:
        raise ScaleError(
            "scale_would_exceed_memory",
            f"Loading {rows:,} rows for {what} would need about {need // 1024**2:,} MB of "
            f"memory, more than the {budget // 1024**2:,} MB allowed. Use a sample or a "
            "step that runs out of core.",
            status=413,
            rows=rows,
            what=what,
            needed_mb=need // 1024**2,
            budget_mb=budget // 1024**2,
        )


def rows_that_fit(row_bytes: float, *, share: float = 0.25) -> int:
    """Rows of ``row_bytes`` that use ``share`` of the budget (partition sizing)."""
    per_row = max(1.0, row_bytes * float(_settings().scale_pandas_overhead))
    return max(1_000, int(budget_bytes() * share / per_row))
