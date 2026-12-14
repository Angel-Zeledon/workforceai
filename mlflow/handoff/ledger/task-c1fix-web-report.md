# c1 fix: web (branch fix/c1-web)

## Failed in c1
tsc 4 errors, eslint 18 errors, vitest 74 failed in 39 files, build.

## Root causes and fixes
- tsc: dynamic i18n keys (LabelingProject, connectionForm test) cast to a literal key; EvidencePanel `lang` typed 'en' | 'es'.
- eslint: plain browser scripts (notebook-bridge/*.js, public/theme-init.js) had no browser globals; added a config block, and an empty catch got a comment.
- Product bugs: DataVersionsPanel compared '' instead of the versions shown; RunNotes stayed read-only when the role arrived after mount; ObjectBrowserDialog suggested "csv" instead of "top" for top.csv; TuneDialog trials box could not be cleared (clamped on every keystroke); ImportRunsDialog form blocked by browser `max` validation instead of capping; chartMath logTicks returned -0.
- Help tips inside labels (getByLabelText matched the "?" button): moved out of the label in EvidenceVerify, ServingRuntimes, ModelMonitorPanel Field, ForecastBacktestPanel, DriversPanel, HpoRunOptions, TrialActionDialog; wrapped controls use HelpLabel (FinetunePanel, PromptEditorDialog, TrackingRuns, TrackedRunPage, MetricDefinitions, ImportRunsDialog).
- Deliberate later changes, tests updated: Reports as 9th nav item and Data > Feature store child, two new global palette routes, Hugging Face tab, backend renamed pipeline error codes (pipeline_run_finished, pipeline_export_format_unknown, detail param), stale fixtures refreshed from shipped assets, es registry_source_invalid placeholders, per-day cap hints, size descriptions with GPU counts, input[list] is a combobox, editor shows textarea and preview.
- Test bugs: `beforeEach(() => mock.mockReset())` returned the mock, so vitest called it as cleanup (unhandled rejection in DeviceApprove, LoadTestCard); select-option races (HF import, scale, Rollout); studio/runs no-literal tests mock panels that call their own APIs.
- Full-suite timeouts under load: NewTrainingJob got a 30s timeout.

## Final runs (Docker, testrig)
- c1fix-web-6: tsc 0, eslint 0 (25 warnings), build 0.
- c1fix-web-10: full vitest 355/355 files, 3031/3031 tests (run with maxForks=3; unrestricted parallel runs on this shared machine OOM-killed tsc and timed out workers: not a code issue).

## Left
Nothing known. Eslint warnings (25) are pre-existing.
