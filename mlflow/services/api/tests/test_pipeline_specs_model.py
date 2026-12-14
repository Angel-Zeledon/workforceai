# services/api/tests/test_pipeline_specs_model.py
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def db_session(tmp_path):
    from pycaret_server.db import Base

    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", future=True)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, future=True)
    with Session() as s:
        yield s


def _make_user_workspace_project_experiment(s):
    from pycaret_server.db import Experiment, Project, User, Workspace

    user = User(email="u@example.com", password_hash="x", display_name="U")
    s.add(user)
    s.flush()
    ws = Workspace(name="WS", created_by=user.id)
    s.add(ws)
    s.flush()
    proj = Project(workspace_id=ws.id, name="P", created_by=user.id)
    s.add(proj)
    s.flush()
    exp = Experiment(
        project_id=proj.id, name="E", task="classification", setup_params={}, created_by=user.id
    )
    s.add(exp)
    s.flush()
    return user, exp


def test_pipeline_spec_round_trips_and_versions(db_session):
    from pycaret_server.db import PipelineSpec

    user, exp = _make_user_workspace_project_experiment(db_session)
    spec_v1 = PipelineSpec(
        experiment_id=exp.id,
        dataset_id=None,
        name="My Pipeline",
        family_id="fam-1",
        version=1,
        steps_json=[
            {"id": "s1", "type": "drop_columns", "columns": ["id"], "params": {}, "enabled": True}
        ],
        model_selection_json={"mode": "single", "model_id": "rf"},
        created_by=user.id,
    )
    db_session.add(spec_v1)
    db_session.commit()
    db_session.refresh(spec_v1)
    assert spec_v1.id is not None

    spec_v2 = PipelineSpec(
        experiment_id=exp.id,
        name="My Pipeline",
        family_id="fam-1",
        version=2,
        steps_json=spec_v1.steps_json,
        model_selection_json=spec_v1.model_selection_json,
        created_by=user.id,
    )
    db_session.add(spec_v2)
    db_session.commit()

    from sqlalchemy import select

    versions = db_session.scalars(
        select(PipelineSpec).where(PipelineSpec.family_id == "fam-1").order_by(PipelineSpec.version)
    ).all()
    assert [v.version for v in versions] == [1, 2]


def test_run_carries_optional_pipeline_spec_link(db_session):
    from pycaret_server.db import PipelineSpec, Run

    user, exp = _make_user_workspace_project_experiment(db_session)
    spec = PipelineSpec(
        experiment_id=exp.id,
        name="Another Pipeline",
        family_id="fam-2",
        version=1,
        steps_json=[],
        model_selection_json={"mode": "single", "model_id": "lr"},
        created_by=user.id,
    )
    db_session.add(spec)
    db_session.flush()

    run = Run(
        experiment_id=exp.id, created_by=user.id, pipeline_spec_id=spec.id, pipeline_spec_version=1
    )
    db_session.add(run)
    db_session.commit()
    db_session.refresh(run)
    assert run.pipeline_spec_id == spec.id
    assert run.pipeline_spec_version == 1
