## Task 5: Web — the "Algorithms" step (select and configure several algorithms)

**Context.** `src/pages/PipelineStudio.tsx` holds local `modelSelection` state
and renders `ModelSelectionPanel` (single vs compare). Save = PATCH a new
version; Execute = save-if-dirty then `POST /pipeline-specs/{id}/execute`.

**Do:** Replace `ModelSelectionPanel` with `AlgorithmsStep`
(`src/components/AlgorithmsStep.tsx`, plus small subcomponents) matching the
mockup's step 1 layout exactly:
- Header area of the studio shows a stepper `Data → Transforms → Algorithms →
  Results` (lucide `Check` on completed steps). Render the stepper where the
  model-selection block is opened/edited; it is presentational (no new
  routing requirement) except that "Results" links to the results view of the
  latest run when one exists (Task 7 provides it; until then link to
  `/runs/:runId`).
- Left panel (280px): `SegmentedControl` of task tabs (Classification,
  Regression, Clustering, Anomaly, Time series); the experiment's task is
  active, others disabled with tooltip "This pipeline's task is <task>";
  search box (lucide `Search`) filtering by name or id; models grouped by
  `family` (group headers uppercase 11px), each row a `Checkbox` + name;
  selected rows tinted `accent-50`.
- Right column: "N algorithms selected", then one `Card` per selected model in
  selection order: header = collapse chevron (lucide `ChevronDown`/`ChevronRight`),
  model name, Automatic/Manual `SegmentedControl`, remove (lucide `X`).
  Automatic body: lucide `Sparkles` + "Uses the algorithm's default values."
  Manual body: fetch `describeApi.model(task, id)` (react-query, cached);
  params with `group === "Search space"` shown first, the rest under a
  collapsed "Advanced parameters (N)" toggle (lucide `SlidersHorizontal`).
  Controls: int/float with min&max → `Slider` (+ number box; values outside the
  hint range are allowed in the number box); int/float without bounds → number
  input; enum → `Select` whose first option is the default labelled
  "<value> · default" (and "None · default" when the default is null); bool →
  `Switch`; unknown → text input parsed as a JSON literal on blur, falling back
  to the raw string. Param name in mono 12.5px; description line 12px muted
  with "range a–b · default x" suffix when known. A "Reset to defaults" ghost
  button per card.
- Footer: secondary "Cancel" (discard local edits) and primary
  "Train N algorithms" (lucide `Play`), disabled when N = 0. It writes
  `model_selection = {mode: "compare", models: [...]}` (manual params only
  include values the user changed from the default), saves, executes, and
  opens the loading screen (Task 6 — until it exists keep the current run
  status behaviour).
- Loading an existing spec with the legacy shape (`single`/`compare` +
  `include`) pre-selects those models in Automatic mode.
- Tests: grouping/search; toggling Manual renders controls of each kind from a
  mocked card; changing `n_estimators` then Train sends the expected
  `models` payload; legacy shape pre-selection; disabled tabs.
Delete `ModelSelectionPanel.tsx` and its test if nothing else imports it.
Release-notes entry.

**Depends on:** Tasks 2, 3.

---

