"""Two trials of one run never share an artifact file.

A tuned copy keeps its source's ``model_id``; before the unique suffix both
were saved to ``runs/<run>/trials/<model_id>.pkl`` and the second one silently
replaced the first.
"""

from __future__ import annotations

import pickle
from collections.abc import Iterator
from pathlib import Path

import pytest

from pycaret_server.config import get_settings
from pycaret_server.runs.orchestrator import RunOrchestrator
from pycaret_server.storage import get_object_store


@pytest.fixture()
def artifact_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def test_same_model_id_twice_keeps_both_artifacts(artifact_dir: Path) -> None:
    orch = RunOrchestrator(max_workers=1)

    first = orch._save_trial_artifact("run1", "lr", {"which": "source"})
    second = orch._save_trial_artifact("run1", "lr", {"which": "tuned"})

    assert first["stored_path"] != second["stored_path"]
    store = get_object_store()
    assert pickle.loads(store.get_bytes(first["stored_path"])) == {"which": "source"}
    assert pickle.loads(store.get_bytes(second["stored_path"])) == {"which": "tuned"}
