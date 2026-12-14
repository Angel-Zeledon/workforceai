# Testing

## The two suites, and the install each one needs

The monorepo has two Python suites. They are run with different commands
and they do **not** share an install scope:

| Suite | Command | Install it needs |
|---|---|---|
| Engine (`pycaret`) | `uv run pytest packages/engine/tests/ -q` | `uv sync --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras --no-extra text` |
| Backend (`pycaret-server`) | `uv run --package pycaret-server pytest services/api/tests/ -q` | `uv sync --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras --no-extra text` |

**Install everything before you measure anything:**

```bash
uv sync --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras --no-extra text
```

The `--no-extra` flags leave out the deep-learning (`deep`, `deep-torch`,
`deep-keras`) and `text` extras: CPU torch, TensorFlow and
sentence-transformers add 1-2 GB, and CI skips them too. Their real-model
tests are opt-in (`PYCARET_RUN_DEEP_TESTS=1`, `PYCARET_RUN_TEXT_MODEL_TESTS=1`)
and skip without the frameworks. To work on them, add `--extra deep-torch`,
`--extra deep-keras` or `--extra text` to a normal sync.

`--all-packages` is the part people miss. Without it `uv` syncs one
workspace member, and the backend suite silently reports a pile of skips
for connectors that are perfectly healthy — just not installed. This is
also exactly what CI runs (`.github/workflows/ci.yml`), so it is the
number a green build has to match.

### Expected engine baseline (2026-08-09, Windows 11 / Python 3.12)

`uv run pytest packages/engine/tests/ -q` → **419 passed, 1 skipped, 0
failed** (420 collected, ~13 min). The one skip is a test that is only
meaningful when `shap` is *missing*, so it skips on a full install by
design.

### Expected backend baseline (2026-08-09, Windows 11 / Python 3.12)

| Install | Collected | Result |
|---|---|---|
| `uv sync --all-packages --all-extras` | 298 | **297 passed, 1 skipped, 0 failed** |
| Core only (`uv run --package pycaret-server …` on a fresh venv) | 289 | **277 passed, 12 skipped, 0 failed** |

The two totals differ because two whole modules
(`test_data_sources_uploads_api.py`, `test_datasource_driver_excel_parquet.py`)
guard at module level and don't collect at all without `openpyxl`/`pyarrow`.

**Zero failures either way.** A `failed` in the backend suite is a real
regression — it is never "you forgot an extra". If you see
`ModuleNotFoundError` reported as a *failure* rather than a skip, that is
a bug in the test, not in your environment: guard it (see below).

### Run them in parallel — it is roughly 3× faster

`pytest-xdist` is already in the `test` dependency group. Serially each
full suite takes ~18–20 min on a developer laptop, which is long enough
that people stop running them. With `-n auto`:

```bash
uv run pytest packages/engine/tests/ -q -n auto                  # ~7 min
uv run --package pycaret-server pytest services/api/tests/ -q \
    -n auto -p no:cacheprovider                                  # ~6.5 min
```

Both suites are xdist-safe and produce the counts above unchanged
(verified 2026-08-09 on the merge of that day's six branches). Pass
`-p no:cacheprovider` when running two suites concurrently so they don't
contend on `.pytest_cache`.

The one remaining skip on a full install is the docker-backed notebook
smoke test, which needs `PYCARET_NB_DOCKER_SMOKE=1` and a running Docker
daemon. The 12 skips on a core-only install are that one plus, one per
optional extra:
`openpyxl` (`excel`, ×2 files), `google-cloud-bigquery` (`bigquery`, ×2),
`pyodbc` (`sqlserver`), `pymysql` (`mysql`), `oracledb` (`oracle`),
`psycopg` (`postgres`, ×2 — Redshift reuses it),
`snowflake-connector-python` (`snowflake`), `skl2onnx` (`export`).

All of those extras — including `pyodbc` and `oracledb` — **do install on
Windows from wheels**; neither needs a system driver to be *imported*.
`pyodbc` only needs the "ODBC Driver 18 for SQL Server" system package to
actually *connect* to a server, which no test in this repo does.

### Tests that need an optional extra

Guard them so a missing extra reports as a **skip**, never a failure.
Follow whichever scope is narrower:

```python
# Whole module needs it (test_datasource_driver_excel_parquet.py):
openpyxl = pytest.importorskip("openpyxl")

# Only one test in the file needs it (test_datasource_driver_mysql.py):
def test_real_dialect_parses_the_url():
    pytest.importorskip("pymysql")
    ...
```

Prefer the per-test form when the rest of the file runs fine without the
extra — a module-level guard throws away that coverage too.

Note that "the driver module lazy-imports its DBAPI" is *not* enough on
its own: `sqlalchemy.create_engine("mysql+pymysql://…")` imports the DBAPI
while resolving the dialect, and a driver helper that imports its client
before validating its config will raise `ModuleNotFoundError` in place of
the `DatasourceDriverError` the test asserts. Those are the two shapes
that need guarding.

Anything imported *unconditionally* by shipped code is a different
problem: it is a missing declaration in `pyproject.toml`, and the fix is
to declare it (with a `docs/revamp/DECISIONS.md` entry), not to skip the
test.

## Test layout

```
tests/
├── conftest.py                  <- minimal (no implicit-state fixtures)
├── test_core_architecture.py    <- fast unit tests for pycaret.core / pycaret.api / pycaret.logging
├── test_e2e_oop.py              <- end-to-end smoke tests, one per task
├── test_datasets.py             <- dataset loaders
└── test_models.py               <- model-registry equality (OOP)
```

All tests run under the OOP API. There is no longer a test file per functional-API module — the 41 3.x test files that coupled to the module-level functional API were deleted in the 4.0 revamp (see session 3 in `docs/revamp/release_notes_pycaret4.md`).

## Run

```bash
# Fast — unit + cheap integration:
uv run pytest tests/test_core_architecture.py tests/test_datasets.py -q    # ~5s

# Full e2e (slow — actually trains models):
uv run pytest tests/ -q                                                    # ~2m

# Single test:
uv run pytest tests/test_e2e_oop.py::test_classification_e2e_oop -v

# Skip the slow end-to-end tests:
uv run pytest tests/ -q -m "not slow"
```

## Markers

| Marker | Meaning |
|---|---|
| `slow` | Tests that train real models; skipped with `-m "not slow"` |
| `plotting` | Plot rendering tests (currently minimal; expands in Phase 3) |

Markers are declared in `pyproject.toml` → `[tool.pytest.ini_options]` → `markers`.

## Writing a new test

### Unit test (fast)

Add to `tests/test_core_architecture.py`. Don't train models here — test data structures, enums, dataclass round-trips, factory functions.

```python
def test_my_new_dataclass_json_roundtrip():
    from pycaret.core.results import CompareResult
    # ... construct with dummy fields, assert to_dict() works
```

### End-to-end test (slow)

Add to `tests/test_e2e_oop.py`. Use `@pytest.mark.slow`. One dataset per task, kept small.

```python
@pytest.mark.slow
def test_my_new_verb_e2e():
    from pycaret.datasets import get_data
    from pycaret.tasks import ClassificationExperiment

    exp = ClassificationExperiment(target="y").fit(get_data("juice"))
    result = exp.my_new_verb(...)
    assert result.pipeline is not None
```

### Do NOT write

- Tests that exercise the 3.x functional API (`pycaret.classification.setup(...)`). It's gone.
- Tests that depend on module-level mutable state (`_CURRENT_EXPERIMENT`). It's gone.
- Tests that exercise killed dependencies (mlflow, boto3, yellowbrick, etc.). See `KILL_LIST.md`.

## CI matrix

CI runs on every push + PR:

- Ubuntu + Windows
- Python 3.11 + 3.12 + 3.13
- `uv sync --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras --no-extra text` + `uv run pytest tests/ -m "not slow"` + `uv run pytest tests/ -m "slow"`

The slow suite is gated on nightly / main-branch pushes in the future; PR checks currently run both.

## Coverage

```bash
uv run pytest --cov=pycaret --cov-report=term-missing tests/
```

`pytest-cov` is in the `test` extra.

## What to do when a test fails

1. **Reproduce locally.** `uv run pytest path/to/test_x.py::test_fn -v`.
2. **Check if it's environmental.** Re-run `uv sync --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras --no-extra text` to be sure the lockfile is current.
3. **Read the failure cluster taxonomy** in `docs/revamp/thinking/phase0_failure_landscape.md` — most test failures on this codebase fall into one of 5 root-cause buckets with known fixes.
4. **If it's a regression from your change**, fix it; if it's pre-existing, file an issue with the label `bug` and reference the test path.
