"""Email for budget alerts, through the platform's own mail sender.

Called by ``budgets.evaluate_budgets`` only when it *creates* an alert row. A level (warn /
exceeded) has one row per budget and month (unique constraint), so each person is mailed at most
once per level and month: that row is the de-duplication.

Recipients: active workspace owners and admins, plus the person a user-scoped budget is about,
each only if their ``cost_alert`` notification switch is on (Account settings > Notifications).
Messages are bilingual (English first, then Spanish) because accounts carry no language.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import mailer, notifications
from pycaret_server.db import CostBudget, WorkspaceMember

_log = logging.getLogger(__name__)

_ADMIN_ROLES = ("owner", "admin", "project_admin")


def _money(value: float, currency: str) -> str:
    return f"{value:,.2f} {currency}"


def recipients(db: Session, b: CostBudget) -> list[str]:
    """Email addresses to notify for ``b``: admins and the scoped user, opted in, deduplicated."""
    ids = list(
        db.scalars(
            select(WorkspaceMember.user_id).where(
                WorkspaceMember.workspace_id == b.workspace_id,
                WorkspaceMember.role.in_(_ADMIN_ROLES),
            )
        )
    )
    if b.scope_kind == "user" and b.scope_id:
        ids.append(b.scope_id)
    out: list[str] = []
    for uid in dict.fromkeys(ids):
        user = notifications._recipient(db, uid, "cost_alert")  # noqa: SLF001 - same package seam
        if user is not None and user.email not in out:
            out.append(user.email)
    return out


def render(payload: dict[str, Any]) -> tuple[str, list[str]]:
    """``(subject, lines)`` in English then Spanish for a ``cost.budget.*`` payload."""
    name = str(payload.get("name") or "")[:80]
    cur = str(payload.get("currency") or "USD")
    spent = _money(float(payload.get("spent") or 0), cur)
    amount = _money(float(payload.get("amount") or 0), cur)
    exceeded = payload.get("level") == "exceeded"
    blocks = bool(payload.get("blocks_new_jobs"))
    if exceeded:
        subject = f"Budget used up: {name} / Presupuesto agotado: {name}"
        en = [f"The budget {name} is used up this month: {spent} of {amount}."]
        es = [f"El presupuesto {name} se ha agotado este mes: {spent} de {amount}."]
        if blocks:
            en.append("New training runs are paused until next month or until you raise it.")
            es.append("Los nuevos entrenamientos están en pausa hasta el mes que viene o hasta que lo subas.")
    else:
        subject = f"Budget warning: {name} / Aviso de presupuesto: {name}"
        en = [f"The budget {name} reached its warning level: {spent} of {amount}."]
        es = [f"El presupuesto {name} ha llegado a su nivel de aviso: {spent} de {amount}."]
    es_note = "Puedes cambiar estos correos en Ajustes de la cuenta > Notificaciones."
    return subject, [*en, "", *es, es_note]


def notify_budget_alert(db: Session, b: CostBudget, payload: dict[str, Any]) -> str:
    """Mail the recipients of a new alert; ``sent`` | ``skipped`` | ``not_configured``. Never raises."""
    try:
        if not mailer.email_enabled():
            return "not_configured"
        to = recipients(db, b)
        if not to:
            return "skipped"
        subject, lines = render(payload)
        base = mailer.web_base_url()
        link = f"{base}/workspaces/{b.workspace_id}/settings/costs" if base else None
        text, page = mailer.notification_message(
            heading=subject, lines=lines, link=link, link_label="Open Costs / Abrir Costes"
        )
        for addr in to:
            mailer.send_async(addr, subject, text, page)
        return "sent"
    except Exception:  # noqa: BLE001 - an email outage must not break training or budgets
        _log.warning("budget alert email failed", exc_info=True)
        return "failed"
