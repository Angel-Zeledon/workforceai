# Deterministic Recommendation Engine (Sub-project C)

Status: draft, implemented
Origin: `PORPUSE.md` §6, decomposed as sub-project C of the "visual ML
platform" vision (see sub-project A's design doc,
`docs/superpowers/specs/2026-07-12-pipeline-studio-engine-design.md`,
for the full five-way decomposition).

## 1. Scope

Build a rule-based (deterministic, no LLM/generative-AI) engine that
takes the already-computed dataset profile (`_compute_dataset_profile`
in `services/api/pycaret_server/api/data_sources.py`) and produces an
ordered list of recommended `PipelineSpec` steps, each in the exact
`{id, type, columns, params, enabled}` shape `PipelineSpec.steps_json`
already uses, annotated with a human-readable `reasoning` string.

Must cover (PORPUSE.md §6, verbatim examples):

1. `StandardScaler` when a numeric column's distribution is
   approximately normal.
2. `RobustScaler` when a numeric column has many outliers.
3. One-Hot Encoding when a categorical column has low cardinality.
4. Frequency Encoding when a categorical column has high cardinality.
5. Drop constant columns.
6. Drop highly correlated columns.
7. PCA when there are hundreds of variables.
8. Type-appropriate imputation (numeric vs. categorical).

Plus one bonus rule that falls directly out of the same profile data
the "drop constant columns" rule uses (`is_id_like`, already computed
and already surfaced as a `warnings` entry): drop ID-like columns
(every value unique) since they carry no learnable signal and
poison distance-based models. Documented here so it's not a surprise
in the diff, but not counted against the "8 rules" requirement.

The user can accept, tweak, or ignore each recommendation — this
sub-project only produces the ordered list + reasoning; acceptance is
just "copy some/all of these dicts into a `PipelineSpec.steps_json` via
the existing CRUD endpoints from sub-project A." No new mutation
endpoint is needed for "accept."

## 2. Where the logic lives

**Decision: engine-side, `packages/engine/pycaret/steps/recommender.py`.**

The alternative (server-side service module under
`services/api/pycaret_server/`) was considered because the input
(profile) is currently only computed server-side and the output
targets a server-side entity (`PipelineSpec.steps_json`). But:

- The profile dict is already fully JSON-safe / plain Python (dicts,
  lists, floats, strings) — no SQLAlchemy objects, no FastAPI request
  context. Nothing about computing recommendations from it requires a
  database, a session, or an HTTP request.
- `PipelineSpec.steps_json` is *itself* just a plain list of dicts
  (`list[dict[str, Any]]` in `PipelineSpecCreate`/`PipelineSpecUpdate`,
  `services/api/pycaret_server/api/schemas.py`) — producing that shape
  doesn't require importing anything from `pycaret_server`.
- The engine already owns the step catalog (`STEP_REGISTRY`,
  `pycaret/steps/base.py`) that the recommendations reference by
  `type` — keeping the rules next to the catalog they recommend from
  means one file to check when a step id changes name or gets removed.
- A pure `profile: dict -> list[dict]` function is trivially reusable
  from a notebook, a CLI, or a future batch-recommendation job, with
  zero server bootstrapping. It's also the cheapest possible thing to
  unit test — no `TestClient`, no SQLite fixture, no auth bootstrap.
- Consistent with "the engine is stateless" (`AGENTS.md` non-negotiable
  #1) and with how `pycaret/steps/compiler.py::simulate_schema` already
  works: pure functions over plain data, no I/O.

The server side becomes a thin adapter: a new route that (a) calls the
*existing* `dataset_profile()` route function to get the profile dict
(reusing 100% of its CSV/driver-reading branches, its cache, its
`_require_access` check — zero duplicated I/O logic) and (b) passes
that dict straight into `pycaret.steps.recommender.recommend_steps()`.

## 3. Rule set

All thresholds are module-level constants in `recommender.py` so they
read as documented policy, not magic numbers scattered through the
logic.

| Constant | Value | Meaning |
|---|---|---|
| `NORMAL_SKEW_MAX` | 0.5 | `abs(skew) <=` this → "approximately normal" |
| `NORMAL_KURTOSIS_MAX` | 1.0 | `abs(excess kurtosis) <=` this → "approximately normal" |
| `MANY_OUTLIERS_PCT` | 0.05 | IQR-outlier fraction of rows above this → "many outliers" |
| `LOW_CARDINALITY_MAX_UNIQUE` | 10 | categorical `unique <=` this → "low cardinality" |
| `HIGH_CARDINALITY_MIN_UNIQUE` | 20 | categorical `unique >` this → "high cardinality" |
| `HIGH_CORRELATION_THRESHOLD` | 0.95 | abs(Pearson r) above this → "highly correlated" |
| `MANY_VARIABLES_THRESHOLD` | 100 | total column count `>=` this → "hundreds of variables" |

A column is excluded from every rule below (other than the
constant/id-like drop rules themselves) once it is flagged
`is_constant` or `is_id_like` — recommending a scaler or encoder for a
column already being dropped is noise, not a recommendation.

Steps are emitted in a fixed pipeline-shaped order so a naive "accept
all" produces a runnable pipeline: structural drops → imputation →
encoding → scaling → dimensionality reduction. Each rule that matches
multiple columns emits **one** step covering all matching columns
(mirrors how a `PipelineSpec` step already scopes to a `columns: [...]`
list via `ColumnTransformer`) rather than one step per column — keeps
the recommended list short and matches how a user would actually build
the pipeline by hand.

1. **Drop constant columns** (`drop_columns`) — any column with
   `is_constant: true`. One step, `columns` = all such names.
2. **Drop ID-like columns** (`drop_columns`, bonus rule) — any column
   with `is_id_like: true` (and not already constant). Separate step
   from #1 so the reasoning stays specific per group.
3. **Drop highly correlated columns** (`correlation_removal`) — scan
   the profile's `correlations.matrix` (upper triangle) for any pair
   with `abs(r) > HIGH_CORRELATION_THRESHOLD`; if any found, emit one
   step targeting the union of numeric columns involved (excluding
   constant/id-like), `params={"threshold": HIGH_CORRELATION_THRESHOLD}`.
   Reuses the *existing* `correlation_removal` step type as-is
   (`pycaret/steps/dimensionality.py::CorrelationRemovalStep`) rather
   than inventing a new one — it already does exactly "drop one column
   from each pair above a threshold" via
   `ColumnTransformer`-compatible `fit`/`transform`, so the
   recommendation only needs to pick which columns feed it.
4. **Imputation, numeric** (`imputation`, `strategy="median"`) — any
   numeric, non-constant, non-id-like column with `missing > 0`. Median
   is used unconditionally (robust to skew/outliers, unlike mean) —
   simpler and safer as a blanket default than branching on skew here
   too.
5. **Imputation, categorical** (`imputation`, `strategy="most_frequent"`)
   — any categorical/text/boolean, non-constant, non-id-like column
   with `missing > 0`.
6. **One-Hot Encoding** (`one_hot_encoding`) — categorical columns
   (excluding constant/id-like) with `unique <= LOW_CARDINALITY_MAX_UNIQUE`.
7. **Frequency Encoding** (`frequency_encoding`) — categorical columns
   (excluding constant/id-like) with `unique > HIGH_CARDINALITY_MIN_UNIQUE`.
   (Columns strictly between the two thresholds get no encoding
   recommendation — deliberately a gap rather than an arbitrary
   tie-break; the user picks for that band.)
8. **Robust Scaler** (`robust_scaler`) — numeric columns (excluding
   constant/id-like) whose `outliers_iqr / n_rows > MANY_OUTLIERS_PCT`.
   Checked *before* the normality rule below so an outlier-heavy column
   never also gets a StandardScaler recommendation.
9. **Standard Scaler** (`standard_scaler`) — numeric columns (excluding
   constant/id-like, and excluding anything already claimed by rule 8)
   with `abs(skew) <= NORMAL_SKEW_MAX` and
   `abs(kurtosis) <= NORMAL_KURTOSIS_MAX`.
10. **PCA** (`pca`) — only when total column count
    (`shape.cols`) `>= MANY_VARIABLES_THRESHOLD`. Targets every numeric
    column (excluding constant/id-like). `n_components` heuristic (no
    eigenvalues available from the profile, so this is intentionally
    conservative): `min(50, max(2, numeric_count // 5))` — roughly keep
    a fifth of the numeric features, capped at 50, floored at 2.

Each recommendation is a dict:

```python
{
    "step": {
        "id": "<uuid4>",
        "type": "<step type id from STEP_REGISTRY>",
        "columns": [...],
        "params": {...},
        "enabled": True,
    },
    "rule": "drop_constant_columns",       # stable rule name, for tests/telemetry
    "reasoning": "col1, col2 son constantes (1 valor único) — no aportan señal; se recomienda eliminarlas.",
}
```

`reasoning` strings are in Spanish (matching PORPUSE.md's own language
and its example reasoning strings) and always name the specific
column(s) and the specific number/percentage that triggered the rule,
per the "cada recomendación debe explicar el motivo" requirement.

`recommend_steps()` takes the profile dict and returns
`list[dict]` — no experiment/task context needed since every rule
reads only column-level stats + the correlation matrix + the total
column count.

## 4. API contract

New route, new router file (additive — `data_sources.py`'s existing
route/behavior is untouched):

```
GET /api/v1/data-sources/{data_source_id}/recommendations?sample_rows=10
```

Mounted in `services/api/pycaret_server/api/recommendations.py`,
registered in `app.py`'s router list. Follows the exact auth pattern of
`data_sources.dataset_profile`: look up the `DataSource`, 404 if
missing, `_require_access(user, db, ds.workspace_id)`, then call
`data_sources.dataset_profile(data_source_id, user, db, sample_rows)`
directly (plain function call — it's decorated as a FastAPI route but
is just a normal Python function; nothing stops calling it in-process)
to get the exact same profile payload the EDA dashboard sees, and feed
it into `pycaret.steps.recommender.recommend_steps()`.

Response shape:

```json
{
  "data_source_id": "...",
  "recommendations": [
    {
      "step": {"id": "...", "type": "drop_columns", "columns": ["region"], "params": {}, "enabled": true},
      "rule": "drop_constant_columns",
      "reasoning": "region es constante (1 valor único en 500 filas) — no aporta señal; se recomienda eliminarla."
    }
  ]
}
```

No new DB table — recommendations are computed on demand from the
existing profile and not persisted. If a user "accepts" one, the
existing `PATCH /pipeline-specs/{id}` (sub-project A) is how it lands
in a real spec; that's a client-side concern (sub-project B territory),
not this sub-project's.

## 5. Testing strategy

- Engine-side unit tests (`packages/engine/tests/test_recommender.py`):
  build small hand-crafted profile-shaped fixture dicts (matching
  `_compute_dataset_profile`'s exact output shape) for each of the 10
  rules in isolation, plus one combined "kitchen sink" fixture, and
  assert the right step type + columns + reasoning substring comes out
  for each. No pandas/DB involved — pure dict-in/list-out.
- One thin server-side integration test
  (`services/api/tests/test_recommendations_api.py`) that uploads a
  small CSV with an engineered constant column + a skewed/outlier
  numeric column + a low-cardinality categorical column through the
  real upload endpoint, then hits the new `/recommendations` endpoint
  and asserts the expected rule names appear — this is the only place
  that exercises the full stack (upload → profile → recommend → JSON).

## 6. Non-goals

- No persistence of recommendations (no new table).
- No "apply" endpoint that mutates a `PipelineSpec` directly from a
  recommendation — sub-project B's UI does that via the existing PATCH
  endpoint once a user picks which ones to keep.
- No model-selection recommendations (which algorithm to train) — out
  of PORPUSE.md §6's scope, which is transformation recommendations
  only.
- No changes to `_compute_dataset_profile` or any existing endpoint
  behavior.
