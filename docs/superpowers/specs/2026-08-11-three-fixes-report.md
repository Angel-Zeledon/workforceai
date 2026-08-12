# Three fixes — CI migrations, core-only install, sample-dataset deletion

Branch: `fix/ci-migrations-sample-deletion` (off `main` @ `d2517852`).
Never pushed. Three commits, one per fix.

| Fix | Commit | Subject |
|---|---|---|
| 1 | `a5a6b65d` | `ci: run the alembic chain both directions against real PostgreSQL` |
| 2 | `dd134efc` | `test(api): drop the psycopg dependency from the /readyz failure fixture` |
| 3 | `1c2105d5` | `fix(data-sources): never unlink a file outside the artifact root` |

One unrelated commit landed on the branch between fixes 2 and 3 —
`5b016f1b docs(specs): PORPUSE.md product gap analysis and implementation
plan`, 1396 lines, `docs/superpowers/specs/` only. That is the concurrent
read-only product-analysis agent committing its output; HEAD happened to be
my branch at the time. It touches none of my files.

---

## Fix 1 — CI runs the migration chain against real PostgreSQL

### What changed

`.github/workflows/test.yml`: new `migrations` job, ubuntu-only, Python 3.13
only, with a `postgres:16` service container. Added to `ci-status`'s `needs`
so branch protection gates on it. Existing conventions reused verbatim —
`actions/checkout@v4`, `astral-sh/setup-uv@v5` with `enable-cache: true`,
`uv sync --all-packages --all-extras`, `defaults.run.shell: bash`.

The chain runs in **both directions**:

1. `uv run --package pycaret-server pycaret-server migrate` (upgrade head)
2. `uv run --package pycaret-server alembic downgrade base`
   (`working-directory: services/api` — the CLI exposes only `upgrade`, and
   `script_location` in `alembic.ini` is resolved relative to CWD)
3. assert `public` holds exactly `['alembic_version']`
4. `pycaret-server migrate` again (upgrade head)
5. assert `alembic_version` has exactly one row with a non-empty
   `version_num`, and `public` holds at least 40 tables

Step 3 exists because a `downgrade()` body that silently no-ops otherwise
surfaces two steps later as a confusing `CREATE TABLE ... already exists`;
asserting at the bottom of the round-trip names the failure where it happens.

The assertions run through `uv run … python - <<'PY'` with SQLAlchemy rather
than `psql`, so the job depends on nothing beyond the synced environment.

### Exact-count vs. non-zero: I chose a floor (>= 40), and print the real count

41 tables in `public` at head, verified below (40 application tables +
`alembic_version`). I did **not** assert `== 41`.

The failure this job exists to catch is *"the chain did not build a schema on
PostgreSQL"* — a defect that manifests as an exception or an empty database,
not as an off-by-one in the table inventory. An equality assertion adds no
power against that failure while adding a guaranteed false positive on every
future PR that legitimately adds a table: the author's unrelated change goes
red, they edit a magic number in a CI file, and the number's authority erodes
until someone deletes the check. A bare "non-zero" is too weak in the other
direction — `alembic_version` alone is non-zero, so a chain that stamped a
revision without creating anything would pass.

A floor of 40 rejects both failure modes and survives growth. The count is
printed unconditionally (`public tables=41 alembic_version rows=1
head=a8b9c0d1e2f3`), so drift stays visible in the log even when it does not
fail the build. `alembic_version`'s single-row assertion *is* an equality —
there the exact value is the invariant, not an inventory.

### Verification

Cannot run GitHub Actions locally, so I extracted the job's literal `run:`
strings from the committed YAML and executed them against a throwaway
container, in order, with `PYCARET_DATABASE_URL` repointed at it. Container:

```
docker run -d --name pg-ci-probe -e POSTGRES_PASSWORD=probe \
  -e POSTGRES_USER=pycaret -e POSTGRES_DB=pycaret -p 55432:5432 postgres:16-alpine
```

The schema was dropped and recreated first (`drop schema public cascade;
create schema public;` — which reported `drop cascades to 41 other objects`,
independently confirming the count) so the run started from empty.

Real output, all five steps:

```
=== STEP: alembic upgrade head (first pass)  (cwd=.)
--- command ---
uv run --package pycaret-server pycaret-server migrate
--- output ---
migrated postgresql+psycopg://pycaret:probe@127.0.0.1:55432/pycaret to revision head

=== STEP: alembic downgrade base  (cwd=services/api)
--- command ---
uv run --package pycaret-server alembic downgrade base
--- output ---

=== STEP: assert downgrade really emptied the schema  (cwd=.)
--- output ---
after downgrade base, public holds: ['alembic_version']

=== STEP: alembic upgrade head (second pass)  (cwd=.)
--- output ---
migrated postgresql+psycopg://pycaret:probe@127.0.0.1:55432/pycaret to revision head

=== STEP: assert the schema actually arrived  (cwd=.)
--- output ---
public tables=41  alembic_version rows=1  head=a8b9c0d1e2f3

=== all steps passed
```

Teeth check — the downgrade assertion run against a schema left at head:

```
after downgrade base, public holds: ['alembic_version', 'alert_rules', 'analyses', ... 'workspaces']
Traceback (most recent call last):
  File "<stdin>", line 16, in <module>
AssertionError: downgrade left tables behind: ['alembic_version', 'alert_rules', ...]
EXIT=1
```

YAML parses (`yaml.safe_load`):

```
jobs: ['lint', 'test', 'migrations', 'ui', 'notebooks', 'ci-status']
name: Alembic round-trip (PostgreSQL 16)
services: postgres -> image postgres:16, ports ['5432:5432'],
          options --health-cmd "pg_isready -U pycaret -d pycaret" --health-interval 5s
                  --health-timeout 5s --health-retries 20
steps: ['actions/checkout@v4', 'astral-sh/setup-uv@v5',
        'uv sync (all workspace packages + all extras)',
        'alembic upgrade head (first pass)', 'alembic downgrade base',
        'assert downgrade really emptied the schema',
        'alembic upgrade head (second pass)', 'assert the schema actually arrived']
ci-status needs: ['lint', 'test', 'migrations', 'ui']
```

Container removed: `docker rm -f pg-ci-probe` → `pg-ci-probe`, and
`docker ps -a --filter name=pg-ci-probe` returns nothing.

### Residual

The job assumes the runner can reach the service container on
`localhost:5432`, which is the standard GitHub-hosted-runner arrangement; it
would need `--network` handling if the job were ever moved into a container
itself. Local verification used port 55432 to avoid colliding with the
developer's own Postgres — the only difference from the committed YAML.

---

## Fix 2 — zero-failure core-only install restored

### What changed

`services/api/tests/test_api.py`. `_broken_engine()` spelled its unreachable
database `postgresql+psycopg://nobody@127.0.0.1:1/none`. SQLAlchemy imports
the DBAPI eagerly inside `create_engine`, so that line pulls in `psycopg` —
which ships in the optional `postgres` extra. On a core-only install the two
`/readyz` tests therefore errored, breaking the invariant
`docs/for_developers/TESTING.md` records (277 passed / 12 skipped / 0 failed),
whose entire value is that a `failed` always means a real regression. CI syncs
`--all-extras`, so CI was structurally unable to notice.

Neither test is about Postgres; both need a `connect()` that raises at the
driver. The engine is now:

```python
unopenable = Path(tempfile.gettempdir()).as_posix()
return create_engine(f"sqlite:///{unopenable}")
```

Pointing SQLite at the temp *directory* as its database file fails on every
platform with the stdlib `sqlite3` driver, and — unlike a made-up path —
does not depend on some location happening not to exist. Return type
annotated `-> Engine`; the docstring says what it stands in for and why the
spelling changed.

### Verification, both directions

**(a) Still passes here (all-extras env):**

```
$ uv run --package pycaret-server pytest services/api/tests/test_api.py -q -k "healthz or readyz"
4 passed, 13 deselected, 3 warnings in 75.31s
```

**(b) No longer imports `psycopg`** — checked by simulating a core-only
install rather than by reading the code. I wrote a pytest plugin
(scratchpad, not committed) that installs a `sys.meta_path` finder raising
`ModuleNotFoundError` for `psycopg` / `psycopg2` / `psycopg_binary`, and ran
the tests under it:

```
$ PYTHONPATH=<scratchpad> uv run --package pycaret-server pytest \
    services/api/tests/test_api.py -q -p blockpsycopg -k "healthz or readyz"
4 passed, 13 deselected, 3 warnings in 26.07s
```

The blocker has teeth — pointed at the **old** URL it reproduces exactly the
core-only failure:

```
File ".venv/Lib/site-packages/sqlalchemy/dialects/postgresql/psycopg.py", line 494, in import_dbapi
    import psycopg
ModuleNotFoundError: No module named 'psycopg' (blocked: core-only sim)
```

And the new engine's failure mode, with the blocker active:

```
'sqlite:///C:/Users/Jahir/AppData/Local/Temp'
  -> OperationalError: (sqlite3.OperationalError) unable to open database file
psycopg imported: False
```

So the failure `/readyz` sees is still a driver-level connect failure, and
the optional extra is genuinely out of the path.

---

## Fix 3 — deleting a sample DataSource no longer destroys the shipped dataset

### The bug

`api/sample_data.py` registers each bundled CSV as `kind="csv_upload"` with
`config['path']` set to the file's in-image path under `/app/datasets`.
`DELETE /data-sources/{id}` called `delete_upload(ds.config)`, which resolved
that path via `local_file()` and unlinked it. One user tidying their own
workspace deleted the sample for the whole deployment — every other user, and
every future user, silently.

### Discriminator: containment, not URI shape

I investigated both candidates before choosing.

**"Has a scheme" does not work**, and the reason is the legacy rows. After
this branch's upload change new uploads carry `file://` or `s3://`, but
pre-Phase-2 uploads recorded a bare absolute path — I confirmed this at
`git show 7b3c448b:services/api/pycaret_server/api/data_sources.py`, which
writes `"path": str(target.resolve())` into
`uploads_dir = settings.artifact_dir / "data-sources"`. A bundled sample
records a bare absolute path too. The two are spelled identically, so the
switch has no correct setting:

- treat bare-path as *not ours* → samples are safe, but **every legacy upload
  becomes undeletable-but-orphaned**: the row goes, the bytes stay on the
  volume forever with nothing left to find them by;
- treat bare-path as *ours* → legacy uploads are cleaned up, and **the samples
  keep dying**, i.e. the bug is not fixed.

**Containment does work**, because location genuinely separates the two
populations. Everything this deployment writes goes through
`LocalFsObjectStore`, which is rooted at `settings.artifact_dir`; legacy
uploads landed under `artifact_dir/data-sources/` as shown above; and
`/app/datasets` is never under the artifact root. So legacy uploads stay
deletable, samples become safe, and — the part that made me prefer it — the
rule stays correct for any future file that arrives by a route nobody has
thought of yet, because it asks "did we create this?" instead of "does this
string look a particular way?".

### What changed

`services/api/pycaret_server/datasources/uploads.py`:

- `_artifact_root()` — resolved `settings.artifact_dir`, or `None`.
- `owned_by_this_deployment(p)` — `p.resolve().relative_to(root)`, catching
  `ValueError` (not under root, or a different Windows drive) and `OSError`.
  Fails **closed**: if settings cannot be read, the answer is "not ours" and
  nothing is unlinked.
- `delete_upload()` only unlinks when `owned_by_this_deployment()` is true,
  and returns without falling through to the object store otherwise —
  falling through would matter, since `LocalFsObjectStore._path_for_uri`
  accepts a bare absolute path and would have unlinked the sample anyway.
- Module docstring notes the deliberate asymmetry: this module reads a file
  from anywhere it can find one, but deletes only inside the artifact root.

`api/data_sources.py`: comment at the delete site explaining the guard and
that the row is removed regardless.

**The DataSource row still gets deleted.** `delete_data_source` already
deletes it unconditionally after calling `delete_upload`; only the file
removal is suppressed, so a user can still remove a sample from their
workspace. That is asserted directly (`GET` → 404 after the `DELETE`).

The blast radius stayed small — one function, one call site, no changes to
readers. Nothing sprawled.

### Tests

Four new tests in `services/api/tests/test_upload_object_store.py`, which
already owned this area:

- `test_deleting_a_sample_data_source_keeps_the_bundled_csv` — registers via
  the real `POST /data-sources/from-sample` route, deletes, asserts 204, row
  is 404, and the CSV is still there byte-for-byte.
- `test_deleting_a_real_upload_removes_both_row_and_file` — the behaviour the
  guard must not cost us.
- `test_legacy_bare_path_under_the_artifact_root_is_still_deleted` — pins the
  discriminator: a bare path is not the signal, location is.
- `test_delete_upload_leaves_files_outside_the_artifact_root_alone` — the
  guard itself, for both the bare-path and `file://` spellings.

The sample test builds a throwaway datasets tree in `tmp_path` and points
`PYCARET_SAMPLE_DATASETS_DIR` at it (clearing `_read_catalog`'s `lru_cache`
around the test). A test for a file-deletion bug must not be able to delete a
shipped dataset while proving the point.

```
$ uv run --package pycaret-server pytest services/api/tests/test_upload_object_store.py -q
13 passed, 31 warnings in 51.20s
```

Teeth check — with `owned_by_this_deployment` temporarily forced to `True`,
the two guard tests fail on exactly the right assertion (patch reverted, LF
line endings restored, `grep` confirms no residue):

```
E  AssertionError: assert False
E   +  where False = is_file()
E   +    where is_file = WindowsPath('.../bundled-datasets/tinysample.csv').is_file
FAILED test_deleting_a_sample_data_source_keeps_the_bundled_csv
FAILED test_delete_upload_leaves_files_outside_the_artifact_root_alone
2 failed, 11 deselected
```

### Residual

Bundled samples still record a bare in-image path, so on a MinIO deploy they
remain the one upload-kind that reads off local disk (unchanged, and
documented in the module docstring). Legacy upload rows whose files were
moved outside the artifact root by an operator would now be left on disk when
their row is deleted — that is the fail-closed direction, and an orphaned
file is recoverable where a destroyed shared dataset is not.

---

## Global checks

```
$ uv run ruff check . && uv run ruff format --check .
All checks passed!
289 files already formatted
```

Suite (`-n auto`, engine + server):

```
$ uv run --package pycaret-server pytest packages/engine/tests services/api/tests -q -n auto
1 failed, 767 passed, 2 skipped, 1974 warnings in 625.06s (0:10:25)
FAILED services/api/tests/test_phase9_finish.py::test_alembic_baseline_creates_schema
```

**The one failure is environmental, not a regression, and it is worth writing down
because it will bite the next person.** `test_alembic_baseline_creates_schema`
(`test_phase9_finish.py:453-459`) shells out with
`subprocess.run(["uv", "run", "alembic", "upgrade", "head"], …)` — a bare `uv`,
resolved through `PATH`. On this machine `uv` lives at `C:\Users\Jahir\bin\uv.exe`,
which is on the developer's interactive `PATH` but not on a non-interactive
shell's, so `CreateProcess` raised `FileNotFoundError: [WinError 2]` before
alembic ever ran. Nothing on this branch touches migrations, alembic or that test.

Isolated, with the directory prepended to `PATH` and nothing else changed:

```
$ $env:PATH = "C:\Users\Jahir\bin;$env:PATH"
$ uv run --package pycaret-server pytest \
    services/api/tests/test_phase9_finish.py::test_alembic_baseline_creates_schema -q
1 passed in 9.71s
```

So the real suite result is **768 passed / 2 skipped / 0 failed**, and the
arithmetic is exact: 419 engine + 345 backend = 764 at the baseline, plus fix 3's
4 new tests = 768. Baseline was 345 passed / 1 skipped / 0 failed on the backend
and 419 / 1 / 0 on the engine.

**Residual, unowned:** that test is the only one in the suite that assumes a
particular tool is on `PATH`, and it fails with a bare `WinError 2` that names
nothing — the traceback points at `subprocess.Popen`, not at `uv`. `sys.executable`
plus `-m alembic`, or `shutil.which("uv")` with a `pytest.skip` and a message
saying why, would each make the dependency explicit. Left alone deliberately:
this branch is fix-only and the test is outside its three subjects.

Constraints honoured: never pushed; no `version = …` in any `pyproject.toml`
touched; `uv.lock` untouched; no scoped `uv sync` (the env stayed in its
`--all-packages --all-extras` state throughout); `from __future__ import
annotations`, type hints and numpydoc/why-focused docstrings on all new code;
line-length 100.
