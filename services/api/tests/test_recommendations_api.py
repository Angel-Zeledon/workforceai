"""Integration test for the recommendation-engine route (Sub-project C).

Exercises the full stack once: upload -> profile -> recommend -> JSON.
Fixture pattern (bootstrap, upload helper, isolated sqlite DB) mirrors
``test_session26.py``.
"""

from __future__ import annotations

from collections.abc import Generator
from io import BytesIO

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_SECRETS_KEY", Fernet.generate_key().decode())

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.crypto import reset_for_tests

    reset_for_tests()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.broker import event_broker
    from pycaret_server.runs.orchestrator import reset_orchestrator
    from pycaret_server.serving import reset_registry

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    reset_registry()
    event_broker.clear()

    with TestClient(create_app()) as c:
        yield c

    reset_orchestrator()
    reset_registry()
    event_broker.clear()
    reset_for_tests()


def _bootstrap(client: TestClient) -> dict:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _headers(tok: dict) -> dict:
    return {"Authorization": f"Bearer {tok['access_token']}"}


def _upload_csv(client: TestClient, headers: dict, ws_id: str, csv_bytes: bytes, name: str) -> str:
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload",
        files={"file": (name, BytesIO(csv_bytes), "text/csv")},
        data={"name": name},
        headers=headers,
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def _build_csv() -> bytes:
    """A CSV engineered to trigger several rules at once:

    - ``region``: constant ("north" every row).
    - ``customer_id``: unique per row (ID-like).
    - ``income``: mostly ~50, with a handful of huge outliers (> 5% of
      rows) so RobustScaler should be recommended, not StandardScaler.
    - ``color``: 3 distinct values → low cardinality → One-Hot.
    - ``zip_code``: a distinct value per row minus a few repeats, kept
      under n_rows so it isn't ID-like, but with > 20 uniques → high
      cardinality → Frequency Encoding.
    """
    n = 40
    lines = ["region,customer_id,income,color,zip_code"]
    colors = ["red", "green", "blue"]
    for i in range(n):
        region = "north"
        customer_id = i
        # ~12% of rows are extreme outliers (>5% threshold).
        income = 5000 if i % 8 == 0 else 50 + (i % 5)
        color = colors[i % 3]
        # String-valued so pandas reads it as categorical (not numeric); 30
        # distinct values > HIGH_CARDINALITY_MIN_UNIQUE (20).
        zip_code = f"z{i % 30}"
        lines.append(f"{region},{customer_id},{income},{color},{zip_code}")
    return ("\n".join(lines) + "\n").encode()


def _create_project(client: TestClient, headers: dict, ws_id: str, name: str) -> str:
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/projects",
        json={"name": name},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _create_experiment(
    client: TestClient,
    headers: dict,
    project_id: str,
    *,
    name: str,
    target: str | None,
    data_source_id: str | None,
    task: str = "classification",
) -> str:
    r = client.post(
        f"/api/v1/projects/{project_id}/experiments",
        json={
            "name": name,
            "task": task,
            "target": target,
            "data_source_id": data_source_id,
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


# A symmetric, bell-shaped multiset of exactly 60 values: skew 0 and
# excess kurtosis well inside the engine's NORMAL_* thresholds, so any
# column built from it earns a StandardScaler recommendation.
_BELL = [-3] + [-2] * 4 + [-1] * 11 + [0] * 28 + [1] * 11 + [2] * 4 + [3]
_WIDE_ROWS = len(_BELL)
# Four values dropped at the mode (0), so the column also carries missing
# data while staying symmetric and keeping its quartiles at ±1 — i.e. it
# still reads as "approximately normal, no outliers" to the engine.
_BELL_MISSING_AT = {16, 17, 18, 19}
# Filler numeric columns padding the frame out to MANY_VARIABLES_THRESHOLD
# (100) so the PCA rule fires.
_WIDE_FILLERS = 90


def _build_wide_csv() -> bytes:
    """A 100-column CSV engineered to fire *every* rule family at once.

    Columns of interest:

    - ``label_num``: near-normal (StandardScaler) *and* missing values
      (median imputation) *and* near-perfectly correlated with
      ``label_num_twin`` — i.e. a numeric target that would otherwise be
      claimed by imputation, scaling, PCA, and correlation removal.
    - ``label_cat``: 4-value categorical — a categorical target that
      would otherwise be claimed by One-Hot encoding.
    - ``miss_num`` / ``miss_cat``: missing data in a non-target column so
      the imputation rules still fire once the target is excluded.
    - ``out_num``: outlier-heavy so RobustScaler still fires.
    - ``corr_a`` / ``corr_b``: a perfectly correlated non-target pair so
      correlation removal still fires.
    - ``color`` (3 uniques) / ``zip_code`` (30 uniques): One-Hot and
      Frequency encoding on non-target columns.
    - ``f0``..``f89``: numeric filler padding the column count to 100.
    """
    names = [
        "label_num",
        "label_num_twin",
        "label_cat",
        "miss_num",
        "miss_cat",
        "out_num",
        "corr_a",
        "corr_b",
        "color",
        "zip_code",
        *[f"f{k}" for k in range(_WIDE_FILLERS)],
    ]
    colors = ["red", "green", "blue"]
    lines = [",".join(names)]
    for i in range(_WIDE_ROWS):
        bell = _BELL[i]
        row = [
            "" if i in _BELL_MISSING_AT else str(bell),
            # Twin: r ≈ 1 against label_num, so the pair only survives
            # correlation removal while label_num is *not* the target.
            f"{bell * 2 + (i % 2) * 0.01:.2f}",
            f"c{i % 4}",
            "" if i % 15 == 0 else str(i % 7),
            "" if i % 15 == 0 else f"m{i % 3}",
            # ~12% of rows are extreme outliers (> the 5% threshold).
            str(5000 if i % 8 == 0 else 50 + (i % 5)),
            str(i % 30),
            str(2 * (i % 30) + 1),
            colors[i % 3],
            f"z{i % 30}",
            # Deterministic, non-constant, roughly uniform filler.
            *[str((i * ((k % 9) + 2)) % 11) for k in range(_WIDE_FILLERS)],
        ]
        lines.append(",".join(row))
    return ("\n".join(lines) + "\n").encode()


def _columns_of(by_rule: dict, rule: str) -> list[str]:
    assert rule in by_rule, f"expected rule {rule!r} in {sorted(by_rule)}"
    return by_rule[rule]["step"]["columns"]


def test_recommendations_endpoint_returns_expected_rules(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_csv(), "recs.csv")

    r = client.get(f"/api/v1/data-sources/{ds_id}/recommendations", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["data_source_id"] == ds_id
    recs = body["recommendations"]
    assert isinstance(recs, list) and recs

    by_rule = {rec["rule"]: rec for rec in recs}

    assert "drop_constant_columns" in by_rule
    assert by_rule["drop_constant_columns"]["step"]["columns"] == ["region"]
    assert "region" in by_rule["drop_constant_columns"]["reasoning"]

    assert "drop_id_like_columns" in by_rule
    assert by_rule["drop_id_like_columns"]["step"]["columns"] == ["customer_id"]

    assert "one_hot_low_cardinality" in by_rule
    assert by_rule["one_hot_low_cardinality"]["step"]["columns"] == ["color"]
    assert by_rule["one_hot_low_cardinality"]["step"]["type"] == "one_hot_encoding"

    assert "frequency_high_cardinality" in by_rule
    assert by_rule["frequency_high_cardinality"]["step"]["columns"] == ["zip_code"]
    assert by_rule["frequency_high_cardinality"]["step"]["type"] == "frequency_encoding"

    assert "robust_scaler_outliers" in by_rule
    assert by_rule["robust_scaler_outliers"]["step"]["columns"] == ["income"]
    assert by_rule["robust_scaler_outliers"]["step"]["type"] == "robust_scaler"
    assert "standard_scaler_normal" not in by_rule

    # Every recommendation has non-empty reasoning and the expected step shape.
    for rec in recs:
        assert rec["reasoning"]
        step = rec["step"]
        assert set(step) == {"id", "type", "columns", "params", "enabled"}
        assert step["enabled"] is True


def test_recommendations_endpoint_excludes_target_column(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_csv(), "recs3.csv")

    # Without target_column: color (low-cardinality categorical) is
    # recommended for One-Hot Encoding as usual.
    r = client.get(f"/api/v1/data-sources/{ds_id}/recommendations", headers=headers)
    assert r.status_code == 200, r.text
    by_rule = {rec["rule"]: rec for rec in r.json()["recommendations"]}
    assert by_rule["one_hot_low_cardinality"]["step"]["columns"] == ["color"]

    # With target_column=color: it must be excluded from the encoding
    # recommendation entirely (it's the label, not a feature).
    r = client.get(
        f"/api/v1/data-sources/{ds_id}/recommendations",
        params={"target_column": "color"},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    by_rule_target = {rec["rule"]: rec for rec in r.json()["recommendations"]}
    assert "one_hot_low_cardinality" not in by_rule_target
    # Everything else (unrelated to the target) is unaffected.
    assert by_rule_target["drop_constant_columns"]["step"]["columns"] == ["region"]
    assert by_rule_target["drop_id_like_columns"]["step"]["columns"] == ["customer_id"]


# ------------------------------------------- server-side target resolution


def test_target_resolved_from_experiment_without_query_param(client: TestClient) -> None:
    """The server knows the target on its own: an Experiment bound to this
    DataSource already records it, so no query param is needed."""
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_csv(), "resolve.csv")
    proj_id = _create_project(client, headers, ws_id, "P")
    _create_experiment(client, headers, proj_id, name="E", target="color", data_source_id=ds_id)

    r = client.get(f"/api/v1/data-sources/{ds_id}/recommendations", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["target_column"] == "color"

    by_rule = {rec["rule"]: rec for rec in body["recommendations"]}
    # ``color`` is the label, so it is no longer One-Hot encoded — and
    # since it was the only low-cardinality categorical, the rule is gone.
    assert "one_hot_low_cardinality" not in by_rule
    # Everything unrelated to the target is untouched.
    assert _columns_of(by_rule, "drop_constant_columns") == ["region"]
    assert _columns_of(by_rule, "drop_id_like_columns") == ["customer_id"]
    assert _columns_of(by_rule, "frequency_high_cardinality") == ["zip_code"]
    assert _columns_of(by_rule, "robust_scaler_outliers") == ["income"]


def test_explicit_target_column_overrides_resolved_target(client: TestClient) -> None:
    """An explicitly-passed ``target_column`` always wins over resolution."""
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_csv(), "override.csv")
    proj_id = _create_project(client, headers, ws_id, "P")
    _create_experiment(client, headers, proj_id, name="E", target="color", data_source_id=ds_id)

    r = client.get(
        f"/api/v1/data-sources/{ds_id}/recommendations",
        params={"target_column": "income"},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["target_column"] == "income"

    by_rule = {rec["rule"]: rec for rec in body["recommendations"]}
    # ``income`` (the caller's target) is excluded from scaling …
    assert "robust_scaler_outliers" not in by_rule
    # … and ``color`` (the recorded one) is back to being a plain feature.
    assert _columns_of(by_rule, "one_hot_low_cardinality") == ["color"]


def test_no_experiment_means_no_resolved_target(client: TestClient) -> None:
    """With nothing recorded, behavior is exactly what it was before."""
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_csv(), "noexp.csv")

    r = client.get(f"/api/v1/data-sources/{ds_id}/recommendations", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["target_column"] is None
    by_rule = {rec["rule"]: rec for rec in body["recommendations"]}
    assert _columns_of(by_rule, "one_hot_low_cardinality") == ["color"]


def test_unsupervised_experiment_leaves_target_unresolved(client: TestClient) -> None:
    """A clustering Experiment has no target — nothing to resolve."""
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_csv(), "unsup.csv")
    proj_id = _create_project(client, headers, ws_id, "P")
    _create_experiment(
        client,
        headers,
        proj_id,
        name="E",
        target=None,
        data_source_id=ds_id,
        task="clustering",
    )

    body = client.get(f"/api/v1/data-sources/{ds_id}/recommendations", headers=headers).json()
    assert body["target_column"] is None
    by_rule = {rec["rule"]: rec for rec in body["recommendations"]}
    assert _columns_of(by_rule, "one_hot_low_cardinality") == ["color"]


def test_conflicting_experiment_targets_use_the_most_recent_one(client: TestClient) -> None:
    """Experiments disagreeing on the label: the most recently updated one is
    used, and the response says which (and what the other candidates were)."""
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_csv(), "conflict.csv")
    proj_id = _create_project(client, headers, ws_id, "P")
    _create_experiment(client, headers, proj_id, name="E1", target="color", data_source_id=ds_id)
    _create_experiment(
        client,
        headers,
        proj_id,
        name="E2",
        target="income",
        data_source_id=ds_id,
        task="regression",
    )

    body = client.get(f"/api/v1/data-sources/{ds_id}/recommendations", headers=headers).json()
    assert body["target_column"] == "income"
    res = body["target_resolution"]
    assert res["source"] == "experiment_latest" and res["experiment_name"] == "E2"
    assert res["candidates"] == ["income", "color"]
    by_rule = {rec["rule"]: rec for rec in body["recommendations"]}
    assert _columns_of(by_rule, "one_hot_low_cardinality") == ["color"]
    assert "robust_scaler_outliers" not in by_rule or "income" not in _columns_of(
        by_rule, "robust_scaler_outliers"
    )
    prof = client.get(f"/api/v1/data-sources/{ds_id}/profile", headers=headers).json()
    assert prof["target"] == "income" and prof["target_resolution"]["source"] == "experiment_latest"


def test_target_of_another_data_source_is_not_borrowed(client: TestClient) -> None:
    """An Experiment on a *different* DataSource must not leak its target."""
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_csv(), "mine.csv")
    other_ds_id = _upload_csv(client, headers, ws_id, _build_csv(), "theirs.csv")
    proj_id = _create_project(client, headers, ws_id, "P")
    _create_experiment(
        client, headers, proj_id, name="E", target="color", data_source_id=other_ds_id
    )

    body = client.get(f"/api/v1/data-sources/{ds_id}/recommendations", headers=headers).json()
    assert body["target_column"] is None
    by_rule = {rec["rule"]: rec for rec in body["recommendations"]}
    assert _columns_of(by_rule, "one_hot_low_cardinality") == ["color"]


def test_resolved_numeric_target_excluded_from_every_rule_family(client: TestClient) -> None:
    """imputation / scaling / PCA / correlation removal all skip the
    server-resolved target, while still firing for real features."""
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_wide_csv(), "wide_num.csv")

    # Baseline: with no target recorded, ``label_num`` is claimed by
    # imputation, scaling, PCA and correlation removal like any feature.
    base = {
        rec["rule"]: rec
        for rec in client.get(
            f"/api/v1/data-sources/{ds_id}/recommendations", headers=headers
        ).json()["recommendations"]
    }
    assert "label_num" in _columns_of(base, "impute_numeric")
    assert "label_num" in _columns_of(base, "standard_scaler_normal")
    assert "label_num" in _columns_of(base, "pca_many_variables")
    assert "label_num" in _columns_of(base, "drop_highly_correlated_columns")

    proj_id = _create_project(client, headers, ws_id, "P")
    _create_experiment(
        client,
        headers,
        proj_id,
        name="E",
        target="label_num",
        data_source_id=ds_id,
        task="regression",
    )

    body = client.get(f"/api/v1/data-sources/{ds_id}/recommendations", headers=headers).json()
    assert body["target_column"] == "label_num"
    by_rule = {rec["rule"]: rec for rec in body["recommendations"]}

    # Imputation — still fires for the non-target column with gaps.
    assert "label_num" not in _columns_of(by_rule, "impute_numeric")
    assert "miss_num" in _columns_of(by_rule, "impute_numeric")
    assert "miss_cat" in _columns_of(by_rule, "impute_categorical")
    # Scaling — both scaler rules still fire for real features.
    assert "label_num" not in _columns_of(by_rule, "standard_scaler_normal")
    assert "label_num" not in _columns_of(by_rule, "robust_scaler_outliers")
    assert "out_num" in _columns_of(by_rule, "robust_scaler_outliers")
    # Dimensionality reduction.
    assert "label_num" not in _columns_of(by_rule, "pca_many_variables")
    assert "corr_a" in _columns_of(by_rule, "pca_many_variables")
    # Correlation removal — the ``label_num``/``label_num_twin`` pair is
    # skipped outright; the non-target pair survives.
    corr_cols = _columns_of(by_rule, "drop_highly_correlated_columns")
    assert "label_num" not in corr_cols
    assert "label_num_twin" not in corr_cols
    assert {"corr_a", "corr_b"} <= set(corr_cols)
    # Encoding is unaffected by a numeric target.
    assert "color" in _columns_of(by_rule, "one_hot_low_cardinality")
    assert "zip_code" in _columns_of(by_rule, "frequency_high_cardinality")

    # Blanket: the target appears in no recommended step whatsoever.
    for rec in body["recommendations"]:
        assert "label_num" not in rec["step"]["columns"], rec["rule"]


def test_resolved_categorical_target_excluded_from_encoding_rules(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_wide_csv(), "wide_cat.csv")

    base = {
        rec["rule"]: rec
        for rec in client.get(
            f"/api/v1/data-sources/{ds_id}/recommendations", headers=headers
        ).json()["recommendations"]
    }
    assert "label_cat" in _columns_of(base, "one_hot_low_cardinality")

    proj_id = _create_project(client, headers, ws_id, "P")
    _create_experiment(client, headers, proj_id, name="E", target="label_cat", data_source_id=ds_id)

    body = client.get(f"/api/v1/data-sources/{ds_id}/recommendations", headers=headers).json()
    assert body["target_column"] == "label_cat"
    by_rule = {rec["rule"]: rec for rec in body["recommendations"]}

    one_hot = _columns_of(by_rule, "one_hot_low_cardinality")
    assert "label_cat" not in one_hot
    assert "color" in one_hot
    assert "zip_code" in _columns_of(by_rule, "frequency_high_cardinality")

    for rec in body["recommendations"]:
        assert "label_cat" not in rec["step"]["columns"], rec["rule"]


def test_recommendations_404_for_unknown_data_source(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    r = client.get(
        "/api/v1/data-sources/00000000-0000-0000-0000-000000000000/recommendations",
        headers=headers,
    )
    assert r.status_code == 404


def test_recommendations_requires_auth(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_csv(), "recs2.csv")

    # No Authorization header at all must be rejected before ever reaching
    # the recommendation logic — same auth dependency as every other
    # data-sources route.
    r = client.get(f"/api/v1/data-sources/{ds_id}/recommendations")
    assert r.status_code in (401, 403)
