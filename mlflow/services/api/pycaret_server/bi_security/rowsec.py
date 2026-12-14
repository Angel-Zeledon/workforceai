"""Viewer row security: policies, the viewer, and the one function every BI path calls.

A *policy* adds a mandatory row filter ``column in values`` on a target (a data source today,
a semantic entity later). The values come from the viewer (an attribute of the member, the
member's role or id) or are fixed. A viewer is *enforced* when their role cannot read the
data anyway (viewer, service account, annotator), when they come through an embed token, or
when an admin previews "view as". Owners, admins and editor roles bypass.

Rules that never bend:

* Closed: a protected target with no matching policy, a policy without a usable value, or a
  policy column that is not in the data refuses the request. It never shows everything.
* Policies are OR-additive: a row is visible when any matching policy allows it.
* Values are data, never SQL or code: a frame uses ``Series.isin(values)``; SQL uses bound
  parameters (:meth:`RowSecurity.sql_predicate`).

The call other code makes::

    frame = bi_security.secure_frame(db, viewer, "data_source", ds.id, frame)       # pandas path
    sql, params = bi_security.secure_sql(db, viewer, "data_source", ds.id, query)   # SQL path

Both return the input unchanged for an unenforced viewer or an unprotected target.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

import pandas as pd
from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import MemberAttribute, RlsPolicy, WorkspaceMember
from pycaret_server.errors import ApiError

#: Workspace roles that cannot read the data directly: row security applies to them.
ENFORCED_ROLES = frozenset({"viewer", "service_account", "annotator"})
SUBJECT_TYPES = frozenset({"role", "user", "group", "embed"})
TARGET_KINDS = frozenset({"data_source", "entity"})
OPS = frozenset({"eq", "in"})
ATTR_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
GROUP_KEY = "group"


# ----------------------------------------------------------------- errors


def _deny(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_403_FORBIDDEN, code, message, **params)


# ----------------------------------------------------------------- viewer


@dataclass(frozen=True)
class Viewer:
    """Who is looking: a member, an admin previewing a member, or an embed token."""

    workspace_id: str
    user_id: str | None
    role: str
    attrs: dict[str, list[str]] = field(default_factory=dict)
    kind: str = "member"  # member | view_as | embed
    enforced: bool = False
    jti: str | None = None
    object_id: str | None = None

    @property
    def groups(self) -> list[str]:
        return list(self.attrs.get(GROUP_KEY, []))


def clean_value(value: Any) -> str | None:
    """A cleaned attribute value (control characters out, length capped), or None if empty."""
    text = _CONTROL.sub("", str(value)).strip()
    if not text:
        return None
    return text[: get_settings().rls_max_value_chars]


def clean_attrs(raw: Any) -> dict[str, list[str]]:
    """Attributes from claims or a form: bounded keys, bounded lists, cleaned strings."""
    s = get_settings()
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[str]] = {}
    for key, vals in raw.items():
        if not isinstance(key, str) or not ATTR_KEY.match(key) or len(out) >= s.rls_max_attr_keys:
            continue
        seq = vals if isinstance(vals, list) else [vals]
        cleaned = [v for v in (clean_value(x) for x in seq[: s.rls_max_attr_values]) if v is not None]
        out[key] = list(dict.fromkeys(cleaned))
    return out


def member_attrs(db: Session, workspace_id: str, user_id: str) -> dict[str, list[str]]:
    rows = db.scalars(
        select(MemberAttribute).where(
            MemberAttribute.workspace_id == workspace_id, MemberAttribute.user_id == user_id
        )
    ).all()
    return clean_attrs({r.key: list(r.values or []) for r in rows})


def viewer_for(db: Session, user: Any, workspace_id: str) -> Viewer:
    """The viewer for a signed-in user. A platform superuser is never restricted.

    A non-member is enforced as role ``none`` (closed), though routes refuse them earlier.
    """
    if getattr(user, "is_superuser", False):
        return Viewer(workspace_id, user.id, "superuser", enforced=False)
    m = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user.id
        )
    )
    role = m.role if m is not None else "none"
    return Viewer(
        workspace_id,
        user.id,
        role,
        attrs=member_attrs(db, workspace_id, user.id) if m is not None else {},
        enforced=m is None or role in ENFORCED_ROLES,
    )


def viewer_view_as(db: Session, admin: Any, workspace_id: str, user_id: str) -> Viewer:
    """An admin previews what ``user_id`` sees. Always enforced, whatever that member's role."""
    from pycaret_server.api.workspaces import _require_admin

    _require_admin(admin, db, workspace_id)
    m = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user_id
        )
    )
    if m is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "rls_user_not_member", "that user is not a member")
    return Viewer(
        workspace_id,
        user_id,
        m.role,
        attrs=member_attrs(db, workspace_id, user_id),
        kind="view_as",
        enforced=True,
    )


def viewer_from_embed(claims: Any) -> Viewer:
    """The viewer of an embed token. Attributes come only from the signed claims."""
    return Viewer(
        claims.workspace_id,
        None,
        "embed",
        attrs=clean_attrs(claims.attrs),
        kind="embed",
        enforced=True,
        jti=claims.jti,
        object_id=claims.object_id,
    )


# ----------------------------------------------------------------- resolving


@dataclass(frozen=True)
class Clause:
    column: str
    values: tuple[str, ...]


@dataclass(frozen=True)
class RowSecurity:
    """The mandatory filter for one viewer on one target: rows matching ANY clause are visible."""

    clauses: tuple[Clause, ...]
    policy_ids: tuple[str, ...] = ()

    @property
    def fingerprint(self) -> str:
        blob = json.dumps([[c.column, list(c.values)] for c in self.clauses], sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()[:16]

    def describe(self) -> list[dict[str, Any]]:
        return [{"column": c.column, "values": list(c.values)} for c in self.clauses]

    # -- pandas path
    def mask(self, df: pd.DataFrame) -> pd.Series:
        """Rows allowed. A column that is not in ``df`` refuses (never "show all")."""
        allowed = pd.Series(False, index=df.index)
        for c in self.clauses:
            if c.column not in df.columns:
                raise _deny(
                    "rls_column_missing",
                    "the row-security column is not in this data",
                    column=c.column[:60],
                )
            s = df[c.column]
            allowed |= s.isin(coerce_values(c.values, kind_of_series(s))).fillna(False).astype(bool)
        return allowed

    def apply(self, df: pd.DataFrame) -> pd.DataFrame:
        return df.loc[self.mask(df)]

    # -- SQL path
    def sql_predicate(
        self,
        columns: list[str] | None = None,
        kinds: dict[str, str] | None = None,
        *,
        quote: str = '"',
        prefix: str = "rls_",
    ) -> tuple[str, dict[str, Any]]:
        """``("col" IN (:rls_0, ...) OR ...)`` and its bound parameters. Values are never inlined.

        ``columns`` (the output columns of the query) makes a missing column refuse here
        instead of failing in the database.
        """
        parts: list[str] = []
        params: dict[str, Any] = {}
        close = {"[": "]"}.get(quote, quote)
        n = 0
        for c in self.clauses:
            if columns is not None and c.column not in columns:
                raise _deny(
                    "rls_column_missing",
                    "the row-security column is not in this query",
                    column=c.column[:60],
                )
            vals = coerce_values(c.values, (kinds or {}).get(c.column, "categorical"))
            name = f"{quote}{c.column.replace(close, close * 2)}{close}"
            if not vals:
                parts.append("1 = 0")
                continue
            holders = []
            for v in vals:
                key = f"{prefix}{n}"
                n += 1
                params[key] = v
                holders.append(f":{key}")
            parts.append(f"{name} IN ({', '.join(holders)})")
        return "(" + " OR ".join(parts or ["1 = 0"]) + ")", params


def kind_of_series(s: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(s):
        return "boolean"
    if pd.api.types.is_datetime64_any_dtype(s):
        return "datetime"
    if pd.api.types.is_numeric_dtype(s):
        return "numeric"
    return "categorical"


_TRUE = {"true", "1", "yes", "y", "t"}
_FALSE = {"false", "0", "no", "n", "f"}


def coerce_values(values: Any, kind: str) -> list[Any]:
    """Policy values as the column's type. Anything that does not parse is dropped (matches nothing)."""
    out: list[Any] = []
    for v in values:
        text = str(v)
        if kind == "numeric":
            try:
                f = float(text)
            except ValueError:
                continue
            if math.isfinite(f):
                out.append(int(f) if f.is_integer() else f)
        elif kind == "boolean":
            low = text.strip().lower()
            if low in _TRUE:
                out.append(True)
            elif low in _FALSE:
                out.append(False)
        elif kind == "datetime":
            t = pd.to_datetime(text, errors="coerce")
            if not pd.isna(t):
                out.append(pd.Timestamp(t))
        else:
            out.append(text)
    return out


def _matches(p: RlsPolicy, viewer: Viewer) -> bool:
    for sub in p.subjects or []:
        t, i = sub.get("type"), str(sub.get("id", ""))
        if t == "role" and i == viewer.role:
            return True
        if t == "user" and viewer.user_id and i == viewer.user_id:
            return True
        if t == "group" and i in viewer.groups:
            return True
        if t == "embed" and viewer.kind == "embed" and i in ("*", viewer.object_id):
            return True
    return False


def _values(p: RlsPolicy, viewer: Viewer) -> list[str] | None:
    """The policy's values for this viewer, or None when it cannot contribute (closed)."""
    src = p.value_source or {}
    if "attr" in src:
        vals = list(viewer.attrs.get(str(src["attr"]), []))
    elif src.get("role"):
        vals = [viewer.role]
    elif src.get("user"):
        vals = [viewer.user_id] if viewer.user_id else []
    elif "literal" in src:
        vals = [str(v) for v in src["literal"] or []]
    else:
        vals = []
    vals = [v for v in vals if v]
    if not vals or (p.op == "eq" and len(vals) != 1):
        return None
    return vals


def policies_for(db: Session, workspace_id: str, target_kind: str, target_id: str) -> list[RlsPolicy]:
    return list(
        db.scalars(
            select(RlsPolicy)
            .where(
                RlsPolicy.workspace_id == workspace_id,
                RlsPolicy.target_kind == target_kind,
                RlsPolicy.target_id == target_id,
                RlsPolicy.enabled.is_(True),
            )
            .order_by(RlsPolicy.created_at, RlsPolicy.id)
        ).all()
    )


def is_protected(db: Session, workspace_id: str, target_kind: str, target_id: str) -> bool:
    return bool(policies_for(db, workspace_id, target_kind, target_id))


def resolve(db: Session, viewer: Viewer, target_kind: str, target_id: str) -> RowSecurity | None:
    """The filter for ``viewer`` on the target; None when nothing applies; raises when closed."""
    if not viewer.enforced:
        return None
    policies = policies_for(db, viewer.workspace_id, target_kind, target_id)
    if not policies:
        return None
    matching = [p for p in policies if _matches(p, viewer)]
    if not matching:
        raise _deny("rls_no_policy", "no row-security policy gives you access to this data")
    clauses: list[Clause] = []
    ids: list[str] = []
    for p in matching:
        vals = _values(p, viewer)
        if vals is None:
            continue
        clauses.append(Clause(p.column, tuple(vals)))
        ids.append(p.id)
    if not clauses:
        raise _deny(
            "rls_attribute_missing",
            "your account has no value for the attribute this data is filtered by",
        )
    return RowSecurity(tuple(clauses), tuple(ids))


# ----------------------------------------------------------------- the seam


def secure_frame(
    db: Session, viewer: Viewer, target_kind: str, target_id: str, df: pd.DataFrame
) -> pd.DataFrame:
    """``df`` limited to the rows ``viewer`` may see (a filtered view; ``df`` is not modified)."""
    rs = resolve(db, viewer, target_kind, target_id)
    return df if rs is None else rs.apply(df)


def secure_sql(
    db: Session,
    viewer: Viewer,
    target_kind: str,
    target_id: str,
    query: str,
    *,
    columns: list[str] | None = None,
    kinds: dict[str, str] | None = None,
    quote: str = '"',
) -> tuple[str, dict[str, Any]]:
    """Wrap an already-validated read-only ``query`` so only the viewer's rows come back.

    Returns ``(sql, params)``: ``SELECT * FROM (<query>) AS rls_scope WHERE <bound predicate>``.
    The query must expose the policy column in its output; otherwise this refuses.
    """
    rs = resolve(db, viewer, target_kind, target_id)
    if rs is None:
        return query, {}
    predicate, params = rs.sql_predicate(columns, kinds, quote=quote)
    inner = query.strip().rstrip(";")
    return f"SELECT * FROM ({inner}) AS rls_scope WHERE {predicate}", params


def guard_user_raw(db: Session, user: Any, workspace_id: str, data_source_id: str | None) -> None:
    """:func:`guard_raw_access` for a signed-in ``user`` on a data source (no-op without a source)."""
    if data_source_id:
        guard_raw_access(db, viewer_for(db, user, workspace_id), "data_source", data_source_id)


def guard_raw_access(db: Session, viewer: Viewer, target_kind: str, target_id: str) -> None:
    """Refuse a path that returns unfiltered data (downloads, raw profile) to an enforced viewer."""
    if viewer.enforced and is_protected(db, viewer.workspace_id, target_kind, target_id):
        raise _deny(
            "rls_raw_access_denied",
            "this data is row-protected: use a query, which shows only the rows you may see",
        )
