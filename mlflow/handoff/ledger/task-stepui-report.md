# task-stepui — Pipeline Studio transformations: horizontal rail + step-by-step wizard

Branch `feat/studio-v2-stepui` (worktree `.worktrees/sv2-stepui`), on top of `feat/studio-v2` @ 05d8a866. Not pushed or merged.

## Commits
- `0451bd05` feat(api): POST /pipeline-specs/{id}/preview-step (before/after sample of an unsaved step)
- `51b01f63` feat(web): Pipeline Studio recipe rail + step-by-step transformation wizard
- (follow-up commit, if any, listed in the final message)

## Root cause of the "gets stuck when scrolling" bug (found in the code)
`pages/PipelineStudio.tsx` locked the editor to a fixed viewport height at lg+ (`lg:h-[calc(100vh-8.5rem)]`, a hard-coded value that did not match the real shell chrome: 52px top bar + main padding, plus the header, error and validation lines that grow) and then put the content in **nested vertical scroll boxes**:
1. the middle column (`lg:h-full lg:overflow-y-auto`) holding the assistant, recommendations and canvas, with a `sticky top-0` "Pipeline" heading inside it;
2. inside that column, the recommendations list (`max-h-64 overflow-y-auto`) and the assistant diff (`max-h-64 overflow-y-auto`);
3. the catalog panel (its own `overflow-y-auto` list; below lg a `max-h-[50vh]` box at the **top** of the page);
4. the config panel (`overflow-y-auto`), and inside it the column list (`max-h-48 overflow-y-auto`) and the `columns` param fieldset (`max-h-40 overflow-y-auto`).
The document itself also still scrolled (the `8.5rem` mismatch plus the runs list below the grid). The wheel or touch scroll goes to the innermost scrollable box under the pointer, so scrolling down the page stopped whenever the pointer crossed one of these boxes. It looked "stuck" until that box hit its end and the scroll chained to the next parent, which might itself be at its end. On phones, the half-screen catalog at the top caught almost every swipe.

**Fix:** no fixed height and no nested vertical scroll boxes in the editor. The page is the only scroll container. The rail scrolls sideways only (`overflow-x-auto`, no vertical overflow, so a vertical wheel passes through). The wizard grows with its content on desktop. Below md it is a full-screen sheet whose body is the one scroll area while it is open, and the page behind it is locked. I also removed the inner `max-h` scrolls of the recommendations and assistant lists, the `columns` param fieldset and the runs list. A regression test checks that the rendered editor has no fixed height and no `overflow-y-auto/scroll` element.

## What changed (UX)
- **Recipe rail** (`components/RecipeRail.tsx`): Dataset -> numbered step cards in order -> "Add step" (or "Add your first step") -> Model selection, laid out horizontally with scroll-snap. Each card shows the category icon, name, columns (+N more), a Disabled pill, and the last validation error (`aria-describedby`). Actions: move earlier/later, duplicate, enable/disable, remove (lucide icons, 32px targets). You can reorder by dragging a card, with the arrow buttons, or with Alt+Left/Right on a focused card. Left/Right/Home/End move focus between cards; Enter/click opens the step in the wizard.
- **Step wizard** (`components/StepWizard.tsx`): four slides that slide in horizontally (direction-aware keyframes; reduced motion is respected through the global rule).
  1. **Columns**: a grid of checkboxes with type badges from the dataset profile (numeric, categorical, datetime, boolean, text), missing %, a "?" tooltip per column (unique count, missing %, sample values), filter, "All numeric (n)" style quick-selects, and Clear. Blocked columns stay visible but disabled, with the reason as their accessible description: the target (tabular), the date index (time series), and columns already replaced by an earlier step ("Already replaced by step 1 (One-hot encoding)"). In time series the target series can only be selected alone.
  2. **Transformation**: the catalog filtered by the selected columns' types (and by time-series scope, target vs exogenous), grouped by category and searchable. It is a radiogroup with roving tabindex (arrows, Home/End, Enter continues). Each card has a "?" tooltip (description and "Works on"). Incompatible steps are listed in a collapsed "Not available for this selection (n)" section with the reason, which includes the `pip install 'pycaret[extra]'` hint when a server extra is missing.
  3. **Settings**: the param form from `param_schema` (via `StepParamInput`) with defaults pre-filled, a "?" tooltip per param (localized description plus default), required markers, inline localized errors (required, number, whole number, min, max, choice) with `aria-invalid`/`aria-describedby`, and "Reset to defaults". Next is blocked while there are errors.
  4. **Preview**: calls the new endpoint. It shows the sample size, Before/After tables (horizontal scroll only), new and removed column chips, or "the column set does not change". A server rejection (`invalid`) shows the reason and blocks Add/Save. `unavailable`, no data source, or an API without the endpoint (404) shows an info note and still allows adding. Network errors show Retry.
  - Progress: a desktop stepper (clickable for reachable slides, `aria-current="step"`). On phones it is a "Step n of 4 · Name" bar with four segments.
  - Keyboard: Enter continues (except on buttons, selects, search fields and the list editor), Esc closes. Focus moves to each slide's heading and returns to the opener on close.
  - Modes: add (optionally prefilled from a recommendation's "Edit columns", keeping the recommendation's step id so it shows as Added) and edit (with "Save step" available from any slide once valid). The emitted step is the unchanged `PipelineSpecStep` shape `{id, type, columns, params, enabled}`.
- Below the rail, when the wizard is closed: the forecast note, the assistant and the recommendations in an auto-fit grid. The model card opens the existing AlgorithmsStep unchanged.
- Removed: `StepCatalogPanel`, `PipelineStudioCanvas`, `StepConfigPanel`, `PipelineStepBlock` (and their tests), `STEP_DND_MIME`, and the unused `canvas.*`/`config.*`/`catalog.*`/`block.*`/`editor.stepConfigAria|selectBlockHint` keys. Added `wizard.*` and `rail.*` in en + es. `editor.invalid` now points to "the pipeline above".

## API (a preview endpoint was missing, so I added a small one)
`POST /api/v1/pipeline-specs/{id}/preview-step`, body `{steps, step_id, available_columns?, rows (1..20, default 5)}`, viewer role, no side effects.
- It loads the spec's CSV data source (the same rules as execute), fits on at most 2,000 rows, drops the target for tabular, and for time series excludes the date column and handles target-series steps separately.
- It runs `simulate_schema` with the same dtype check as `/validate`, then compiles the steps before the candidate and the steps including it, and runs `fit_transform` on both.
- It returns `status` (`ok`, `invalid` with `{step_id, message}`, or `unavailable`), `input_columns`, `output_columns`, `added_columns`, `removed_columns`, and before/after samples (the step's columns plus added columns, capped at 12) and `sample_rows`. A fit exception is returned as `invalid`, not a 500.
- Tests: `services/api/tests/test_pipeline_specs_preview.py` (9: imputation fills NaN, one-hot new columns, earlier steps applied first, dtype mismatch invalid, consumed column invalid, nothing saved, unknown step_id 422, no data unavailable, auth 401). The preview tests plus `test_pipeline_specs_api.py` pass (21 passed). Ruff check and format are clean.
- Note: `pycaret_server/demo.py` is missing from this branch (gitignored by `demo*.py`; fixed on another branch in fb8889cb). I copied it locally, untracked, only so the API tests could import; it is not committed.

## Tests (web)
- New: `stepWizard.helpers.test.ts` (12), `StepWizard.test.tsx` (11: full 4-slide flow with payload check, blocked target/consumed reasons, time-series target mixing, keyboard Enter/arrows/Esc, invalid preview blocks Save, edit in place, no preview available, 404 = unsupported, new/removed columns, Spanish), `RecipeRail.test.tsx` (7: order, open/add/model, buttons, keyboard focus + Alt reorder, drag-drop reorder, validation error description, empty state).
- Updated: `PipelineStudio.test.tsx` (new flow helper; scroll regression test; dialog focus/Esc; target blocked; preview call payload; edit/remove; recommendation "Edit columns" via the wizard; time-series step offering and date index blocking). Also `studio.a11y.test.tsx`, `hyperparamHelp.i18n.test.tsx` and `catalogLocalizer.test.tsx` were ported off the deleted components. The long wizard flows get a 30 s test timeout because they took more than 5 s on the busy shared machine.
- Run (forks, no file parallelism): StepWizard, PipelineStudio, studio.a11y and RecipeRail: 57/57 passed. stepWizard.helpers, hyperparamHelp.i18n and catalogLocalizer passed in the earlier run.
- Typecheck, eslint and build: see the final message (run once after the last change).

## Screenshots
Skipped. The Vite dev server from this worktree (port 3047, proxy to 8021) started, but the page never finished loading in the Chrome tab: the tab's scripts timed out and Vite warned that the Geist font sits outside its serving allow list because node_modules is a junction into studio-v2. I closed the tab and stopped the server, which was only my own PID on port 3047. Also, the 8021 API runs studio-v2 code without the new endpoint, so the preview slide there would show the "server does not offer previews yet" note. No `qa-shots/stepui-*.png` were captured.

## Follow-ups
- After merging, restart the dev/prod API so `/preview-step` exists. Until then the wizard degrades to the 404 "unsupported" note.
- Optional: a visual QA pass at 1440 light/dark and 375 once the API includes the endpoint.
