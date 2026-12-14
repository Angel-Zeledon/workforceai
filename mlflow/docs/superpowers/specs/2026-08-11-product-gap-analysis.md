# PORPUSE.md product gap analysis and implementation plan

*Written 2026-08-11. Branch at time of writing: `fix/ci-migrations-sample-deletion`.*

Spec under assessment: `../../../../PORPUSE.md` (repo-external — it lives in the
parent directory `mymlflow/`, one level above this repo. Several source files
cite it as their authority, e.g. `apps/web/src/components/PipelineStepBlock.tsx:6`
and `apps/web/src/pages/PipelineStudioList.tsx:8`, but it is not in the tree, so
no reader of this repo alone can check those claims.)

---

## 1. Method, and why it is what it is

This repo has a demonstrated failure mode: code that exists, is documented as
shipped, and has never executed. In the last two days the Redis queue backend,
MinIO storage and the PostgreSQL migration chain were each found to have been
"implemented" for months without ever having run
(`docs/revamp/STATUS.md:9-29`), and file upload was completely broken under the
production configuration (`docs/revamp/STATUS.md:50`). All were found by running
things, not by reading them.

So every item below is classified as one of:

- **Works** — something demonstrates it actually ran: a test that exercises the
  behaviour meaningfully against real data, or a recorded execution.
- **Built, unproven** — the code looks complete; nothing demonstrates it running.
  Each such verdict names the specific test or run that would settle it.
- **Partial** — some of the section's requirements are met and others are not.
- **Missing** — nothing implements it.

`docs/revamp/STATUS.md` is treated as a statement of intent, not as evidence.
Section 5 below lists the places where it and the code disagree.

Two standing caveats on what "a passing test" proves here:

- **The backend suite is SQLite-only.** `docs/revamp/STATUS.md:18` and `:77`
  concede this structurally cannot catch the PostgreSQL class of defect, and the
  recommended migration-chain CI job "was recommended and deliberately not
  implemented".
- **There is no browser-level test anywhere.** No Playwright, no Cypress, no
  Vitest browser mode. Every UI verdict of "Works" rests on jsdom with mocked
  endpoints. No test in this repo has ever driven the real UI against the real
  API.

---

## 2. Scope correction: who this is actually for

`PORPUSE.md` justifies itself throughout by reference to "un usuario sin
conocimientos de programación" — a user who cannot program (`PORPUSE.md:3`,
`:397`). The maintainer has since clarified that the real target is a
**developer who does not know data science or machine learning**: someone who
reads stack traces, uses a terminal, calls an API and reads docs, but does not
know which model to pick, what preprocessing a dataset needs, what a metric
means, or whether a result is any good.

**That divergence between the written spec and the stated intent is itself a
finding**, and it re-scopes several sections:

| Spec section | Justified in PORPUSE.md by | Re-scoped for a developer |
|---|---|---|
| §14 drag & drop | avoiding code entirely | a visual editor earns its place by making ML *structure legible*, not by avoiding code |
| §12 export / §13 deploy | fallbacks when the UI runs out | **assets** — generated Python, the API and the SDK are the point, not an admission of failure |
| §8 dynamic forms | so a non-programmer never types | so a developer can see the whole knob surface and its defaults without reading sklearn source |
| §6 recommendations | convenience | **the product's core value** — this user needs to know *why* RobustScaler and not StandardScaler |
| §2 task detection | convenience | a real ML decision this user cannot reliably make |

Two consequences run through the plan in section 7:

- **Plain-language error messages are not high-value work.** A developer
  recovers from `ObjectStoreError: not an s3 URI`. Errors must be *accurate*;
  a wrong-but-friendly message is worse than a precise technical one.
- **ML judgement and interpretation are the scarce goods.** Guardrails
  (leakage, imbalance, overfitting, train/test discipline) and explanation
  ("is ROC AUC 0.72 good for my problem?") are what this user cannot supply
  themselves. Everything else they can work around.

---

## 3. Verdicts at a glance

| § | Requirement | Verdict |
|---|---|---|
| 1 | Dataset Manager: 11 sources + automatic 13-item analysis | **Partial** |
| 2 | Automatic problem-type detection | **Missing** |
| 3 | Data Pipeline Studio (visual, block-based, multi-pipeline) | **Partial** |
| 4 | Transformation catalogue (31 named transforms) | **Partial** |
| 5 | Per-transform column selection | **Works** |
| 6 | Deterministic recommendation engine | **Partial** (engine Works, unreachable from the product) |
| 7 | All algorithms, auto-discovered, no manual lists | **Partial** — and broken for 3 of 5 task types |
| 8 | Automatic/manual model config, dynamically generated forms | **Missing** |
| 9 | Optimization: none / grid / random / Bayesian / Optuna | **Partial** — random only for the main tasks |
| 10 | Model comparison incl. time, size, variable count | **Partial** |
| 11 | Versioning of 6 entity kinds with rollback | **Partial** |
| 12 | Export in 8 formats | **Partial** |
| 13 | Deployment + artifact download | **Partial** |
| 14 | Frontend: 7 block verbs, 7 block display fields | **Partial** |
| 15 | Architecture: reuse, don't break, stay modular | **Works** |
| — | Objetivo final (end-to-end, no code) | **Partial** |

---

## 4. Per-section assessment

### §1 — Dataset Manager — **Partial**

Two independent requirements. The connectors are largely unproven; the automatic
analysis is not automatic and is missing four of its thirteen items.

#### §1a Connectors — 3 of 11 proven

All eleven kinds are registered (`services/api/pycaret_server/datasources/factory.py:52-62`)
and every driver implements all four protocol methods — there is not a single
`NotImplementedError` in `services/api/pycaret_server/`. The gap is entirely in
evidence, not in code completeness.

**Works (3).**

- `csv_upload` — `datasources/csv_driver.py:29,41,50,81`. Proven by
  `services/api/tests/test_upload_object_store.py:116` (real uploaded file,
  asserts real columns and row count) and `:221-223`, which does a `read_full`
  through a fake S3 store and then
  `pd.testing.assert_frame_equal(df, pd.read_csv(io.BytesIO(_CSV)))`. This is
  the strongest driver test in the repo.
- `excel_upload` — `datasources/excel_driver.py:37,52,65,96`. Proven by
  `services/api/tests/test_datasource_driver_excel_parquet.py:40-64`, which
  writes a genuine two-sheet `.xlsx` and asserts
  `tables == ["Sheet1", "Sheet2"]` from real `pd.ExcelFile.sheet_names`.
- `parquet_upload` — `datasources/parquet_driver.py:33,48,57,88`. Proven by
  `test_datasource_driver_excel_parquet.py:88-108` against a real `.parquet`.

Caveat: both Excel/Parquet test files gate at module level
(`test_datasource_driver_excel_parquet.py:15-16`,
`test_data_sources_uploads_api.py:22-23`), so on a core-only install these two
drop from *Works* to **zero coverage**.

**Partial — SQLite-substituted (5): `postgres`, `redshift`, `mysql`, `sqlserver`, `oracle`.**

The DataFrame-shaping logic genuinely executes, but against an in-memory SQLite
database, and for two of the five the dialect-specific code is removed first:

- `postgres` — `test_datasource_driver_postgres.py` is six tests, **all about the
  connection string**. `:27` asserts the URL; `:71-81` imports the real driver
  and asserts only `eng.dialect.name == "postgresql"`, with a docstring at `:73`
  admitting "no network I/O — create_engine is lazy". **Nothing in that file
  calls `test_connection`, `list_tables`, `introspect` or `read_full`**; those
  bodies only execute via the Redshift subclass tests.
- `redshift` — `test_datasource_driver_redshift.py:98` monkeypatches
  `sqlalchemy.create_engine` to return a SQLite engine. `list_tables` at `:84-90`
  runs against a `_FakeEngine` returning a hardcoded tuple, so the assertion
  `tables == ["public.events"]` proves the f-string, not that the
  `information_schema` SQL at `postgres_driver.py:107-115` is valid.
- `mysql` — `test_datasource_driver_mysql.py:127-138` asserts **SQL text as a
  string**: `assert "information_schema.tables" in sql_text`. The module docstring
  at `:17-19` is candid: "a connection-string + query-shape test, not a
  live-database test."
- `sqlserver` — `test_datasource_driver_mssql.py:165` does
  `monkeypatch.setattr(mssql_driver, "_inject_top", lambda q, n: f"{q} LIMIT {n}")`.
  **The one T-SQL-specific behaviour in `introspect` is patched out before
  `introspect` runs.** No test calls `SqlServerDriver.test_connection`.
- `oracle` — `test_datasource_driver_oracle.py:169` patches `_paginate` away
  identically. `SELECT 1 FROM dual` (`oracle_driver.py:118`) has never executed.

**Built, unproven (3): `bigquery`, `snowflake`, `http`.**

- `bigquery` — `test_datasource_driver_bigquery.py:103` replaces the whole client;
  `:115` asserts the SQL string; `:127` carries a self-documenting admission:
  `assert len(schema.sample_rows) == 3  # fake client ignores LIMIT`.
  `BigQueryDriver.test_connection` (`bigquery_driver.py:82-90`) **has no test at
  all**. *Settles it:* a test against the BigQuery emulator, or a
  `--live-warehouse`-gated job, asserting `SELECT COUNT(*) AS c FROM ({query})`
  (`bigquery_driver.py:121`) is accepted and that DATE/TIME columns map through
  `to_dataframe()`.
- `snowflake` — `test_datasource_driver_snowflake.py:104` fakes `_connect`. The
  `cursor.description` tuple layout that `list_tables` indexes into
  (`snowflake_driver.py:109-111`) is **invented by the test itself** at `:59-65`.
  If real Snowflake `SHOW TABLES` names its columns differently,
  `cols.index("name")` raises `ValueError` and nothing here would catch it.
  *Settles it:* one authenticated `SHOW TABLES` against a real trial account,
  with the real `description` recorded as a fixture.
- `http` — **no HTTP round trip of any kind.** No `respx`, `responses` or
  `httpx.MockTransport` is installed; `test_datasource_driver_http.py:106`
  monkeypatches `requests.request` itself. What *is* proven are the pure
  functions `_extract_records` (`:57-92`) and `_build_headers` (`:36-54`) — those
  are Works. Unproven: `raise_for_status` (`http_driver.py:98`), timeouts
  (`:96`), the `params` passthrough (`:95`, captured but never asserted),
  redirects, non-JSON bodies, TLS. *Settles it:* add `respx` and assert against a
  transport, including a 401 and a non-JSON body.

**The single API-level connector test is a deliberate negative test.**
`test_connections_new_kinds_api.py:118` points at `127.0.0.1:1` and `:132`
asserts `body["ok"] is False`. It proves routing and the error path; it proves
nothing about a successful connection. `:141-156` creates an `http` connection
and asserts only `201` — it never calls `/test`.

**Genuinely missing capability, not just evidence:**

- **Pagination is absent everywhere, and for HTTP that is a correctness bug, not
  a limitation.** `http_driver.py:84-99` issues exactly one request and never
  looks for `next`, `next_page_token`, a `Link` header or a cursor;
  `config['params']` (`:95`) is static. Most real JSON APIs page, so this
  connector silently returns page 1 and calls it the dataset.
- **Type mapping does not exist.** `_sql_common.py:71` reports
  `str(s.dtype)` — pandas' inference over a 20-row sample, not the database's
  declared type. A Postgres `NUMERIC` whose sampled rows are integral reports
  `int64`. `nullable` is **hardcoded `True`** for every SQL driver
  (`_sql_common.py:73`, `postgres_driver.py:143`) while file/HTTP drivers set it
  to "this sample contained a null" (`csv_driver.py:69`) — the same key, two
  different meanings, and no test asserts it for any driver.
- **`read_full` has no limit or streaming in any of the 11 drivers**
  (`datasources/base.py:69-74` documents this as intentional). For BigQuery
  (`:136`) and Snowflake (`:162`) that is a full-table materialisation with real
  money attached.

**Three latent defects found while reading:**

1. `kind="s3"` is registerable (`api/data_sources.py:65`) but **no `s3` driver is
   registered** (`factory.py:52-62`), so profiling such a row 400s at
   `data_sources.py:544-549`. The module docstring at `:15` lists `s3` as
   supported.
2. `POST /workspaces/{id}/data-sources` **rejects 8 of the 11 kinds**
   (`data_sources.py:422-427` allows only `s3` and `postgres`) while its own
   docstring at `:14-18` claims all of them register through that route.
3. The remote-profile cache is never invalidated. `data_sources.py:498-501`
   states the Refresh button "calls `POST /data-sources/{id}/refresh` which
   clears this entry"; `refresh_dataset` (`connections.py:397-448`) **never
   touches `_PROFILE_CACHE`**. A remote profile is cached for the process
   lifetime.

#### §1b Automatic dataset analysis — 8 of 13, and not automatic

One implementation: `_compute_dataset_profile`
(`services/api/pycaret_server/api/data_sources.py:579-812`).

**It is not automatic.** All three upload handlers — `upload_csv`
(`:202-256`), `upload_excel` (`:266-328`), `upload_parquet` (`:338-389`) — read
five rows for column names (`:230`, `:300`, `:361`), estimate a row count, insert
the row and return. **None calls `_compute_dataset_profile`; nothing enqueues a
job; there is no background task.** The profile is computed lazily on
`GET /data-sources/{id}/profile` (`:468`).
`docs/revamp/CONTROL_PLANE_SPEC.md:719` lists a `dataset_profile_job` job type
with no handler and no enqueue site.

| # | Required by §1 | Verdict | Where |
|---|---|---|---|
| 1 | column types | Works | `data_sources.py:629-644` |
| 2 | % nulls | Works | `:625`, `:646`, `:805-806` |
| 3 | cardinality | Works | `:627`, `:648` |
| 4 | distribution | Works | `:679-697` (30-bin histogram), `:702-710` (top-10) |
| 5 | descriptive stats | Works | `:665-677` |
| 6 | correlations | Works | `:769-779` (Pearson only) |
| 7 | constant columns | Works | `:649`, warning `:731-739` |
| 8 | **duplicate columns** | **Missing** | `:595` computes `df.duplicated()` — duplicate **rows**. No `df.T.duplicated()`, no pairwise column equality anywhere. |
| 9 | **possible leakage** | **Missing** | `_compute_dataset_profile` **has no target parameter** (signature `:579`), so it structurally cannot compute leakage. See below. |
| 10 | highly-correlated columns | Partial, misplaced | The matrix is emitted (`:774-777`) but **never thresholded** — `:730-789` has no high-correlation warning. Detection lives in `packages/engine/pycaret/steps/recommender.py:128-165` behind a *different* endpoint. |
| 11 | outliers | Works (numeric, IQR) | `:661-664`, `:676` — but buried in `stats` and never raised as a warning. |
| 12 | **class balance** | **Missing** | No target is known to the profiler. `api/plots.py:51,407-408` has a `class_distribution` plot but it `requires: ["y_train"]` — a post-training artifact, not dataset analysis. |
| 13 | **dataset quality score** | **Missing** | No score is computed anywhere. The UI "Quality" tab (`apps/web/src/pages/DataProfile.tsx:866-893`) renders `profile.warnings`, a list. |

Real evidence for items 1-7 and 11: `services/api/tests/test_session26.py:376-417`
uploads a real 5-row CSV and asserts computed values, not shapes — notably
`:402` `assert by_name["score"]["stats"]["min"] == 0.2` and `:408`
`assert by_name["id"]["is_id_like"] is True`. `:429-436` asserts the `constant`
warning. That is a genuine profiler test.

**Leakage deserves its own paragraph**, because for the corrected user profile it
is the single most consequential omission. The only leakage-shaped signals in the
entire product are:

1. An **LLM prompt** asking the model to "Flag target-leakage risks"
   (`services/api/pycaret_server/llm/consultations/dataset_analysis.py:39`) —
   advisory, non-deterministic, requires a configured provider and an API key.
2. A **client-side badge that can never render.**
   `apps/web/src/components/DatasetExploreModal.tsx:97-98` tests
   `c.cardinality_pct > 80`, but the backend emits that field as a **fraction in
   [0,1]** (`data_sources.py:648`: `unique / non_null`). The condition is
   unsatisfiable; the "leak?" chip is dead code. The identical unit bug sits two
   lines down at `:100` (`c.missing_pct > 50` against `:646` `missing / n_rows`),
   so the "sparse" chip never renders either — and its label
   `${c.missing_pct.toFixed(0)}% missing` would print `0%` if it did.
   `apps/web/src/pages/DataProfile.tsx:51-56` gets the same conversion right.
   **There is no `DatasetExploreModal.test.tsx`**, which is exactly why this
   shipped. Note also that even if it worked, it detects *ID-like columns*, not
   target leakage: it never looks at the target.

The `DataProfile.tsx` page (~900 lines, six tabs, Plotly figures) is correctly
wired to the live endpoint (`:114-120` → `apps/web/src/api/endpoints.ts:1421-1427`)
but has **zero tests** — no `DataProfile.test.tsx` exists. **Built, unproven** at
the UI layer, and the bug above is the proof that this matters.

---

### §2 — Automatic problem-type detection — **Missing**

Nothing deterministic suggests the task type. The user always picks.

- `apps/web/src/pages/NewExperiment.tsx:170` —
  `const [task, setTask] = useState<TaskType>('classification')`. The task is a
  hardcoded default, changed by clicking one of five pills (`:353-356`).
- Grepping `infer_task|detect_task|suggest_task|problem_type|auto_detect` across
  `services/api/` returns **no matches**. (`packages/engine`'s `auto_detect_sp` /
  `_auto_detect_seasonality` at `pycaret/core/experiment.py:1205` are
  time-series *seasonality* detection, a different thing.)
- The only task suggestion in the product is **LLM-backed**:
  `llm/consultations/dataset_analysis.py:84` builds a prompt whose output schema
  includes `task_type`. Its result is rendered as pretty-printed JSON with the
  instruction **"Copy values you like into the New Experiment wizard"**
  (`apps/web/src/components/AnalyzeDatasetModal.tsx:139-142`). So the one feature
  that addresses §2 requires an API key, is non-deterministic, and terminates in
  manual JSON transcription.

Related and worth flagging as an internal inconsistency: `NewExperiment.tsx:103`
`autoDetectTarget(columns)` **guesses the target from column names** — precisely
the technique `docs/revamp/DECISIONS.md:94` rejects "outright" as "exactly what
that section forbids". The rule was applied server-side and violated client-side.

Everything needed to do this properly is already computed: `kind`, `unique`,
`is_constant`, `is_id_like` and the dtype are all in the profile
(`data_sources.py:629-650`). The missing piece is ~60 lines of rules and a
`suggested_task` field, not new infrastructure.

---

### §3 — Data Pipeline Studio — **Partial**

The core mechanism is real and demonstrably executes.

- Compiler: `packages/engine/pycaret/steps/compiler.py:117-155`.
- Spec → trained model end to end, **not mocked**:
  `services/api/tests/test_pipeline_specs_execute.py:59-97` runs with
  `PYCARET_RUNS_BACKEND=inprocess` (`:16`), calls the real orchestrator, blocks
  on `get_orchestrator().wait_for(run_id, timeout=30)` (`:94`) and asserts
  `status == "succeeded"` (`:97`). `:100-146` then promotes the resulting trial
  and asserts the Pipeline carries `pipeline_spec_id`/`version` (`:145-146`) —
  a real, promotable trained artifact exists. **Works.**
- Multiple independent pipelines per dataset: `PipelineSpec` rows are created per
  experiment (`api/pipeline_specs.py:91`), listed at `:151`, and the UI creates
  new blank ones at `apps/web/src/pages/PipelineStudioList.tsx:186-195,253`.
  **Works.**

Where it falls short of §3:

- The execute test covers **one single-step, single-column spec**
  (`test_pipeline_specs_execute.py:69-77`); the second test uses `"steps": []`
  (`:112`). A regression that dropped `_pipeline_spec_steps` on the floor would
  leave both green. *Settles it:* one execute test with a multi-step spec that
  asserts the fitted experiment's `custom_preprocessing` is non-None and that the
  transformed feature count changed.
- **There is no DELETE route for a `PipelineSpec`** (routes are create/list/get/
  versions/patch/validate/execute — `api/pipeline_specs.py:91,151,181,196,218,264,292`)
  and no delete affordance in the UI. Pipelines accumulate forever.
- The canvas is a fixed linear chain `Dataset → steps → Model → Result`
  (`apps/web/src/components/PipelineStudioCanvas.tsx:104-169`), not a graph. This
  is a deliberate, documented decision
  (`docs/superpowers/specs/2026-07-18-pipeline-studio-frontend-design.md:37-40`)
  and matches every example in `PORPUSE.md:66-137`, all of which are linear.
  Correct call; noted so it is not mistaken for a gap.

---

### §4 — Transformations — **Partial**

**The catalogue is genuinely auto-derived**, unlike the model catalogue (§7).
`STEP_REGISTRY` (`packages/engine/pycaret/steps/base.py:16`) is populated by the
`register_step` decorator (`:60-65`); `list_steps()` is literally
`[step_cls.to_card() for step_cls in STEP_REGISTRY.values()]`
(`packages/engine/pycaret/api/describe.py:754-763`); the HTTP surface is a
13-line passthrough (`services/api/pycaret_server/api/pipeline_steps.py:11-13`);
the UI fetches it rather than hardcoding (`apps/web/src/api/endpoints.ts:918`,
consumed at `apps/web/src/pages/PipelineStudio.tsx:90`). Proven by
`packages/engine/tests/test_describe_steps.py:6-12`
(`assert {c.id for c in cards} == set(STEP_REGISTRY)`) and
`test_steps_registry.py:27-49` (registers a live dummy step, asserts it appears).
**Works.**

29 step ids cover all 31 names in `PORPUSE.md:145-177`. **No spec transform is
absent.** Three qualifications:

- **Box Cox has never been fitted.** It is a `choices` value of
  `power_transformer` (`packages/engine/pycaret/steps/scaling.py:92`, built at
  `:100`), and the only power-transform test pins `method="yeo-johnson"`
  (`packages/engine/tests/test_steps_scaling.py:38`). Its documented constraint
  — strictly positive values (`scaling.py:93`) — is unenforced and untested.
  **Built, unproven.** *Settles it:* one test fitting `method="box-cox"` on a
  positive column and one asserting the failure mode on a column with zeros.
- **`embeddings` is TF-IDF + TruncatedSVD, not embeddings.** Self-declared at
  `packages/engine/pycaret/steps/text.py:62-65`: "a lightweight,
  dependency-free approximation — not a transformer-based embedding".
  **Partial** against the spec word.
- **`outlier_treatment` cannot remove rows.** `method="remove"` is deliberately
  unsupported (`packages/engine/pycaret/steps/outliers.py:55-61`, choices at
  `:96`). **Partial** against "tratamiento de outliers".

**22 of the 29 steps have never run through the compiler.** Only
`drop_columns`, `rename_columns`, `imputation`, `one_hot_encoding`,
`standard_scaler`, `tfidf` and `bag_of_words` appear in
`packages/engine/tests/test_pipeline_compiler.py`; the rest are tested only in
isolation (`step.build(...).fit()/.transform()`). That gap matters because
`ColumnTransformer` wrapping plus `set_output("pandas")` is exactly what broke
the text steps once already — the workaround is documented at
`compiler.py:188-203`. The riskiest of the 22 is `target_encoding`
(`packages/engine/pycaret/steps/encoding.py:146`), which raises `ValueError` if
`y is None` (`:118-119`): nothing proves `y` survives the
`Pipeline.fit(X, y) → ColumnTransformer` hop. **Built, unproven at the
integration level.** *Settles it:* one parametrised test that compiles and fits
each registered step id in turn.

Also note: the only assertion on catalogue size is `>= 24`
(`test_describe_steps.py:12`, `services/api/tests/test_pipeline_steps_catalog.py:44`),
so a step silently vanishing would not fail CI.

---

### §5 — Column selection — **Works**

Scoping is real, and it is per-step rather than one shared transformer:

```
compiler.py:142-147
        ct = ColumnTransformer(
            [(step_id, transformer, columns)],
            remainder="passthrough",
            verbose_feature_names_out=False,
        )
```

Proven by `packages/engine/tests/test_pipeline_compiler.py:68-104`, which builds
the exact four-step `PORPUSE.md` example on a real six-row DataFrame containing a
real NaN and calls `pipeline.fit_transform(df)`. The UI exposes it through
`apps/web/src/components/ColumnPickerModal.tsx` and the step config panel.

One real weakness: **no test anywhere asserts the transformed values** coming out
of a compiled pipeline. Every assertion is `shape[0]` or `shape[1]`
(`test_pipeline_compiler.py:104,113,143,167`). A compiler bug that scoped a step
to the wrong column, or passed everything through untouched, would leave all of
them green. *Settles it:* one test asserting `standard_scaler` on a chosen column
yields ~zero mean for that column and leaves a non-scoped column bit-identical.

Two documented-but-untested limits in schema simulation are worth recording:

- **The opaque-block placeholder.** Any column-changing step other than
  `drop_columns`/`rename_columns` collapses its outputs to a fake name like
  `<one_hot_encoding:s2>` (`compiler.py:109-112`, `_opaque_name` at `:30-31`),
  which `/validate` returns to the UI as `remaining_columns`
  (`api/pipeline_specs.py:279-289`). **A spec that references a column produced
  by an earlier one-hot / PCA / date-extraction step is rejected even though the
  real pipeline could run it.** The one test that cross-checks prediction against
  reality (`test_pipeline_compiler.py:190-207`) covers only `rename_columns` —
  the case where the prediction is exact.
- **The execute path skips dtype validation entirely.**
  `compile_pipeline_spec` calls `simulate_schema(steps, initial_columns)` with no
  `column_dtypes` (`compiler.py:126`), so dtype checking exists only on the
  interactive `/validate` route. And the execute path passes `list(df.columns)` —
  **including the target** — as `initial_columns`
  (`runs/orchestrator.py:324`, `:860`), while the compiled transformer is later
  fitted on `X` with the target dropped. A step scoped to the target column
  validates cleanly and then fails at fit time. Untested.

---

### §6 — Recommendation engine — **Partial: the engine Works, the product does not have it**

This is the most striking result in the audit, and given the corrected user
profile it is the most important.

**The engine is excellent and genuinely proven.** All eight rules named in
`PORPUSE.md:221-228` are implemented in
`packages/engine/pycaret/steps/recommender.py`, plus two bonus rules, each with a
human-readable reason interpolating the actual column names and the statistics
that triggered it:

| Rule | Impl | Threshold | Reason |
|---|---|---|---|
| StandardScaler when near-normal | `:295-309` | `abs(skew) ≤ 0.5` and `abs(kurtosis) ≤ 1.0` (`:28`, `:31`) | `:301-304` |
| RobustScaler when many outliers | `:281-294` | outliers/rows > 0.05 (`:34`) | `:288-291` |
| One-Hot when low cardinality | `:210-227` | `unique ≤ 10` (`:37`) | `:222-225` |
| Frequency when high cardinality | `:230-247` | `unique > 20` (`:40`) | `:242-245` |
| Drop constant columns | `:95-105` | `is_constant` | `:101-104` |
| Drop highly correlated | `:128-165` | `abs(r) > 0.95` (`:48`) | `:159-163`, quotes each pair and its `r` |
| PCA when many variables | `:313-329` | `total_cols ≥ 100` (`:51`) | `:324-327` |
| dtype-appropriate imputation | `:168-185` (median), `:188-207` (most_frequent) | `missing > 0` | `:180-183`, `:202-205` |

Evidence is real, not fixture-shaped: `services/api/tests/test_recommendations_api.py`
builds actual CSV bytes with an engineered constant column, an ID column, a
~12%-outlier column and two categoricals (`_build_csv:99-124`), uploads them
through the real endpoint (`_upload_csv:88-96`) so the profile comes from real
pandas dtypes, and asserts each rule fires on the right column (`:253-271`).
`_build_wide_csv:175-230` builds a genuine 100-column statistical fixture for the
PCA and normality rules. Every recommendation is structurally guaranteed to carry
a reason (`recommender.py:88-89`), asserted by a blanket loop rather than a spot
check (`packages/engine/tests/test_recommender.py:330-349`). Threshold boundaries
are individually tested (`:458-584`).

**And none of it is reachable from the product.** A case-insensitive grep for
`recommend` across `apps/web/src` returns **zero matches**. The typed API client
(`apps/web/src/api/endpoints.ts`) defines `pipelineStepsApi` (`:915-919`) and
`pipelineSpecsApi` including `validate` (`:944`) and `execute` (`:955`), but has
**no binding for `GET /data-sources/{id}/recommendations`** — a route that
exists (`api/recommendations.py:60`), is mounted (`app.py:186`), was extended
with target-awareness on 2026-08-09 (`docs/revamp/STATUS.md:89`), and is fully
tested. There is no panel, no button, no test, and therefore no accept / modify /
ignore loop (`PORPUSE.md:232`).

The design doc anticipated that acceptance needs no new endpoint —
"acceptance is just 'copy some/all of these dicts into a
`PipelineSpec.steps_json` via the existing CRUD endpoints'"
(`docs/superpowers/specs/2026-07-18-recommendation-engine-design.md:37-42`) — and
that CRUD is wired (`endpoints.ts:930,941`, `PipelineStudio.tsx:203-209`). But
nothing performs the copy.

So: **recommendation production — Works. Recommendation delivery — Missing.**
The ML judgement this product exists to supply is sitting behind an unrouted URL.

---

### §7 — Complete algorithm library, auto-discovered — **Partial, and broken for three of five task types**

`PORPUSE.md:258-260` is explicit: new algorithms must appear "automáticamente sin
modificar código. No mantener listas manuales."

**The model catalogue is a hand-maintained list.** `packages/engine/pycaret/api/describe.py`:

- `_CLASSIFICATION_MODELS` — 19 hand-written `ModelCard` literals (`:34-176`).
- `_REGRESSION_MODELS` — 25 hand-written literals (`:178-359`).
- `_MODELS_BY_TASK` (`:361-365`) contains **only those two keys**, with the
  comment "clustering / anomaly / time_series fall through to runtime-only
  listing below".
- `list_models()` therefore **returns `[]`** for clustering, anomaly and
  time-series (`:687-689`).

The file says so itself at `:26-32` ("These are hand-curated for the common case
(not exhaustive)") and at `:5` ("a hand-curated registry seeded from the legacy
containers").

**The promised runtime fallback does not exist.** The module docstring claims
`list_available_models(experiment)` "goes through the legacy containers to return
the *complete, runtime-accurate* picture" (`:9-10`, repeated `:30-31`). The legacy
directory was deleted in session 46 (`docs/revamp/STATUS.md:187-192`), and the
function as written (`:726-740`) reads the same static list and recomputes only
`is_available`. **The docstring describes a code path that no longer exists.**

Meanwhile the auto-discoverable source is right there and unused. The engine
ships `get_all_model_containers()` in all five registries
(`packages/engine/pycaret/containers/models/{classification.py:1612,
regression.py:1951, clustering.py:449, anomaly.py:436, time_series.py:2922}`),
holding **24 / 30 / 10 / 13 / 34 = 111 model containers**, and
`Experiment.models()` (`packages/engine/pycaret/core/experiment.py:1946`) already
reads them. The introspection layer surfaces 44 of those 111 and zero for three
task types.

**This is user-visible breakage, not a metadata nit.** The empty list propagates:

- `GET /describe/models?task=clustering` → `[]`
  (`services/api/pycaret_server/api/describe.py:21-27`).
- The workspace **model library seeds from it** — `_sync_task` calls
  `list_models(task_type)` (`api/model_library.py:88`) — so clustering, anomaly
  and time-series libraries are permanently empty.
- **Pipeline Studio's algorithm dropdown is empty for those tasks.**
  `apps/web/src/pages/PipelineStudio.tsx:93-96` fetches `describeApi.models(task)`
  and feeds it to `ModelSelectionPanel` (`:415`), which renders
  `models.map(...)` (`components/ModelSelectionPanel.tsx:75-79`). A user who
  creates a clustering experiment can build a pipeline and then cannot pick an
  algorithm.
- The same applies to metrics: `_METRICS_BY_TASK` (`describe.py:421-424`) has
  only classification and regression, so the "Sort by" dropdown
  (`ModelSelectionPanel.tsx:140-152`) is empty too.

Combined with §4's note that `custom_preprocessing` rejects time-series by design
(`core/experiment.py:555-561` guards the flags; the Studio path is
classification/regression/clustering/anomaly per `docs/revamp/STATUS.md:121`),
**the Pipeline Studio is in practice a classification-and-regression product.**

---

### §8 — Model configuration, automatic and manual — **Missing**

`PORPUSE.md:272-285` requires a manual mode exposing *all* hyperparameters, with
forms generated dynamically from the model's own information — name, description,
type, range, default — and explicitly "No codificar formularios manualmente."

**`ModelCard.hyperparameters` is always empty.** The field is declared and
documented as "Populated on demand by `describe_model`"
(`packages/engine/pycaret/api/cards.py:100-101`, default `[]` at `:115`).
`grep -c "hyperparameters=" packages/engine/pycaret/api/describe.py` returns
**0** — none of the 44 `ModelCard` literals sets it. `describe_model`
(`describe.py:693-698`) is a pure lookup over that list and populates nothing.
There is **no estimator introspection anywhere**: no `inspect.signature`, no
`get_params()`, no docstring parsing feeding a `ParameterCard`.

The frontend acknowledges this by discarding the field:
`apps/web/src/api/types.ts:520` — `hyperparameters: unknown[];`. And
`GET /describe/models/{model_id}` — the per-model detail route
(`services/api/pycaret_server/api/describe.py:30-37`) — is **never called from
the UI**; `describeApi` exposes only `setupParams`, `models`, `metrics`
(`endpoints.ts:145-154`).

`ModelSelectionPanel.tsx` renders a model dropdown (`:65-79`), a compare
multi-select (`:87-114`), `n_select` (`:121-133`) and `sort` (`:140-152`) — and
**zero hyperparameter inputs**. There is **no automatic/manual toggle**; the only
mode switch is single-vs-compare (`:45-58`). The `custom_params` column in the
model library is rendered read-only as `JSON.stringify`
(`components/ModelLibrarySection.tsx:124-125`) with no editor. The one place a
hyperparameter is influenced at all is a post-hoc random search where the user
sets an iteration count and never sees a parameter
(`components/TrialActionDialog.tsx:79,102`).

**What does work, and is worth reusing:** the generic form machinery is genuinely
schema-driven and well tested. `components/DynamicForm.tsx:197-314` renders
`ParameterCard`s including descriptions (`:263-267`) and min/max range hints
(`:268-273`); `DynamicForm.test.tsx:8-12` locks in "100% data-driven";
`StepConfigPanel.tsx:158-197` does the same for step params. Both are fed real
schemas — `describe_setup_params` (`NewExperiment.tsx:207`) and
`StepCard.param_schema`. **The renderer exists; the model-hyperparameter data
source does not.**

Note that even for setup params, the descriptions are hand-written prose in
Python source (`describe.py:613-616,627,636-639,650-654`), not derived — and many
`ModelCard`s have no `description` at all (`knn` `:43-48`, `nb` `:50-55`,
`dt` `:57-62`).

---

### §9 — Optimization — **Partial**

`PORPUSE.md:290-295` asks for none / Grid / Random / Bayesian / Optuna.

| Optimizer | Classification / Regression | Time series |
|---|---|---|
| none | Works — `supervised.py:505-529` falls through to a plain CV fit when no search space exists | Works |
| Random | Works — `RandomizedSearchCV` (`packages/engine/pycaret/core/supervised.py:472,541`) | Works — `ForecastingRandomizedSearchCV` (`tasks/time_series.py:1002`) |
| **Grid** | **Missing** | Works — `search_algorithm='grid'` → `ForecastingGridSearchCV` (`time_series.py:944,1002,1015`) |
| **Bayesian** | **Missing** | **Missing** |
| **Optuna** | **Missing** | **Missing** |

`Experiment.tune_model` for the two main task types is `RandomizedSearchCV` and
nothing else — the signature (`supervised.py:375-386`) has no `search_algorithm`
or `search_library` parameter at all, and the docstring at `:387` says so.
Grepping `optuna|skopt|scikit-optimize|bayes` across `packages/engine` and
`services/api` returns **no matches**; the only mention of `GridSearchCV` outside
time-series is a docstring in `runs/orchestrator.py:1147`.

So the brief's premise — "Grid and random exist" — is itself half wrong: for
classification and regression, **only random exists.**

Two secondary limitations:

- **Continuous search spaces are discarded.** `supervised.py:499-505` prefers the
  registry's `tune_grid` (a `dict[str, list]`) over `tune_distributions` because
  the latter uses a PyCaret distribution type `RandomizedSearchCV` won't accept.
  The comment calls adapting it "a future polish". So random search samples from
  a coarse discrete grid, not a distribution.
- **No optimizer selector exists in the UI.** `TrialActionDialog.tsx` offers
  "Random-search the estimator's hyperparameter space" (`:79`) with an `n_iter`
  (`:61`) and an `optimize` metric (`:111`). There is no place to choose grid, and
  nothing to choose Bayesian or Optuna with.

Adding Optuna would mean a new dependency, which per `AGENTS.md` requires an ADR
in `docs/revamp/DECISIONS.md`.

---

### §10 — Model comparison — **Partial**

`PORPUSE.md:303-317` names fourteen columns. The scores are there; the four
operational columns are not.

**The leaderboard carries scores only.** `compare_models` assembles each row as
`{"Model": mid}` plus the mean CV metrics
(`packages/engine/pycaret/core/supervised.py:224-228`). There is no `TT (Sec)`,
no size, no inference time, no feature count. Sorting is by a single metric
(`:271-275`).

| Column | Verdict |
|---|---|
| Accuracy / Precision / Recall / F1 / ROC AUC | Works — `describe.py:368-400`, computed per fold |
| MAE / RMSE / MAPE / R² | Works — `describe.py:402-419` |
| **Training time** | **Partial** — captured per trial (`db/models.py:360` `duration_ms`, set at `runs/orchestrator.py:900,909`) and returned by the API (`api/runs.py:219,327`), but **not a leaderboard column and not rendered in any comparison view** |
| **Model size** | **Partial** — same: `db/models.py:381` `size_bytes`, set at `orchestrator.py:896`, returned at `api/runs.py:223,342` — never displayed for comparison |
| **Inference time** | **Missing** — grep for `inference_time`/`predict_time` returns nothing. Per-request latency exists only *after* deployment (`api/deployments.py:770-776`, `PredictionLog`), which is a different measurement at a different point in the lifecycle |
| **Number of variables** | **Missing** — no `n_features` anywhere |

**Sort / filter / select the best** does work: `components/TrialsCard.tsx` has
sortable columns (`:6`, `:568-579`), filtering (`:89,129`) and multi-select
(`:179-183`), and `is_best` is stamped on the Trial row (`db/models.py`, exposed
at `api/runs.py:220`). But the table's headers are `#`, `Model`, metrics,
`Pipeline` (`:387-413`) — the two operational numbers that already exist in the
payload are not among them. `pages/TrialCompare.tsx` compares exactly **two**
trials and only over the metrics dict (`:64-74,138-142`).

**Interpretation — the thing this user actually needs — is LLM-only.** Nothing
deterministic says whether a number is good. `MetricCard.description` is empty for
`Prec.`, `F1`, `Kappa`, `MCC` (`describe.py:391-399`) and for **every regression
metric** (`:402-419`). The only explanation surface is
`components/RunExplainerCard.tsx:23` → `llmApi.explainRun`, which requires a
configured provider and an API key, is explicitly advisory, and returns prose.
Absent an LLM, the platform produces numbers and stops. There is no baseline
comparison (a `dummy` model exists in the catalogue at `describe.py:168-175` but
nothing forces it into a comparison as a floor), no train-vs-holdout gap surfaced
as an overfitting signal, and no statement of what the metric means for the
user's problem.

---

### §11 — Versioning — **Partial**

`PORPUSE.md:321-330`: datasets, pipelines, transformations, models, parameters,
experiments — all versioned, all restorable.

| Entity | Versioned? | Restore/rollback? |
|---|---|---|
| **Datasets** | Works — `Dataset.version` (`db/models.py:1310-1312`), bumped per DataSource refresh (`api/connections.py:397-448`) | **Missing** — no route lists or restores a prior Dataset version |
| **Pipelines (specs)** | Works — `family_id`/`version` (`db/models.py:259-260`); PATCH is copy-on-write, inserting the next version (`api/pipeline_specs.py:229,237-249`); versions listed at `:196` | **Partial** — the UI exposes a version `<select>` that *navigates* to an older version (`pages/PipelineStudio.tsx:304-318`), and saving from there creates a new head. That is a workable restore-by-fork, but there is no explicit "restore this version" and the `>1` branch is never rendered in any test (`PipelineStudio.test.tsx:236` stubs a single version) |
| **Transformations** | Works — they are the `steps_json` inside a versioned `PipelineSpec`, so they version with it | as above |
| **Models** | Works — `Pipeline.family_id`/`version` (`db/models.py:435-436`), `RegisteredModelVersion` (`:1146-1153`) | **Works** — `POST /registered-models/{id}/versions/{v}/rollback` (`api/registry.py:335`) and `POST /deployments/{id}/rollback` (`api/deployments.py:604`) |
| **Parameters** | **Partial** — `setup_params`/`plan_params` are frozen in the immutable `Run.snapshot` (read at `api/runs.py:302`) and per-trial `params` (`db/models.py:428`), so history exists | **Missing** — nothing re-runs a prior parameter set as such; the user re-enters it |
| **Experiments** | **Missing** — `Experiment` has no `version` or `family_id` column | **Missing** |

So: four of six entity kinds carry a version, two of six have a real rollback
path. The "restore any version" promise holds for deployed models, is
approximated for pipeline specs, and does not exist for datasets, parameters or
experiments.

---

### §12 — Export — **Partial**

Five format names are routed
(`api/runs.py:660-666`: `python_script`, `notebook`, `joblib`, `onnx`, `mlflow`;
handler at `:688`); the spec's "sklearn Pipeline", "trained model" and "pickle"
are collapsed onto the pre-existing `GET /runs/{id}/trials/{tid}/download`
(`api/runs.py:595`), which streams cloudpickle bytes. That collapse is defensible.

The fixture is real, not a mock: `services/api/tests/test_exports.py:117-144`
POSTs a genuine `create` run on iris, waits for `succeeded` (`:138`), and the
export context `joblib.load`s the real on-disk artifact (`exports/common.py:140`).
So these run against a real fitted pipeline.

| Format | Status | Evidence / gap |
|---|---|---|
| joblib | **Works** | `test_exports.py:274-293` — deserialises, calls `.predict()`, and cross-checks the result against the live `/predict` endpoint (`:293`). The strongest export test in the repo |
| sklearn Pipeline / model / pickle | **Works** | Same artifact, streamed by `runs.py:595`; surfaced in the UI at `pages/TrialDetail.tsx:424-430` |
| **Python script** | **Built, unproven** | `test_exports.py:227` calls `compile(source, "<export>", "exec")` — a syntax check. It never imports the deps, never calls `main()`, never predicts. No `runpy`/`subprocess` anywhere in `services/api/`. `exports/python_script.py:12-15` claims it is "genuinely runnable with no extra setup". *Settles it:* run the generated script in a subprocess against the exported artifact and compare its output to `/predict` |
| **Notebook** | **Built, unproven** | `test_exports.py:249-256` does `nbformat.validate` plus substring matching. No `nbclient`, no `papermill`, no `ExecutePreprocessor` in the repo. **Additionally**: `exports/notebook.py:21` does a bare `import nbformat` with no guard, and `nbformat` is in the `notebook` extra (`services/api/pyproject.toml:106`) — so on a core-only install this raises **HTTP 500**, not the clean 422 `onnx_export.py:68-72` produces for the same situation. `test_exports.py:301`'s docstring claim that "the other four formats are exercised on a core-only install" is false for this one |
| **ONNX** | **Built, unproven** | `test_exports.py:320-321` calls `onnx.checker.check_model` — a graph-validity check that does not execute the model. **No `onnxruntime.InferenceSession`, no output comparison against the sklearn pipeline.** Deliberate: `.superpowers/sdd/export-formats-report.md:49,92`. A numerically wrong conversion passes every test. For a format whose entire purpose is cross-runtime portability, this is the largest single evidence gap in §12. *Settles it:* add `onnxruntime` to the `export` extra and assert `np.allclose(onnx_out, sklearn_out)` |
| **MLflow** | **Built, unproven — and the docs contradict each other** | `test_exports.py:339-355` asserts the zip contains the right filenames and the YAML holds the right strings. `mlflow.pyfunc.load_model()` is never called. See section 5 for the contradiction between `DECISIONS.md:105` and `mlflow_export.py:96-97` |

**No export format except the raw pipeline download is reachable from the UI.**
Grepping `/export/`, `exportFormat`, `export_format` across `apps/web/src`
returns **zero matches**; `endpoints.ts` has no export binding at all. Documented
as a non-goal at `.superpowers/sdd/export-formats-report.md:89`. Under the
corrected user profile this matters less than it would for a non-programmer — a
developer can curl the route — but the routes are undiscoverable without reading
`api/runs.py`.

---

### §13 — Deployment — **Partial**

**Serving works and is genuinely proven.**
`services/api/tests/test_phase9_finish.py:283-346` trains a real model on iris,
waits for `succeeded` (`:301`), promotes (`:309`), creates a deployment (`:320`),
POSTs a real iris row and asserts `200`, two predictions, a `latency_ms`
(`:334-338`) and that the metrics rolled up (`:345-346`). Corroborated by
`test_session22.py:245-279` (prediction log written, latency recorded) and
`:282-300` (garbage columns → 400). **Works.**

What "deploy" means here: a DB row plus a process-global LRU cache of unpickled
pipelines (`serving.py:22,63-104,157-166`), answering
`POST /deployments/{slug}/predict` (`api/deployments.py:779-795`) from the same
FastAPI process. `serving.py:1-10` states this plainly. `services/deployment-runtime/`
is a **README stub** — one file, 1081 bytes, whose own line 3 says "Status: stub."
So a deployment does not survive a restart as a warm endpoint, cannot scale
independently of the control plane, and cannot be shipped to another host.

Gaps:

- **"Download all artifacts to use in another application" (`PORPUSE.md:349`) is
  Missing.** The per-trial routes exist (`api/runs.py:595`, `:688`) but there is
  no model- or deployment-scoped bundle; `api/registry.py` has no download route
  at all. The only "everything" download is `GET /admin/backup`
  (`api/backup.py:55`), a superuser full-system tarball — a backup, not a
  portable model. To hand a model to another team a user makes six authenticated
  calls and reassembles by hand.
- **Two untested routes, one with a defect.**
  `POST /inference/{ws}/{model}/predict` (`api/deployments.py:801-878`) has no
  test — grep for `api/v1/inference/` in the test tree returns nothing — and its
  404 message at `:874-876` concatenates fragments such that
  `version {m.current_version_id}` is emitted **literally, unformatted** (the
  f-string prefix is on the first fragment only).
  `create_deployment_from_version` (`:476-557`) is also untested, despite a
  docstring at `:513-519` explaining it exists because without its back-fill "the
  actual /predict route 500s with 'no saved pipeline'".
- **UI.** `pages/Deployments.tsx` is a read-only list with no create button
  (`:29,32,58-60`); creation lives on `RegisteredModelDetail.tsx:350-354,394` and
  `components/DeployFromPipelineDialog.tsx`. `components/PredictTester.tsx` is
  well designed — it pre-seeds the payload with a **real holdout row** from
  `GET /pipelines/{id}/input-schema` (`:34-51`, backend `api/deployments.py:346-374`)
  — but its three tests mock `@/api/endpoints` (`PredictTester.test.tsx:7-20`),
  omit `pipelinesApi` entirely, and therefore **never exercise the schema-seeding
  path**; all three hit the hardcoded iris fallback (`PredictTester.tsx:21-24`).
  Neither `Deployments.tsx` nor `DeploymentDetail.tsx` has a test file.

---

### §14 — Frontend — **Partial**

#### The seven block verbs

| Verb | Verdict | Evidence |
|---|---|---|
| Move / reorder | **Works** | Buttons `components/PipelineStepBlock.tsx:118-131`; drag `PipelineStudioCanvas.tsx:130-138`; handler `pages/PipelineStudio.tsx:170-172`; pure fn `PipelineStudio.helpers.ts:92-110`; tests `PipelineStudio.helpers.test.ts:120-133` and `PipelineStudioCanvas.test.tsx:161-178` |
| Duplicate block | **Works** | `PipelineStepBlock.tsx:132-134`, `helpers.ts:67-84`, tests `helpers.test.ts:92-109`, `Canvas.test.tsx:97-98` |
| Delete block | **Works** | `PipelineStepBlock.tsx:141-143`, `helpers.ts:61-63`, tests `helpers.test.ts:85-90`, `Canvas.test.tsx:99-100` |
| **Disable temporarily** | **Works** | Pause/Play control `PipelineStepBlock.tsx:135-140`, visual state `:93,111-115`; **the backend honours it for real** — `enabled` is part of the step shape (`api/schemas.py:202`) and `compiler.py:130-131` skips disabled steps when building the sklearn pipeline. Tests `Canvas.test.tsx:102-103`, `helpers.test.ts:111-118`. One untested branch: `test_pipeline_compiler.py:31-36` covers only `simulate_schema`'s skip (`compiler.py:71`), not the compile-time skip |
| **Copy a pipeline** | **Missing** | No handler; `PipelineStudioList.tsx:111,186-195` only offers "New pipeline" with `steps: []` (`:253`). **No clone/copy route exists** (`api/pipeline_specs.py` routes at `:91,151,181,196,218,264,292`) |
| Reuse a pipeline | **Partial** | Only within a version family (`PipelineStudio.tsx:304-318`). No "start from this pipeline", no cross-project reuse, and **no way to apply a pipeline to a different dataset** — the dataset is fixed at creation (`PipelineStudioList.tsx:248-255`). Untested (see §11) |
| **Save as template** | **Missing** | `pages/ExperimentTemplates.tsx` saves `setup_params` bundles for the New-Experiment wizard (`:109-196`, backend `api/templates.py`) — a **different object**. Nothing in the Studio references `templatesApi` |

Bonus gap: **no delete for a pipeline spec** either, in route or UI.

#### The seven block display fields

`components/PipelineStepBlock.tsx` renders icon (`:97-101`), name (`:64,105-107`),
description (`:65,146-148`) and per-step validation errors (`:170-174`, wired from
`/validate` at `PipelineStudio.tsx:267-271`). **Works.**

- **Parameters — Partial.** A count only: `"{n} params configured"` plus up to
  three column chips (`:66,149-169`). Actual names and values live in the side
  panel (`StepConfigPanel.tsx:158-197`).
- **State — Partial.** Enabled/disabled (`:93,111-115`) and selected (`:89-90`)
  only. Run status attaches to the *model* node, not to steps
  (`PipelineStudioCanvas.tsx:160-165`).
- **Execution time — Missing at every layer, not just the UI.** The component
  admits it (`:8-11`: "Real per-block execution status/duration isn't available
  at this granularity from the engine … so this card intentionally does not
  fabricate it"), and that is accurate: there is **no timing instrumentation
  inside `packages/engine/pycaret/steps/`** — no `perf_counter`, no `EventKind`
  emitted from any step — and `compile_pipeline_spec` (`compiler.py:117-155`)
  builds a plain sklearn Pipeline with no timing wrapper. Timing exists only at
  run (`db/models.py:315`), trial (`:360`) and engine-event
  (`packages/engine/pycaret/logging/events.py:86`) granularity.

There is **no `PipelineStepBlock.test.tsx`**; the block is exercised only
indirectly through the canvas tests, which never assert the icon, the description
or the param-count line.

#### Drag and drop

Two real drag paths: catalogue card → canvas
(`StepCatalogPanel.tsx:74-78` sets MIME `application/x-pipeline-step`;
drop targets `PipelineStudioCanvas.tsx:109-117,139-140,148-157`; handler
`:84-102`) and block reordering (`:134-138`, MIME
`application/x-pipeline-reorder`). Native HTML5 DnD, no library — a documented,
sensible decision given a linear array
(`docs/superpowers/specs/2026-07-18-pipeline-studio-frontend-design.md:34-60`).

**Tested only synthetically.** `PipelineStudioCanvas.test.tsx:115-133` fires
`dragOver`/`drop` with a **hand-rolled fake `dataTransfer`** (`:36-49`). That
proves the drop handler branches on MIME type and computes the right index. It
does **not** exercise `dragstart` on the catalogue card, does not prove
`setData` runs, and cannot prove a real mouse drag works in a browser.
`StepCatalogPanel.tsx:10-12` says outright that its tests avoid simulating native
drag. **Built, unproven** for the gesture itself. (Also: dataset upload is a
plain `<input type="file">`, `components/DataSourcesSection.tsx:283`, not a drop
zone — so `PORPUSE.md:361`'s "todo debe funcionar mediante drag & drop" is not
literally met.)

#### Where programming knowledge leaks in

Under the corrected user profile most of these are acceptable, but they should be
recorded:

- **Every form label is the raw Python parameter name.** `DynamicForm.tsx:249`
  renders `{p.name}` verbatim — `train_size`, `fold_strategy`, `n_jobs`,
  `session_id`, `use_gpu`. `ParameterCard` (`cards.py:61-69`) has no `label`
  field. For a developer this is arguably *better* than a friendly label, since
  it maps 1:1 onto the generated Python — but it should be a deliberate choice,
  not an accident.
- **Opaque compiler identifiers surface in the UI.** `<one_hot_encoding:s1>`
  placeholders from `compiler.py:30-31,112` appear in `remaining_columns` shown
  at `PipelineStudio.tsx:376`.
- **JSON textareas** on `ExperimentTemplates.tsx:178` (saving a template requires
  hand-writing `setup_params` JSON), `Monitoring.tsx:409`,
  `DriftReportsCard.tsx:167,179`, `PredictTester.tsx:103`,
  `TrialDetail.tsx:1783`, plus several admin screens.
- **Every LLM advisory ends in manual JSON transcription** —
  `AnalyzeDatasetModal.tsx:139-142` ("Copy values you like into the New
  Experiment wizard"), and the same in `ExperimentDesignerModal.tsx:187,190`,
  `DeploymentReviewModal.tsx:132`, `DriftAnalysisModal.tsx:167`,
  `FailureDebuggerCard.tsx:89`.

---

### §15 — Architecture — **Works**

`PORPUSE.md:385-393`: respect the existing architecture, break nothing, replace
nothing that already works, reuse PyCaret's engine, stay modular.

This has been honoured well, and it is the strongest section of the audit.

- **The Studio reuses the engine rather than forking it.**
  `compile_pipeline_spec` produces a real `sklearn.pipeline.Pipeline`
  (`compiler.py:117-155`) that is handed to the existing
  `Experiment(custom_preprocessing=...)` hook
  (`packages/engine/pycaret/core/experiment.py:271,306,324,584-596`) and executed
  through the existing `Run`/`Trial` dispatch (`runs/orchestrator.py:157-164`).
  **No new execution engine was introduced.** Proven independently by
  `packages/engine/tests/test_custom_preprocessing_hook.py:8-22,25-46` plus
  clustering/anomaly variants `:69-129`.
- **Additive, not replacing.** The classic `Experiment`/`setup_params` flow is
  untouched and still the only path `test_runs.py` exercises; `PipelineSpec` sits
  alongside it.
- **Train/test discipline is respected on the custom path.** The split happens at
  `core/experiment.py:568-573` and `preprocess_pipeline.fit(X_train)` at `:593`
  fits on training data only. That is the correct behaviour and worth naming
  explicitly, because it is the guardrail this product's user most depends on and
  most cannot verify.
- The six credentialed connectors needed **zero new API routes**, reusing the
  Phase-4 `Connection`/driver dispatch (`docs/revamp/STATUS.md:124`).

Two architectural blemishes, both about *catalogues*:

- **Two catalogues, two philosophies.** The step catalogue is registry-derived
  and self-updating (`steps/base.py:16,60-65`); the model and metric catalogues in
  the same file family are hand-written literals (`api/describe.py:34-424`). §7's
  breakage is the direct consequence.
- **Stale docstrings describing deleted code paths** (`describe.py:9-10,30-31`).
  A reader trusting them concludes §7 is solved.

Residual risks the repo already owns and has not closed
(`docs/revamp/STATUS.md:65-73`) remain open: the `BRPOP` job-loss window, the
connect-timeout folded into "no work", `runs/__init__.py` dragging sklearn into
every importer (~17 s per CLI invocation), and `db/session.py` binding its engine
at import time.

---

### Objetivo final — **Partial**

`PORPUSE.md:397-408` lists ten capabilities. Measured against recorded evidence:

| Capability | Verdict |
|---|---|
| upload a dataset | **Works** — `test_phase9_finish.py:113-171` uploads a real CSV and trains from it end to end (`:167-170` asserts `succeeded`) |
| automatically analyse data quality | **Missing as "automatically"** — §1b; the analysis is on-demand and is missing leakage, class balance, duplicate columns and a quality score |
| create one or several visual pipelines | **Works** — §3 |
| choose exactly which transformations on which columns | **Works** — §5 |
| train any algorithm for any of the five task types | **Partial** — classification and regression only in practice; §7 |
| configure hyperparameters automatically or manually | **Partial** — automatic only; §8 |
| compare models | **Partial** — scores only, no interpretation; §10 |
| save versions | **Partial** — §11 |
| download the pipeline and the trained model | **Works** for the pickle; **Partial** for everything else; §12 |
| deploy or integrate elsewhere | **Partial** — in-process serving works, portable bundle missing; §13 |

The one recorded full-stack execution
(`docs/superpowers/plans/2026-08-10-prod-compose-smoke-results.md`) is real and
valuable — HTTPS through Caddy, a Redis-dispatched worker run proven by a
worker-only heartbeat key, a MinIO artifact, a byte-identical streamed download.
But note what it exercised: **`plan=create` on the bundled `iris` sample**, i.e.
the *classic* Experiment path on a dataset baked into the image. It did not
exercise an uploaded dataset (which is exactly how the MinIO upload bug survived
it — `docs/revamp/STATUS.md:50`), and it did not exercise a `PipelineSpec` at all.
**The Pipeline Studio path — the product's headline feature — has never run
outside SQLite and an in-process orchestrator.**

---

## 5. Where `STATUS.md` and the code disagree

Recording these because the disagreement is itself a finding.

1. **`STATUS.md:123` presents sub-project C (recommendation engine) as shipped
   ✅, and `:89` records a further improvement to it.** Both are true of the
   engine and the endpoint. Neither mentions that **the feature has no UI at
   all** — zero occurrences of `recommend` in `apps/web/src`. A reader of
   `STATUS.md` would reasonably conclude the recommendation engine is a
   product feature. It is not; it is an unrouted endpoint.

2. **`STATUS.md:122` describes sub-project B as delivering "single/compare model
   selection".** True for classification and regression; for clustering, anomaly
   and time-series the dropdown is **empty**, because `list_models` returns `[]`
   (`api/describe.py:361-365,687-689`). Nothing anywhere records this.

3. **`packages/engine/pycaret/api/describe.py:9-10` and `:30-31` claim
   `list_available_models` goes "through the legacy containers to return the
   *complete, runtime-accurate* picture".** The legacy directory was deleted in
   session 46 (`STATUS.md:187-192`) and the function reads the static list
   (`:726-740`). The docstring documents a path that does not exist — and it is
   precisely the path §7 depends on.

4. **`packages/engine/pycaret/api/cards.py:100-101` documents
   `ModelCard.hyperparameters` as "Populated on demand by `describe_model`".** It
   never is: `grep -c "hyperparameters=" describe.py` → 0.

5. **`docs/revamp/DECISIONS.md:105` states the MLflow bundle was "Verified
   against a real, current MLflow (3.14.0) install: the generated bundle loads
   correctly via both `mlflow.pyfunc.load_model()` and `mlflow.sklearn.load_model()`
   and produces correct predictions."** The code comment at
   `exports/mlflow_export.py:96-97` says the opposite: "this bundle was **never**
   validated against a running `mlflow` install." Whichever is right, no
   repeatable check exists — `test_exports.py:339-355` only inspects filenames and
   YAML strings. A one-off manual verification that contradicts the source
   comment is not evidence.

6. **`api/data_sources.py:14-18` claims nine kinds register through
   `POST /workspaces/{id}/data-sources`; `:422-427` allows two.** And `:15` lists
   `s3` as supported while no `s3` driver is registered (`factory.py:52-62`).

7. **`api/data_sources.py:498-501` states the Refresh button clears the profile
   cache.** `refresh_dataset` (`connections.py:397-448`) never touches
   `_PROFILE_CACHE`.

8. **`test_exports.py:301` asserts in its docstring that "the other four formats
   are exercised on a core-only install".** False for `notebook`, which does a
   bare `import nbformat` (`exports/notebook.py:21`) against a package that lives
   in an extra (`services/api/pyproject.toml:106`).

9. **`docs/revamp/DECISIONS.md:94` rejects inferring the target from column names
   "outright" as "exactly what [PORPUSE.md §6] forbids".** `NewExperiment.tsx:103`
   `autoDetectTarget(columns)` does exactly that, client-side.

To STATUS.md's credit, it is unusually candid elsewhere — `:57-61` ("Not
verified — say this out loud"), `:63-73` (seven named residual risks), `:112` and
`:133` conceding the connectors are verified "at the query/URL-construction
boundary only", and `:75-77` admitting the CI gap it proved and did not close.
The problem is not dishonesty; it is that ✅ at the section level hides gaps at
the feature level.

---

## 6. What should **not** be built as specified

Four items in `PORPUSE.md` should be scoped differently or declined. Each is
argued, not just asserted.

### 6.1 §13 — "deploy using PyCaret's existing capabilities"

`PORPUSE.md:347` asks to deploy "utilizando las capacidades existentes de
PyCaret". Those capabilities are `deploy_model()`, `create_api()`,
`create_docker()` and `create_app()` — **all deliberately removed** and on the
kill list (`docs/revamp/KILL_LIST.md:25-26,61-69`), with `AGENTS.md`'s
non-negotiable #9 forbidding reintroduction. The spec is asking for something the
architecture has already decided against, for good reasons (the engine should not
ship a web server).

**Do instead:** treat the control plane's own `Deployment` + `serving.py` as *the*
deployment capability — which is what §13 actually needs — and spend the effort on
the genuinely missing half of §13, the portable artifact bundle (item 7 in the
plan). Do not resurrect `deploy_model`.

### 6.2 §12 — MLflow export

`PORPUSE.md:342` lists MLflow. `mlflow` is kill-listed, so the current
implementation hand-builds the directory contract from a remembered spec
(`exports/mlflow_export.py:79-110`), validated only against itself. That is the
worst of both worlds: a format whose entire value is interoperability, with
interoperability untested, and with the repo's own docs contradicting each other
about whether it was ever checked (section 5, item 5).

**Do instead:** either add a *test-only* dev dependency on `mlflow` and assert
`mlflow.pyfunc.load_model()` round-trips (no runtime dependency, kill list
untouched), or delete the format and document that users should
`mlflow.sklearn.log_model()` the exported joblib themselves — a one-liner for a
developer. Shipping an unverified MLflow bundle is worse than shipping none,
because it will fail in the user's MLflow, not in ours.

### 6.3 §14 — "todo debe funcionar mediante drag & drop"

For the corrected user profile, drag-and-drop is a means, not the point. The
canvas already has button-based equivalents for every drag operation
(`PipelineStepBlock.tsx:118-131`, `StepCatalogPanel`'s `+ Add`), which are more
accessible, keyboard-navigable and — not incidentally — actually testable.
Extending DnD to dataset upload and other surfaces to satisfy the literal wording
would add untestable surface for no gain to a developer.

**Do instead:** keep DnD where it aids comprehension (assembling the chain), keep
the button path as the tested, accessible equivalent, and drop "everything must
be drag & drop" as a goal.

### 6.4 §4 — "Embeddings"

`PORPUSE.md:176` lists Embeddings alongside TF-IDF and Bag of Words. A real
implementation means a transformer model, which means `torch` or
`sentence-transformers` — hundreds of megabytes, a GPU story, a model-download
story, and a large new dependency surface, all for one step in a catalogue of 29.
The current stand-in (TF-IDF + TruncatedSVD, `steps/text.py:62-65`) is honest
about what it is.

**Do instead:** rename the step to `svd_text_features` so it stops claiming to be
something it is not, and treat real embeddings as an opt-in extra only if a user
asks. Do not add a deep-learning dependency to satisfy a one-word bullet.

### 6.5 A note on §2 and LLMs

`PORPUSE.md:217` forbids generative AI in the **recommendation engine** (§6) and
is silent about §2. That silence should be read narrowly: **task detection must
also be deterministic.** It is a decision the platform makes on the user's behalf
that changes every downstream default; it must be reproducible, explainable, and
must work without an API key. The LLM path may *supplement* it. It must not be
the only implementation, which is what it is today.

---

## 7. Implementation plan

Ordered by value to **a developer who does not know ML**, not by technical
tidiness.

### The governing argument: prove before you build

For this user, the ranking rule is not "a broken feature is worse than no
feature" — a developer can route around a broken feature. It is stronger and more
specific: **this user's entire relationship with the platform is trust in its ML
judgement, because they cannot audit that judgement themselves.** They can check
whether a button works. They cannot check whether a leakage warning is right,
whether the train/test split was honoured, or whether an ONNX export predicts the
same thing as the pipeline it came from. They will trust the platform exactly as
far as it behaves predictably, and will fall back to a notebook the moment it
doesn't.

That has a sharp consequence for ordering: **an unverified correctness-critical
path is worth less than nothing, because it converts silent wrongness into
confident wrongness.** An ONNX model that predicts differently from its source
pipeline (§12), a Snowflake driver whose column parsing was invented by its own
test (§1a), a leakage check that can never fire (§1b) — each of these is a
feature that will produce a wrong answer with no error message. That is the worst
possible failure mode for someone who cannot evaluate the answer.

So items 1-3 below are verification and correctness, not construction. But note
that item 1 is also the largest *feature* win in the list — the highest-value
work happens to be finishing something already built rather than starting
something new.

---

### Tier 1 — the ML judgement this user came for

**1. Wire the recommendation engine into the Pipeline Studio.**
*Delivers:* the user opens a pipeline for their dataset and sees "RobustScaler on
`income` — 12% of values fall outside 1.5×IQR", with Accept / Edit columns /
Dismiss per recommendation. Accepting inserts the step into the canvas.
*Serves:* §6 (and much of §2's spirit).
*Size:* Small-Medium. The backend is complete, tested and target-aware
(`api/recommendations.py:60-104`); acceptance is copying step dicts into
`steps_json` through CRUD that already exists
(`endpoints.ts:930,941`; `PipelineStudio.tsx:203-209`), per the original design
(`docs/superpowers/specs/2026-07-18-recommendation-engine-design.md:37-42`). The
work is one endpoint binding, one panel component, and tests.
*Depends on:* nothing.
*Why first:* it is the single highest ratio of user value to effort in the entire
repo. The product's differentiating feature is finished and unplugged. For a user
whose scarce resource is ML judgement, this is the feature.

**2. Deterministic leakage, class-balance and quality signals in the profile.**
*Delivers:* on any dataset with a known target, a warning list that includes
"`total_charges` correlates 0.98 with target `churn` — likely leakage",
"target `churn` is 94/6 — consider stratification and prefer F1 over accuracy",
"columns `a` and `b` are identical", plus a quality score.
*Serves:* §1b items 8, 9, 12, 13 — the four missing ones.
*Size:* Medium. `_compute_dataset_profile` (`data_sources.py:579`) needs an
optional `target` parameter (resolvable by the same conservative
`Experiment.target` logic already written at `api/recommendations.py:30-56`),
plus four computations: `df.T.duplicated()` for duplicate columns; per-feature
target correlation / mutual information for leakage; `value_counts` ratio on the
target for balance; a weighted roll-up for the score. Also **fix the two unit
bugs** in `DatasetExploreModal.tsx:97,100` (comparing fractions against 80 and 50)
and add the missing test file that would have caught them.
*Depends on:* nothing.
*Why second:* leakage is the mistake this user cannot catch unaided and the one
that silently produces a great-looking useless model. Today the only leakage
signal in the product is dead code and an LLM prompt.

**3. Prove the correctness-critical paths that already exist.**
*Delivers:* confidence, and the discovery of whatever is currently wrong.
*Serves:* §5, §12, §3, §1a.
*Size:* Medium, and separable into independently valuable pieces:
  - **a.** One test asserting *transformed values* out of a compiled pipeline —
    `standard_scaler` on a scoped column yields ~zero mean, an unscoped column is
    bit-identical (§5). Today every compiler assertion is a row count.
  - **b.** A parametrised test compiling and fitting **each** of the 29 registered
    step ids (§4). 22 have never been through `ColumnTransformer` +
    `set_output("pandas")`, which has broken steps before
    (`compiler.py:188-203`). `target_encoding` is the likeliest failure.
  - **c.** Add `onnxruntime` to the `export` extra and assert
    `np.allclose(onnx_predictions, sklearn_predictions)` (§12). Without this the
    ONNX export is a coin flip.
  - **d.** Execute the generated Python script in a subprocess and the notebook
    with `nbclient`, comparing outputs to `/predict` (§12). Both currently claim
    to be runnable on the strength of a `compile()` call.
  - **e.** Fix `exports/notebook.py:21` to guard its `nbformat` import the way
    `onnx_export.py:68-72` does, so a core-only install gets 422 not 500.
  - **f.** A multi-step `PipelineSpec` execute test asserting `custom_preprocessing`
    was non-None and the feature count changed (§3).
*Depends on:* nothing.
*Why third and not first:* items 1 and 2 add capability this user has none of;
item 3 protects capability they already have. But 3(c) in particular should not
slip — an ONNX export that predicts differently from its source is exactly the
confident-wrongness failure described above.

---

### Tier 2 — the algorithms and the results

**4. Derive the model and metric catalogues from the engine registries.**
*Delivers:* all 111 models across all five task types appear automatically;
clustering, anomaly and time-series stop showing an empty dropdown; new engine
algorithms appear with no code change, as §7 demands.
*Serves:* §7 (and unblocks §8).
*Size:* Medium. Replace the literals in `api/describe.py:34-424` with a call
through `get_all_model_containers()` — which exists in all five registries
(`containers/models/*.py:436,449,1612,1951,2922`) and is already used by
`Experiment.models()` (`core/experiment.py:1946`). Map container → `ModelCard`.
Do the same for metrics. Delete the stale docstrings at `describe.py:9-10,30-31`.
Add a test asserting the catalogue is non-empty for **all five** tasks.
*Depends on:* nothing. Note `api/model_library.py:88` and
`PipelineStudio.tsx:93-96` inherit the fix for free.

**5. Populate `ModelCard.hyperparameters` and render a manual mode.**
*Delivers:* selecting an algorithm shows every hyperparameter with its type,
default and range; a per-model Automatic / Manual toggle.
*Serves:* §8.
*Size:* Medium. Backend: derive `ParameterCard`s from the container's
`tune_grid`/`tune_distributions` (which carry real ranges) plus
`inspect.signature` on the estimator for defaults and types — the field and the
contract already exist (`cards.py:100-101,115`). Frontend: `DynamicForm.tsx` is
already 100% data-driven and tested (`DynamicForm.test.tsx:8-12`) and can render
these unchanged; add the toggle to `ModelSelectionPanel.tsx` and stop discarding
the field at `types.ts:520`. Call the per-model route
(`api/describe.py:30-37`) that is currently never called.
*Depends on:* **item 4** — hyperparameters should come from the same container
objects, so deriving the catalogue first avoids doing the traversal twice.
*Note for this user:* a developer benefits from seeing the whole knob surface with
defaults far more than a non-programmer would. Keep the raw parameter names —
they map 1:1 onto the generated Python of §12, which is a feature.

**6. Make the comparison answer "is this any good?"**
*Delivers:* the leaderboard gains training time, model size and feature count as
sortable columns; every metric carries a one-line explanation of what it measures
and which direction is better; a `dummy` baseline row is always present so the
user can see how much the model beats guessing; the train-vs-holdout gap is
surfaced as an overfitting signal.
*Serves:* §10, and the interpretation need the corrected user profile elevates.
*Size:* Medium. Training time (`db/models.py:360`) and model size (`:381`) are
**already captured and already returned** by `api/runs.py:219,223` — this is
display work in `TrialsCard.tsx:387-413` and `TrialCompare.tsx`. Feature count
needs one line at artifact-write time. Metric descriptions need filling in at
`describe.py:391-419`, where most are empty strings. Inference time needs a
timed `predict` on the holdout during trial finalisation.
*Depends on:* nothing, though it pairs naturally with item 4's metric work.
*Explicitly deterministic:* this must not route through the LLM. Today the only
explanation surface is `RunExplainerCard.tsx:23` → `llmApi.explainRun`, which
requires an API key and is advisory by design.

---

### Tier 3 — task selection, connectors, and the rest

**7. Deterministic problem-type suggestion.**
*Delivers:* on selecting a dataset and a target, the wizard proposes a task type
with a stated reason ("`churn` has 2 distinct values in 5,000 rows → binary
classification"), pre-selected but freely overridable (`PORPUSE.md:54`).
*Serves:* §2.
*Size:* Small. Every input already exists in the profile — `kind`, `unique`,
`is_constant`, `is_id_like`, dtype (`data_sources.py:629-650`). Rules: datetime
index + one numeric series → time series; no target → clustering or anomaly;
target with ≤ ~20 discrete values or a non-numeric dtype → classification;
continuous numeric target → regression. Add `suggested_task` + `reason` to the
profile response and consume it at `NewExperiment.tsx:170`. Also **remove or
justify `autoDetectTarget` (`NewExperiment.tsx:103`)**, which violates
`DECISIONS.md:94`.
*Depends on:* item 2 is a natural companion (both extend the profile with
target-aware output) but not a hard prerequisite.

**8. A portable model bundle.**
*Delivers:* one authenticated call returns a zip containing the fitted pipeline,
the generated Python script, `requirements.txt` with pinned versions, the input
schema and a README — everything needed to run the model in another application.
*Serves:* §13's second half (`PORPUSE.md:349`), and §12 by making the four
unsurfaced formats discoverable.
*Size:* Small-Medium. All the pieces exist (`api/runs.py:595,688`,
`exports/*`); this is an assembling route plus a UI button on `TrialDetail.tsx`.
*Depends on:* item 3(c,d) — do not ship a bundle whose script and ONNX have never
been executed.
*Why it matters more for a developer than a non-programmer:* this user's exit
path into their own codebase is a first-class feature, not a fallback.

**9. Connector reality-check, in priority order.**
*Delivers:* the connectors either work against real servers or are labelled
honestly.
*Serves:* §1a.
*Size:* Medium, and explicitly staged:
  - **a.** Docker-compose-based integration tests, gated behind a marker, for
    **Postgres and MySQL** — the two most likely to be used. This is the same
    gap the repo already identified for migrations and chose not to close
    (`docs/revamp/STATUS.md:75-77`); one Postgres service container serves both.
  - **b.** `respx`-based transport tests for the **HTTP** connector, plus
    **real pagination** (`next` / `next_page_token` / `Link` / cursor) — today
    `http_driver.py:84-99` fetches page 1 and calls it the dataset, which is a
    silent-wrong-answer bug, not a missing feature.
  - **c.** Replace the SQLite substitution for **SQL Server and Oracle** — at
    minimum stop monkeypatching `_inject_top` and `_paginate` away
    (`test_datasource_driver_mssql.py:165`, `test_datasource_driver_oracle.py:169`),
    so the one dialect-specific behaviour each driver has is actually executed.
  - **d.** For **BigQuery and Snowflake**, either obtain trial credentials for a
    gated job or **mark them experimental in the UI**. The Snowflake
    `description`-tuple parsing (`snowflake_driver.py:109-111`) is fiction
    validated against fiction (`test_datasource_driver_snowflake.py:59-65`);
    shipping it as equal to CSV is the misleading part.
  - **e.** Fix the three latent defects: the unregistered `s3` kind
    (`data_sources.py:65` vs `factory.py:52-62`), the docstring/allowlist
    contradiction (`:14-18` vs `:422-427`), and the never-busted profile cache
    (`:498-501` vs `connections.py:397-448`).
*Depends on:* nothing.
*Why this tier and not higher:* the three proven connectors (CSV, Excel, Parquet)
cover the overwhelming majority of a first-time user's needs, and a developer can
export from their warehouse to a file. The urgency is honesty, not capability —
which is why (d) offers labelling as an acceptable outcome.

**10. Close the §14 verb gaps: copy, save-as-template, delete.**
*Delivers:* duplicate a pipeline (including onto a different dataset), save one as
a reusable template, delete one.
*Serves:* §14, §3, §11.
*Size:* Small-Medium. Three routes on `api/pipeline_specs.py` (clone, template
CRUD, delete) plus buttons on `PipelineStudioList.tsx`. Note the existing
`ExperimentTemplates` feature (`api/templates.py`) is a different object and
should not be overloaded.
*Depends on:* nothing.

**11. Complete versioning: dataset version history and pipeline-spec restore.**
*Delivers:* a Dataset version list with the ability to pin a run to an earlier
snapshot; an explicit "restore this version" on a pipeline spec rather than
navigate-and-resave.
*Serves:* §11.
*Size:* Small-Medium. The columns exist (`db/models.py:1310-1312`, `:259-260`);
this is routes and UI. Experiment-level versioning should be **declined** unless
a concrete need appears — an Experiment is already a thin container over
versioned PipelineSpecs and immutable Run snapshots, so versioning it adds a
table for little gain.
*Depends on:* nothing.

**12. Optimizer selection.**
*Delivers:* a choice of no tuning / random / grid, exposed in the UI.
*Serves:* §9.
*Size:* Small for grid (add `search_algorithm` to `supervised.py:375-386`,
dispatching to `GridSearchCV`, mirroring what `time_series.py:944,1002` already
does), plus a selector in `TrialActionDialog.tsx`. Adapting
`tune_distributions` → scipy distributions (`supervised.py:499-505`) is a
separate small piece that makes random search meaningfully better.
*Depends on:* item 5 (a user who cannot see hyperparameters has no use for a
search-space choice).
*Bayesian / Optuna: recommend deferring.* Each needs a new dependency and an ADR
(`AGENTS.md`). For this user, a well-chosen random search over a correct space
beats a Bayesian search they cannot configure. Revisit once item 5 makes search
spaces visible.

**13. Per-step execution timing.**
*Delivers:* the "execution time" field §14 asks each block to show.
*Serves:* §14.
*Size:* Medium — it requires instrumenting the step layer, which has **no timing
at all** today (no `perf_counter`, no `EventKind` in
`packages/engine/pycaret/steps/`), most likely as a timing wrapper inside
`compile_pipeline_spec` (`compiler.py:117-155`) emitting engine events.
*Depends on:* nothing.
*Ranked last deliberately:* `PipelineStepBlock.tsx:8-11` already chose to show
nothing rather than fabricate a number, which is the right call. For a
preprocessing chain that runs in milliseconds, per-step timing is close to pure
decoration. Do this when someone asks.

---

### Explicitly not scheduled

- Resurrecting `deploy_model` / `create_api` / `create_docker` (§6.1).
- Real transformer embeddings (§6.4) — rename the step instead.
- Universal drag-and-drop (§6.3).
- Experiment-level versioning (item 11).
- Bayesian / Optuna optimizers (item 12) — defer, do not decline.
- Plain-language error rewriting — per the corrected user profile, errors must be
  accurate, not friendly. The `ObjectStoreError: not an s3 URI` class of message
  is fine.

---

## 8. The one-line summary

The engine work is good and the architecture has been respected (§15). The
recurring failure is not bad code — it is **code that was built and never
connected, or connected and never exercised**: a recommendation engine with no
UI, a model catalogue that returns an empty list for three of five task types, a
`hyperparameters` field that is always empty, a leakage badge that can never
render, an ONNX export that has never been executed, and eight connectors that
have never touched a real server. For a developer who does not know ML, the
fastest route to a product worth trusting is to finish plugging in what is
already built (items 1-2), prove the parts whose wrongness would be silent
(item 3), and only then extend.
