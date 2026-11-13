"""A Run's terminal transition happens once, so its side effects fire once.

Two finalisers (two trial workers both seeing the last trial finish, or a
worker racing another reconcile) used to both read ``status="running"``,
both write a terminal status and both fire the run webhook + email. These
tests force that interleaving with a barrier and count the side effects.

Fixture + helpers are duplicated locally, matching this suite's convention
of self-contained test files.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "inprocess")

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
        future=True,
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    with TestClient(create_app()) as c:
        yield c
    reset_orchestrator()


@pytest.fixture
def side_effects(monkeypatch) -> dict[str, list[Any]]:
    """Record every webhook fan-out and run-finished email instead of sending."""
    import pycaret_server.notifications as notifications
    import pycaret_server.webhooks as webhooks

    calls: dict[str, list[Any]] = {"webhooks": [], "emails": []}
    monkeypatch.setattr(
        webhooks, "fire_event_async", lambda event, payload: calls["webhooks"].append(event)
    )
    monkeypatch.setattr(
        notifications, "notify_run_finished", lambda run_id: calls["emails"].append(run_id)
    )
    return calls


def _run_with_finished_trials(client: TestClient) -> str:
    """A running Run whose trials are all terminal: ready to be finalised."""
    from pycaret_server.db import Experiment, Project, Run, Trial, get_session

    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    p_id = client.post(
        f"/api/v1/workspaces/{ws_id}/projects",
        json={"name": f"P {uuid.uuid4().hex[:6]}"},
        headers=headers,
    ).json()["id"]
    exp_id = client.post(
        f"/api/v1/projects/{p_id}/experiments",
        json={"name": "race", "task": "classification", "target": "target", "setup_params": {}},
        headers=headers,
    ).json()["id"]
    me = client.get("/api/v1/auth/me", headers=headers).json()

    s = get_session()
    try:
        workspace_id = s.get(Project, s.get(Experiment, exp_id).project_id).workspace_id
        run = Run(experiment_id=exp_id, status="running", created_by=me["id"], snapshot={})
        s.add(run)
        s.commit()
        for model_id, acc in (("lr", 0.8), ("nb", 0.9)):
            s.add(
                Trial(
                    run_id=run.id,
                    experiment_id=exp_id,
                    workspace_id=workspace_id,
                    name=model_id,
                    model_id=model_id,
                    kind="compare",
                    status="succeeded",
                    metrics={"Accuracy": acc},
                )
            )
        s.commit()
        return run.id
    finally:
        s.close()


def _racing_sessions(n: int) -> list[Session]:
    """Sessions that rendezvous right after reading the Run, before writing it.

    ``reconcile_run_status`` reads the Run's status and then lists its Trials;
    holding every caller at that first Trial query guarantees they all saw the
    Run as non-terminal, which is exactly the window the bug lives in.
    """
    from pycaret_server.db import session as sess_mod

    barrier = threading.Barrier(n, timeout=10)

    class _RacingSession(Session):
        _waited = False

        def scalars(self, *args: Any, **kwargs: Any):
            if not self._waited:
                self._waited = True
                barrier.wait()
            return super().scalars(*args, **kwargs)

    factory = sessionmaker(
        bind=sess_mod.engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
        class_=_RacingSession,
    )
    return [factory() for _ in range(n)]


def _finalise_concurrently(run_id: str, n: int = 2) -> None:
    from pycaret_server.runs.orchestrator import reconcile_run_status

    errors: list[BaseException] = []

    def _worker(session: Session) -> None:
        try:
            reconcile_run_status(session, run_id)
        except BaseException as exc:  # noqa: BLE001 — surfaced by the assert below
            errors.append(exc)
        finally:
            session.close()

    threads = [threading.Thread(target=_worker, args=(s,)) for s in _racing_sessions(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors, errors


def test_concurrent_finalisers_fire_run_side_effects_once(client, side_effects) -> None:
    from pycaret_server.db import Run, Trial, get_session

    run_id = _run_with_finished_trials(client)

    _finalise_concurrently(run_id)

    assert side_effects["webhooks"].count("run.succeeded") == 1, side_effects["webhooks"]
    assert side_effects["emails"] == [run_id]

    s = get_session()
    try:
        run = s.get(Run, run_id)
        assert run.status == "succeeded"
        assert run.finished_at is not None
        assert [row["Model"] for row in run.leaderboard] == ["nb", "lr"]
        ranks = {t.model_id: (t.rank, t.is_best) for t in s.query(Trial).filter_by(run_id=run_id)}
        assert ranks == {"nb": (1, True), "lr": (2, False)}
    finally:
        s.close()


def test_finalising_an_already_terminal_run_fires_nothing(client, side_effects) -> None:
    from pycaret_server.db import get_session
    from pycaret_server.runs.orchestrator import reconcile_run_status

    run_id = _run_with_finished_trials(client)
    for _ in range(2):
        s = get_session()
        try:
            reconcile_run_status(s, run_id)
        finally:
            s.close()

    assert side_effects["webhooks"].count("run.succeeded") == 1
    assert side_effects["emails"] == [run_id]


def test_status_claim_never_moves_a_terminal_run(client) -> None:
    """A stale session that still thinks the Run is live cannot overwrite it."""
    from pycaret_server.db import Run, get_session
    from pycaret_server.runs.orchestrator import _claim_run_status

    run_id = _run_with_finished_trials(client)
    stale = get_session()
    other = get_session()
    try:
        assert stale.get(Run, run_id).status == "running"  # cached as live
        assert _claim_run_status(other, run_id, "failed", error="boom") is True
        other.commit()

        assert _claim_run_status(stale, run_id, "running") is False
        assert _claim_run_status(stale, run_id, "succeeded") is False
        stale.commit()
    finally:
        stale.close()
        other.close()

    s = get_session()
    try:
        run = s.get(Run, run_id)
        assert (run.status, run.error) == ("failed", "boom")
    finally:
        s.close()


def test_legacy_worker_transition_fires_only_for_the_winner(client, side_effects) -> None:
    """The single-call ``_execute`` path uses the same guarded transition."""
    from pycaret_server.db import Run, get_session
    from pycaret_server.runs.orchestrator import get_orchestrator

    run_id = _run_with_finished_trials(client)
    orch = get_orchestrator()

    assert orch._transition(run_id, status="succeeded", error=None) is True  # noqa: SLF001
    assert orch._transition(run_id, status="failed", error="late") is False  # noqa: SLF001

    s = get_session()
    try:
        run = s.get(Run, run_id)
        assert (run.status, run.error) == ("succeeded", None)
    finally:
        s.close()
