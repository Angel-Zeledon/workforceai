"""Dataset contract check: does a table still look like what a consumer expects?

A contract is a JSON document::

    {"columns": [{"name", "dtype": int|float|str|bool|datetime, "nullable",
                  "min", "max", "allowed_values", "regex"}],
     "min_rows": int, "max_age_hours": number, "date_column": str}

:func:`check_contract` is pure (no I/O, no clock: ``now`` is passed in) and
returns violations with a stable ``code``, the ``column`` (or ``None``), a
``severity`` (``error`` or ``warn``), the ``count`` of offending rows and a short
actionable message in English (``message``) and Spanish (``message_es``).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pandas as pd

DTYPES = ("int", "float", "str", "bool", "datetime")

#: code -> (severity, English, Spanish). Also the catalogue strings (no placeholders).
CODES: dict[str, tuple[str, str, str]] = {
    "contract_invalid": (
        "error",
        "The data contract is not valid.",
        "El contrato de datos no es válido.",
    ),
    "contract_column_missing": (
        "error",
        "A column required by the contract is missing from the data.",
        "Falta en los datos una columna que exige el contrato.",
    ),
    "contract_type_mismatch": (
        "error",
        "A column does not have the type the contract expects.",
        "Una columna no tiene el tipo que espera el contrato.",
    ),
    "contract_null_not_allowed": (
        "error",
        "A column that cannot be empty has empty cells.",
        "Una columna que no admite vacíos tiene celdas vacías.",
    ),
    "contract_out_of_range": (
        "error",
        "A column has values outside the range allowed by the contract.",
        "Una columna tiene valores fuera del rango que permite el contrato.",
    ),
    "contract_unexpected_value": (
        "error",
        "A column has values that are not allowed by the contract.",
        "Una columna tiene valores que el contrato no permite.",
    ),
    "contract_dates_unparseable": (
        "error",
        "A date column has values that cannot be read as dates.",
        "Una columna de fechas tiene valores que no se pueden leer como fechas.",
    ),
    "contract_too_few_rows": (
        "error",
        "The data has fewer rows than the contract requires.",
        "Los datos tienen menos filas de las que exige el contrato.",
    ),
    "contract_stale_data": (
        "warn",
        "The newest date in the data is older than the contract allows.",
        "La fecha más reciente de los datos es más antigua de lo que permite el contrato.",
    ),
    # Stored contracts (``contracts/``): volume bounds and the freshness SLA.
    "contract_too_many_rows": (
        "error",
        "The data has more rows than the contract allows.",
        "Los datos tienen más filas de las que permite el contrato.",
    ),
    "contract_volume_change": (
        "warn",
        "The number of rows changed by more than the contract allows since the last check.",
        "El número de filas cambió más de lo que permite el contrato desde la última comprobación.",
    ),
    "contract_sla_missed": (
        "error",
        "The data was not brought up to date within the freshness limit of the contract.",
        "Los datos no se actualizaron dentro del límite de frescura del contrato.",
    ),
}


def _v(code: str, column: str | None, count: int, en: str, es: str, severity: str | None = None) -> dict[str, Any]:
    return {
        "code": code,
        "column": column,
        "severity": severity or CODES[code][0],
        "count": int(count),
        "message": en,
        "message_es": es,
    }


def validate_contract(contract: Any) -> list[str]:
    """Structural problems of a contract document (empty when it is usable)."""
    if not isinstance(contract, dict):
        return ["the contract must be a JSON object"]
    problems: list[str] = []
    cols = contract.get("columns", [])
    if not isinstance(cols, list):
        return ["columns must be a list"]
    for i, c in enumerate(cols):
        if not isinstance(c, dict) or not isinstance(c.get("name"), str) or not c["name"]:
            problems.append(f"columns[{i}] needs a name")
            continue
        if c.get("dtype") not in DTYPES:
            problems.append(f"column {c['name']!r}: dtype must be one of {', '.join(DTYPES)}")
        if "allowed_values" in c and not isinstance(c["allowed_values"], list):
            problems.append(f"column {c['name']!r}: allowed_values must be a list")
        if c.get("regex") is not None:
            import re

            try:
                re.compile(c["regex"])
            except (re.error, TypeError):
                problems.append(f"column {c['name']!r}: regex does not compile")
    for key in ("min_rows", "max_age_hours", "max_rows", "max_row_change_pct", "freshness_sla_hours"):
        v = contract.get(key)
        if v is not None and (isinstance(v, bool) or not isinstance(v, int | float) or v < 0):
            problems.append(f"{key} must be a non-negative number")
    if contract.get("max_age_hours") is not None and not contract.get("date_column"):
        problems.append("max_age_hours needs date_column")
    return problems


def _type_ok(s: pd.Series, dtype: str) -> bool:
    if dtype == "int":
        if pd.api.types.is_bool_dtype(s):
            return False
        if pd.api.types.is_integer_dtype(s):
            return True
        if pd.api.types.is_float_dtype(s):
            nn = s.dropna()
            return bool((nn == nn.round()).all())
        return False
    if dtype == "float":
        return pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)
    if dtype == "bool":
        return pd.api.types.is_bool_dtype(s) or set(s.dropna().unique()) <= {True, False}
    if dtype == "datetime":
        return pd.api.types.is_datetime64_any_dtype(s)
    return pd.api.types.is_string_dtype(s) or s.dtype == object


def _dates(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, errors="coerce", utc=True)


def check_contract(
    df: pd.DataFrame,
    contract: dict[str, Any],
    now: datetime,
    *,
    total_rows: int | None = None,
    previous_rows: int | None = None,
    data_as_of: datetime | None = None,
) -> list[dict[str, Any]]:
    """Violations of ``contract`` in ``df``; ``total_rows`` is the size before any sampling.

    ``previous_rows`` (rows at the last check) enables ``max_row_change_pct``; ``data_as_of`` (when
    the data was last brought up to date) enables ``freshness_sla_hours``.
    """
    problems = validate_contract(contract)
    if problems:
        raise ValueError("; ".join(problems))
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    out: list[dict[str, Any]] = []
    n = len(df) if total_rows is None else total_rows
    min_rows = contract.get("min_rows")
    if min_rows is not None and n < min_rows:
        out.append(
            _v(
                "contract_too_few_rows", None, n,
                f"The data has {n} rows but the contract needs at least {int(min_rows)}. Load more data or lower min_rows.",
                f"Los datos tienen {n} filas y el contrato exige al menos {int(min_rows)}. Carga más datos o baja min_rows.",
            )
        )
    max_rows = contract.get("max_rows")
    if max_rows is not None and n > max_rows:
        out.append(
            _v(
                "contract_too_many_rows", None, n,
                f"The data has {n} rows but the contract allows at most {int(max_rows)}. Check for duplicated loads.",
                f"Los datos tienen {n} filas y el contrato permite como máximo {int(max_rows)}. Revisa si hay cargas duplicadas.",
            )
        )
    change = contract.get("max_row_change_pct")
    if change is not None and previous_rows:
        pct = abs(n - previous_rows) * 100.0 / previous_rows
        if pct > change:
            out.append(
                _v(
                    "contract_volume_change", None, abs(n - previous_rows),
                    f"Rows went from {previous_rows} to {n} ({pct:.0f}%); the contract allows {change}%.",
                    f"Las filas pasaron de {previous_rows} a {n} ({pct:.0f}%); el contrato permite {change}%.",
                )
            )
    sla = contract.get("freshness_sla_hours")
    if sla is not None and data_as_of is not None:
        asof = data_as_of if data_as_of.tzinfo else data_as_of.replace(tzinfo=UTC)
        age = (now - asof).total_seconds() / 3600.0
        if age > sla:
            out.append(
                _v(
                    "contract_sla_missed", None, 0,
                    f"The data was last brought up to date {age:.1f} h ago; the contract allows {sla} h.",
                    f"Los datos se actualizaron por última vez hace {age:.1f} h; el contrato permite {sla} h.",
                )
            )
    for spec in contract.get("columns", []):
        name = spec["name"]
        if name not in df.columns:
            out.append(
                _v(
                    "contract_column_missing", name, 0,
                    f"Column '{name}' is missing. Add it to the data or remove it from the contract.",
                    f"Falta la columna '{name}'. Agrégala a los datos o quítala del contrato.",
                )
            )
            continue
        s = df[name]
        dtype = spec["dtype"]
        nulls = int(s.isna().sum())
        if spec.get("nullable", True) is False and nulls:
            out.append(
                _v(
                    "contract_null_not_allowed", name, nulls,
                    f"Column '{name}' has {nulls} empty cells but cannot be empty. Fill or drop those rows.",
                    f"La columna '{name}' tiene {nulls} celdas vacías pero no admite vacíos. Rellénalas o descarta esas filas.",
                )
            )
        nn = s.dropna()
        if dtype == "datetime" and not pd.api.types.is_datetime64_any_dtype(s):
            # Text dates are fine when every value parses; otherwise they are broken dates.
            bad = int(_dates(nn).isna().sum())
            if bad:
                out.append(
                    _v(
                        "contract_dates_unparseable", name, bad,
                        f"Column '{name}' has {bad} values that are not valid dates. Fix their format (e.g. 2026-01-31).",
                        f"La columna '{name}' tiene {bad} valores que no son fechas válidas. Corrige su formato (p. ej. 2026-01-31).",
                    )
                )
            continue
        if not _type_ok(s, dtype):
            out.append(
                _v(
                    "contract_type_mismatch", name, len(nn),
                    f"Column '{name}' is {s.dtype} but the contract expects {dtype}. Cast it upstream.",
                    f"La columna '{name}' es {s.dtype} pero el contrato espera {dtype}. Conviértela antes de cargar.",
                )
            )
            continue
        if dtype in ("int", "float") and (spec.get("min") is not None or spec.get("max") is not None):
            lo, hi = spec.get("min"), spec.get("max")
            bad_mask = pd.Series(False, index=nn.index)
            if lo is not None:
                bad_mask |= nn < lo
            if hi is not None:
                bad_mask |= nn > hi
            bad = int(bad_mask.sum())
            if bad:
                out.append(
                    _v(
                        "contract_out_of_range", name, bad,
                        f"Column '{name}' has {bad} values outside [{lo}, {hi}]. Check the source or widen the range.",
                        f"La columna '{name}' tiene {bad} valores fuera de [{lo}, {hi}]. Revisa el origen o amplía el rango.",
                    )
                )
        allowed = spec.get("allowed_values")
        if allowed is not None:
            bad = int((~nn.isin(allowed)).sum())
            if bad:
                out.append(
                    _v(
                        "contract_unexpected_value", name, bad,
                        f"Column '{name}' has {bad} values not in the allowed list. Map them or extend allowed_values.",
                        f"La columna '{name}' tiene {bad} valores fuera de la lista permitida. Reasígnalos o amplía allowed_values.",
                    )
                )
        regex = spec.get("regex")
        if regex is not None and dtype == "str":
            bad = int((~nn.astype(str).str.fullmatch(regex)).sum())
            if bad:
                out.append(
                    _v(
                        "contract_unexpected_value", name, bad,
                        f"Column '{name}' has {bad} values that do not match the pattern {regex}. Clean them upstream.",
                        f"La columna '{name}' tiene {bad} valores que no cumplen el patrón {regex}. Límpialos antes de cargar.",
                    )
                )
    dc = contract.get("date_column")
    if dc and dc in df.columns:
        parsed = _dates(df[dc].dropna())
        bad = int(parsed.isna().sum())
        declared_dt = any(c["name"] == dc and c["dtype"] == "datetime" for c in contract.get("columns", []))
        if bad and not declared_dt:
            out.append(
                _v(
                    "contract_dates_unparseable", dc, bad,
                    f"Column '{dc}' has {bad} values that are not valid dates. Fix their format (e.g. 2026-01-31).",
                    f"La columna '{dc}' tiene {bad} valores que no son fechas válidas. Corrige su formato (p. ej. 2026-01-31).",
                )
            )
        max_age = contract.get("max_age_hours")
        valid = parsed.dropna()
        if max_age is not None and len(valid):
            newest = valid.max().to_pydatetime()
            age_h = (now - newest).total_seconds() / 3600.0
            if age_h > max_age:
                out.append(
                    _v(
                        "contract_stale_data", dc, 0,
                        f"Newest '{dc}' is {age_h:.1f} h old; the contract allows {max_age} h. Refresh the source.",
                        f"El valor más reciente de '{dc}' tiene {age_h:.1f} h; el contrato permite {max_age} h. Actualiza el origen.",
                    )
                )
    elif dc and dc not in df.columns and not any(c["name"] == dc for c in contract.get("columns", [])):
        out.append(
            _v(
                "contract_column_missing", dc, 0,
                f"Column '{dc}' is missing. Add it to the data or remove it from the contract.",
                f"Falta la columna '{dc}'. Agrégala a los datos o quítala del contrato.",
            )
        )
    return out
