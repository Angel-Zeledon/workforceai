"""Download many models of a run as one zip (FLOWSTATE B)."""

from __future__ import annotations

import csv
import io
import zipfile

import pytest
from _project_world import World, client, make_world  # noqa: F401


@pytest.fixture
def world(client) -> World:  # noqa: F811
    w = make_world(client)
    w.ids.update(_add_trials(w))
    return w


def _add_trials(w: World) -> dict[str, str]:
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage import get_object_store

    store = get_object_store()
    ids: dict[str, str] = {}
    with sess_mod.session_factory() as db:
        first = db.get(Trial, w.trial)
        first.stored_path = store.put_bytes("t/lr.pkl", b"LR" * 2000)
        first.size_bytes = 4000
        first.rank, first.is_best = 1, True
        first.metrics = {"Accuracy": 0.9, "AUC": 0.8}
        first.duration_ms = 1500.0
        for key, over in {
            "rf": {
                "stored_path": store.put_bytes("t/rf.pkl", b"RF"),
                "rank": 2,
                "metrics": {"Accuracy": 0.8, "F1": 0.5},
                "name": "=cmd()",
            },
            "gone": {"stored_path": "file:///nowhere/x.pkl", "rank": 3, "model_id": "dt"},
            "bad": {"status": "failed", "model_id": "svm"},
            "base": {
                "stored_path": store.put_bytes("t/b.pkl", b"BASE"),
                "is_baseline": True,
                "model_id": "dummy",
            },
        }.items():
            t = Trial(
                run_id=w.run,
                experiment_id=w.experiment,
                workspace_id=w.ws,
                **{"model_id": key, "status": "succeeded", **over},
            )
            db.add(t)
            db.flush()
            ids[key] = t.id
        db.commit()
    return ids


def _download(w: World, who: str = "editor", headers: dict | None = None, **params):
    return w.client.get(
        f"/api/v1/runs/{w.run}/models/download",
        params=params,
        headers={**w.h(who), **(headers or {})},
    )


def _zip(r) -> zipfile.ZipFile:
    assert r.status_code == 200, r.text
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.testzip() is None
    return z


def test_all_models_with_readme_and_metrics(world: World) -> None:
    r = _download(world)
    z = _zip(r)
    assert r.headers["content-type"] == "application/zip"
    assert f'filename="E_run-{world.run[:8]}_models.zip"' in r.headers["content-disposition"]
    assert z.namelist() == [
        "README.md",
        "metrics.csv",
        "requirements.txt",
        "models/01_lr.pkl",
        "models/02_cmd.pkl",
        "models/05_baseline.pkl",
    ]
    assert z.read("models/01_lr.pkl") == b"LR" * 2000
    readme = z.read("README.md").decode()
    assert "joblib.load" in readme and "Not included" in readme
    assert "its training failed" in readme and "its file is not stored" in readme
    rows = {x["trial_id"]: x for x in csv.DictReader(io.StringIO(z.read("metrics.csv").decode()))}
    assert len(rows) == 5
    best = rows[world.trial]
    assert best["Accuracy"] == "0.9" and best["best"] == "yes" and best["training_seconds"] == "1.5"
    assert rows[world.ids["rf"]]["F1"] == "0.5" and best["F1"] == ""
    assert rows[world.ids["gone"]]["not_included_because"] == "missing"
    # A model name cannot become a spreadsheet formula.
    assert rows[world.ids["rf"]]["model"] == "'=cmd()"
    assert "scikit-learn==" in z.read("requirements.txt").decode()


def test_only_the_picked_models_and_spanish_readme(world: World) -> None:
    r = _download(world, trial_id=[world.ids["rf"]], headers={"Accept-Language": "es"})
    z = _zip(r)
    assert [n for n in z.namelist() if n.startswith("models/")] == ["models/02_cmd.pkl"]
    assert "Instala las versiones" in z.read("README.md").decode()


def test_permissions(world: World) -> None:
    for who in ("admin", "owner", "editor", "viewer", "wsviewer"):
        assert _download(world, who).status_code == 200, who
    assert _download(world, "outsider").status_code == 404
    assert world.client.get(f"/api/v1/runs/{world.run}/models/download").status_code == 401


def test_unknown_or_foreign_trial_is_404(world: World) -> None:
    assert _download(world, trial_id=["nope"]).status_code == 404


def test_nothing_to_download(world: World) -> None:
    r = _download(world, trial_id=[world.ids["gone"], world.ids["bad"]])
    assert r.status_code == 409
    assert r.json()["code"] == "run_has_no_model_files"


def test_size_limit(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setattr(get_settings(), "model_archive_max_bytes", 1000)
    r = _download(world)
    assert r.status_code == 413
    assert r.json()["code"] == "model_archive_too_large"
    assert _download(world, trial_id=[world.ids["rf"]]).status_code == 200


def test_export_of_a_missing_file_is_gone_not_500(world: World) -> None:
    r = world.client.get(
        f"/api/v1/runs/{world.run}/trials/{world.ids['gone']}/export/joblib",
        headers=world.h("editor"),
    )
    assert r.status_code == 410


def _checked_out_while_opening(monkeypatch) -> list[int]:
    """Connections out of the pool each time a stored file is opened for sending."""
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage import get_object_store

    seen: list[int] = []
    store = get_object_store()
    real = type(store).open

    def spy(self, uri):
        seen.append(sess_mod.engine.pool.checkedout())
        return real(self, uri)

    monkeypatch.setattr(type(store), "open", spy)
    return seen


def test_no_connection_is_held_while_the_zip_is_sent(world: World, monkeypatch) -> None:
    seen = _checked_out_while_opening(monkeypatch)
    _zip(_download(world))
    assert seen == [0, 0, 0]


def test_no_connection_is_held_while_one_model_is_sent(world: World, monkeypatch) -> None:
    """The proxied (object store) path of the single download."""
    from pycaret_server.storage import get_object_store

    seen = _checked_out_while_opening(monkeypatch)
    monkeypatch.setattr(type(get_object_store()), "scheme", "s3")
    r = world.client.get(
        f"/api/v1/runs/{world.run}/trials/{world.ids['rf']}/download", headers=world.h("editor")
    )
    assert r.status_code == 200 and r.content == b"RF"
    assert seen == [0]


def test_archives_are_limited_per_person(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    monkeypatch.setattr(get_settings(), "rate_limit_models_archive_user", 2)
    assert _download(world).status_code == 200
    assert _download(world).status_code == 200
    blocked = _download(world)
    assert blocked.status_code == 429 and blocked.headers["retry-after"]
    assert _download(world, "viewer").status_code == 200


@pytest.mark.parametrize("name", ["Модель", "模型", "año ñandú", "a/b c"])
def test_any_pipeline_name_gives_a_valid_file_name(world: World, name: str) -> None:
    from pycaret_server.db import Experiment
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.get(Experiment, world.experiment).name = name
        db.commit()
    r = _download(world)
    _zip(r)
    assert r.headers["content-disposition"].isascii()
    assert f"_run-{world.run[:8]}_models.zip" in r.headers["content-disposition"]
