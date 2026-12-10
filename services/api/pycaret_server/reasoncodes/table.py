"""The reason code table: validation, suggested defaults and warnings.

An entry maps some model inputs to one customer-facing reason::

    {"code": "R03", "features": ["debt_ratio"], "allowed": True,
     "text": {"en": "Debt is high relative to income", "es": "La deuda es alta en relación con los ingresos"}}

Everything here is deterministic. Suggested texts come from a small keyword
lexicon applied to the *tokens* of each input name (``debt_ratio`` -> ``debt``,
``ratio``), never a substring match, so ``mortgage`` is not ``age``.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

CODE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,15}$")
MAX_ENTRIES = 80
MAX_FEATURES_PER_ENTRY = 25
MAX_TEXT = 200
MAX_NOTE = 200
TOP_N_DEFAULT = 4
TOP_N_MAX = 6
METHODS = ("shapley", "occlusion", "points_below_max")
BASELINES = ("approved", "all")
LANGUAGES = ("en", "es")
ADVERSE = ("yes", "no")
DEFAULT_MIN_CONTRIBUTION = 0.001
DEFAULT_DOMINANT_SHARE = 0.7
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_TOKEN = re.compile(r"[A-Za-z]+|[0-9]+")
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")

#: Name tokens that stand for a protected characteristic (or a proxy of one).
PROTECTED_TOKENS = frozenset(
    {
        "sex",
        "sexo",
        "gender",
        "genero",
        "age",
        "edad",
        "race",
        "raza",
        "ethnic",
        "ethnicity",
        "etnia",
        "religion",
        "religious",
        "nationality",
        "nacionalidad",
        "marital",
        "civil",
        "disability",
        "disabled",
        "disab",
        "discapacidad",
        "zip",
        "zipcode",
        "postal",
        "postcode",
        "cp",
        "pregnant",
        "pregnancy",
        "embarazo",
        "birth",
        "birthdate",
        "dob",
        "nacimiento",
        "born",
        "surname",
        "apellido",
        "country",
        "pais",
        "neighborhood",
        "barrio",
        "colonia",
    }
)
#: With these next to it, ``age`` is the age of an account or a file, not of a person.
AGE_COMPANIONS = frozenset(
    {
        "account",
        "credit",
        "loan",
        "history",
        "card",
        "file",
        "bureau",
        "vehicle",
        "car",
        "asset",
        "cuenta",
        "credito",
        "historial",
        "tarjeta",
    }
)

#: key -> (name tokens, English reason, Spanish reason). First match in this order wins.
LEXICON: tuple[tuple[str, frozenset[str], str, str], ...] = (
    (
        "dti",
        frozenset({"dti", "debt", "deuda", "indebtedness", "endeudamiento", "leverage"}),
        "Debt is high relative to income",
        "La deuda es alta en relación con los ingresos",
    ),
    (
        "delinquency",
        frozenset(
            {
                "delinquent",
                "delinquency",
                "late",
                "arrears",
                "overdue",
                "mora",
                "atraso",
                "atrasos",
                "default",
                "defaults",
                "missed",
                "impago",
                "impagos",
            }
        ),
        "Late or missed payments on record",
        "Hay pagos atrasados o no realizados en el historial",
    ),
    (
        "utilization",
        frozenset({"utilization", "utilisation", "utilizacion", "limit", "limite", "revolving"}),
        "Credit limits are used to a high degree",
        "Se utiliza una parte muy alta de los límites de crédito",
    ),
    (
        "inquiries",
        frozenset(
            {"inquiries", "inquiry", "consultas", "enquiries", "applications", "solicitudes"}
        ),
        "Too many recent credit applications",
        "Demasiadas solicitudes de crédito recientes",
    ),
    (
        "history",
        frozenset({"history", "historial", "bureau", "buro", "score"}),
        "Length or quality of the credit history",
        "Antigüedad o calidad del historial crediticio",
    ),
    (
        "employment",
        frozenset(
            {
                "employment",
                "employ",
                "job",
                "tenure",
                "seniority",
                "empleo",
                "antiguedad",
                "laboral",
                "occupation",
                "ocupacion",
            }
        ),
        "Length or stability of employment",
        "Antigüedad o estabilidad en el empleo",
    ),
    (
        "income",
        frozenset(
            {
                "income",
                "salary",
                "wage",
                "earnings",
                "ingreso",
                "ingresos",
                "salario",
                "sueldo",
                "renta",
            }
        ),
        "Income is low for the amount requested",
        "Los ingresos son bajos para el importe solicitado",
    ),
    (
        "savings",
        frozenset(
            {
                "savings",
                "ahorro",
                "ahorros",
                "deposits",
                "depositos",
                "assets",
                "activos",
                "reserves",
            }
        ),
        "Savings or assets are limited",
        "Los ahorros o activos son limitados",
    ),
    (
        "balance",
        frozenset({"balance", "saldo", "outstanding", "pendiente"}),
        "Outstanding balances are high",
        "Los saldos pendientes son altos",
    ),
    (
        "amount",
        frozenset(
            {
                "amount",
                "loan",
                "monto",
                "importe",
                "principal",
                "prestamo",
                "credito",
                "requested",
                "solicitado",
            }
        ),
        "The amount requested is high",
        "El importe solicitado es alto",
    ),
    (
        "term",
        frozenset({"term", "plazo", "duration", "duracion", "months", "meses"}),
        "The term of the loan",
        "El plazo del préstamo",
    ),
    (
        "payment",
        frozenset(
            {"payment", "payments", "installment", "cuota", "cuotas", "pago", "pagos", "repayment"}
        ),
        "The payment is high compared with what you can afford",
        "La cuota es alta frente a tu capacidad de pago",
    ),
    (
        "collateral",
        frozenset(
            {"collateral", "guarantee", "garantia", "aval", "ltv", "down", "enganche", "entrada"}
        ),
        "Collateral or down payment is insufficient",
        "La garantía o la entrada son insuficientes",
    ),
    (
        "accounts",
        frozenset({"accounts", "cuentas", "tradelines", "trades", "cards", "tarjetas"}),
        "Number of accounts or credit lines",
        "Número de cuentas o líneas de crédito",
    ),
    (
        "velocity",
        frozenset(
            {
                "velocity",
                "frequency",
                "frecuencia",
                "count",
                "transactions",
                "transacciones",
                "txn",
                "txns",
            }
        ),
        "Unusual number of transactions",
        "Número inusual de transacciones",
    ),
    (
        "transaction_amount",
        frozenset({"transaction", "transaccion", "purchase", "compra", "spend", "gasto"}),
        "Unusual transaction amount",
        "Importe de la transacción inusual",
    ),
    (
        "device",
        frozenset(
            {"device", "dispositivo", "ip", "browser", "navegador", "geo", "location", "ubicacion"}
        ),
        "Device or location not seen before",
        "Dispositivo o ubicación no vistos antes",
    ),
    (
        "time",
        frozenset({"hour", "hora", "night", "noche", "weekday", "weekend"}),
        "Unusual time of the transaction",
        "Hora inusual de la transacción",
    ),
)


def tokens(name: str) -> list[str]:
    """Lower-case word tokens of a column name (``debtRatio``, ``debt_ratio`` -> debt, ratio)."""
    out: list[str] = []
    for chunk in re.split(r"[^A-Za-z0-9]+", str(name)):
        for part in _CAMEL.split(chunk):
            out.extend(t.lower() for t in _TOKEN.findall(part))
    return out


def looks_protected(name: str) -> bool:
    """True when the name reads like a protected characteristic or a proxy of one."""
    toks = tokens(name)
    for t in toks:
        if t not in PROTECTED_TOKENS:
            continue
        if t in ("age", "edad") and any(c in AGE_COMPANIONS for c in toks):
            continue
        return True
    return False


def pretty(name: str) -> str:
    """``debt_ratio`` -> ``debt ratio``."""
    words = tokens(name)
    return " ".join(words) if words else str(name)


def lexicon_key(name: str) -> str | None:
    toks = set(tokens(name))
    for key, words, _en, _es in LEXICON:
        if toks & words:
            return key
    return None


def suggest_entries(
    features: list[str], importance: dict[str, float] | None = None
) -> list[dict[str, Any]]:
    """A starting table for ``features``: grouped by meaning, protected names not allowed.

    Deterministic: more important inputs get the lower code numbers (name breaks ties).
    Entries whose text is generic (no lexicon match) carry ``generic: true`` so the
    editor can ask for a review. The result is a draft; nothing is saved by it.
    """
    imp = importance or {}
    ordered = sorted(dict.fromkeys(str(f) for f in features), key=lambda f: (-imp.get(f, 0.0), f))
    groups: dict[str, list[str]] = {}
    order: list[str] = []
    protected: list[str] = []
    for f in ordered:
        if looks_protected(f):
            protected.append(f)
            continue
        key = lexicon_key(f) or f"own:{f}"
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(f)
    entries: list[dict[str, Any]] = []
    by_key = {k: (en, es) for k, _w, en, es in LEXICON}
    for i, key in enumerate(order, start=1):
        feats = groups[key]
        if key in by_key:
            en, es = by_key[key]
            generic = False
        else:
            label = pretty(feats[0])
            en = f"Information in your application: {label}"
            es = f"Información de tu solicitud: {label}"
            generic = True
        entries.append(
            {
                "code": f"R{i:02d}",
                "features": feats,
                "allowed": True,
                "text": {"en": en[:MAX_TEXT], "es": es[:MAX_TEXT]},
                "generic": generic,
            }
        )
    for i, f in enumerate(protected, start=1):
        entries.append(
            {
                "code": f"X{i:02d}",
                "features": [f],
                "allowed": False,
                "text": {"en": "", "es": ""},
                "note": "Looks like a protected characteristic or a proxy for one",
                "generic": False,
            }
        )
    return entries[:MAX_ENTRIES]


def _table_error(detail: str, **params: Any) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "reasoncodes_bad_table",
        f"the reason code table is not valid: {detail}",
        detail=detail,
        **params,
    )


def _clean_text(value: Any, field: str, *, limit: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise _table_error(f"{field} must be text")
    text = " ".join(_CONTROL.sub(" ", value).split())
    if len(text) > limit:
        raise _table_error(f"{field} is longer than {limit} characters")
    return text


def normalize_entries(raw: Any, features: list[str] | None) -> list[dict[str, Any]]:
    """The table as stored, or a coded 422. ``features`` are the model's inputs (``None``: unchecked)."""
    if not isinstance(raw, list):
        raise _table_error("entries must be a list")
    if len(raw) > MAX_ENTRIES:
        raise _table_error(f"at most {MAX_ENTRIES} codes")
    known = set(features) if features is not None else None
    seen_codes: set[str] = set()
    seen_feats: dict[str, str] = {}
    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise _table_error("each code must be an object")
        code = str(item.get("code") or "").strip()
        if not CODE_RE.fullmatch(code):
            raise _table_error(f"{code!r} is not a valid code (letters, digits, - and _, up to 16)")
        if code.upper() in seen_codes:
            raise _table_error(f"the code {code} appears twice")
        seen_codes.add(code.upper())
        feats_in = item.get("features")
        if not isinstance(feats_in, list) or not feats_in:
            raise _table_error(f"{code} needs at least one input")
        if len(feats_in) > MAX_FEATURES_PER_ENTRY:
            raise _table_error(f"{code} has more than {MAX_FEATURES_PER_ENTRY} inputs")
        feats: list[str] = []
        for f in feats_in:
            f = str(f)
            if known is not None and f not in known:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "reasoncodes_feature_unknown",
                    f"{f!r} is not an input of this model",
                    feature=f,
                )
            if f in seen_feats:
                raise _table_error(f"the input {f} is in {seen_feats[f]} and in {code}")
            seen_feats[f] = code
            feats.append(f)
        allowed = bool(item.get("allowed", True))
        text_in = item.get("text") or {}
        if not isinstance(text_in, dict):
            raise _table_error(f"{code}: text must have an en and an es part")
        text = {
            lang: _clean_text(text_in.get(lang), f"{code} text ({lang})", limit=MAX_TEXT)
            for lang in LANGUAGES
        }
        if allowed and not (text["en"] and text["es"]):
            raise _table_error(f"{code} needs a text in English and in Spanish")
        entry: dict[str, Any] = {"code": code, "features": feats, "allowed": allowed, "text": text}
        note = _clean_text(item.get("note"), f"{code} note", limit=MAX_NOTE)
        if note:
            entry["note"] = note
        if item.get("generic"):
            entry["generic"] = True
        out.append(entry)
    return out


def table_warnings(
    entries: list[dict[str, Any]],
    features: list[str],
    importance: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """What a reviewer should look at: ``{"kind", "codes", "features"}`` (kinds are translated by the UI)."""
    imp = importance or {}
    feats = set(features)
    out: list[dict[str, Any]] = []
    forbidden = [
        (e["code"], f)
        for e in entries
        if not e.get("allowed", True)
        for f in e["features"]
        if f in feats
    ]
    if forbidden:
        out.append(
            {
                "kind": "forbidden_used",
                "codes": sorted({c for c, _ in forbidden}),
                "features": sorted({f for _, f in forbidden}),
            }
        )
    looks = [
        (e["code"], f)
        for e in entries
        if e.get("allowed", True)
        for f in e["features"]
        if looks_protected(f)
    ]
    if looks:
        out.append(
            {
                "kind": "protected_looking_allowed",
                "codes": sorted({c for c, _ in looks}),
                "features": sorted({f for _, f in looks}),
            }
        )
    mapped = {f for e in entries for f in e["features"]}
    free = [f for f in features if f not in mapped]
    if free:
        free.sort(key=lambda f: (-imp.get(f, 0.0), f))
        out.append({"kind": "unmapped", "codes": [], "features": free})
    generic = [e["code"] for e in entries if e.get("generic") and e.get("allowed", True)]
    if generic:
        out.append({"kind": "generic_text", "codes": generic, "features": []})
    gone = sorted({f for e in entries for f in e["features"] if f not in feats})
    if gone:
        out.append(
            {
                "kind": "unknown_feature",
                "codes": sorted({e["code"] for e in entries if set(e["features"]) & set(gone)}),
                "features": gone,
            }
        )
    return out


def clean_settings(raw: Any) -> dict[str, Any]:
    """Optional numeric settings (``min_contribution``, ``dominant_share``), validated."""
    out: dict[str, Any] = {}
    if raw is None:
        return out
    if not isinstance(raw, dict):
        raise _table_error("settings must be an object")
    for key, lo, hi, default in (
        ("min_contribution", 0.0, 0.5, DEFAULT_MIN_CONTRIBUTION),
        ("dominant_share", 0.3, 1.0, DEFAULT_DOMINANT_SHARE),
    ):
        if key in raw and raw[key] is not None:
            try:
                v = float(raw[key])
            except (TypeError, ValueError):
                raise _table_error(f"{key} must be a number") from None
            if not lo <= v <= hi:
                raise _table_error(f"{key} must be between {lo} and {hi}")
            out[key] = round(v, 6)
        else:
            out[key] = default
    return out
