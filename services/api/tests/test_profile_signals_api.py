"""End-to-end proof that the deterministic profile signals actually fire.

Builds genuine CSV bytes with a column engineered to leak the target,
pushes them through the real upload route and reads the real profile
route, so the numbers come from real pandas dtypes rather than a
hand-written fixture dict. Same pattern as
``test_recommendations_api.py:88-124``, and for the same reason: a
leakage check that cannot be shown firing is the dead code this work
exists to replace.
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


class _Lcg:
    """Reproducible pseudo-random source — no numpy seed, no test flake.

    A plain modular LCG rather than ``random``/``numpy`` so the CSV bytes
    are byte-identical on every machine and Python version, which is what
    makes the asserted warning *text* stable.
    """

    def __init__(self, seed: int = 12345) -> None:
        self.state = seed

    def next(self) -> int:
        self.state = (self.state * 1103515245 + 12345) % 2147483648
        return self.state


_N_ROWS = 200


def _build_leaky_csv() -> bytes:
    """A churn CSV where one column is a re-encoding of the label.

    - ``churn``: the target. ~1 row in 5, so the classes come out near
      4:1 and the class-balance rule has something to say.
    - ``refund_amount``: **the engineered leak** — ~900 when the customer
      churned and ~0 when they did not, i.e. a refund that is only ever
      issued *after* the outcome it is being used to predict. Pearson r
      against ``churn`` is ≈ 1.0.
    - ``tenure_months`` / ``monthly_charge``: drawn independently of the
      label, so they must *not* be flagged.
    - ``tenure_months_copy``: byte-identical to ``tenure_months`` — the
      duplicate-column case ``df.duplicated()`` (duplicate *rows*) has
      never caught.
    - ``plan_currency``: constant.
    """
    rng = _Lcg()
    header = (
        "churn,refund_amount,tenure_months,tenure_months_copy,monthly_charge,region,plan_currency"
    )
    lines = [header]
    regions = ["north", "south", "east", "west"]
    for _ in range(_N_ROWS):
        churn = 1 if rng.next() % 5 == 0 else 0
        tenure = rng.next() % 60 + 1
        monthly = 20 + rng.next() % 80
        refund = (900 if churn else 0) + rng.next() % 7
        region = regions[rng.next() % 4]
        lines.append(f"{churn},{refund},{tenure},{tenure},{monthly},{region},USD")
    return ("\n".join(lines) + "\n").encode()


def _profile(client: TestClient, headers: dict, ds_id: str, **params) -> dict:
    r = client.get(
        f"/api/v1/data-sources/{ds_id}/profile",
        headers=headers,
        params=params or None,
    )
    assert r.status_code == 200, r.text
    return r.json()


def _by_kind(body: dict, kind: str) -> list[dict]:
    return [w for w in body["warnings"] if w["kind"] == kind]


# ─────────────────────────────────────────────────── leakage fires


def test_leakage_warning_fires_on_engineered_leak(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_leaky_csv(), "churn.csv")

    body = _profile(client, headers, ds_id, target_column="churn")

    leaks = _by_kind(body, "possible_leakage")
    assert leaks, "the engineered leak must produce a warning"
    columns = {w["column"] for w in leaks}
    assert "refund_amount" in columns
    # Independent features must not be dragged in with it.
    assert "tenure_months" not in columns
    assert "monthly_charge" not in columns

    leak = next(w for w in leaks if w["column"] == "refund_amount")
    assert leak["severity"] == "error"
    # The message must name the column, the statistic and the number.
    assert "refund_amount" in leak["message"]
    assert "churn" in leak["message"]
    assert "Pearson" in leak["message"]

    assert body["leakage"]["target"] == "churn"
    assert body["leakage"]["flagged"] == ["refund_amount"]
    top = body["leakage"]["scores"][0]
    assert top["column"] == "refund_amount"
    assert top["strength"] > 0.95


def test_no_leakage_warning_without_a_target(client: TestClient) -> None:
    """Same bytes, no target — the profiler must not invent one."""
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_leaky_csv(), "churn.csv")

    body = _profile(client, headers, ds_id)

    assert body["target"] is None
    assert _by_kind(body, "possible_leakage") == []
    assert body["class_balance"] is None
    assert body["leakage"]["scores"] == []
    assert body["suggested_task"]["task"] == "clustering"


def test_target_resolves_from_an_existing_experiment(client: TestClient) -> None:
    """No query param: the label comes from the Experiment bound to the source.

    This is the reuse of ``recommendations._resolve_target_column``; the
    profile must never infer a target from a column *name*.
    """
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_leaky_csv(), "churn.csv")

    project_id = client.post(
        f"/api/v1/workspaces/{ws_id}/projects",
        json={"name": "p"},
        headers=headers,
    ).json()["id"]
    r = client.post(
        f"/api/v1/projects/{project_id}/experiments",
        json={
            "name": "e",
            "task": "classification",
            "target": "churn",
            "data_source_id": ds_id,
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text

    body = _profile(client, headers, ds_id)
    assert body["target"] == "churn"
    assert "refund_amount" in {w["column"] for w in _by_kind(body, "possible_leakage")}


# ───────────────────────────────────────── the other missing signals


def test_duplicate_columns_class_balance_and_quality(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_leaky_csv(), "churn.csv")

    body = _profile(client, headers, ds_id, target_column="churn")

    # 8 — duplicate *columns* (df.duplicated() only ever saw rows).
    assert body["duplicate_columns"] == [["tenure_months", "tenure_months_copy"]]
    dupes = _by_kind(body, "duplicate_columns")
    assert len(dupes) == 1
    assert "tenure_months_copy" in dupes[0]["message"]

    # 12 — class balance, with the ratio named in the message.
    balance = body["class_balance"]
    assert balance is not None
    assert balance["target"] == "churn"
    assert balance["n_classes"] == 2
    assert balance["imbalance_ratio"] > 1.0
    imbalance = _by_kind(body, "class_imbalance")
    assert len(imbalance) == 1
    assert f"{balance['imbalance_ratio']:.1f}:1" in imbalance[0]["message"]

    # 10 — the correlation matrix is now thresholded, not just emitted.
    high_corr = _by_kind(body, "high_correlation")
    assert {w["column"] for w in high_corr} == {"tenure_months"}
    assert "Pearson r=1.000" in high_corr[0]["message"]

    # 13 — a quality score that can be taken apart.
    quality = body["quality"]
    assert 0.0 <= quality["score"] <= 100.0
    assert quality["grade"] in {"A", "B", "C", "D", "F"}
    names = {c["name"] for c in quality["components"]}
    assert {"missing", "leakage", "class_balance", "duplicate_columns"} <= names
    assert quality["applicable_weight"] == sum(c["weight"] for c in quality["components"])
    # The leakage component must be the one carrying a full penalty here.
    leak_component = next(c for c in quality["components"] if c["name"] == "leakage")
    assert leak_component["penalty"] == 1.0


def test_quality_drops_target_only_components_without_a_target(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_leaky_csv(), "churn.csv")

    body = _profile(client, headers, ds_id)
    names = {c["name"] for c in body["quality"]["components"]}
    assert "leakage" not in names, "no target means no leakage evidence, not a clean bill"
    assert "class_balance" not in names


def test_outlier_warning_is_raised_not_buried(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    # ~12% of rows sit far outside 1.5×IQR — above the engine's 5% bar.
    rows = ["income"] + [str(5000 if i % 8 == 0 else 50 + i % 5) for i in range(40)]
    ds_id = _upload_csv(client, headers, ws_id, ("\n".join(rows) + "\n").encode(), "income.csv")

    body = _profile(client, headers, ds_id)
    outliers = _by_kind(body, "outliers")
    assert [w["column"] for w in outliers] == ["income"]
    assert "1.5×IQR" in outliers[0]["message"]


# ────────────────────────────────────────────── suggested task (§2)


@pytest.mark.parametrize(
    ("csv", "target", "expected", "needle"),
    [
        (
            b"churn,amount\nyes,1\nno,2\nyes,3\nno,4\nyes,5\n",
            "churn",
            "classification",
            "2 distinct values",
        ),
        (
            b"grade,amount\n1,1.5\n0,2.5\n1,3.5\n0,4.5\n1,5.5\n",
            "grade",
            "classification",
            "whole-number",
        ),
        (
            b"price,amount\n1.5,1\n2.25,2\n3.75,3\n4.5,4\n5.125,5\n",
            "price",
            "regression",
            "continuous quantity",
        ),
    ],
)
def test_suggested_task_rules(
    client: TestClient, csv: bytes, target: str, expected: str, needle: str
) -> None:
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, csv, f"{target}.csv")

    body = _profile(client, headers, ds_id, target_column=target)
    suggestion = body["suggested_task"]
    assert suggestion["task"] == expected
    assert suggestion["target"] == target
    assert needle in suggestion["reason"]
    assert target in suggestion["reason"]


def test_suggested_task_time_series(client: TestClient) -> None:
    csv = b"ds,sales\n2024-01-01,10.5\n2024-01-02,11.25\n2024-01-03,9.75\n2024-01-04,12.0\n"
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, csv, "sales.csv")

    body = _profile(client, headers, ds_id, target_column="sales")
    assert body["suggested_task"]["task"] == "time_series"
    assert "ds" in body["suggested_task"]["reason"]


def test_profile_cache_is_keyed_on_the_target(client: TestClient) -> None:
    """A no-target profile must not be served to a caller that named one."""
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_leaky_csv(), "churn.csv")

    first = _profile(client, headers, ds_id)
    assert first["target"] is None
    second = _profile(client, headers, ds_id, target_column="churn")
    assert second["target"] == "churn"
    assert second["leakage"]["flagged"] == ["refund_amount"]
    # …and back again: the cache holds one entry per source, so each change
    # of target recomputes rather than serving the previous target's payload.
    assert _profile(client, headers, ds_id)["target"] is None


def _messy_csv() -> bytes:
    """Columns that raise most kinds of warning, plus repeated rows."""
    lcg = _Lcg()
    rows = ["row_id,gap,flat,code,a,b,twin,spread,y"]
    for i in range(300):
        a = lcg.next() % 1000
        y = 1 if i % 100 == 0 else 0
        gap = "" if i % 4 else str(lcg.next() % 50)
        spread = 100000 if i % 60 == 0 else lcg.next() % 10
        rows.append(f"{i},{gap},7,code-{i % 180},{a},{a * 2 + 1},{a},{spread},{y}")
    rows += rows[1:4]
    return ("\n".join(rows) + "\n").encode()


@pytest.mark.parametrize("lang", ["en", "es"])
def test_every_warning_the_server_sends_has_a_sentence(client: TestClient, lang: str) -> None:
    """The Data page and the pipeline's Data step show warnings by kind + params."""
    import json
    import re
    from pathlib import Path

    locales = Path(__file__).resolve().parents[3] / "apps" / "web" / "src" / "i18n" / "locales"
    texts = json.loads((locales / lang / "data.json").read_text(encoding="utf8"))["warningText"]
    tok = _bootstrap(client)
    h = _headers(tok)
    ws = client.get("/api/v1/workspaces", headers=h).json()[0]["id"]
    seen: dict[str, dict] = {}
    for name, csv_bytes, target in (
        ("messy.csv", _messy_csv(), "y"),
        ("leaky.csv", _build_leaky_csv(), "churn"),
    ):
        ds = _upload_csv(client, h, ws, csv_bytes, name)
        for w in _profile(client, h, ds, target_column=target)["warnings"]:
            seen[w["kind"]] = w
    # The common ones really fire, so the loop below checks real output.
    assert {"missing", "constant", "possible_leakage"} <= set(seen), sorted(seen)
    for kind, w in seen.items():
        key = re.sub(r"_([a-z])", lambda m: m[1].upper(), kind)
        if kind == "possible_leakage":
            key = f"possibleLeakage_{w['params']['verdict']}"
        variants = [texts[k] for k in (key, f"{key}_one", f"{key}_other") if k in texts]
        assert variants, f"{lang}: no text for {kind}"
        sent = set(w["params"]) | {"measure"}
        for text in variants:
            assert set(re.findall(r"{{(\w+)", text)) <= sent, (kind, text, w["params"])
