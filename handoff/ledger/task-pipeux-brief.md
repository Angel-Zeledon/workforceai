# PIPEUX - column-first pipeline editor (owner's request 2026-11-23, verbatim intent)

Owner (Spanish, paraphrased closely): "I can't properly choose which data transformations I want for each column, I don't
understand how, I don't understand that 'add step' thing"; "in the pipeline where the steps are shown I want to be able to
redo any step just by going there"; "it is so simple to follow a set of steps and go back wherever I want just by clicking";
"I don't know where I am or how to go back to a previous step"; "the column transformations with those slides look awful".

## What it must be
Pipeline editor = one page with an always-visible stage bar and, per stage, one plain screen. No slides, no modal wizard,
no "add step" concept as the way in, no nested scroll boxes.

Stage bar (sticky under the page header, numbered, current highlighted, done = check, EVERY stage clickable at any time,
`?stage=` in the URL so browser Back works, prev/next buttons at the bottom of each stage with the stage names on them):
1 Data | 2 Columns | 3 Models | 4 Train (ES: Datos | Columnas | Modelos | Entrenar)

1 Data: dataset, rows/columns, target column selector if the spec has it (or say where it is chosen), link to profile.
2 Columns (the heart):
   - A table with one row per dataset column: name, type icon + label, 2-3 sample values, % missing, distinct count, badges
     (target / date index / ID-like), and a "Transformations" cell.
   - The Transformations cell shows the operations applied to that column as ordered chips ("Fill missing: median",
     "Standardise", "One-hot") and a clear "Choose…" control. It opens an inline menu (not a modal) listing ONLY what is valid
     for that column's type, in plain-language groups: Fill missing values / Scale numbers / Encode categories / Dates /
     Text / Outliers / Transform distribution / Remove column / ... with one line of what it does, and "Recommended" first.
     Picking one applies it at once with defaults. "No changes" is an explicit state.
   - Clicking a chip expands that row in place: parameters with "?" tooltips (keep every tooltip), before/after preview of that
     column, Remove, move earlier/later. Closing is obvious. Only one row open at a time.
   - Select several rows (checkboxes, by type "all numeric") -> "Apply to N columns" bar with the same menu.
   - "Apply recommended to all" with an undo toast; per-column recommendation shown in plain text in its row.
   - Search and filter by type; works at 1280, 1536 and phone width (rows become cards).
   - Operations on several columns together (PCA, interactions, feature selection, ...) live in a separate "Across columns"
     section below the table with the same inline editing.
   - Beside/above: "Steps in order" compact numbered list of the actual steps (what RecipeRail has: duplicate, disable, delete,
     reorder with keyboard). Click ANY step -> its full editor opens in place as ONE panel with everything together (columns,
     operation - which can be changed to another one, i.e. redo the step -, parameters, before/after preview, Save/Cancel).
3 Models: existing AlgorithmsStep + validation settings. 4 Train: existing review (Validate, Execute, run status).
Header keeps Save version / version picker / more menu; unsaved state clearly shown; nothing lost when moving between stages.

## Mapping to the unchanged data model (PipelineSpecStep list; server API unchanged)
Pure helpers in a new `components/columnBoard.helpers.ts` with thorough unit tests:
- column -> ordered list of steps that include it. Apply op to column(s): append the column to an existing enabled step with the
  same step type AND identical params only if that keeps that column's order valid (no later step already consumes that column)
  and the step accepts it; else create a new step at the end. Editing params for one column of a shared step splits it off
  into its own step right after; removing a column from a step deletes the step when empty. Order-affecting moves operate per step.
- Reuse stepWizard.helpers / stepCompatibility for validity (target, date index, consumed columns, dtype) and StepParamInput,
  preview endpoint, recommendations (accept = same mapping). Columns produced by earlier steps (e.g. date parts) are listed
  as derived rows (greyed "created by step 1") if the preview/validate API exposes them; otherwise skip.

## Constraints
Geist, existing tokens/components, light+dark, line icons, en + es i18n (parity test), a11y (keyboard, labels, focus
management), no native confirm, no PyCaret wording. Delete StepWizard slides and RecipeRail horizontal strip once replaced, porting their
useful tests. Keep the AI assistant panel and recommendations working with the new editor. Update learn lessons? NO (separate task).
