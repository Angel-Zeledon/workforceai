"""A trial job fits the run's Pipeline Studio steps on the real engine.

Regression for the 2026-11-22 production outage: every trial of a run whose
pipeline had a ``frequency_encoding`` step failed in ``setup`` with
``ValueError: Length mismatch: Expected axis has 1 elements, new values have
0 elements``. The payload below is that run's, on the bundled sample dataset
it used.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from pycaret.logging.base import NullLogger

DATASET = Path(__file__).resolve().parents[3] / "datasets" / "us_presidential_election_results.csv"

PROD_STEPS = [
    {
        "id": "86c96780-ff85-4d9f-b56e-f3ee389eae83",
        "type": "date_extraction",
        "columns": [],
        "params": {"parts": ["year", "month", "day", "dayofweek"]},
        "enabled": True,
    },
    {
        "id": "2a43d1b7-8ca0-4abd-8549-b8a5310f3653",
        "type": "drop_columns",
        "columns": ["dem_poll_avg_margin"],
        "params": {},
        "enabled": True,
    },
    {
        "id": "e6ba7230-9cb3-4462-b91f-26d9bf2eb3a9",
        "type": "one_hot_encoding",
        "columns": ["incumbent_party"],
        "params": {},
        "enabled": True,
    },
    {
        "id": "75a11580-89d7-4db3-a81a-cfa3c2a40be6",
        "type": "frequency_encoding",
        "columns": ["state"],
        "params": {},
        "enabled": True,
    },
]


@pytest.fixture
def no_db_logger(monkeypatch) -> None:
    from pycaret_server.runs import orchestrator

    monkeypatch.setattr(orchestrator, "DBEventLogger", lambda **_kw: NullLogger())


@pytest.mark.parametrize(
    "steps",
    [
        pytest.param(PROD_STEPS, id="prod-run-0ed82a5e"),
        pytest.param(
            [
                {"id": "b", "type": "binary_encoding", "columns": ["state"], "params": {}},
                {"id": "w", "type": "winsorization", "columns": ["dem_poll_avg"], "params": {}},
                {"id": "o", "type": "outlier_treatment", "columns": ["dem_poll_avg_margin"]},
                {"id": "l", "type": "log_transform", "columns": ["cycle"], "params": {}},
                {"id": "f", "type": "frequency_encoding", "columns": ["incumbent_party"]},
            ],
            id="other-one-to-one-steps",
        ),
        pytest.param(
            [{"id": "t", "type": "target_encoding", "columns": ["state"], "params": {}}],
            id="target-encoding-string-labels",
        ),
    ],
)
def test_trial_job_fits_pipeline_spec_steps(no_db_logger, steps) -> None:
    from pycaret_server.runs.orchestrator import _fit_experiment_from_payload

    rows = pd.read_csv(DATASET).to_dict(orient="records")
    payload = {
        "task": "classification",
        "target": "party_winner",
        "setup_params": {"fold": 2},
        "model_id": "dummy",
        "data_inline": rows,
        "pipeline_spec_steps": steps,
        "experiment_id": "exp-1",
    }
    run = SimpleNamespace(id="run-1", experiment_id="exp-1", snapshot={})

    exp, _spec = _fit_experiment_from_payload(payload, run)
    result = exp.create_model("dummy")

    assert result.metrics is not None
    transformed = exp.get_config("X_train_transformed")
    assert not transformed.columns.empty
    assert transformed.columns.is_unique
