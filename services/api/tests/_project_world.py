"""Shared setup for the project-role and comment tests.

One workspace with one project and one user per role edge:

- ``admin``      bootstrap superuser (workspace admin)
- ``wsadmin``    workspace role ``admin``, not a superuser
- ``owner``      workspace ``member`` with an explicit ``owner`` project role
- ``editor``     workspace ``member`` with no explicit role (default: editor)
- ``viewer``     workspace ``member`` with an explicit ``viewer`` project role
- ``wsviewer``   workspace role ``viewer`` with no explicit role
- ``outsider``   no membership at all

The project holds an experiment, a pipeline spec, and a run with one trial
(the run and trial are inserted directly: no engine work is needed).
"""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass, field

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.delenv("PYCARET_PROJECT_DEFAULT_ROLE", raising=False)

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(sess_mod.engine)
    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


@dataclass
class World:
    client: TestClient
    ws: str
    project: str
    experiment: str
    spec: str
    run: str
    trial: str
    headers: dict[str, dict[str, str]] = field(default_factory=dict)
    ids: dict[str, str] = field(default_factory=dict)

    def h(self, who: str) -> dict[str, str]:
        return self.headers[who]


_PASSWORD_HASH: list[str] = []


def _password_hash() -> str:
    """One bcrypt hash shared by every helper user (they log in by token)."""
    if not _PASSWORD_HASH:
        from pycaret_server.auth import hash_password

        _PASSWORD_HASH.append(hash_password("supersecret"))
    return _PASSWORD_HASH[0]


def add_user(
    ws: str | None,
    email: str,
    ws_role: str | None,
    project: str | None = None,
    project_role: str | None = None,
) -> tuple[str, dict[str, str]]:
    """Create a user (optionally a workspace member with a project role)."""
    from pycaret_server.auth import create_access_token
    from pycaret_server.db import ProjectMember, User, WorkspaceMember
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        u = User(
            email=email,
            display_name=email.split("@")[0].title(),
            password_hash=_password_hash(),
            is_active=True,
            is_superuser=False,
        )
        db.add(u)
        db.flush()
        if ws is not None and ws_role is not None:
            db.add(WorkspaceMember(workspace_id=ws, user_id=u.id, role=ws_role))
        if project is not None and project_role is not None:
            db.add(ProjectMember(project_id=project, user_id=u.id, role=project_role))
        db.commit()
        uid = u.id
    token = create_access_token(user_id=uid, email=email, is_superuser=False)
    return uid, {"Authorization": f"Bearer {token}"}


def make_world(client: TestClient) -> World:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    assert r.status_code in (200, 201), r.text
    admin = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get("/api/v1/workspaces", headers=admin).json()[0]["id"]
    project = client.post(
        f"/api/v1/workspaces/{ws}/projects", json={"name": "P"}, headers=admin
    ).json()["id"]
    experiment = client.post(
        f"/api/v1/projects/{project}/experiments",
        json={"name": "E", "task": "classification", "target": "y"},
        headers=admin,
    ).json()["id"]
    spec = client.post(
        f"/api/v1/projects/{project}/pipeline-specs",
        json={
            "name": "S",
            "task": "classification",
            "target_column": "y",
            "steps": [],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=admin,
    ).json()["id"]

    from pycaret_server.db import Run, Trial, User
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        admin_id = db.query(User).filter(User.email == "admin@example.com").one().id
        run = Run(experiment_id=experiment, status="succeeded", created_by=admin_id)
        db.add(run)
        db.flush()
        trial = Trial(
            run_id=run.id,
            experiment_id=experiment,
            workspace_id=ws,
            model_id="lr",
            status="succeeded",
        )
        db.add(trial)
        db.commit()
        run_id, trial_id = run.id, trial.id

    w = World(
        client=client,
        ws=ws,
        project=project,
        experiment=experiment,
        spec=spec,
        run=run_id,
        trial=trial_id,
    )
    w.headers["admin"] = admin
    w.ids["admin"] = admin_id
    for who, ws_role, project_role in (
        ("wsadmin", "admin", None),
        ("owner", "member", "owner"),
        ("editor", "member", None),
        ("viewer", "member", "viewer"),
        ("wsviewer", "viewer", None),
    ):
        uid, hdr = add_user(ws, f"{who}@example.com", ws_role, project, project_role)
        w.headers[who], w.ids[who] = hdr, uid
    uid, hdr = add_user(None, "outsider@example.com", None)
    w.headers["outsider"], w.ids["outsider"] = hdr, uid
    return w
