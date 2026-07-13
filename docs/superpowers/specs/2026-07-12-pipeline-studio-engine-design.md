# Pipeline Studio — Engine & Data Model (Sub-project A)

Status: draft, pending user review
Origin: `PORPUSE.md` (repo root) — the full "visual ML platform" vision.
This is the **first of five sub-projects** decomposed from that vision:

- **A. Pipeline Studio — engine & data model** (this document)
- B. Pipeline Studio — visual drag & drop editor (frontend, depends on A)
- C. Deterministic recommendation engine (depends on A, feeds B)
- D. Additional data source connectors (independent)
- E. Additional export formats (independent)

## 1. Scope and non-goals

PORPUSE.md's core, uncontested idea (§3, called out as "la funcionalidad
principal") is a pipeline made of ordered, column-scoped transformation
blocks, ending in one or more algorithms, with multiple independent
pipelines allowed per dataset. Everything else the document asks for
either already exists in this repo (model/hyperparameter introspection,
auto-EDA, model comparison via Run/Trial, pipeline versioning, model
registry, deployment) or belongs to a later sub-project.

**This sub-project delivers:**

- A new data model (`PipelineSpec`) representing that visual recipe:
  ordered steps (each scoped to specific columns) + a model-selection
  step (single algorithm or a compare-many set), versioned, scoped to
  one dataset.
- An engine-side introspectable step catalog (~25 transform types from
  PORPUSE.md §4) and a compiler that turns a `PipelineSpec`'s steps into
  a real `sklearn.pipeline.Pipeline`.
- Backend CRUD + validate + execute endpoints for `PipelineSpec`,
  wired into the *existing* `Run`/`Trial` execution machinery.

**Explicitly out of scope for this sub-project:**

- Any new frontend UI (no drag & drop editor — sub-project B).
- The deterministic recommendation engine (sub-project C) — it will
  read `PipelineSpec`/dataset-profile data produced here, but designing
  its rules is a separate spec.
- New data connectors or export formats (D, E).
- Changing the existing classic `Experiment`/`setup_params` flow in any
  way. It keeps working exactly as it does today.

## 2. Relationship to existing `Experiment`/`Run` model

Today, one `Experiment.setup_params` is a flat dict of global `setup()`
flags (imputation strategy, encoding, scaling — applied uniformly to
all columns of the matching dtype), and a `Run` compares N algorithms
against that single fixed preprocessing.

PORPUSE.md asks for something structurally different: ordered,
user-defined steps, each scoped to specific columns, with multiple
independent recipes per dataset. Rather than extend `setup_params` to
carry this (high risk: touches `ExperimentConfigForm.tsx`, the LLM
`dataset_analysis` consultation's config shape, and the engine's
`setup()` flag parsing — all working, live contracts), this design adds
`PipelineSpec` as a **new, additive entity**. The classic Experiment
flow is untouched. The only shared touchpoint with existing code is a
single branch inside `RunOrchestrator` (§5) at the point where it
builds the preprocessing pipeline.

This trades a short-term duplication (two ways to configure a training
run) for zero regression risk on a system that already works — matching
PORPUSE.md §15's own instruction not to break or replace existing,
working components.

## 3. Data model

New table `pipeline_specs` (named to avoid colliding with the existing
`Pipeline` table, which stores *fitted* artifacts with its own
`family_id`/`version` versioning):

| Field | Type | Notes |
|---|---|---|
| `id` | PK | |
| `project_id` | FK → `projects` | |
| `dataset_id` | FK → `datasets` | a specific dataset version/snapshot |
| `name` | str | |
| `task` | enum | `classification`\|`regression`\|`clustering`\|`anomaly`\|`time_series` |
| `target_column` | str, nullable | required for supervised tasks |
| `family_id` | str | groups versions of the same pipeline definition |
| `version` | int | increments within a family |
| `steps_json` | JSON | ordered list of step definitions (below) |
| `model_selection_json` | JSON | single model or compare-many set + tuning config |
| `created_by`, `created_at`, `updated_at` | | |

Each entry in `steps_json`:

```json
{
  "id": "step-uuid",
  "type": "standard_scaler",
  "columns": ["Edad", "Ingreso", "Precio"],
  "params": { "with_mean": true },
  "enabled": true
}
```

`enabled: false` lets a step be temporarily disabled without deleting
it (PORPUSE.md §14).

**Versioning:** every edit to a `PipelineSpec` creates a new row
(same `family_id`, `version + 1`) rather than mutating in place — the
same pattern already used by the `Pipeline` artifact table. "Roll back"
means executing (or cloning forward) an older version; nothing is ever
overwritten.

**Execution linkage:** executing a specific `PipelineSpec` version
creates a `Run` (existing table) carrying a new `pipeline_spec_id` +
`pipeline_spec_version` FK pair. The fitted-artifact `Pipeline` row
that promotion already produces today gains the same FK pair, so a
deployed model can be traced back to the exact visual recipe that
produced it.

## 4. Engine: step registry and compiler

**Step introspection** mirrors the existing `ModelCard`/`ParameterCard`
pattern (`packages/engine/pycaret/api/schemas.py`,
`docs/for_agents/INTROSPECTION_API.md`). A new `StepCard` (frozen
dataclass, `.to_dict()`) exposes, per registered transform type:

- `id`, `name`, `description`, `category` (scaling / encoding /
  imputation / dimensionality / feature-selection / outliers /
  datetime / text / structural)
- `param_schema: list[ParameterCard]` — reuses the existing parameter
  schema type so the same dynamic-form rendering approach used for
  hyperparameters today works for step parameters too.
- `applicable_dtypes` — the column kinds (numeric/categorical/datetime/
  text/boolean) this step may legally operate on.

Two new introspection functions, `list_steps()` and
`describe_step(id)`, parallel to `list_models`/`describe_model`. This
directly benefits sub-project B: the frontend can render a config form
for any block without hardcoding it, and adding a new transform type
later is registering one class — no UI or engine-core changes (same
principle PORPUSE.md §7 asks for algorithms).

**v1 step catalog:** all ~25 transformations listed in PORPUSE.md §4
(structural: drop/rename columns, change dtype; imputation; scalers:
Standard/MinMax/Robust/MaxAbs/Normalizer/QuantileTransformer/
PowerTransformer; encoders: One-Hot/Ordinal/Frequency/Target/Binary/
Label; transforms: Log/Box-Cox/Yeo-Johnson; PCA; feature selection;
low-variance removal; correlation removal; Winsorization; outlier
treatment; date extraction; cyclical variables; TF-IDF; Bag of Words;
embeddings). Implementation should extract/reuse the transformer
logic already built into `core/experiment.py`'s internal
`ColumnTransformer` construction wherever an equivalent already exists,
rather than reimplementing it. The `embeddings` step may require a new
dependency; check `docs/revamp/KILL_LIST.md` and log any new
top-level dependency in `docs/revamp/DECISIONS.md` per AGENTS.md.

**Compiler (`compile_pipeline_spec`):** translates an ordered
`steps_json` into a real `sklearn.pipeline.Pipeline`. Each step is
wrapped as `ColumnTransformer([(step.id, transformer, step.columns)],
remainder="passthrough")`; all such wrapped steps are chained, in
order, inside one `Pipeline`, with the model-selection step's
estimator(s) appended last. No bespoke execution engine — this is
pure, idiomatic sklearn composition.

**Schema simulation:** steps that add/remove/rename columns (drop,
one-hot expansion, PCA, feature selection) change what columns exist
for every subsequent step. The compiler must track this evolving
column schema (simulating `.get_feature_names_out()` chaining) so a
step's `columns` list is validated against the schema *as it exists at
that point in the chain* — not the original dataset's raw schema. This
same simulation is reused by validation (§6) and will later back
sub-project B's "columns available at this block" UI.

## 5. Backend API and execution

New router `pipeline_specs.py`, following existing router conventions:

- `POST /projects/{project_id}/pipeline-specs` — create (version 1, new `family_id`)
- `GET /projects/{project_id}/pipeline-specs` — list latest version per family, filterable by `dataset_id`
- `GET /pipeline-specs/{id}` — get one version
- `GET /pipeline-specs/family/{family_id}/versions` — version history
- `PATCH /pipeline-specs/{id}` — edit → creates and returns a new version row
- `POST /pipeline-specs/{id}/validate` — dry-run validation (§6), no execution
- `POST /pipeline-specs/{id}/execute` — triggers a `Run` via the existing `RunOrchestrator`, linked via `pipeline_spec_id`/version
- `GET /pipeline-steps/catalog` — exposes `list_steps()` over HTTP, same shape as the existing `model_library`/`describe` endpoints

Auth follows the existing workspace/project role checks already
enforced on other project-scoped routers — no new permission concept.

**The one touchpoint with existing code:** inside `RunOrchestrator`,
at the point where it currently builds a preprocessing pipeline from
`setup_params`, add a branch: if the `Run` carries a `pipeline_spec_id`,
build preprocessing via `compile_pipeline_spec(...)` instead. Every
other part of `RunOrchestrator` (event emission, `Trial` creation,
metrics, failure handling) is unchanged.

`model_selection_json` supports two modes, mirroring today's Run
behavior: `"single"` (one algorithm → one `Trial`) and `"compare"`
(N algorithms → N `Trial`s, ranked on the existing leaderboard) — the
same comparison mechanics PORPUSE.md §10 already describes, just fed a
custom preprocessing pipeline instead of a `setup()`-driven one.

## 6. Validation and error handling

- `POST /pipeline-specs/{id}/validate` (and validation on create/edit)
  runs synchronously, using the schema-simulation logic from §4, and
  returns structured per-step errors (`step_id` + message) — e.g. a
  referenced column doesn't exist at that point in the chain, or a
  step's `applicable_dtypes` don't match the column's actual type.
- All-or-nothing: a `PipelineSpec` that fails validation cannot be
  executed. No silently skipping a broken step.
- Runtime failures not caught by static validation (e.g. an edge case
  in the actual data) surface through the existing `Run`/`Trial`
  failure state and `EventKind` log — no new error-reporting channel.

## 7. Testing

- **Engine:** one unit test per step type (verifies `build()` produces
  the correct transformer and expected output on a fixture DataFrame),
  plus end-to-end `compile_pipeline_spec` tests using the three worked
  examples from PORPUSE.md §3 itself as fixtures (Pipeline A: drop →
  impute → one-hot → StandardScaler → PCA → RandomForest; Pipeline B:
  ordinal → RobustScaler → XGBoost; Pipeline C: no scaling → CatBoost).
- Schema-simulation tests: column evolution across structural steps
  (drop, one-hot expansion, PCA collapse).
- **API:** integration tests for CRUD + versioning (edit creates a new
  version; older versions remain executable), `/validate` (valid and
  invalid step configs), `/execute` (creates a linked `Run`, produces
  the right number of `Trial`s for single/compare mode).
- **Regression:** existing Experiment/Run/`setup_params`-based tests
  must keep passing unmodified — proof the `RunOrchestrator` branch
  didn't disturb the existing path.

## Open items for the implementation plan (not blocking this spec)

- Exact registration mechanism for step classes (decorator vs. static
  registry) — follow whatever pattern `list_models` already uses under
  the hood, for consistency.
- Whether `embeddings` as a step type needs a new dependency; resolve
  against `KILL_LIST.md`/`DECISIONS.md` during planning.
