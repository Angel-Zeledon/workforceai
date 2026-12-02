"""Which columns the what-if explorer may never suggest changing.

Two kinds, both decided from the column name and its data, never from a person's
say-so:

- *protected*: attributes of a person the law or ethics says a decision must not
  depend on (sex, age, race, religion...). A "what would have to change" answer
  that told someone to change them would be absurd or discriminatory.
- *id-like*: identifiers and row numbers. Changing one is meaningless.

The name check works on whole words (so ``page`` and ``image`` are not ``age``)
in English and Spanish. The data check catches an identifier with an ordinary
name: a text column that is nearly all different, or a whole-number column that
counts up with no repeats.
"""

from __future__ import annotations

import re
from typing import Any

#: Whole words (lowercase, no accents) that mark a protected attribute.
PROTECTED_WORDS = frozenset(
    {
        "sex", "sexo", "gender", "genero", "race", "raza", "ethnic", "ethnicity", "etnia",
        "religion", "religious", "religioso", "nationality", "nacionalidad", "citizenship",
        "ciudadania", "disability", "disabled", "discapacidad", "marital", "married",
        "casado", "pregnant", "pregnancy", "embarazo", "embarazada", "orientation",
        "orientacion", "age", "edad", "birth", "birthday", "birthdate", "nacimiento",
        "dob", "immigrant", "inmigrante", "ancestry", "ascendencia", "skin",
    }
)  # fmt: skip
#: Word stems that mark a protected attribute even inside a longer word.
PROTECTED_STEMS = (
    "gender", "ethnic", "religio", "nationalit", "disabilit", "pregnan", "estadocivil",
    "maritalstatus", "birthdat", "fechanac", "sexualorient",
)  # fmt: skip
#: Whole words that mark an identifier.
ID_WORDS = frozenset(
    {
        "id", "ids", "uuid", "guid", "index", "idx", "rowid", "ssn", "dni", "nif", "nie",
        "passport", "pasaporte", "folio", "serial", "identificador", "codigo", "code",
    }
)  # fmt: skip

#: Nouns that, followed by ``id`` in one word, name an identifier.
GLUED_NOUNS = frozenset(
    {
        "customer", "user", "client", "order", "product", "account", "patient", "employee",
        "member", "session", "transaction", "invoice", "item", "device", "student", "cliente",
        "usuario", "pedido", "producto", "cuenta", "paciente", "empleado",
    }
)  # fmt: skip

_SPLIT = re.compile(r"[^a-z0-9]+")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_ACCENTS = str.maketrans("áéíóúüñÁÉÍÓÚÜÑ", "aeiouunAEIOUUN")


def words(name: str) -> list[str]:
    """Lowercase whole words of a column name (``CustomerID`` -> customer, id)."""
    spaced = _CAMEL.sub(" ", str(name).translate(_ACCENTS))
    return [w for w in _SPLIT.split(spaced.lower()) if w]


def is_protected_name(name: str) -> bool:
    ws = words(name)
    if any(w in PROTECTED_WORDS for w in ws):
        return True
    squashed = "".join(ws)
    return any(stem in squashed for stem in PROTECTED_STEMS)


def is_id_name(name: str) -> bool:
    ws = words(name)
    if any(w in ID_WORDS for w in ws):
        return True
    # "customerid", "userid": the id glued to a common noun ("valid" is not one).
    return bool(ws) and ws[-1].endswith("id") and ws[-1][:-2] in GLUED_NOUNS


def looks_like_id(series: Any) -> bool:
    """A column that is nearly all different values: text, or whole numbers counting up."""
    import pandas as pd

    s = series.dropna()
    n = len(s)
    if n < 30:
        return False
    nunique = int(s.nunique())
    if pd.api.types.is_bool_dtype(s):
        return False
    if pd.api.types.is_integer_dtype(s):
        return nunique >= 0.98 * n
    if pd.api.types.is_numeric_dtype(s):
        return False
    return nunique >= 0.9 * n and nunique > 50


def blocked_reason(name: str, series: Any) -> str | None:
    """``"protected"``, ``"id"`` or ``None`` for a column that may be changed."""
    if is_protected_name(name):
        return "protected"
    if is_id_name(name) or looks_like_id(series):
        return "id"
    return None
