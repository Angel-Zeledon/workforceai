# BF1 report - dtype gate (branch feat/studio-v2-bf1)

## What BF1 did overall
- Engine: `steps/dtypes.py` is the single kind vocabulary (numeric, categorical, datetime, text, boolean, empty); `TransformStep.accepted_dtypes_for` is exposed on the step card as `accepted_dtypes`. The compiler starts every pipeline with `BoolToInt`, wraps each step's columns in `KindFilter` and ends with `AutoFeaturePrep` (ordinal-encode categoricals, expand date strings, cast bools, drop all-null / constant / free-text columns, with notes and logs). `simulate_schema` raises `StepDtypeError` for a step on an incompatible kind.
- API: `StepDtypeError` is a coded 422 `step_<step_id>_cannot_run_on_column` on create, update and execute; `/validate` errors carry `code` + `params`; dataset profile kinds follow the engine rule.
- Web: shared `stepCompatibility.ts` (mirrors the engine), localized validation text (en/es).

## Fix round (after review: "UI does not prevent incompatible picks")
STEPUI replaced StepCatalogPanel / StepConfigPanel / PipelineStudioCanvas with the StepWizard. Merged feat/studio-v2, deleted the two BF1-edited files, took STEPUI's PipelineStudio layout, and ported the intent:
- `stepWizard.helpers.ts` now goes through the shared helper in both directions. `stepBlockFor` (transformation filtered by selected column kinds) uses `acceptedKinds` / `acceptedKindsAnyParams` instead of the strict `applicable_dtypes`; `withDtypeBlocks` (column side) blocks columns the chosen transformation cannot run on, with the same rule. No duplicated logic.
- Columns slide: incompatible columns are disabled, with the reason as accessible description (en + es), and are skipped by "all <kind>".
- `pruneIncompatible` (uses `incompatibleSelection`) drops already-selected incompatible columns when the settings change (e.g. imputation strategy mean/median vs most_frequent). `compatibleColumns`/`incompatibleSelection` are no longer dead code. `fitParamsToKinds` starts imputation on `most_frequent` when the selection includes categoricals, so the step is not falsely blocked.
- Transformation "works on" list now shows the accepted kinds.
- Server coded 422 is unchanged and remains the backstop.
- Tests: StepWizard (disabled + reason, es description, prune on strategy change, imputation default fit), stepWizard.helpers (column-side blocks, prune, fit).

Behavior note: because the shared rule is the looser accepted set, encoders and numeric steps now accept booleans/numerics where the engine does; fixtures that relied on the strict list were updated.

## Release-notes text
**Pipeline Studio: dtype-aware steps.** Steps are checked against column kinds (numeric, categorical, date, text, boolean, empty). The step wizard disables columns the chosen transformation cannot process, explaining why, and removes them from the selection if you change a setting that narrows what the step accepts. Saving or running a spec with a step on a column it cannot process returns a coded 422 naming the step and column. The engine no longer crashes on raw string, date, text, boolean or all-null columns: booleans become integers, categoricals are ordinal-encoded, date strings are expanded to year/month/day/day-of-week, and all-null, constant or free-text columns are dropped, with each decision logged.

## Known follow-ups
- Auto-dropped columns (`notes_`) are not surfaced in the run result UI.
- Pruning on a settings change is silent (no toast).
