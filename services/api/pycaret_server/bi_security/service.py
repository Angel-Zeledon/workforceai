"""Create / update policies and member attributes with validation and the evaluation cap."""

from __future__ import annotations

from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.bi_security.rowsec import (
    ATTR_KEY,
    OPS,
    SUBJECT_TYPES,
    TARGET_KINDS,
    clean_attrs,
    clean_value,
)
from pycaret_server.config import get_settings
from pycaret_server.db import DataSource, RlsPolicy
from pycaret_server.errors import ApiError


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "rls_policy_invalid", message, field=field)


def policy_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(select(func.count()).select_from(RlsPolicy).where(RlsPolicy.workspace_id == workspace_id))
        or 0
    )


def check_quota(db: Session, workspace_id: str) -> None:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    cap = getattr(limits, "max_rls_policies", None) if limits is not None else None
    if cap is not None and policy_count(db, workspace_id) >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "rls_policy_limit",
            f"this workspace can keep at most {cap} row-security policies",
            max=cap,
        )


def validate_value_source(raw: Any) -> dict[str, Any]:
    s = get_settings()
    if not isinstance(raw, dict) or len(raw) != 1:
        raise _invalid("value_source", "give exactly one of attr, role, user or literal")
    (key, val), = raw.items()
    if key == "attr":
        if not isinstance(val, str) or not ATTR_KEY.match(val):
            raise _invalid("value_source", "attribute names are lowercase letters, digits and _")
        return {"attr": val}
    if key in ("role", "user"):
        if val is not True:
            raise _invalid("value_source", f"{key} must be true")
        return {key: True}
    if key == "literal":
        if not isinstance(val, list) or not val or len(val) > s.rls_max_attr_values:
            raise _invalid("value_source", f"literal needs 1 to {s.rls_max_attr_values} values")
        vals = [v for v in (clean_value(x) for x in val) if v is not None]
        if not vals:
            raise _invalid("value_source", "literal values are empty")
        return {"literal": list(dict.fromkeys(vals))}
    raise _invalid("value_source", "give exactly one of attr, role, user or literal")


def validate_subjects(raw: Any) -> list[dict[str, str]]:
    s = get_settings()
    if not isinstance(raw, list) or not raw or len(raw) > s.rls_max_subjects:
        raise _invalid("subjects", f"give 1 to {s.rls_max_subjects} subjects")
    out: list[dict[str, str]] = []
    for sub in raw:
        if not isinstance(sub, dict) or sub.get("type") not in SUBJECT_TYPES:
            raise _invalid("subjects", "a subject is a role, user, group or embed")
        sid = clean_value(sub.get("id"))
        if sid is None:
            raise _invalid("subjects", "a subject needs an id")
        item = {"type": sub["type"], "id": sid}
        if item not in out:
            out.append(item)
    return out


def validate_target(db: Session, workspace_id: str, kind: str, target_id: str) -> None:
    if kind not in TARGET_KINDS:
        raise _invalid("target_kind", "target kind must be data_source or entity")
    if kind == "data_source":
        ds = db.get(DataSource, target_id)
        if ds is None or ds.workspace_id != workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")


def validate_fields(name: Any, column: Any, op: Any) -> tuple[str, str, str]:
    name = clean_value(name)
    column = clean_value(column)
    if not name or len(name) > 120:
        raise _invalid("name", "give the policy a name (up to 120 characters)")
    if not column or len(column) > 120:
        raise _invalid("column", "give the column to filter")
    if op not in OPS:
        raise _invalid("op", "operator must be eq or in")
    return name, column, op


def set_member_attributes(db: Session, workspace_id: str, user_id: str, raw: Any) -> dict[str, list[str]]:
    """Replace the attributes of a member with the (cleaned) given map."""
    from pycaret_server.db import MemberAttribute

    s = get_settings()
    if not isinstance(raw, dict) or len(raw) > s.rls_max_attr_keys:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "rls_attribute_invalid",
            f"give at most {s.rls_max_attr_keys} attributes",
            field="attributes",
        )
    for key, vals in raw.items():
        seq = vals if isinstance(vals, list) else [vals]
        if not isinstance(key, str) or not ATTR_KEY.match(key) or len(seq) > s.rls_max_attr_values:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "rls_attribute_invalid",
                f"attribute names are lowercase letters, digits and _; at most {s.rls_max_attr_values} values each",
                field=str(key)[:40],
            )
    cleaned = clean_attrs(raw)
    existing = {
        r.key: r
        for r in db.scalars(
            select(MemberAttribute).where(
                MemberAttribute.workspace_id == workspace_id, MemberAttribute.user_id == user_id
            )
        ).all()
    }
    for key, row in existing.items():
        if key not in cleaned or not cleaned[key]:
            db.delete(row)
    for key, vals in cleaned.items():
        if not vals:
            continue
        if key in existing:
            existing[key].values = vals
        else:
            db.add(MemberAttribute(workspace_id=workspace_id, user_id=user_id, key=key, values=vals))
    db.commit()
    return {k: v for k, v in cleaned.items() if v}
