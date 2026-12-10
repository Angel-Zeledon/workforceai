# FLOWSTATE + PIPEFLOW report (branch feat/studio-v2-flowstate, not pushed)

Started as "every step of the flow bar remembers" (be81d7e5, shipped in 87b2242c). The owner then replaced the design:
the step bar leaves the pages, the steps live only inside the pipeline, the sidebar pages are histories.

## 1. The pipeline page holds its six steps (PIPEFLOW, 4229ae9e and following)
- Left list (tabs on phones, scrolled to the current one): 1 Data, 2 Columns, 3 Models, 4 Train, 5 Results, 6 Deploy. Each with state and one line; all clickable at any time; Back works.
- URL: `?step=data|columns|models|train|results|deploy`, `op=` (open transformation, was `step=`), `run=`, `tab=`, `sort=`, `pick=`, `page=`, `a=`/`b=`/`view=`, `model=` + `mtab=` (model open in place), `dmodel=` / `deployment=` (Deploy). Old links (`?stage=...&step=<id>`, `stage=review`) still open the right step.
- Data: dataset facts, target, warnings, sample rows, quality (folded), "Use another dataset" (copies the pipeline: the API has no way to change the dataset of a version and the transformations belong to its columns), link to the dataset page.
- Train: review + train, then the training of any run of this pipeline (selector): live progress, "How it was trained" (dataset + version at the time, target, steps, models, CV, seed, duration), log, "Train again with these settings" (new run of the same version / same request, confirmed first). When training ends, Results opens in place.
- Results: run selector (all versions), leaderboard / compare / forecast, models open in place with "Back to results", "Deploy the best model". A run that failed or is running explains itself, links its training and the last run with results. Default run: the one chosen, else the one in progress, else the newest with results; a run that is gone falls back.
- Deploy: this pipeline's endpoints (status, URL, test box, link to the deployment page) and the deploy form for any model of any of its runs; after deploying one stays in the pipeline.
- Steps not possible yet say why and have a button to the step to do first.
- Opening a pipeline without saying which step returns to where that person left it (per user + pipeline family; server + local/session storage).
- `nav/runLinks.ts`: components that show runs take their links from a context, so the same components work on history pages and inside a pipeline.
- Histories: Runs rows, the run page and the deployment page have "Open in pipeline". List filters, sorts, tabs and pages of Runs, Data, Deployments, a run and a dataset stay in the URL (be81d7e5).
- Removed: FlowBar, useFlowBar, useTrackFlow, flowMemory, bar parts of flowSteps (deriveFlow stays for the overview's next step), their tests and i18n keys, PipelineStudioRunStatus is no longer used by the editor (component and test left).

## 2. Downloads (6f8d727c)
- Leaderboard row: one-click Download of any model + menu (stored file, joblib, pickle, ONNX, bundle, Python script, deployment kits). Same on the winner card, model page, run header and every registry version. Disabled with the reason when there is no file; ONNX refused by the server (422) shows as "not possible".
- "Download all models" / "Download selected": one streamed zip (models, metrics.csv of every model with why a file is missing, README in the UI language, requirements.txt). `GET /runs/{id}/models/download?trial_id=`; viewer role like the single download; limit `PYCARET_MODEL_ARCHIVE_MAX_BYTES` (2 GiB) and 200 models; demo accounts may download as before (no rule restricts it).
- Files are named `<model>_run-<id8>`. Downloads run in a tray (progress, cancel, retry) that survives page changes.
- Anyone can tick models (to download); Combine says why it is off. `export/*` of a file that is gone is 410 instead of 500, and works with an object store.

## 3. Durable state and drafts (844924a6, 18ff076e)
- Migration `f3b8d1a6c2e4` (revises e7c3b9a1d4f6, single head): table `user_project_states` (user, project, key, JSON). `GET/PUT/DELETE /projects/{id}/my-state/{key}`, `GET .../my-state?prefix=`. Private to the user, viewer role, 256 KB per value, oldest drafts evicted over 60, removed with the project and the account.
- Pipeline drafts: kept in localStorage at once and on the server 2 s later (and on leaving), per user + version. Coming back: "Restored your unsaved changes · Discard" (Discard can be undone). A draft of an older version is offered, never applied over a newer one. Leaving no longer asks when the draft is kept; it still asks when storage is not available.
- With `expect_latest` (HT-STUDIO): when the server says the pipeline has a newer version, the error offers "Open the latest version" and "Save mine as a new version".

## Release-notes text
**A pipeline in one place.** Data, columns, models, training, results and deployment of a pipeline are now steps of its page; the other pages are the history of everything. Every step, run, model and view is remembered and opens again where you left it, on any device. Unsaved pipeline edits are kept and restored. Any trained model can be downloaded in one click, and many as one zip.

## Tests
- API: test_project_state 13, test_run_downloads 7, test_error_codes + test_migration_text_revisions (single head): pass. Ruff clean on touched files.
- Web (vpsci ALL on a57f19fd, feat/studio-v2 e31cab50 merged): tsc 0, eslint 0 warnings, 176 files / 1593 tests pass.
- API after the merge: test_run_downloads, test_project_state, test_error_codes, test_migration_text_revisions: 31 pass. Ruff has one finding in google_auth.py, not touched here.
- New web tests: PipelineStudio.steps, PipelineStudio.drafts, usePipelinePlaces, pipelinePlaces (with runLinks and the step URL), downloads in RunResults, training in RunDetail.

## Screenshots
`qa-shots/pipeflow-<1280|390>-es-<view>[-full].png`: data, columns, models, train, results, results-picked, model, compare, failed, deploy, runs, run, runtrain. Real app (vite) in headless Chrome against a mock API with invented data: never the real API.

data, columns, train, results, model, failed, deploy, runs are from the polished version; models, results-picked, compare, run, runtrain are from the pass before it. All were taken before the last wording change ("3 pasos" is now "3 transformaciones", "Pasos en orden" is "Transformaciones en orden").

## For RECIPES (extension points)
- Columns: `PipelineStudio.tsx`, block `stage === 'columns' && !editingStep`; the board is `<ColumnBoard steps onChange>` and the left list `<StepList>`: a per-algorithm switcher goes above the board and feeds those two.
- Models: `<AlgorithmsStep modelSelection onChange>` (cards untouched by this branch). New URL params for a chosen recipe go through `setPlace()`; they are remembered with the pipeline automatically.
- Drafts store `steps`, `modelSelection` and open edits (`PipelineDraft` in `hooks/usePipelineDraft.ts`): a new part of the spec must be added there and to `draftIsSaved`.

## Not done / not verified
- Docs, lessons and the exam bank still describe the flow bar and "Review & run": 42 files under apps/learn/content and apps/site/content plus academy/courses/foundations/questions.yaml (`grep -rl "flow bar\|Review & run\|barra de flujo\|Revisar y ejecutar"`), and their screenshots. Needs a docs task.
- Not run against a real backend: training, deploying, downloading a real model and two devices at once were only tested with mocks (API parts with SQLite tests). Postgres migration not run.
- The zip is received as a blob in the browser (no direct-to-disk streaming): fine for the 2 GiB limit in Chrome, heavy on phones.
- `docs/revamp` not touched (CLAUDE.md forbids it without approval); the release-notes text is above.
