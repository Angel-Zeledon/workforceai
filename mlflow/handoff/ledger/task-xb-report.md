# Task xb: accessibility fixes, group B (Studio and experiment setup)

Worktree `.worktrees/sv2-xb`, branch `feat/studio-v2-xb`, base `38ee22fa`. Not pushed or merged.

Commit: `fbbdcc9d` fix(web): group B accessibility fixes (Studio, experiment setup).

## Findings fixed

| ID | Sev | Fix |
|---|---|---|
| B1 | High | `ExperimentDesignerModal` now uses the shared `Dialog` (props API unchanged): title/description from the existing `designer.*` keys, `size="lg"`, Close button in the footer, lucide `X` from `Dialog` replaces the `✕` glyph, and the `bg-white/80` overlay is gone. Escape, initial focus and `aria-labelledby` come from `Dialog`; the trap, focus return and `useId` title arrive with E1 at merge. Also: `useId` ids instead of the global `id="ds"`/`id="goal"`, `aria-hidden` on the required `*` (inputs already have `required`), `role="alert"` on the error, and dark variants on the advice text. |
| B2 | High | Swept every group B file using the controller rule: `text-ink-400` used as text becomes `text-ink-500 dark:text-ink-400`; `text-ink-500` without a dark variant gains `dark:text-ink-400`; `dark:text-ink-500/600` paired with light ink-400/500 becomes `dark:text-ink-400` (this covers the `PipelineDiagram` chip). That covers all the cited lines (AlgorithmList headings, the AlgorithmTuning disabled reason, ParameterField description and reset icon, PipelineStepBlock action icons, PipelineAssistantPanel 10px mono, PipelineDiagram `:126`/`:671`) and about 90 more. Small text on `bg-ink-100` pills (`PipelineStepBlock` "disabled" badge, the StepConfigPanel dtype chip) now uses `text-ink-600 dark:text-ink-300`, since ink-500 on ink-100 is 4.40:1. The dtype-mismatch chip goes from `text-warn-600` to `text-warn-700` (3.07:1 to passing). The inverted launch banner in `NewExperiment` (ink-900 in light, white in dark) is unchanged: its colours already pass. No token hex values were changed. |
| B3 | Medium | `PipelineStepBlock` is now an `<article aria-labelledby>`. It no longer has `role="button"`, `tabIndex`, `aria-label` or a key handler. Selection moved to a real `<button aria-pressed>` on the step name, with `aria-describedby` pointing to the description and the "N params configured" line. Up/down/duplicate/enable/delete remain sibling buttons, so no control sits inside another. Clicking the card is still a mouse shortcut, and drag-and-drop is unchanged. The drag handler types were widened to `HTMLElement` (in `PipelineStudioCanvas` too). |
| B4 | Medium | The tuning `SegmentedControl` gets `grid w-full grid-cols-2 sm:flex sm:w-auto` through its `className`. Below `sm` the four options sit in a 2x2 grid, so the long Spanish labels wrap inside their cell instead of overflowing. The Spanish labels themselves are unchanged. |
| B5 | Medium | `ExperimentConfigForm`: `Field` renders its label as a `<span id>` and wraps the controls in `role="group" aria-labelledby`. Children receive the label id through a render prop. The seed input and the GPU switch are named by that id. The range slider gets `aria-label` plus `aria-valuetext` ("Train 70%, test 30%"). The fold stepper's `−`/`+` glyph buttons get names ("Fewer folds" / "More folds") and the value is `aria-live`. The preset chips and the fold-strategy segmented buttons get `aria-pressed`. The generic fallback switch and text input are named after the engine param (data, so not translated). Also, `Switch` was a non-focusable `<span role="switch">`; it is now a `<button role="switch">`, so the GPU and fallback toggles are keyboard-operable. The preprocessing cards are `<button aria-pressed>` with a decorative `SwitchVisual`, which removes a switch nested inside a button. `StepConfigPanel` labels now use `htmlFor` into `StepParamInput`, which accepts a new optional `id` prop and passes it to the list editor's input (the `columns` kind keeps its fieldset/legend). In `NewExperiment`, the template `<span>` became a `<label htmlFor>`. A heuristic scan of every group B control found no other unnamed control. |
| B6 | Medium | `Stepper`: upcoming steps use ink-500/dark ink-400 (from the sweep), and completed steps carry an `sr-only` " (completed)" (`stepper.completed`, en + es). |
| B9 | Low | When the server has no optuna, the reason (`algorithms.tuning.bayesianUnavailable`) is also shown as visible text in the tuning row, not only as the disabled option's `title`. |
| B10 | Low | `PipelineStudioList` empty-state heading: `h3` becomes `h2`. |
| extra | - | `ParameterField` reset button `p-1` becomes `p-[5px]`, for a 24px target (2.5.8). Tables in `card overflow-hidden` in two group-B-owned files (`pages/ExperimentDetail.tsx` runs table and `ExperimentTrialsCard.tsx`, listed in the audit as C6, C7) are wrapped in `overflow-x-auto`. The C7 ink-400 text in `ExperimentTrialsCard` is covered by the B2 sweep. |

The hyperparameter "?" tooltips (`InfoTooltip` in ParameterField, AlgorithmTuning, ForecastSettings) were not touched and stay keyboard-reachable. The existing tooltip test in `AlgorithmTuning.test.tsx` still passes.

## Not fixed here (files outside group B)

- **B7**: `pages/ExperimentTemplates.tsx` belongs to group E and `components/ModelLibrarySection.tsx` to group D. Both need the `overflow-x-auto` table wrapper.
- **B8**: `components/ui/InfoTooltip.tsx` and `components/InfoIcon.tsx` belong to group E. The fix is to add `p-1 -m-1` or `min-h-6 min-w-6` to the trigger and make InfoIcon's popover keyboard/hover-persistent.
- **B5 (part)**: the task `<select>` in `ModelLibrarySection.tsx:69` (group D) needs an `aria-label`.
- C6/C7 in `ExperimentDetail.tsx` and `ExperimentTrialsCard.tsx` are listed under group C, but those files are owned by group B. I fixed them here, so group C should skip them.

## i18n

New keys (en + es, `experiments` namespace): `stepper.completed`, `configForm.split.sliderAria`, `configForm.split.sliderValue`, `configForm.cv.foldsDecreaseAria`, `configForm.cv.foldsIncreaseAria`. Glossary: fold = "partición". There are no new `studio` keys.

## Tests

- New file `src/components/studio.a11y.test.tsx` (6 tests). Step block: selection through a real button reachable by keyboard, with an accessible description; no button nested in a button or `role=button`; actions do not select. Config form: every control is named; the GPU switch is focusable and toggles with Space; preprocessing cards are pressed buttons with no inner switch. Stepper: the "(completed)" text and `aria-current`.
- `ExperimentDesignerModal.test.tsx`: added a test that the dialog is named and that Escape closes it.
- `AlgorithmTuning.test.tsx`: added an assertion that the Bayesian reason is visible text.
- `PipelineStudioCanvas.test.tsx`: block names are now read from the button text instead of `aria-label`.
- Ran, 2 to 3 files at a time: studio.a11y, ExperimentDesignerModal, PipelineStudioCanvas, AlgorithmTuning, experiments.i18n, AlgorithmsStep(+forecast), DynamicForm, ParameterField, PipelineAssistantPanel, PipelineStudioRunStatus, StepCatalogPanel, StepConfigPanel, StepParamInput, i18n parity, NewExperiment, PipelineStudio(+linkedDataset), PipelineStudioList, studio.i18n. All pass (218 tests). On the first batched run, `NewExperiment.test.tsx` had 2 timeouts against its 5 s `waitFor` because eslint was running in parallel; run alone, the file passes 5/5. The failures were timing only and unrelated to this change.
- `npm run typecheck` and eslint (`--max-warnings 0`) on the changed files: clean (exit 0, no warnings).
