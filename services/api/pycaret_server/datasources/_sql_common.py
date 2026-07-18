"""Shared helpers for the SQL-flavoured datasource drivers.

Deduplicates the "sample-value JSON coercion" and "build the `columns`
list from a DataFrame" logic that ``csv_driver.py`` / ``postgres_driver.py``
each carry their own (working, untouched) inline copy of. Every *new*
SQL driver added after those two uses this module instead of growing a
fourth copy.
"""

from __future__ import annotations

from typing import Any


def jsonable(v: Any) -> Any:
    """Coerce a pandas/numpy scalar into something ``json.dumps`` accepts."""
    try:
        import numpy as np

        if isinstance(v, np.generic):
            return v.item()
        if isinstance(v, np.ndarray):
            return v.tolist()
    except Exception:  # noqa: BLE001
        pass
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


def columns_from_dataframe(df: Any, *, nullable: bool = True) -> list[dict[str, Any]]:
    """Build the ``SchemaDescription.columns`` list from a sampled DataFrame.

    ``nullable=True`` matches the Postgres driver's behaviour (a LIMITed
    sample can't prove a column is non-nullable); drivers reading a fully
    materialised local file (CSV/Excel/Parquet) pass ``nullable=False``
    default reasoning-per-column instead — see those drivers.
    """
    columns: list[dict[str, Any]] = []
    for col in df.columns:
        s = df[col]
        non_null = s.dropna()
        sample = non_null.iloc[0] if non_null.shape[0] else None
        columns.append(
            {
                "name": str(col),
                "dtype": str(s.dtype),
                "nullable": nullable,
                "sample": jsonable(sample),
            }
        )
    return columns


def sample_rows_from_dataframe(df: Any) -> list[dict[str, Any]]:
    """JSON-safe ``list[dict]`` for ``SchemaDescription.sample_rows``."""
    return [{k: jsonable(v) for k, v in row.items()} for row in df.to_dict(orient="records")]
