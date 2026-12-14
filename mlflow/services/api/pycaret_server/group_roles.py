"""Identity-provider groups -> workspace role (SAML, OIDC ``groups`` claim, SCIM groups).

One rule set for every source: the member's role becomes the most privileged
role among the workspace's mappings that match one of their groups; with no
match, the identity provider's default role. Guard rails: an ``owner`` is never
changed, a mapping never grants ``owner``, and the last admin-class member is
never demoted. Without ``group_role_sync`` in the workspace's security policy
the groups only choose the role of a newly provisioned member.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import audit, authz
from pycaret_server.db import (
    WorkspaceGroupMapping,
    WorkspaceMember,
    WorkspaceSecurityPolicy,
)

MAX_GROUPS = 500


def clean_groups(groups: Iterable[Any]) -> list[str]:
    out: list[str] = []
    for g in groups:
        s = str(g).strip()[:256]
        if s and s not in out:
            out.append(s)
        if len(out) >= MAX_GROUPS:
            break
    return out


def mapped_role(db: Session, workspace_id: str, groups: Iterable[str]) -> tuple[str, str | None] | None:
    """``(role, custom_role_id)`` the groups give, or ``None`` when no mapping matches."""
    wanted = {g.lower() for g in groups}
    if not wanted:
        return None
    best: tuple[int, int, str, str | None] | None = None
    for m in db.scalars(
        select(WorkspaceGroupMapping).where(WorkspaceGroupMapping.workspace_id == workspace_id)
    ):
        if m.group_name.lower() not in wanted:
            continue
        # A built-in role beats a custom role on the same base (it is never narrower).
        key = (authz.ROLE_RANK.get(m.role, 0), 0 if m.custom_role_id else 1, m.role, m.custom_role_id)
        if best is None or key[:2] > best[:2]:
            best = key
    return None if best is None else (best[2], best[3])


def sync_enabled(db: Session, workspace_id: str) -> bool:
    pol = db.scalar(
        select(WorkspaceSecurityPolicy).where(WorkspaceSecurityPolicy.workspace_id == workspace_id)
    )
    return bool(pol and pol.group_role_sync)


def initial_role(db: Session, workspace_id: str, groups: Iterable[str], default_role: str) -> tuple[str, str | None]:
    """Role of a member being provisioned now."""
    return mapped_role(db, workspace_id, groups) or (default_role, None)


def _admin_count(db: Session, workspace_id: str) -> int:
    from pycaret_server.api.workspaces import ADMIN_ROLES

    return int(
        db.scalar(
            select(func.count())
            .select_from(WorkspaceMember)
            .where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.role.in_(ADMIN_ROLES),
            )
        )
        or 0
    )


def sync_member(
    db: Session,
    member: WorkspaceMember,
    groups: Iterable[str],
    default_role: str,
    *,
    source: str,
    request: Any = None,
) -> bool:
    """Apply the mappings to an existing member when sync is on. True when the role changed."""
    from pycaret_server.api.workspaces import ADMIN_ROLES

    if member.role == "owner" or not sync_enabled(db, member.workspace_id):
        return False
    groups = clean_groups(groups)
    role, custom = mapped_role(db, member.workspace_id, groups) or (default_role, None)
    if role == "owner":
        return False
    if (member.role, member.custom_role_id) == (role, custom):
        return False
    if member.role in ADMIN_ROLES and role not in ADMIN_ROLES and _admin_count(db, member.workspace_id) <= 1:
        return False
    before = (member.role, member.custom_role_id)
    member.role, member.custom_role_id = role, custom
    audit.record_event(
        db,
        "member.role.sync",
        request=request,
        workspace_id=member.workspace_id,
        target_type="user",
        target_id=member.user_id,
        payload={
            "source": source,
            "from": before[0],
            "to": role,
            "custom_role_from": before[1],
            "custom_role_to": custom,
            "groups": groups[:50],
        },
    )
    return True
