"""Connector specs: what the connection gallery, the forms and the docs know about a kind.

The driver registry (``pycaret_server.datasources.factory``) stays the one place that maps a
``kind`` to a driver. A :class:`ConnectorSpec` adds what the registry never carried: which
gallery group a kind is in, which fields its form has, which optional package it needs and
under which licence, and which capabilities it offers (SQL, browsing, incremental sync...).

Specs are plain data (no imports of client libraries), so listing them never loads a driver.
Each ``catalog_*.py`` module of this package exposes ``SPECS``; :func:`all_specs` joins them.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Any

#: Gallery groups, in the order the gallery shows them.
GROUPS: tuple[str, ...] = (
    "files",
    "databases",
    "aws",
    "azure",
    "google",
    "nosql",
    "warehouses",
    "apis",
)

#: What a connector can do. ``sql``: free-form read-only SELECT; ``browse``: lists tables /
#: collections; ``describe``: columns of one table; ``incremental``: an incremental sync key;
#: ``write``: a ``write_frame`` seam exists (nothing in this package writes by default).
CAPABILITIES: frozenset[str] = frozenset({"sql", "browse", "describe", "incremental", "write"})

#: Per-import options every connector with ``incremental`` / sampling accepts (see
#: ``connectors.options``); a spec lists only its own extras in ``options``.
COMMON_OPTION_KEYS: tuple[str, ...] = (
    "limit",
    "sample_size",
    "incremental_key",
    "incremental_unique_key",
    "incremental_full",
)

#: Field kinds a form can render.
FIELD_KINDS: frozenset[str] = frozenset({"text", "number", "select", "bool", "textarea"})

#: What the connection's secret holds (the form labels the credential box with it).
SECRET_KINDS: frozenset[str] = frozenset(
    {
        "none",  # nothing to store (local files, public APIs)
        "password",  # a database password
        "token",  # an API token / key
        "service_account",  # a Google service-account key (JSON)
        "aws_keys",  # JSON {access_key_id, secret_access_key, session_token?} or "ID:SECRET"
        "azure",  # JSON {tenant_id, client_id, client_secret} (or key / SAS)
        "json",  # any other JSON credential
    }
)


@dataclass(frozen=True)
class Field:
    """One input of a connection form.

    ``key`` is the config key the driver reads. Its label and its "(?)" help are looked up in
    the web catalogue under ``help/connectors.json`` by the same key, so a field name that two
    kinds share (``host``, ``port``, ``database``) is written (and translated) once.
    """

    key: str
    type: str = "text"
    required: bool = False
    options: tuple[str, ...] = ()
    placeholder: str = ""
    default: str | None = None
    #: Shown under "Advanced" (optional tuning: SSL, timeouts, sample sizes).
    advanced: bool = False

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"key": self.key, "type": self.type, "required": self.required}
        if self.options:
            out["options"] = list(self.options)
        if self.placeholder:
            out["placeholder"] = self.placeholder
        if self.default is not None:
            out["default"] = self.default
        if self.advanced:
            out["advanced"] = True
        return out


@dataclass(frozen=True)
class ConnectorSpec:
    kind: str
    #: Product name, never translated (``MongoDB``, ``Azure SQL Database``).
    label: str
    group: str
    #: Two to four letters shown as the logo (plain text: no third-party logos).
    badge: str
    #: Other gallery groups the kind is also listed under (DynamoDB: ``aws`` and ``nosql``).
    also_in: tuple[str, ...] = ()
    #: ``find_spec`` module name and pip requirement of the optional client, ``None`` when the
    #: kind needs nothing that is not already a core dependency.
    module: str | None = None
    package: str | None = None
    #: Name of the ``pycaret-server`` extra that installs ``package``.
    extra: str | None = None
    #: SPDX-ish licence of ``package`` (MIT / BSD-3-Clause / Apache-2.0 / ISC / PSF-2.0).
    license: str = ""
    #: SQL dialect (a key of ``sql_guard.SQL_DIALECTS``); ``None`` when the kind has no SQL.
    dialect: str | None = None
    fields: tuple[Field, ...] = ()
    #: What the reader chooses *per import* (next to the table / collection): a filter, a
    #: projection, a row limit, a sheet. Stored on the data source, not on the connection.
    options: tuple[Field, ...] = ()
    secret: str = "password"
    #: The credential box may stay empty (ambient cloud identity, public data, IAM tokens).
    secret_optional: bool = False
    capabilities: frozenset[str] = frozenset({"browse"})
    #: Docs page (``apps/site/content/docs/{en,es}/connectors/<slug>.md``).
    docs: str = ""
    #: ``stable`` only when the kind is exercised against the real service in CI; the
    #: registry's own list (``factory._STABLE_KINDS``) decides for the original kinds.
    maturity: str = "experimental"
    #: Short note on a limit worth showing next to the form ("sample-based schema").
    note: str = ""
    #: Existing kinds keep their hand-written form in the web app; they only join the gallery.
    legacy_form: bool = False
    #: An upload format (opens the file dialog instead of a connection form).
    upload_format: str | None = None
    #: Operator-facing hint shown when the optional package is missing.
    install_hint: str = field(default="", compare=False)

    def __post_init__(self) -> None:
        if self.group not in GROUPS or any(g not in GROUPS for g in self.also_in):
            raise ValueError(f"{self.kind}: unknown group {self.group!r} {self.also_in!r}")
        if self.secret not in SECRET_KINDS:
            raise ValueError(f"{self.kind}: unknown secret kind {self.secret!r}")
        bad = set(self.capabilities) - CAPABILITIES
        if bad:
            raise ValueError(f"{self.kind}: unknown capabilities {sorted(bad)}")
        for f in self.fields:
            if f.type not in FIELD_KINDS:
                raise ValueError(f"{self.kind}.{f.key}: unknown field type {f.type!r}")
            if f.type == "select" and not f.options:
                raise ValueError(f"{self.kind}.{f.key}: a select needs options")
        if not 2 <= len(self.badge) <= 4:
            raise ValueError(f"{self.kind}: the badge is two to four letters")

    @property
    def sql(self) -> bool:
        return "sql" in self.capabilities

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "label": self.label,
            "group": self.group,
            "also_in": list(self.also_in),
            "badge": self.badge,
            "package": self.package,
            "extra": self.extra,
            "license": self.license,
            "dialect": self.dialect,
            "fields": [f.as_dict() for f in self.fields],
            "options": [f.as_dict() for f in self.options],
            "secret": self.secret,
            "secret_optional": self.secret_optional,
            "capabilities": sorted(self.capabilities),
            "docs": self.docs or self.kind,
            "note": self.note,
            "legacy_form": self.legacy_form,
            "upload_format": self.upload_format,
        }


#: Catalogue modules, in gallery order within a group. Each exposes ``SPECS``.
_CATALOG_MODULES: tuple[str, ...] = (
    "catalog_files",
    "catalog_core",
    "catalog_sql",
    "catalog_cloud",
    "catalog_nosql",
)

_CACHE: dict[str, ConnectorSpec] | None = None


def all_specs() -> dict[str, ConnectorSpec]:
    """Every spec by kind. A missing catalogue module is skipped, never fatal."""
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    out: dict[str, ConnectorSpec] = {}
    for name in _CATALOG_MODULES:
        try:
            mod = importlib.import_module(f"pycaret_server.connectors.{name}")
        except ModuleNotFoundError as exc:
            if exc.name == f"pycaret_server.connectors.{name}":
                continue
            raise
        for spec in getattr(mod, "SPECS", ()):
            if spec.kind in out:
                raise ValueError(f"connector kind {spec.kind!r} is declared twice")
            out[spec.kind] = spec
    _CACHE = out
    return out


def reset_cache() -> None:
    """Forget the joined specs (tests that add a catalogue module)."""
    global _CACHE
    _CACHE = None


def spec_for(kind: str) -> ConnectorSpec | None:
    return all_specs().get(kind)


def specs_in_group(group: str) -> list[ConnectorSpec]:
    return [s for s in all_specs().values() if s.group == group]


def supports(kind: str, capability: str) -> bool:
    s = spec_for(kind)
    return bool(s and capability in s.capabilities)


def sql_kinds() -> frozenset[str]:
    """Kinds with free-form SQL (their queries go through ``sql_guard``)."""
    return frozenset(k for k, s in all_specs().items() if s.sql)


def option_keys(kind: str) -> frozenset[str]:
    """Config keys a person may set per import for ``kind`` (anything else is dropped)."""
    spec = spec_for(kind)
    own = {f.key for f in spec.options} if spec else set()
    return frozenset(own | set(COMMON_OPTION_KEYS))


def role_gated_kinds() -> frozenset[str]:
    """Kinds that read through the workspace's own credentials (need the SQL-running role)."""
    return frozenset(
        k
        for k, s in all_specs().items()
        if not s.upload_format and s.group != "files" and k != "http"
    )
