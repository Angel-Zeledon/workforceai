"""Budget alert emails: recipients, notification switch, bilingual text, one mail per level and month."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from _project_world import World, client, make_world  # noqa: F401

API = "/api/v1"


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


@pytest.fixture
def outbox(monkeypatch) -> list[tuple[str, str, str]]:
    from pycaret_server import mailer

    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(mailer, "email_enabled", lambda: True)
    monkeypatch.setattr(mailer, "web_base_url", lambda: "https://app.test")
    monkeypatch.setattr(mailer, "send_async", lambda to, subject, text, html: sent.append((to, subject, text)))
    return sent


def _sess():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _spend(w: World, micro: int, uid: str) -> None:
    from pycaret_server.db import CostUsage

    with _sess() as db:
        db.add(
            CostUsage(
                workspace_id=w.ws, project_id=w.project, user_id=uid, subject_kind="trial",
                subject_id=f"t{micro}{uid}", bucket="final", target="server",
                ended_at=datetime.now(UTC), seconds=1.0, cost_micro=micro, currency="USD", source="worker",
            )
        )
        db.commit()


def _budget(w: World, **body):
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/costs/budgets", json={"name": "Team", "amount": 10, **body}, headers=w.h("admin")
    )
    assert r.status_code == 201, r.text
    return r.json()


def _evaluate(w: World):
    from pycaret_server.costs.budgets import evaluate_budgets

    with _sess() as db:
        return evaluate_budgets(db, w.ws)


def test_admins_get_one_bilingual_email_per_level(world: World, outbox) -> None:
    _budget(world)
    _spend(world, 9_000_000, world.ids["admin"])
    _evaluate(world)
    warn = [m for m in outbox if "warning" in m[1].lower()]
    assert warn and {m[0] for m in warn} >= {"admin@example.com", "wsadmin@example.com"}
    assert "editor@example.com" not in {m[0] for m in outbox}
    subject, text = warn[0][1], warn[0][2]
    assert "Aviso de presupuesto" in subject and "nivel de aviso" in text and "reached its warning level" in text
    assert "https://app.test/workspaces/" in text
    n = len(outbox)
    _evaluate(world)
    assert len(outbox) == n  # same level, same month: nothing more
    _spend(world, 2_000_000, world.ids["admin"])
    _evaluate(world)
    used = [m for m in outbox if "used up" in m[1].lower()]
    assert used and "agotado" in used[0][1]
    n = len(outbox)
    _evaluate(world)
    assert len(outbox) == n


def test_the_notification_switch_is_respected(world: World, outbox) -> None:
    r = world.client.put(
        f"{API}/auth/me/notifications",
        json={"run_finished": False, "run_failed": True, "drift_alert": False, "cost_alert": False},
        headers=world.h("wsadmin"),
    )
    assert r.status_code == 200 and r.json()["cost_alert"] is False
    _budget(world)
    _spend(world, 9_500_000, world.ids["admin"])
    _evaluate(world)
    got = {m[0] for m in outbox}
    assert "wsadmin@example.com" not in got and "admin@example.com" in got


def test_old_clients_keep_the_cost_switch(world: World) -> None:
    h = world.h("wsadmin")
    base = {"run_finished": False, "run_failed": True, "drift_alert": False}
    world.client.put(f"{API}/auth/me/notifications", json={**base, "cost_alert": False}, headers=h)
    r = world.client.put(f"{API}/auth/me/notifications", json=base, headers=h)  # no cost_alert field
    assert r.json()["cost_alert"] is False
    assert world.client.get(f"{API}/auth/me/notifications", headers=world.h("viewer")).json()["cost_alert"] is True


def test_a_user_budget_also_mails_that_user(world: World, outbox) -> None:
    from pycaret_server.db import WorkspaceMember

    _budget(world, scope_kind="user", scope_id=world.ids["editor"], amount=1)
    _spend(world, 2_000_000, world.ids["editor"])
    _evaluate(world)
    assert "editor@example.com" in {m[0] for m in outbox}
    with _sess() as db:
        assert db.query(WorkspaceMember).count() >= 1


def test_nothing_is_sent_without_email_configured(world: World, monkeypatch) -> None:
    from pycaret_server import mailer
    from pycaret_server.costs.notify import notify_budget_alert
    from pycaret_server.db import CostBudget

    monkeypatch.setattr(mailer, "email_enabled", lambda: False)
    _budget(world)
    with _sess() as db:
        b = db.query(CostBudget).one()
        assert notify_budget_alert(db, b, {"level": "warn", "name": "x"}) == "not_configured"


def test_email_failure_never_breaks_the_evaluation(world: World, monkeypatch) -> None:
    from pycaret_server import mailer

    monkeypatch.setattr(mailer, "email_enabled", lambda: True)

    def boom(*a, **k):
        raise RuntimeError("smtp down")

    monkeypatch.setattr(mailer, "send_async", boom)
    _budget(world)
    _spend(world, 9_500_000, world.ids["admin"])
    assert _evaluate(world)  # alerts still recorded
