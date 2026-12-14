# UI review findings (package ui-review, wave 3, 2026-12-14)

Owner: "revisa bien la UI y haz mejoras para facilidad y entendimiento e intuicion del usuario al que apuntamos" (data engineers, data scientists, data analysts, ML engineers, agentic engineers).

Method: four read-only passes over all 123 pages of `apps/web/src/pages` (sampling the 1.9k and 2.9k line files by grep), each page checked against the same eight categories, plus repo-wide greps for the shared patterns (window.confirm, one-click destructive buttons, hand-built error lines, hand-built empty states). The per-page results are in the appendix (parts 1 to 4). The app shell, sidebar and mobile layout were not reviewed (nav-personas and pwa-mobile own them).

Categories: (a) jargon without a "(?)" tip, (b) empty state without a next step, (c) advanced options inline, (d) inconsistent verbs, (e) errors without a fix, (f) destructive action without confirm, (g) too many fields on one screen, (h) inconsistent terminology.

## Repo-wide numbers (before the changes)

| Pattern | Count |
|---|---|
| `window.confirm` in code (native, unstyled, titled with the site address) | 15 sites in 13 files |
| One-click destructive buttons (delete / remove / revoke / archive / stop with no dialog) | about 35 sites |
| Hand-built error lines `<p className="error">{errorMessage(x)}</p>` or red variants, no fix, no retry | about 196 |
| Pages with a hand-built empty box and no action | 11 of the pages that list things |
| Forms using `AdvancedSection` | 8 files, none of the build, train or settings pages |
| Names for the same thing | Pipeline / Recipe / DAG pipeline / Workflow; Deployment / Endpoint; Analyses / Statistical tests; Saved models / Registered models / Models; machine / compute agent / worker; Try again / Retry |

## Cross-page patterns (most repeated first)

1. Terminology drift against the nav-personas vocabulary: the sidebar says Recipes, Endpoints, Statistical tests, Models, Workflows, but page titles, empty states, subtitles and help said Pipelines, Deployments, Analyses, Saved models, "DAG pipelines".
2. Errors printed raw (`errorMessage()`), with no line saying what to do (permission, not found, validation, server) and usually no retry.
3. Destructive actions: native `window.confirm`, or no confirmation at all (revoke links, delete budget, delete study, remove member, stop a server).
4. Empty states that are one grey sentence without an action.
5. Long forms with rare options inline (NewTrainingJob about 12 sections, Optimization dialog, NotebookServers start form, ServingRuntimes dialog, ComputePools pool form, ScheduledReports about 22 fields, UsagePlan about 60 meters).
6. Verbs: New / Create / Add / Connect / Link for the same flow; Delete / Remove / Revoke / Unlink / Clear / Turn off for ending something; four Save labels; Try again vs Retry.
7. Jargon with no tip: DAG, cron, HMAC, JWT, PAT, p50/p95, scale-to-zero, leader lock, Kubeconfig (many already have a tip in the help catalogue; the gap is wiring them to the page).
8. P1 stale claim: AdminIntegrations said SSO is "Coming in V2" while OIDC, SAML and SCIM ship.

## Canonical glossary (en + es)

Applied by this package and pinned by `apps/web/src/i18n/glossary.ts` (+ `glossary.test.ts`). Full table with the meaning of each word and the older names to avoid: `handoff/ledger/ui-glossary.md`.

| en | es | Replaces |
|---|---|---|
| Recipe | Receta | pipeline (Pipeline Studio) |
| Workflow | Flujo | DAG pipeline, orchestration pipeline |
| Model | Modelo | saved model, registered model |
| Endpoint | Endpoint | deployment (the verb "Deploy" stays) |
| Run | Ejecucion | experiment run, job (trials stay inside a run) |
| Worker | Equipo de computo | machine, compute agent (copy not yet renamed, see Open) |
| Agent | Agente | AI agent only |
| Subscription | Suscripcion | scheduled report |
| Statistical tests | Pruebas estadisticas | Analyses |
| Dataset / Data source | Conjunto de datos / Fuente de datos | |

Verbs: New opens a flow, Create finishes it, Add attaches an existing thing, Save keeps edits, Delete destroys, Remove detaches, Revoke invalidates a key or link, Archive hides, Stop interrupts running work, Cancel only closes a dialog, Retry repeats a failed request.

## Fixed in this package

Shared components (all with tests in `components/ui/uiReview.test.tsx`):
- `ErrorBanner` (`components/ui/ErrorBanner.tsx`): one way to show a failed request, inline or card; localised sentence plus a "how to fix" line for 400, 403, 404, 413, 422 and 5xx (`errors:fix.*`, en+es); coded errors keep their own remedy. `RetryErrorCard` now delegates to it.
- `FormSection` (`components/ui/FormSection.tsx`): titled group of fields with the "(?)" beside the title; `advancedId` tucks the group behind `AdvancedSection`.
- `useConfirmAction` (`components/useConfirmAction.tsx`): `ask({ kind, name, onConfirm })` opens the app `ConfirmDialog` (kinds delete, remove, revoke, archive, stop; strings in `common:confirm.*`, en+es).
- Page header, empty state, advanced section and confirm dialog already existed (`PageHeader`, `EmptyState`, `AdvancedSection`, `ConfirmDialog`, `TypedConfirmDialog`); they were extended or adopted, not duplicated.

Applied:
- Errors: about 200 hand-built error lines replaced by `ErrorBanner` across 105 files.
- Confirmations: all 15 `window.confirm` sites moved to the in-app dialog; 34 one-click destructive buttons now ask first (govern2 cards, public links, share links, holdouts, saved batches, inbox routes, large-data prep, prediction destinations, guardrails, materializations, lineage, triggers, estimators and metrics archive, label-extract jobs, agent memory, prompts, saved explorations, costs budget and price, optimization study delete and stop, notebook server stop, serving runtime stop, labeling member removal, data sync reset).
- Terminology en+es (about 60 strings): Recipes (Studio list and workspace list, project overview and flow, use cases, empty states, runs empty state, datasets next step), Endpoints (list page, empty states, logs, versions, API-key scopes, usage meter, cost kinds, lineage), Models (registry title), Statistical tests (project menu and page), Workflows (DAG list title and Studio link), Subscriptions and alerts (scheduled reports title), "Registered webhooks" (was "Subscriptions"), Retry everywhere (was "Try again" in six places). Help entries retitled: Endpoint (deployed model), Workflow (DAG), new `terms.recipe` and `terms.run` wired to the Recipes and Runs headers.
- Empty states with the one action: Secrets and Connections (open the create dialog), Webhooks, Schedules, API keys and Machines (point to the form); text rewritten to say what to do next.
- Advanced: NotebookServers start form keeps only the size and editor visible; worker, access, idle time and SSH keys sit behind "Advanced options".
- P1: RunBoardView (run charts) now asks "Leave without saving?" when the panel layout has unsaved edits (same `useLeaveGuard` as Pipeline Studio).
- P1: AdminIntegrations SSO card no longer says "Coming in V2"; it links to Settings > SSO & provisioning.

## Open (not done in this package, with reason)

- Rename "machine / compute agent" to Worker in the compute, notebook-server and model-package copy: about 60 strings and four page tests; needs one coordinated pass (the glossary already fixes the word).
- "Experiment" and "Training job" as names of runs (project tabs, NewExperiment, TrainingJobs page): changes route labels and many tests; the glossary says Run, the rename is the next pass.
- "Delete trial", "Promote trial" copy on TrialDetail and the raw `{{error}}` interpolations there (page is 2.9k lines; the `ErrorBanner` is the replacement).
- `AdvancedSection` for the other long forms (NewTrainingJob, Optimization dialog, ServingRuntimes dialog, ComputePools pool form, ScheduledReports, UsagePlan meters), and `PageHeader` for the settings sub-pages that still use a bare heading.
- Password rule worded three ways (Signup, Setup, Reset) and AccountSettings hard-codes "min. 10 characters"; auth primary buttons are `btn-primary` on Setup and `btn-accent` elsewhere.
- Delete vs Remove in saved objects (ScheduledReports, MetricDefinitions) and the four Save labels: the verb table is written; the per-page rename is open.
- Unconfirmed in this list: accepting workspace ownership, publishing a public incident, saving audit retention, promoting a member to admin (part 4, needs product wording).

---

# Appendix: per-page findings

Severity: P1 = user gets stuck or loses data, P2 = confusing or inconsistent, P3 = polish. Line numbers are those of the base commit (e96d35a25); a bullet may already be fixed above.

# Part 1: data and analyst pages

Read-only audit. Paths are relative to `apps/web/src/`. Severity: P1 = user gets stuck or loses data, P2 = confusing or inconsistent, P3 = polish. Strings are the en locale text. Locale namespaces: `data.json`, `queries.json`, `explore.json`, `dashboards.json`, `reports.json`, `settings.json`, `workspaces.json`, `entities.json`, `runs.json`, `transforms.json`.

## Datasets (pages/Datasets.tsx)
- P3 (e) :127, :146, :184: errors are "Couldn't load this data source: {{error}}", "Refresh failed: {{error}}", "Couldn't load versions: {{error}}". The raw server text is pasted in with no hint on what to do (check the connection, refresh again).
- P3 (d) :184-191: a hand-made "Retry" button next to the error. Other pages use `RetryErrorCard`, which gives a different look and wording.
- P2 (h) :209 `datasets.emptyNextStep` = "Build a pipeline from it". In Pipeline Studio the term is "Recipe", and the action probably opens Prepare data or a Run.
- P2 (a) :313-316 table headers "Dtype", "Nullable", "Sample" and "Held" status ("On hold" at :228, "New data found, on hold because columns changed.") have no HelpTip. A user will not know how to release a held version.
- P3 (a) the page is named "Dataset versions" (fallback) but the action is "Refresh now" and the empty state says "No snapshots yet". Three words for one thing: version, snapshot, copy ("New data copied.").

## DataProfile (pages/DataProfile.tsx)
- P2 (g) :152-166: 11 tabs in one strip (Overview, Columns, Correlations, Missing, Quality, Sample, Ask, "Label & extract", "Why it changed", Checks, Versions). It mixes EDA with Q&A, labeling and versioning. Group the last five behind a "More" tab or move them out.
- P2 (e) :186-189: the profile error is the raw `errorMessage(...)` in red text plus a plain `btn-secondary` "Retry". It is not `RetryErrorCard` and gives no next step.
- P3 (b) :1129 `profile.noSample` = "No sample rows available." and :1069 "No quality issues detected. Dataset looks clean." are plain text. The no-sample case should say how to get rows (refresh the source).
- P3 (a) "Pearson correlation", "ID-like", "Constant", "Quality grade" (kpi.gradeHint "grade {{grade}}") have no HelpTip. Only 2 HelpTips on a 1,187-line page.
- P3 (d) headings are built by hand as `<h2 className="text-sm font-semibold ...">` at :325, :352, :839, :910, :990 instead of `SectionHeader`.

## PrepareData (pages/PrepareData.tsx)
- P2 (h) `prepare.note` :193: "They are not the training steps of a pipeline (those are learned on the training rows only)". "Pipeline" is the wrong word here (Recipe). The note is also a long paragraph with no HelpTip.
- P2 (h) `prepare.save.readOnly` :393: "Your role can look at this recipe but not save it." This collides with "Recipe" = Pipeline Studio. Prepare data steps should be called "steps" or "prepare steps".
- P2 (d) :395: the main button changes between "Create dataset" and "Save and rebuild". Other pages use "Save". Also "Rebuild" and "Refresh" mean the same thing (compare "Refresh now" on Datasets).
- P3 (e) :398 and :322: `errorMessage(save.error)` shows raw text with no fix hint.
- P3 (c) :348-357: "Column you will predict (optional)" is always shown in the Result card. It is a rare leak-check option, so move it behind `AdvancedSection`.
- P3 (d) "Remove" is used for inputs ("Remove {{name}}"), steps ("Remove this step") and the form ("Remove"). "Delete" is not used, which is fine. Keep it consistent with the rest of the app, where saved objects use "Delete".

## Transforms (pages/Transforms.tsx)
- P1 (f) components/transforms/ModelsTab.tsx:425: deleting a SQL model uses `window.confirm(tt('editor.deleteConfirm'))`. Use `ConfirmDialog`.
- P2 (h) page title "SQL models" (`transforms.page.title`) and tab "Models" collide with the canonical "Model" (a trained artifact). Suggested name: "SQL transforms" or "SQL tables".
- P2 (a) tab "DAG" (`tab.dag`) and "Contracts and freshness" have no HelpTip beside them. Add "(?)" to the tabs or a one-line meta under each tab. "DAG" could be "Dependency graph".
- P3 (h) tab "Runs" here means SQL model runs, not training Runs. Say "Build history".
- P3 (g) 5 tabs on a page whose subtitle ("Build tables from SELECT statements that read each other...") describes only the first.

## FeatureStore (pages/FeatureStore.tsx)
- P1 (f) components/featstore/FeatureViewDetail.tsx:114 (delete a feature view and "all its versions"), components/featstore/FeaturePlatformPanels.tsx:167 (delete stream), :311 (delete transform), :60 (switch online store, "Switching empties the current online store."). All use `window.confirm`. Move to `ConfirmDialog`, and use `TypedConfirmDialog` for the online store switch because it is data-affecting.
- P2 (c) the create form (`featureStore.create.*`) shows Entity keys, Time column, Features, Lookback, Tags, "Serve online" and "Automatic refresh" on one dialog. Lookback, Tags, Serve online and Automatic refresh should sit behind `AdvancedSection`.
- P2 (a) "Entity keys" has a hint but "Lookback", "Time column" and "point-in-time" (in `trainingSets.empty`: "train on point-in-time features") have no "(?)". Use HelpLabel.
- P3 (d) header: "New feature view" (primary) and "Build training set" (overflow menu, :68). The second one is the key action for data scientists and is hidden in the overflow menu.
- P3 (d) `lookups.save` = "Save lookups" and `lookups.add` = "Add" are inconsistent with "Create ..." on the create dialog.

## Labeling (pages/Labeling.tsx)
- P3 (e) :195: `errorMessage(create.error)` is printed in red with no fix.
- P3 (d) :200: the secondary button is "Cancel" and the form submit is "Create project". The page uses "New labeling project", so make the button "Create labeling project" or the header "New project". The dialog is not an `AdvancedSection` candidate (8 fields is fine).

## LabelingProject (pages/LabelingProject.tsx)
- P1 (f) :463: `drop` removes a team member and calls `labelingApi.removeMember` with no confirm. Their existing labels may be lost from the agreement stats.
- P2 (a) Setup tab: "Smart ordering" (`setup.active`, "Show first what the model is least sure about") and the "Re-rank now" button are active learning and have no HelpTip. The measure ("margin") is stored but not shown.
- P2 (g) the Setup tab stacks Team, Smart ordering and Export on one screen. Export is the finish step and is under "Setup", which is hard to find. Give it its own tab or a primary "Export labels" button in the header.
- P3 (d) "Remove" (`setup.remove`) vs "Delete" elsewhere. "Save and next" vs "Skip" is good.
- P3 (e) :155, :398, :498-518: each error is a bare red `<p>` with `errorMessage()`.

## ImageSource, AllDatasets, Inbox
Clean (see the end of the file).

## Queries (pages/Queries.tsx)
- P2 (f) components/queries/SavedList.tsx:92-100: deleting a saved query uses an inline two-step button ("saved.confirmDelete") instead of `ConfirmDialog`. It does not say that the query version history will be removed.
- P2 (b) :293 `source.none` = "There is no database connection or uploaded CSV file yet. Add one in Data or in Settings > Connections." This is plain text and "Data" and "Settings > Connections" are not links. Use `EmptyState` with one action: "Add a connection".
- P2 (d) four different save labels: "Save" (`editor.save`), "Save changes" (`editor.update`), "Save as new" (`editor.saveNew`), "Save query" (dialog title) plus "Save" (`saved.confirmSave`). Pick one verb ("Save") and use "Save as new query" only for the copy.
- P3 (a) `params.add` "Add parameter" with `:min_units` syntax in the placeholder, but no HelpTip for how parameters bind.
- P3 (e) `setError(errorMessage(e))` for save and delete: raw server text.
- P3 (d) "Cancel" (`saved.cancel`) is fine; the page title "SQL editor" and the Transforms page "SQL models" both do SQL, and a short hint on the difference would help.

## Explore (pages/Explore.tsx)
- P1 (f) :434: the trash button on a saved exploration calls `remove.mutate(p.id)` directly. There is no confirm (and a saved exploration can be used as a materialized source: `MaterializeButton` is next to it).
- P2 (d) :402 `save.action` = "Save" with label "Name to save" next to `result.csv` "Download CSV". Fine, but the list is called "Saved explorations" while Queries uses "Saved".
- P2 (g) the "Cohorts" and "Funnel" forms show 6-8 inputs each ("Who (customer, user, order owner)", "Date of the event", "Cohort period", "Periods to follow", "Follow", "Show as percent of the first period"). Put "Periods to follow", "Follow" and percent behind `AdvancedSection`.
- P3 (a) "Pivot", "Cohorts" and "Funnel" (kinds) have a help button at :414 only for reading the result, not for choosing the kind.

## Dashboards (pages/Dashboards.tsx)
Mostly good: `EmptyState`, `ConfirmDialog`, `RetryErrorCard`.
- P3 (d) create dialog: "New dashboard" opens a dialog whose submit is "Create". Others use "Create + noun" (Labeling: "Create project"). Pick one.
- P3 (h) the title "Dashboards" and the Reports page link "Run charts and alerts" (reports `list.dashboards`) point to different things. A user cannot tell where to put a chart.

## DashboardPage (pages/DashboardPage.tsx)
- P2 (f) :329: "Remove panel" is immediate (state change). It is protected by the "You have unsaved changes." banner but there is no undo. P3 if saves are versioned (they are: "Save version"), so just state "You can restore it from Versions".
- P2 (b) :306 `noPanels` = "This dashboard has no panels yet." In view mode this is plain text with no action. Show "Edit dashboard" as the primary action.
- P3 (d) "Save version" here and "Save" then "Save version" (two clicks) in ReportEditor. "Close editor" vs "Done" elsewhere.
- P3 (g) edit mode has the filter-definition builder (Label, Column, "The date column of each panel", "Add date range", "Add category filter") inline above the panels. Put it behind `AdvancedSection`.

## Reports (pages/Reports.tsx)
- P2 (h) the page is "Reports" ("Charts and tables of your runs, kept as versions") while "Scheduled reports and alerts" and "Dashboards" also exist. "Reports" in the sidebar will be read as scheduled reports (canonical "Subscriptions"). Name it "Run reports".
- P3 (d) header actions "Import runs" and "Run charts and alerts" are two secondary links with unclear targets.
- P3 (d) delete is in each row as "Delete {{name}}" with a proper `ConfirmDialog`. Good.

## ReportEditor (pages/ReportEditor.tsx)
- P2 (d) :182: "Save" opens a dialog titled "Save a new version" with a second "Save version" button. One click should save and the note should be optional inline.
- P3 (e) :126-141 mutation errors become a `message` banner with raw `errorMessage()`.
- P3 (b) `editor.empty` = "This report has no blocks yet. Add text, charts or tables below." is plain text. "Block" is jargon for a non-technical analyst. Say "section".

## ScheduledReports (pages/ScheduledReports.tsx)
- P2 (h) title "Scheduled reports and alerts", button "New report", and limits text "{{schedules}} of {{maxSchedules}} reports". The canonical name is "Subscriptions". "New report" is confusable with the Reports page ("New report" there too, `reports list.new`).
- P2 (g)/(c) the form (:196-630) has about 22 fields on one dialog: Name, What to send (5 kinds), per-kind source fields, Group by, Kind (Report/Alert), Email language, Alert condition, Number, Quiet period (minutes), Frequency, Every (minutes), Day of the week, Day of the month, Hour (0-23), Minute (0-59), Time zone, recipients, "Also send a signed webhook event". Put Email language, Quiet period, Minute, Time zone and webhook behind `AdvancedSection`.
- P2 (d) row action "Remove" (:831) with title "Remove report"; SemanticModels uses "Delete this model?". Pick Delete for saved objects.
- P3 (a) "Quiet period (minutes)", "signed webhook event" and "governed metric" (`kindMetric` = "A governed metric") need a "(?)". `Help` count is high in this file but not for these labels.
- P3 (e) :619-624 and :804 show raw `errorMessage()` for preview, save and send failures.

## SemanticModels (pages/SemanticModels.tsx)
- P2 (c)/(g) the editor shows Tables, Relationships (From table/From column/To table/To column/Kind/Active), Measures (Type, Table, Calculation, Column, Column or formula, Metric key, Formula, Unit), and Hierarchies (Levels, "Columns, broad to narrow (comma separated)") all on one screen. Relationships and Hierarchies should be behind `AdvancedSection` for first-time users.
- P2 (a) "Kind" for cardinality (`semantic.cardinality` = "Kind"), "Hierarchies", "Measures" and "Semantic models" itself need a "(?)". `Kind` appears 3 times with different meanings.
- P2 (d) list action says "Delete" (:457) while the row remove in the editor says "Remove" (:196), and the check button is "Check" (`semantic.validate`), not "Validate". ConfirmDialog is used and is good.
- P3 (h) "Data source", "Tables" and "Dataset" are all used for the same input.

## MetricDefinitions (pages/MetricDefinitions.tsx)
- P2 (c) the form shows "Other words (English)" and "Other words (Spanish)" (synonyms), "Currency", "Count the different values of", and "Top (divide this)/Bottom (by this)" inline. Put synonyms and the ratio fields behind `AdvancedSection`.
- P2 (d) "Remove" (:583) vs SemanticModels "Delete". Also "Approve" is only for admins (`metrics.needsAdmin` "Only a workspace owner or admin can approve it. Until then it is not used in answers.") and is shown as small text.
- P3 (a) "Governed metric", "Approved v{{version}}" and "Suggest from my columns" need a "(?)".
- P3 (h) the page is "Metric definitions" and the prefix in the schedule form is "Metric". Keep one name.

## StartFlow (pages/StartFlow.tsx)
- P2 (e) :329-333: when the run query fails the page shows the raw `errorMessage(run.error)`. The hint for failed training ("Often a column has to be fixed in the file.") is good, but the query failure has none.
- P3 (b) no `EmptyState` for "no data". The data step uses "Try it with example data", which is good.
- P3 (h) copy uses "Training your model…" (fine) and "recommendations"; "Run" is not mentioned, so a user cannot find the run later. Add a link to the Run.

## Requests (pages/Requests.tsx)
- P3 (d) header "New request" and the filter "Show" with "Everyone's", "Asked by me", "Assigned to me". Fine. "Requests to data science" is long; consider "Requests". No further issues. Treated as clean.

## Customers (pages/Customers.tsx)
- P2 (h) :321 "two ready pipelines", :400 "Open the churn risk pipeline", :405 "Open the spend pipeline", :414 "Train a pipeline, deploy the best model". Pipeline Studio calls them "Recipes", and trained things are "Models", and "deploy" produces an "Endpoint". Use "Recipe", "Model" and "Endpoint".
- P2 (a) "Churn", "ABC (Best customers)", "Cohorts", "Hibernating" and "control group" (`control.label`) have no "(?)". Only the VAT section has hints.
- P3 (g) three numbered steps plus 5 result tabs is good, but step 3 mixes 6 fields (`churnMode`, `churnDays`, `valueDays`, `control`). `Advanced` exists (:322); move "Control group" under it as well.
- P3 (b) `pick.none` = "No data yet. Upload or connect your orders, or try the example." is plain text. Use `EmptyState` with the primary action "Try with an example shop".

## Lineage (pages/Lineage.tsx)
- P2 (b) components/lineage/LineageExplorer.tsx:178: empty state is a hand-built `<h2>`+`<p>` ("Nothing connected yet") with no action button. Use `EmptyState` with "Open Workflows" or "Open Datasets".
- P3 (a) no HelpTip for "Column lineage", "Export", or what a node kind means. The page has zero HelpTips.
- P3 (h) the empty text lists "runs, workflows, features, dashboards or agents", which is the right vocabulary. Keep.

## Connections (pages/Connections.tsx)
- P2 (b) :151-152 the empty state is a hand-built `<h2>` + `<p>`: "No connections" / "Register a Postgres or S3 backend so DataSources can target it." There is no action button. Use `EmptyState` with "New connection". "Backend" and "DataSources" (CamelCase) are jargon; say "database or storage" and "data sources".
- P2 (f) :190-230: delete uses a custom `Dialog` with a hand-written red button (`!border-red-600 !bg-red-600 ...`) instead of `ConfirmDialog`. The in-use warning is good, but then the text ("DataSources pointing at it stay but won't resolve.") should say what to do next.
- P2 (e) :220 `className="error"` with raw `errorMessage(remove.error)`. Connection test errors show as `connections.statusError` = "error" (lowercase), "no config", "ok": raw status words.
- P3 (d) "New connection" -> "Create" (`actions.create`) vs "Test", "Browse tables" ("Register as DataSource"). Say "Add data source".
- P3 (a) "Kind" (`create.kindLabel`) and "DataSource name" have no "(?)".

## Analyses (pages/Analyses.tsx)
- P2 (h) "Analyses" with the subtitle "Statistical procedures over a data source: t-tests, ANOVA, regression, survival, forecasting." Canonical name is "Statistical tests". "Procedure" (:480) is an extra word for "test".
- P2 (b) :193 `savedEmpty` = "Nothing saved yet — pick a procedure above to start." is plain text. OK because the picker is directly above, but a viewer sees the viewer note only.
- P2 (e) :648-655: the delete mutation has no visible `onError`, so a failed delete does nothing. Also the preview empty text says "hit Preview" (casual).
- P3 (d) "Save" and "Preview" and "Run again"; "back to analyses" (lowercase). Delete has a menu `confirm` (good).
- P3 (a) "p-value", "effect size", "test statistic" and "95% CI" are shown without a "(?)". The analyst audience will know, but the data engineer will not. One HelpTip on the result card is enough.

## ForecastWorkbench (pages/ForecastWorkbench.tsx)
- P2 (e) :47-53: when `succeeded` is false the panel always says "Awaiting run completion…". For a failed or cancelled run this is wrong and it never ends. Show the run status and a link to its logs.
- P3 (a) tab names "Residuals" and "ACF / PACF" are jargon in the tabs; the HelpTips are only on the chart titles after clicking (:82-125).
- P3 (h) "Forecast vs. actual" and "Diagnostics for the time-series model." fine, but "model" here means the trained Model of the Run.

## Clean
ImageSource (has `ConfirmDialog`, clear gone/error states), AllDatasets (thin wrapper, uses `WithHelp`), Inbox (tabbed, delegates to components), Requests (has `EmptyState`, counts, filters).

## Cross-page patterns
1. window.confirm on destructive actions: ModelsTab.tsx:425 (SQL model), FeatureViewDetail.tsx:114, FeaturePlatformPanels.tsx:60/167/311, plus no confirm at all on Explore.tsx:434 (saved exploration), LabelingProject.tsx:463 (team member), and inline two-step in SavedList.tsx:92. Move all to `ConfirmDialog` or `TypedConfirmDialog`.
2. Errors printed as raw `errorMessage(e)` in a bare red `<p>` (Datasets, DataProfile, PrepareData, Labeling, LabelingProject, Queries, ScheduledReports, StartFlow, Connections, Analyses). None says how to fix. Add a shared `ErrorLine` that maps known codes to a sentence plus an action, and use `RetryErrorCard` for loads.
3. Empty states are hand-built text or `<h2>+<p>` with no action (Connections, Lineage, Queries `source.none`, Customers `pick.none`, Analyses `savedEmpty`, DashboardPage `noPanels`, DataProfile `noSample`). Use `EmptyState` with one primary action.
4. Long forms without `AdvancedSection` (zero uses in ScheduledReports, MetricDefinitions, SemanticModels, FeatureStore create, Explore cohort/funnel, DashboardPage filter builder). Only Customers uses it. Put locale, time zone, quiet period, synonyms, hierarchies, lookback and tags behind it.
5. Delete vs Remove for saved objects: Delete (Dashboards, Reports, SemanticModels list, Connections, Analyses) vs Remove (ScheduledReports, MetricDefinitions, Labeling members, Prepare steps). Rule: Delete for saved objects, Remove for taking an item out of a list in the same form.
6. Save wording: "Save", "Save changes", "Save as new", "Save version", "Save and rebuild", "Save and next", "Save lookups", plus two-click save in ReportEditor. Use "Save" and let a note field handle versions.
7. Terminology drift: "pipeline" where Recipe is meant (PrepareData `prepare.note`, Customers :321/:400/:405/:414, Datasets `emptyNextStep`), "recipe" for Prepare data steps (PrepareData readOnly), "Models" for SQL models (Transforms), "Analyses/Procedure" instead of "Statistical tests", "Scheduled reports" instead of "Subscriptions", "Reports" vs "Scheduled reports" vs "Dashboards" with no explanation, "DataSource"/"Data source"/"Dataset"/"Tables" mixed.
8. Jargon without "(?)": DAG, Dtype, Nullable, Held version, Pearson, Churn, Cohorts, Control group, Cardinality, Hierarchies, Governed metric, Lookback, Point-in-time, Smart ordering, ACF/PACF, p-value. Add HelpLabel or HelpTip next to each.


# Part 2: build and train pages

Scope: apps/web/src/pages (NewExperiment ... NotebookServers). Read-only audit, no source edited.
Severity: P1 = user gets stuck or loses data, P2 = confusing or inconsistent, P3 = polish.
Note: no page in this part uses `AdvancedSection` (only LLMSettings.tsx and Customers.tsx do), and no page uses `window.confirm`.

## NewExperiment
- P2 (g) NewExperiment.tsx:551-570 "Configuration" renders the whole `ExperimentConfigForm` (split, preprocessing, CV, every setup param) inline after 2 other sections. Put everything except task/target/split behind `AdvancedSection` ("Train/test split, preprocessing, and cross-validation. Defaults are sensible").
- P2 (h) :312 title "Quick train wizard", :362 "Experiment name", :634 "Create & run experiment". Canonical is "Run"; the same flow is "New run" in ExperimentDetail:477 and "Train" in PipelineStudio. Use one noun ("Run") and one verb.
- P2 (a) :339 "— pick to pre-fill setup params —" and :348 "Templates pre-fill the advanced configuration": "setup params" is engine jargon with no (?) beside the select (:325 label "Start from template").
- P3 (d) :626/:634 "Cancel" / "Create & run experiment" differ from ExperimentDetail:614 "Submit run" and NewTrainingJob:714 "Start training job". Three verbs (Create & run / Submit / Start) for the same act.
- P3 (e) :559 schema load error shows raw `errorMessage()` with only "Retry"; no hint that the engine may be down or who to ask.

## NewTrainingJob
- P2 (g/c) NewTrainingJob.tsx:450-690 one long form: Code, Data, Hyperparameters, Environment variables, Connections, Resources (CPUs, "Memory (GB)", "GPUs per machine", "GPU type (optional)"), "Distributed training" (torchrun), "Compute pool", "Spot nodes", "Machines to use (optional)", "Retries and time limit", "Save the model as (optional)". Only Name, Code, Command, Data are needed to start. Wrap :450 onward in `AdvancedSection`.
- P2 (h) :568 "No pool: my compute agents" and :607-621 "Machines to use", "Add a machine": canonical term is "Worker". Same page says both "machine" and "agent".
- P2 (h) :224 "New training job" / list page "Training jobs": canonical is "Run" ("Run from code" in TrackingRuns). Users see Runs, Runs from code, Training jobs and Experiments as 4 lists.
- P3 (a) :521 "Several GPUs or machines (torchrun)" and :600 "MLFLOW_CHECKPOINT_DIR ... MLFLOW_RESUME=1": raw env var names in a hint, fine for MLE, no HelpTip on "Spot nodes" outcome.
- P3 (d) :707/:714 "Cancel" / "Start training job" versus "Create" in notebooks, "Create pipeline" in Studio.

## ExperimentDetail
- P2 (b) ExperimentDetail.tsx:363-373 empty "No runs yet" is a hand-built dashed box with no button; text says "Press New run to start one" but the button is in the header. Use `EmptyState` with the "New run" action.
- P2 (h) :293-299 "Delete experiment", :342 tab "Runs", :477 "New run" / :614 "Submit run": an Experiment contains Runs here, but TrackingRuns uses "Experiment" as a filter for code runs. Decide whether "Experiment" survives; canonical says "Run".
- P2 (a) :343 tab "Setup parameters" and :451 "Using engine defaults for every parameter (none overridden)": jargon without HelpTip beside the tab.
- P3 (a) :492-495 plan options "Compare models (ranking)", "Train one model", "Search preprocessing × models", "Preprocessing only" are good but the label "Plan" (:484) has a HelpTip only in the table header, not in the dialog.
- P3 (d) :606 "Cancel" / :614 "Submit run" vs RunDetail:271 "Train again" and TrainingJobDetail:211 "Run again": three names for repeat.
- Delete is a typed confirm (:625-646): good.

## ExperimentTemplates
- P2 (g/c) ExperimentTemplates.tsx:254-262 field "setup_params (JSON)" is a raw JSON textarea (6 rows). Non-JSON users are stuck; the only guidance is the error "The setup parameters must be a valid JSON object, for example {"fold": 5}." (:263). Offer "Save from a finished run" or move the textarea to `AdvancedSection`.
- P2 (b) :90-96 empty list is a dashed box with a `<Trans>` text; no button to create a template. Use `EmptyState` with a primary action that focuses the form.
- P2 (a) :107 column "Setup keys" and :129 "(empty)": meaningless to analysts.
- P3 (d) :273 "Save template" vs :218 heading "New template" (New vs Save), :142 "Delete" row button. Fine otherwise; delete uses a dialog.
- P3 (h) page title "Experiment templates" while the wizard is "Quick train wizard"; also overlaps with UseCaseTemplates ("Use cases"): two "template" concepts.

## TrialDetail
- P1 (e) TrialDetail.tsx:444, :636, :641, :1586 errors are interpolated raw: "Could not load trial: {{error}}", "Could not delete the trial: {{error}}", "Withdraw failed: {{error}}". The 409 "refused while a pipeline references it" (:417) surfaces as raw text with no "Withdraw the promotion first" next step (the menu hint at :616 exists, the error does not).
- P2 (h) page names a trained artifact a "Trial" (:439 "Loading trial…", :614 "Delete trial", :798 "Promote trial", :1884 "Compare with another trial"). Canonical: the artifact is a "Model", trials stay inside a run. Also :323/:1029 tab "Pipeline" for the fitted sklearn pipeline vs Studio "Recipe".
- P2 (a/h) :522-526 "Promote" with tooltip "Creates a Pipeline + a new Model Registry version", :799 "Creates a workspace Pipeline + a new Model Registry version. Same name reuses the existing model and bumps the version.", :598 "Clear the back-link and delete the registry entry", :604 "The pipeline row will be removed (only if no deployments reference it)". Database words in user copy. Use "Save as model" / "Remove from Models"; and canonical deploy word is "Endpoint" (:520 "Deploy", :335 "Deploy & export").
- P2 (d) :596 "Withdraw" vs :614 "Delete trial" vs elsewhere "Remove"/"Delete": three words for undoing.
- P2 (g) :321-335 up to 15 tabs (Overview, Impact, Pipeline, Hyperparameters, Plots, Predict, What if, Responsible AI, Validation, Model card, Fairness, Who it helps, New data, Artifact, Deploy & export). Tabs "Who it helps", "New data", "Artifact" have no HelpTip. Group rare ones (Artifact, Fairness, Responsible AI, Model card) under an overflow or "More".
- P2 (a) :540-568 menu "Improve" with "Tune", "Optimize settings", "Ensemble", "Calibrate probabilities": Tune vs Optimize settings is not explained beyond hints ("Quick search..." vs "Bayesian search and early stopping"). The hints are good; the labels collide.
- P3 (a) :1298 "No estimator params extracted (older runs predate trial-level params)", :1182 "the trial pickle could not be inspected", :1710 "Saved to the trial row": developer wording.
- P3 (b) :2056 "No predictions yet ..." fine; :1888 "This run only has one trial — nothing to compare against." gives no next step (run Compare models).
- Delete trial and Withdraw use confirm dialogs (:602, :620): good.

## TrialCompare
- P2 (h) :143 "Side-by-side metrics and parameters for two trials of the same run." and :114 "Compare needs two trained models in this run." mix "trial" and "model" in one page. Say "model" throughout.
- P2 (a) :199-200 column headers "A" / "B", :247 "tie" and :132 tab "Pipeline structure": A/B are not tied to model names in the header (names only in the selectors). Show the model name in the header.
- P3 (d) :333 link "Open →" vs "View details" (RunResults:420).
- P3 (b) :114 and :176 are dead-end sentences; :176 does say what to do, :114 does not (link back to the run).

## RunDetail
- P2 (d) RunDetail.tsx:271 "Train again", :345 "Cancel run", :350 title "Cancel this run?" / :352 confirmLabel "Cancel run": a "Cancel" confirm whose button is also "Cancel" confuses the dialog (cancel what?). Use "Stop run" / "Keep running".
- P2 (a) :140-147 tabs "Changes", "Training", "Charts", "Compare", "Leaderboard": "Changes" (diff vs previous run) and "Training" (the log) are unclear. Add HelpTip or rename ("Differences", "Log").
- P2 (h) :334 "Open in pipeline" (Studio pipeline = Recipe), :337 "Model card", :340 "Register best model" vs :279 "Deploy best model"; "Register" = save to Models, "Deploy" = Endpoint. Use "Save to Models" and "Deploy as endpoint".
- P3 (d) :274/:335 "Event log" appears twice (header action and overflow).
- P3 (e) :207 error shows raw `errorMessage` plus Retry; fine but no hint when it is a 404.

## RunResults
- P2 (b) RunResults.tsx:615 "No models were trained in this run." and :432-433 "No model finished successfully in this run." are plain text; the second has "Edit pipeline" (:448) as the only action. Use `EmptyState`; the failure list "Why they failed" (:437) is good.
- P2 (g) :525-560 a toolbar of sort, "Transformations" filter, "All recipes" select, "Show all columns", "Validated without leakage" before the table: advanced filters inline. Keep the table first; put filters behind `AdvancedSection`.
- P2 (a) :475 "Ranked by PR-AUC: the class the models look for is under 10% of the rows, where AUC and Accuracy make a model look better than it is." Good explanation but PR-AUC has no HelpTip; :554 "Validated without leakage" has none either.
- P2 (d) :515 "Download all models ({{n}})" with "..." ("Downloading..."): ellipsis char differs from "Loading…" used elsewhere. Also "Edit pipeline" (:448) should be "Edit recipe" if Studio pipeline = Recipe.
- P3 (e) :304 raw stored `error` string via `localizeCode(...)`, fallback "No error message was recorded." has no next step.

## RunBoards
- P2 (h) RunBoards.tsx:70 title "Run charts", :77 "New run chart", :92 "No dashboards yet", :175 "Delete this dashboard?": the same object is called "Run chart", "dashboard" and "board" (file name). Pick one ("Run charts" or "Dashboards"); also overlaps the Dashboards product area.
- P3 (d) :145 "Create" for a "New run chart" dialog; :121 "Delete" row button vs `ConfirmDialog` (fine).
- Empty state uses `EmptyState` with an action: good.

## RunBoardView
- P1 (f) RunBoardView.tsx:33-39, :90-91 panels are edited in local state (`dirty`) and saved only by "Save layout"; no leave guard or unsaved marker, so navigating away ("All dashboards", sidebar) silently loses edits. Add the same "Leave without saving?" dialog as PipelineStudio:1839.
- P2 (f) :121 "Remove panel" deletes immediately (recoverable only by not saving). Acceptable once the unsaved guard exists; add a visible "Unsaved changes" pill.
- P2 (b) :103 "No panels yet. Pick a type and press Add panel." is plain text, not `EmptyState`.
- P3 (a) :112-121 icon-only buttons (Move up, Move down, Edit panel, Remove panel) have aria-labels but no visible text or title tooltip.
- P3 (d) :49 "Loading..." (three dots) vs "Loading…" elsewhere.

## TrackingRuns
- P2 (a) TrackingRuns.tsx:232 filter placeholder "metrics.loss < 0.3 AND params.optimizer = 'adam'" is a query language; there is a HelpLabel, but no example chips ("Quick filters" are only status/nested). Add 2 clickable examples.
- P2 (b) :343-352 empty/no-match states are hand-built boxes (no action). "No runs yet" says to log from code but has no "Log from your code" button (the how-to is a tab on TrackedRunPage). Use `EmptyState` with a link to that how-to.
- P2 (h) :164 "Runs from code" vs ProjectRuns "Runs": two lists of runs; :176 "Experiment" filter conflicts with canonical "Run".
- P2 (g) :176-330 filter bar has Experiment, Show (Active/Deleted), Filter, Quick filters, Group by, Columns, Compare, Delete, Restore all at once. Group-by and columns are rare: put in an overflow.
- P3 (d) :238 "Apply" / :247 "Clear" / :330 "Delete" (soft) / :335 "Restore": Delete is actually reversible, label OK; :341 "Loading..." vs "Loading…".

## TrackingCompare
- P2 (a) TrackingCompare.tsx:90-93 tabs "Parallel coordinates", "Scatter", "Confusion matrices", "System" are chart jargon; HelpTips exist inside each tab (:103, :111, :200, :218) but not on the tab labels the user chooses from.
- P3 (b) :53 "Pick two or more runs from code in the runs list to compare them." has a link ("All runs") but is not an `EmptyState`.
- P3 (e) :68 "Only the first {{max}} runs are compared." shows no way to choose which.

## TrackedRunPage
- P2 (a) TrackedRunPage.tsx:120 overflow "Export to W&B or Comet", :330 "Register ONNX file as a model", :362 "Only if the file has a single input tensor: the column names in order, separated by commas." Jargon-heavy dialog (ONNX, tensor) with the fields visible at once; put "Input columns" in `AdvancedSection`.
- P2 (h) :330-348 "Register as model", "Open models": canonical is "Models" (saved models); use "Save as model" to match RunDetail "Register best model" cleanup.
- P3 (b) :167-168 "No metrics logged yet" is good copy but a hand-built box; add a "Log from your code" button that switches to the `howto` tab (:68).
- P3 (d) :339 "Cancel" in dialog, other dialogs "Close" after success (:335 "Open models").

## TrainingJobs
- P2 (h) TrainingJobs.tsx:52 title "Training jobs", :47 "New training job": canonical "Run". Also :24-26 "Git · {{ref}}", "Uploaded folder" fine.
- P3 (a) :93 column "GPU hours" has HelpTip; :61 "Status" label uses runs.trialStatus tip meant for trials.
- Empty state (:78) uses `EmptyState` with a primary action: good.

## TrainingJobDetail
- P2 (h) :267-285 "Machines", "Machine" column and :216 "Cancel job"/"Run again": canonical worker/Run.
- P2 (a) :73 "Image" and :83 "Digest" and :282 "Exit code": container terms (HelpTips exist for Image and Exit code, none for Digest, Rank (has)).
- P2 (e) :167 failure falls back to "The job failed without a reason." with no next step (open logs / retry); :226 "Why it failed" good when a code exists.
- P3 (d) :201 "Cancel job" with confirm "Cancel this training job?" / confirmLabel "Cancel job" (:314-316): same "Cancel" confusion as RunDetail. Use "Stop job" / "Keep running".
- Cancel uses ConfirmDialog: good.

## TrainingEnvironments
- P2 (b) TrainingEnvironments.tsx:336 "No environments yet. A job without one runs with what the machine already has." is a hint line with an icon, with a "New version" button elsewhere (:302) not in the empty state. Use `EmptyState` with "New environment".
- P2 (e) :333 `{envs.error && <p className="error">{errorMessage(envs.error)}</p>}`: raw text, no Retry (other lists use `RetryErrorCard`).
- P2 (d/a) :95 "New environment version", :302/:358 "New version", :196 "Save version": creating the first environment is called a "version". A first-time user looking for "Create environment" will not find it. Name: "New environment" (first) and "New version" (existing).
- P2 (c) :143-175 "Kind" (packages vs image), "Python version (optional)", "Needs a GPU", "Description (optional)": show Name + spec first, rest in `AdvancedSection`.
- P3 (a) :238 "in use" and :243 "Archive" are fine; "Archive" differs from "Delete" elsewhere but is explained in the dialog.

## Optimization
- P2 (g/c) Optimization.tsx:77-296 "New optimization study" dialog has Name, Goal, Direction, Search method, Early stopping, Number of trials, Trials at once, Time limit, Validation folds, Limit, Value, plus the search space and HpoRunOptions. Everyone sees all 11+ fields. Keep Name/Goal/Number of trials; move the rest into `AdvancedSection`.
- P2 (b) :334 "No studies yet. Open a trained model and choose Improve, then Optimize settings." is a plain `<p>` with a 3-step instruction and no button; use `EmptyState` with a "New study" action.
- P2 (e) no error branch for `studies` (:334 only handles empty list); a failed load shows nothing.
- P2 (d) :328 "New study" vs :77 dialog title "New optimization study" vs :296 "Start study" vs page title "Optimization": study/optimization/HPO. Pick "Optimization study".
- P3 (a) :199-200 "Higher is better"/"Lower is better" good; :207 " (Not installed)" next to a search method gives no way to install. :213 "Early stopping" Off/... good with HelpLabel.

## OptimizationStudy
- P1 (f) OptimizationStudy.tsx:148 "Delete" button calls `remove.mutate()` directly: no confirm dialog, deletes the study and all its trials, then navigates away. Add `ConfirmDialog`.
- P2 (f) :132 "Stop" is immediate with no confirm and no explanation of whether trials are kept.
- P2 (e) :109 `if (!s) return null;` renders a blank page while loading and when the study 404s (no spinner, no error, no way back). :110 mutation errors only surface through one shared `error` slot, raw.
- P2 (e) :169 "The study stopped: {{code}}" shows a raw error code; map it to a sentence plus what to do.
- P2 (a) :232 "Use your own code": "Ask for the next candidate, run it anywhere and report the result. Several workers can ask at the same time." (ask/tell protocol) has no HelpTip nor code sample link; "Meets limits", "State", "#" columns (:45-51) are bare.
- P3 (d) :145 "Run more" (add trials) vs "Add trials" aria-label; :154 "Train best settings" vs Optimization "Start study".

## HpoCharts
- P3 (b) HpoCharts.tsx:37,:83,:115 "Needs finished trials." and :58 "No trial reported intermediate results." are bare; say "Charts appear when 2 trials finish" and what "intermediate results" are (Learning curves).
- P3 (a) "Breaks a limit", "Pareto front" (:23-25) in the legend with HelpTips at card level (OptimizationStudy:207). Clean otherwise (presentational).

## PipelineStudio
- P2 (h) PipelineStudio.tsx:1053 "Loading pipeline…", :1057 "Pipeline not found.", :1307 "Duplicate as a new pipeline", :1386 "You can look at this pipeline but not change it", and en studio.json:268 "Visual preprocessing and model recipes": the Studio object is called "pipeline" while the word "recipe" is used for the preprocessing variant (:1505 "Finish or cancel the open transformation before changing recipe", :1513 "Recipes are not used for forecasting"). Canonical is pipeline = "Recipe"; the current mix means "recipe" has two meanings on one screen.
- P2 (h) stage names (studio.json stages.names): "Data / Columns / Algorithms / Train / Results / Deploy". "Columns" step holds transformations, the page text says "transformation" (:1505, summary "{{count}} transformation"), and "Deploy" creates an endpoint (summary "{{count}} endpoint"). Rename "Deploy" to "Endpoint" or use "Deploy as endpoint".
- P2 (e) :1057 `<p className="error">{errorMessage(spec.error) || 'Pipeline not found.'}</p>` has no Retry or back link; :1404 "No data source backs this pipeline's dataset anymore — it may have been deleted. ..." is long with no button to relink.
- P2 (d) :1155 "Save as version…" (also "Save mine as a new version" :1399, "Duplicate as a new pipeline" :1307): the verb for saving changes is "Save as version"; elsewhere "Save". Rename to "Save" (new version is implicit; the subtitle already says every save makes a version).
- P2 (a) :896 "Confirm the estimated cost of the LLM candidates (Algorithms step) before training." thrown as an error message: the user gets a blocking error at train time. Show the cost control inline next to Train.
- P3 (f) good: :1839 "Leave without saving?" guard, :1878 "Restore v{{version}}?" confirm, step delete has undo toasts (:639 "Step {{index}} deleted.").
- Not read in full (1899 lines); only grepped.

## PipelineStudioList
- P2 (h) PipelineStudioList.tsx:126 title "Pipelines", :132 "New pipeline", :149 "No pipelines yet", :151 "Create your first pipeline", :389 "Create pipeline": canonical is "Recipe"; and WorkspacePipelines:61 labels the DAG list "DAG pipelines" (canonical "Workflow"). Two products share "Pipelines".
- P2 (e) :142-143 `specs.error` renders only a red card with `errorMessage` and no Retry button (other pages use `RetryErrorCard`).
- P2 (d) :129 "New" menu with "New pipeline" (:132) and "Quick train wizard" (:134), plus empty-state "Create your first pipeline" (:151) and "Train it" (:155): "Train it" is ambiguous.
- P2 (g) :381-510 "New pipeline" dialog asks Name, Dataset (or feature store), Task, Target column, and for forecasting more; ok but "Target column" free text input (:502 placeholder "e.g. churn") appears when the column list cannot load; explain why.
- P3 (a) :188 "{{n}} steps" and :193-204 "Not trained yet", "Training…", "The latest run failed": fine. Delete/Duplicate/Save-as-template icon buttons (:219-234) are icon-only with tooltips only; there is a dialog for delete (PipelineManagement.tsx:325).

## WorkspacePipelines
- P2 (h) WorkspacePipelines.tsx:59 title "Pipelines" (HelpTip), :61 secondary "DAG pipelines" -> `/orchestration`, :93 "Open a project and create your first pipeline there." Canonical: "Recipes" and "Workflows". "DAG" is jargon for analysts.
- P2 (b) :92-94 empty state uses `EmptyState` but its action is only a `nextStep` ("Go to Projects"): no primary action. Add "Go to Projects" as the primary.
- P3 (e) :85 "Could not load the pipelines of {{name}}." has no Retry; :82 projects error is a bare red card.

## ProjectRuns
- P2 (h) ProjectRuns.tsx:84 title "Runs" with meta "Every training run across this project's pipelines.", :127 placeholder "Pipeline, experiment or model", :254 "Open in pipeline": uses 3 other names for the thing a Run belongs to; also :96 "Pick 2 to 6 runs from code".
- P2 (b) :146-150 empty state is a hand-built box (with a "Go to Pipelines" button); switch to `EmptyState` and fix the label "Train" (:79) vs "Go to Pipelines" so the action matches the text "press Train".
- P3 (e) :139 "Could not load runs." followed by raw `errorMessage` plus Retry: acceptable.
- P3 (d) :134 "Loading runs" (no ellipsis) vs "Loading…".

## WorkspaceRuns
- P2 (b) WorkspaceRuns.tsx:141-145 empty box says "Runs appear here once you train a pipeline in one of your projects." with "Go to Projects": too far from the action; link to the Studio/new run of the last used project.
- P2 (a) :77 "Import from Weights & Biases" in overflow with no HelpTip on the other imports; fine, but no explanation of what is imported.
- P3 (d)/(h) duplicates ProjectRuns text ("Runs"); same placeholder at :124; P3 "Loading runs" (:130).

## UseCaseTemplates
- P2 (h) UseCaseTemplates.tsx:172 title "Use cases", :495 "Try it creates a project, the sample data and a ready pipeline." and :544 "These are the column steps already set in your pipeline.": say "recipe". Page also overlaps "Experiment templates" (two "templates").
- P2 (d) :288 "Try it", :275/:368 "Create another", :351 "Open my project", :359 "See details": "Try it" does not say it creates a project (creates records, :172 explains). Use "Create sample project".
- P2 (a) :513 "Role" (column role) and :528 "Target" have HelpTips; "What it means" (:516) does not need one; :593 "Measured by training this case on its sample; your own data will differ." good.
- P3 (b) :204-206 empty state is fine (EmptyState with nextStep only); add a primary action ("Create an empty project").
- P3 (e) :626 "Could not download the template." no next step; :180 raw `errorMessage(use.error)`.

## Notebooks
- P2 (b) Notebooks.tsx:171-175 hand-built empty box: "No notebooks yet" / "Spawn a JupyterLab session bound to this project." "Spawn ... session" is infrastructure language and does not match the button ("New notebook"); in lite mode text is wrong ("runs in your browser"). Use `EmptyState` with "New notebook" and a lite/full-aware sentence.
- P2 (d) :214 dialog "New notebook" with submit :278 "Create" (OK) but :331 row button "Open" starts a server session; :395 "Stop session"; :343 "Delete this notebook?" Consistent enough; P3 only.
- P2 (a) :246 "Kernel", :131 "JupyterLab containers spawned per session": jargon in header; HelpLabel exists on Kernel.
- P3 (e) :108 "The session could not be stopped; it will close on its own when idle." good; :156-161 "Could not open the session: {{raw}}" raw errors (no fix).
- P3 (d) :395 "Stopping..." (three dots).

## NotebookEditor
- P2 (d) NotebookEditor.tsx:390 "Save" while :350 status says "Autosave is on": button and status disagree; make the status "Saved {{when}}" and keep Save as an explicit action only if needed.
- P2 (d) :447/:456 "Try again" vs "Retry" in the rest of the app (common.json actions.retry); :594 "Go back" vs "Back" (actions.back); :601 "Close".
- P2 (f) :512-524 conflict dialog "This notebook changed elsewhere" offers "Download .ipynb", "Use saved version", "Keep my version": clear and safe; but "Keep my version" (:519, replaces theirs) has no confirm. Acceptable P3.
- P3 (e) :347 browser requirement banner is long raw sentence ("it needs WebAssembly, Web Workers and IndexedDB"). Lead with "Use a recent Chrome, Edge, Firefox or Safari."
- P3 (a) :396 hint "Runs in your browser; nothing runs on our servers..." is a good HelpTip use; :571 "(kernel idle)" jargon.

## NotebookServers
- P2 (h) NotebookServers.tsx:143 "Your own Jupyter server, running on a compute agent of this workspace", :214 "Compute agent", :220 "Any online agent", :277 "Add a compute agent", :376 "Agent": canonical is "Worker". It also collides with "Agent" = AI agent.
- P2 (c) :200-267 "Start a server" form shows Size, Editor, Compute agent, Access, "Stop when idle after (minutes)", "SSH public keys (optional)" all at once. Only Size/Editor matter; put the last four in `AdvancedSection`.
- P2 (f) :406 "Stop" shuts down the server immediately with no confirm or message about what is kept ("Your files stay in your home volume" is in the header, not at the button).
- P2 (a) SSH help text (:267) and :443 "mymlflow ssh {{id}}" / "~/.ssh/config": CLI instructions for analysts; HelpTips exist on most rows.
- P3 (d) :290 "Starting..." (three dots) vs "Starting…"; :290 "Start server" vs Notebooks "Open".

## Cross-page patterns
1. Hand-built empty states with no button (ExperimentDetail:363, ExperimentTemplates:90, TrackingRuns:343, TrackedRunPage:167, ProjectRuns:146, WorkspaceRuns:141, Notebooks:171, Optimization:334, RunBoardView:103, RunResults:615, TrainingEnvironments:336). Only 5 pages use `components/ui/EmptyState`; WorkspacePipelines passes only `nextStep`.
2. `AdvancedSection` is used on zero pages in this part. Long forms show everything inline: NewTrainingJob (12 sections), Optimization dialog (11+ fields), NewExperiment config, NotebookServers start form, TrainingEnvironments, TrackedRunPage ONNX dialog.
3. Destructive or leave-losing actions without a safeguard: OptimizationStudy Delete (:148) and Stop (:132), NotebookServers Stop (:406), RunBoardView unsaved layout (:33). (No `window.confirm` in this part; all others use ConfirmDialog.)
4. Terminology drift against the canonical list: Pipeline vs Recipe (Studio list, header, use cases, RunResults "Edit pipeline"), "DAG pipelines" vs Workflow, "machine"/"compute agent"/"agent" vs Worker, "Trial" for a model (TrialDetail, TrialCompare), Experiment/Training job/Run from code/Run chart all naming runs, "Deploy" vs Endpoint, "Register"/"Promote"/"Withdraw" vs Models.
5. Same action, different verbs: Create & run experiment / Submit run / Start training job / Train again / Run again / New run; Cancel run + "Cancel" confirm button (RunDetail:350, TrainingJobDetail:314) should be "Stop"; Retry vs Try again; Back vs Go back; Withdraw/Delete/Remove; "Loading..." vs "Loading…".
6. Raw or code-level errors with no fix: TrialDetail:444/:636/:641 ("...: {{error}}"), OptimizationStudy:169 ("The study stopped: {{code}}"), PipelineStudioList:143, TrainingEnvironments:333 (no Retry), WorkspacePipelines:82/:85, Optimization list (no error branch), OptimizationStudy:109 `return null` blank page.
7. Database or engine jargon in user copy: "setup params", "Pipeline row", "registry entry", "trial pickle", "estimator params", "torchrun", "tensor", "Pareto front", "ask/tell" ("Use your own code"). Several have no HelpTip beside the label (tabs "Who it helps", "New data", "Artifact", "Changes", "Setup keys").
8. Too many tabs/toolbars at once: TrialDetail has 15 tabs and an Improve menu with 4 similar verbs; TrackingRuns filter bar has 9 controls; RunResults has 4 filters above the table. Group rare items under "More" or `AdvancedSection`.

Pages with nothing worth reporting: none fully clean; HpoCharts and TrainingJobs are the closest (only P3).


# Part 3: models, deploy, AI and automation pages

Read-only audit. Paths are relative to `apps/web/src/`. Severity: P1 = user stuck or loses data, P2 = confusing or inconsistent, P3 = polish. Category letters (a) to (h) follow the brief. Line numbers are from the worktree at review time; locale keys live in `i18n/locales/en/`.

## RegisteredModels
- P2 (h) `pages/RegisteredModels.tsx:124` `registeredModels.title` = "Saved models" but the empty state says "No registered models yet", the dialog says "New registered model", the detail page says "Model not available". Pick one: canonical is "Models" (top-nav label too).
- P2 (h) `registeredModels.subtitle` = "Named, versioned references a Deployment points at." Canonical is "Endpoint", not "Deployment".
- P2 (d) Primary button is "New model" (`registeredModels.newModel`), dialog submit is "Create", secondary is "Import model". The platform mixes New/Create/Add/Register ("Register a model to version it..." in `registeredModels.emptyBody`).
- P3 (b) `registeredModels.emptyNextStep` = "Register the best model of a run" is a link to the workspace root, not to a run list. The empty state has two competing actions ("New model" and the next step) and a viewer gets none. Make "Import model" or "Open runs" the one primary action.
- P3 (e) Line 166-174 list load error prints `errorMessage()` raw above a bare "Retry"; no sentence like "Could not load models" (Deployments has `deployments.loadError` plus `RetryErrorCard`, use that here).

## RegisteredModelDetail
- P2 (h) `modelDetail.versionsEmpty` = "No versions yet. Promote a Trial from a Run's detail page to create the first version." Trials stay inside a run; also it is plain text with no link or EmptyState button (line 404).
- P2 (a) `deployDialog.authWorkspace` = "workspace — JWT of a workspace member", `authApiKey` = "api-key — callers send a workspace API key", `authPublic` = "public — any signed-in user (workspace admins only)". Raw enum values plus "JWT" jargon in `<option>` text (lines 770-772); "public" that means "any signed-in user" is misleading.
- P2 (g) Deploy dialog (line 701-790) asks slug, auth mode and other fields in one go; slug "globally unique, 3-64 chars" is only validated on submit (`deployDialog.slugHint`). Suggest auto-slug from model name and put auth under AdvancedSection (default workspace).
- P2 (d) Version actions are "Request promote", "Execute promotion", "Roll back to this", "Archive", "Dismiss"; mixed verbs. "Request promote" is not grammatical ("Request promotion").
- P2 (f) Delete model uses a bespoke typed-name dialog (`DeleteModelDialog`, line 798) instead of `components/TypedConfirmDialog.tsx`; behaviour matches but copy and keyboard handling will drift.
- P3 (h) `deployDialog.title` = "Deploy v1" and `modelDetail.deploy` = "Deploy" but the object created is an Endpoint; button should read "Create endpoint" to match Deployments page naming once the rename is decided.
- P3 (a) "Push to Hugging Face" (`hubPush.menu`) is in the version overflow menu with no HelpTip on what is sent.

## ModelCard
- P2 (h) `modelCard.promoteDescription` = "Save the trained pipeline into the workspace's pipeline registry" and field `modelCard.pipelineName` = "Pipeline name". Canonical: trained artifact is a "Model", registry holds Models. "Pipeline" reads as Recipe/Workflow here.
- P2 (h) Page title "Model card" vs the existing HelpTip id `runs.modelCard`; the card is per Run, but the term "run" is only in the subtitle. Fine, but `modelCard.notPromotedBody` says "registers the fitted model into the workspace's pipeline registry" (same pipeline/registry mixup).
- P2 (b) `modelCard.kpiEmpty` = "No metric summary yet — promote the run or finish training to populate." and `modelCard.noPlots` = "No diagnostic plots available yet for task type "{{task}}"." have no action; they are plain text lines (line 131).
- P3 (d) Promote flow: button "Promote run" (`modelCard.promoteSubmit`), dialog title "Promote this run", elsewhere "Request promote". Pick Promote everywhere.
- P3 (e) Line 255 `promote.error` is printed raw; the "name exists" case is handled but a 409/403 shows API text.

## ModelPackages
- P2 (h) `pkg.title` = "Model packages", `pkg.subtitle` = "Models trained from code or imported, ready to serve on your machines." Two nouns (package and model) and "machines" instead of Worker.
- P2 (b) `pkg.emptyBody` = "A training job that saves a model makes one. You can also import a model trained elsewhere." The EmptyState (line 62) has an import action in the header only; "training job" should be "Run". Put "Import a model" as the EmptyState primary action.
- P3 (a) Column "Origin" and "Framework" (`pkg.columns.flavor`) have no HelpTip; "flavor" key vs "Framework" label is fine, but "Origin" values are internal codes.

## ModelPackageDetail
- P1/P2 (b)(h) Line 136 `pkg.serve.noAgents` = "Add a machine in Settings to serve this model." is plain text with no link to Compute, and says "machine" while the labels say "Machine"/"agent" (`pkg.serve.agent` = "Machine", `env.picker.serveNone` = "The package's own or the agent's"). Canonical: Worker. User with no worker is stuck on this card.
- P2 (a) `pkg.serve.useGpu` = "Use the GPU", `pkg.checksum` = "Checksum" (sha256), `pkg.signature.shape` = "Shape": no HelpTip beside Serving, Signature, Checksum; "Inputs and outputs" section is not explained for analysts.
- P2 (g) Page stacks 7 sections (Overview, Serving, Predict, Score a dataset, Server model, Signature, Files, Delete) on one scroll; "Serve it from the server" (`pkg.serverModel.*`) is a rare ONNX-only path that should sit in an AdvancedSection.
- P2 (h) `pkg.openJob` = "Open the training job" should be "Open the run"; `pkg.serverModel.deploy` = "Go to deployments" (Endpoints).
- P3 (d) Buttons: "Score" (`pkg.batch.start`), "Predict", "Start serving", "Make a server model": Make/Start/Score/Predict with no shared pattern. Delete is correctly confirmed.

## Deployments
- P2 (h) Page title "Deployments" (`deployments.title`) with tabs "Endpoints / Health / Recommender" (`deployments.tabs.*`), table column "Endpoint" and subtitle "Live prediction endpoints". Canonical term is Endpoint; page title, nav, "Deploy a model" button, empty state "No deployments yet" all should say Endpoints.
- P2 (a) Tab "Recommender" (`deployments.tabs.recommender`) has no HelpTip and is not a deployment concept for most users; tab "Health" holds monitoring and drift together (`MonitoringBody` + `DriftBody`, line 105).
- P2 (b) `deployments.emptyNextStep` = "Open a project and deploy its best model from a run" is a second link beside the action "Open model registry" (`deployments.emptyAction`); two actions, neither creates anything. Make the primary "Deploy a model" (dialog or picker).
- P3 (a) Columns "p50", "p95", "Access" (`deployments.colP50`, `colP95`, `colAccess`) have no HelpTip; analysts will not know percentile latency.
- P3 (d) Header action "Deploy a model" vs model detail "Deploy" vs dialog "Deploy v1".

## DeploymentDetail
- P2 (g) 14 tabs (`detail.tabs.*`: Overview, Test, Sheets and Excel, What if, Schedule, Send to CRM, Actions, Monitor, Challengers, Serving, Compliance, Evidence, Approvals, Versions). Group them (Use / Operate / Govern) or show the rare ones under "More".
- P2 (a) Tab labels "Challengers", "Actions", "Evidence", "Sheets and Excel", "What if" have no HelpTip; "Actions" is ambiguous (alert actions? model actions?).
- P2 (h) `detail.pipelineId` = "Pipeline ID", `detail.openInPipeline` = "Open in pipeline", `detail.deleteConfirm` = "The underlying pipeline is not deleted" (should be Model); `model.trialLink` = "Trial" link; `detail.backToWorkspaces` = "Back to workspaces" (should go to the Endpoints list); `detail.deleteTitle` "Delete deployment?".
- P2 (e) Line 276 `remove.error` is a bare `<p class="error">` under the header, away from the confirm dialog that triggered it; the dialog has closed when the error shows.
- P3 (h) Details panel exposes "Deployment ID", "Workspace ID", "Pipeline ID" with no copy buttons or labels for what each is used for (API calls).

## ServingRuntimes
- P2 (a) `serving.runtimes.subtitle` = "Separate serving processes that deployments can run on, each with its own replicas, scaling and resources." Replicas, scale-to-zero, "cold start", "Scale on" metric: only 4 HelpTips for ~12 fields; "Most models loaded" (`serving.runtimes.maxModels`) is unexplained.
- P2 (c)(g) Add/Edit dialog (line 260-436) has name, min/max replicas, scale to zero, autoscale metric + target, GPU toggle + count, CPU, memory, max models in one form with no AdvancedSection (count 0). Keep name, replicas, resources; move autoscaling and GPU under Advanced.
- P2 (f) Stop button (line 216-222) calls `servingRuntimesApi.stop` immediately; stopping a runtime takes endpoints off it. Needs a confirm (or at least text "Endpoints on it answer inside the app").
- P3 (d) Row buttons: "Edit", "Delete", "Stop", "Check health", "Kubernetes manifest", "Compose file" (download with no verb). Title "Delete this runtime?" matches; row button "Delete" is fine.
- P3 (h) `serving.runtimes.empty` = "No serving runtimes yet. Deployments answer inside the app." plain text under header "Add runtime"; use EmptyState with "Add runtime" and say "Endpoints".

## Agents
- P2 (b) Line 164: `list.empty` = "No agents yet." with `list.emptyHint` = "Create one, give it tools and try it in the Playground." but no `action` on the EmptyState; the only create button is in the toolbar above and is hidden for viewers.
- P2 (g) Builder tab (components/agentrt) shows model, run-as, tools (7 groups), approval rules, limits (5), memory, RAG, guardrails (4 rules + PII kinds), output schema, version note in one form. `builder.mode` offers Form/JSON; guardrails, memory, limits and "Tools run as" should be AdvancedSection.
- P2 (a) `builder.deny` = "Blocked tool patterns" (glob `rollback_*`), `builder.runAs` = "Tools run as", `builder.override.*`, `builder.outputSchema` = "Answer JSON schema": only 3 HelpTips on the list page; engineers can read it, analysts cannot.
- P3 (d) "Archive"/"Restore" on rows with no confirm (reversible, so fine) but "Restore" vs "Unarchive" key naming; elsewhere (Costs, Compute) the same action is "Delete"/"Remove". Tab "Approvals" inside an agent versus top-level "Approvals" page: add context ("Agent approvals").
- P3 (h) `page.title` = "AI agents" while nav and the rest use "Agents"; `builder.tools.rag_pipelines` = "RAG pipelines" (acceptable, RagOps term) but see RagOps.

## Knowledge
- P2 (b) Line ~: `knowledge.noModel` = "Asking needs an AI model. Ask a workspace admin to set one up in Settings > Integrations." Plain text, no link for admins, and the path "Settings > Integrations" differs from the real LLM settings page title "LLM provider settings".
- P2 (d) Mutation is `remove` but button/dialog say "Delete" (`knowledge.remove` = "Delete"); in ComputeAgents "Remove" means revoke. Pick one verb (Delete for data, Remove for links).
- P3 (a) "Search by words and meaning" / "Search by words" (`knowledge.retrievalHybrid/Keyword`) is shown as a status line with no HelpTip; `knowledge.usage` ("passages") is unexplained.
- P3 (b) `knowledge.emptyBody` = "Add a PDF, Word or text file to start asking questions about it." EmptyState has no action button; the upload control sits elsewhere.

## RagOps
- P2 (h) `page.title` = "RAG and agents" but the tabs are Pipelines / Guardrails / Conversations / Playground; there is no agents tab here (Agents is its own page). "Pipelines" in this page are retrieval pipelines, not Recipes or Workflows; rename "Retrieval" or "RAG pipelines".
- P2 (e) Lines 41-42: on error it renders `<ErrorLine>` and the EmptyState "RAG and agents are not available" together (double message), and the EmptyState has no action ("Ask an admin to enable...").
- P3 (a) "Guardrails", "Playground" tabs without HelpTips; `page.subtitle` = "...guard the gateway, judge conversations and compare prompts" is jargon-heavy.

## LLMSettings
- P2 (e) `llmSettings.noKeyBody` = "...every other LLM-backed feature will fail with 400 until a key is saved below." Raw HTTP code in user copy; say "will not work".
- P2 (a) `llmSettings.subtitle` = "Which LLM answers dataset and experiment consultations. Advisory only: the deterministic engine executes what you approve." Reasonable for engineers; "consultations" is unexplained for analysts. `llmSettings.clearHint` = "Delete the stored key + provider row" ("row" is DB jargon); `llmSettings.testHint` = "Round-trip probe the configured provider".
- P3 (d) Buttons "Save changes" (`llmSettings.saveChanges`) vs generic "Save"; "Clear" (`llmSettings.clear`) for destructive delete, "Rotate key"/"Cancel rotation"; use "Remove key" and the standard Cancel.
- P3 (h) `llmSettings.baseUrlPlaceholder` = "https://api.openai.com/v1 (Azure / Ollama / proxies)" is inside AdvancedSection (good); "Model name" free text with no list of valid options.
- Mostly good: uses HelpLabel (11), AdvancedSection (3), and a confirm for Clear.

## PublicAgentChat
- P3 (e) Line 21: send errors are appended as a "note" with `errorMessage(e)` raw in the chat (public, unauthenticated users see API text). Map to a friendly "Something went wrong, try again".
- P3 (b) `public.empty` = "Ask a question to start." No example prompts; fine for a public page.
- P3 (a) No HelpTip needed (public). Clean otherwise: footer disclaimer present, invalid-link message says what to do.

## Orchestration
- P2 (h) `pipelines.title` = "DAG pipelines" and the buttons "New pipeline" / "Create pipeline" / tab "Pipelines" while the subtitle says "Workflows of steps". Canonical for DAG pipelines is "Workflow"; "DAG" is jargon (no HelpTip).
- P2 (b) Line 110: `pipelines.empty` = "No pipelines yet. Name one above to start from the retrain template." is a muted paragraph; use EmptyState with a "New workflow" action and mention the template.
- P2 (e) Lines 108 and 138: list/scheduler errors are raw `errorMessage()` in red text with no retry.
- P3 (a) "Scheduler" tab and "Scheduler leader" / "Leader lock" / "Lease ends" (`pipelines.scheduler.*`) is infra jargon in a user-facing tab; only admins see it. Move to Admin or put behind AdvancedSection.
- P3 (d) Tab "Runs" lists workflow runs; the global Runs page lists experiment runs; add scope to the title ("Workflow runs").

## OrchestrationDetail
- P1/P2 (f) Line 209: `window.confirm(t('pipelines.deleteConfirm'))` for "Delete pipeline" (native dialog, no name, no typed confirm; deletes history too). Use `ConfirmDialog`/`TypedConfirmDialog`.
- P2 (e) Line 192-193: if the pipeline fails to load, the page is a single red `<p>` with the raw error; no Retry and no back link.
- P2 (h) Buttons "Delete pipeline", "Start run", "Save version", "Clear cached results"; tabs "Editor/YAML/Runs/Triggers/Versions/Export": use "workflow". `pipelines.noParams` = "This pipeline has no parameters."
- P2 (g) Editor, YAML, Triggers, Versions, Export is six tabs; Export and YAML are rare (advanced).
- P3 (d) "Save version" with optional note `pipelines.saveNote` shows even for trivial edits; "Check and apply" (`pipelines.yaml.apply`) vs "Save" semantics are explained only in `pipelines.yaml.help`.
- P3 (a) Step type names and "cache" ("Clear cached results") need a HelpTip on what is cached.

## Schedules
- P2 (h) Page title "Schedules" (`schedules.title`). Canonical: "Subscriptions" are scheduled reports; these are task schedules (retrain, alert check, batch predict, dataset refresh). Either rename to "Scheduled tasks" or keep and make sure Subscriptions is separate; today Webhooks also uses "Subscriptions" as a section title (`webhooks.subscriptionsTitle`), which collides.
- P2 (a) `schedules.kinds.driftMonitor` = "Drift snapshot (legacy)", `datasetRefreshHint` = "Re-introspect a DataSource; bump its version row.", `driftCheckHint` = "Evaluate every alert rule... Slack/email/webhook": developer jargon in the Kind picker; the cron summary and "Custom schedule (cron {{cron}}, UTC)" is shown without a HelpTip.
- P2 (b) Line 276: `schedules.empty` = "No schedules yet — create one above..." plain text. Fine as pointer but "above" breaks on narrow layouts; use EmptyState with a "New schedule" action.
- P3 (d) Row actions: "Run now" vs "Delete" vs toggle "Enabled"; creation: dialog title "New schedule", submit "Create schedule". `schedules.notice.deleted` shows a toast after deleting (good), but `schedules.adminOnly` banner leaves non-admins with a read-only list and no way to request access.
- P3 (e) `schedules.notice.runError` = "Could not run {{name}}: {{error}}" appends the raw error.

## Webhooks
- P2 (a) `webhooks.subtitle` = "Outgoing HTTP POSTs on platform events, HMAC-SHA256 signed via the configured secret." and `webhooks.secretLabel` = "Shared secret (optional, ≥ 8 chars)", placeholder "used for HMAC signature", column "Secret", pills "signed"/"unsigned": security jargon with no HelpTip (3 in file), nothing for analysts on how to verify the signature.
- P2 (h) `webhooks.subscriptionsTitle` = "Subscriptions" for webhook endpoints (collides with canonical "Subscriptions" = scheduled reports).
- P2 (b) Line 190: `webhooks.empty` = "No webhooks yet — subscribe to platform events to integrate Slack, PagerDuty..." plain text; no EmptyState and no "Create webhook" action in it.
- P3 (c) New webhook form shows URL, secret and the full event-types checklist (lines ~430-445) at once; secret could be under AdvancedSection, with "all events" as default.
- P3 (d) Row action "Send test" / "Delete" with a confirm (good); create button "Create webhook" vs the Costs "Add budget".

## Costs
- P2 (g) One long page: summary + period/group-by, Unit prices (per target, 5 numeric fields each), Budgets form, Idle resources (lines 52-496). The price editor is rare configuration and should be behind AdvancedSection or a "Set prices" dialog.
- P2 (f) `BudgetCard` delete (line 258-262, button at ~290) and price "Remove" (line 182) call the API immediately: no confirm, no undo. A budget that blocks runs is deleted in one click.
- P2 (e) Errors are printed inline as `errorMessage()` (lines 103, 229, 246, 328, 410, 446), without Retry; save errors in the price row appear far from the Save button.
- P2 (a) Budget form `costs.budgets.scopeId` = "Id" (a raw UUID the user has to type or paste?) next to "Scope"; "Warn at %", "GB-hours", "Cores (always-on)" have help but the "Id" field needs a picker.
- P3 (d) "Remove" (prices) vs "Delete" (budgets) vs "Add budget" vs "Save prices" vs "Export CSV".
- P3 (b) `costs.idle.empty` = "Nothing idle. Good." and `costs.budgets.empty` = "No budgets yet." are plain text; the latter has no "Add budget" action.

## GitRepositories
- P2 (a) `gitRepositories.subtitle` = "Project to Git repo sync. Publishes experiments, trials and runs as YAML manifests (artifact URIs only)." Not explained for an analyst; `secretLabel` = "PAT secret" (PAT undefined), `prefixLabel` = "Path prefix", "Clone URL", "(none — publish via API only)".
- P2 (h) Same subtitle lists "experiments, trials and runs": canonical is "runs" only. `gitRepositories.autoPublishLabel` = "Auto-publish on every Run completion" (good, uses Run).
- P2 (d) Button "Link repository" opens "Link Git repository", submit "Link"; destructive action is "Unlink" (confirm present, good); card buttons "Publish", "Publish now" (two keys, `gitRepositories.publish`/`publishNow`): pick one.
- P2 (e) `gitRepositories.publishFailed` = "Publish failed: {{error}}" with raw server/git text, no hint (e.g. check the token has write access).
- P3 (b) `gitRepositories.emptyBody` = "Add a GitHub / GitLab / Gitea / Bitbucket repo and assign it to a project..." uses "Add" while the button is "Link repository".

## EvidenceVerify
- P2 (a) `evidence.verify.title` = "Verify evidence" and "Evidence pack (ZIP)", "Signing key {{id}}", "Files added": no HelpTip for what an evidence pack is or where to get one (it comes from a Deployment's Evidence tab); `evidence.verify.keyOther` = "It is not this server's current key." does not say whether this is a problem.
- P3 (e) Line 138-140: upload error shown raw (`errorMessage`), no "is this the ZIP exported from the Evidence tab?".
- P3 (b) No guidance before a file is chosen beyond `evidence.verify.intro`; no link to where packs are created.

## Approvals
- P2 (h) `approvals.subtitle` = "Make sure a second person looks at a model before it answers real requests." and `approvals.empty` = "No approval requests for this endpoint yet." (uses "endpoint": good) but the page header and nav say "Approvals" with no scope; the Agents page has a second "Approvals" tab for agent tool approvals. Disambiguate ("Model approvals").
- P2 (b) Line 140: `approvals.empty` is plain text with no explanation of how a request is created ("Request promote" on a model version or an Endpoint's Approvals tab).
- P3 (d) Row actions: "Approve", "Reject", "Execute action"; the confirm dialog for reject/execute is custom (lines 190-225) not `ConfirmDialog`; Approve has no confirm (acceptable) but there is no comment requirement on reject.
- P3 (a) `approvals.signatureCount` = "{{done}}/{{required}} signatures", "Signer 1", "request payload" (raw JSON): jargon with no HelpTip (2 in file).
- P3 (e) `approvals.actionFailed` = "The action did not complete. {{message}}" gives a raw message and no next step.

## ComputeAgents
- P2 (h) Page title `compute.title` = "Compute", file name `ComputeAgents`, UI says "machine" ("Add machine", "Name of the machine", "Your machines"), `compute.subtitle` refers to "mymlflow" (brand name hard-coded, not PyCaret). Canonical term is "Worker".
- P2 (b) Line 173: `compute.empty` = "No machines yet. Add one to train on your own hardware." is a plain card with no button; the add form is above, but use EmptyState with "Add worker".
- P2 (d) `compute.revoke` is labelled "Remove" and `compute.rotate` "New token"; confirm text for revoke says "its running or waiting trainings fail. This cannot be undone" (should say "runs"). Confirm dialogs are present (good).
- P3 (a) `compute.fileNote` explains `ps`/`docker inspect` token handling (long jargon block), `compute.gpuHint` = "add --gpus all after docker run" are raw command hints; keep but behind a "Show details" disclosure.
- P3 (e) The one-time token screen (`compute.createdTitle`) has "I have run it" as the only exit; if the user closes the tab the token is lost with no "rotate" prompt (Rotate exists; mention it).

## ComputePools
- P2 (g) One file (629 lines) renders Clusters, Pools, Nodes and queue, Project quotas, Usage on a single page, and the "Add a pool" form has 12 fields (`pools.poolName` ... `pools.spotProvider`, `pools.idleMinutes`). No AdvancedSection (count 0): GPU type, spot/preemptible, idle minutes, max nodes should be advanced.
- P2 (a) "Kubeconfig", "Namespace", "Spot / preemptible nodes", "Stop idle nodes after (minutes)", "gang" (`pools.gang`), "Queue/Waiting", "Trials at once": only 1 HelpTip; `pools.kubeconfigHint` = "A token or client certificate for a service account limited to this namespace" assumes a Kubernetes admin. Also `pools.noApiUrl` = "Set PYCARET_PUBLIC_BASE_URL or PYCARET_K8S_AGENT_URL on the server..." raw env vars in the UI with no docs link.
- P2 (h) `pools.title` = "Managed compute" vs `compute.title` = "Compute" (ComputeAgents) vs queue admin "Worker": three names for the same area; also "Training jobs, AutoML trials, notebooks and serving" should use "Runs".
- P2 (f) Line 369-372, 445: "Stop idle nodes" (`scaleDown`), "Turn off"/"Turn on" (`toggle`) and quota "Back to defaults" (`reset`) fire immediately with no confirm; turning off a pool makes waiting work fail.
- P3 (d) "Remove" (cluster, pool) with confirm (good) vs Costs "Delete"; "Connect a cluster"/"Connect" vs "Add a pool"/"Add pool" (Connect vs Add).
- P3 (e) `pools.removePoolConfirm` = "...Work waiting for it fails." ends the sentence abruptly without saying how to retry.

## QueueAdmin
- P2 (a) `queueAdmin.workerQueues` = "Worker queues (env)", `queueAdmin.gpuQueueWarning` = "No GPU available — gpu queue jobs will be released", "Runs backend", "Redis", "Last lock", "In flight": ops jargon, only 1 HelpTip. Admin-only, so P3 for non-admins.
- P2 (b) Line 149: `queueAdmin.queuesEmpty` = "No queues have seen traffic yet. Submit a run to populate the default queue." plain text; no link to start a run. `workersEmptyTitle` = "No workers currently holding a lock" says nothing about how to add a Worker (link to Compute).
- P3 (e) Errors show as a title + `errorMessage()` per section ("Couldn't load the queues."), no Retry (auto-refresh every 5s covers it, but a persistent 403 loops).
- P3 (h) Read-only page: no actions to drain or retry a stuck queue, so an admin who sees "Failed: 12" has nowhere to go; at least link to the failed runs.

## Cross-page patterns
1. Terminology drift (h): Deployment vs Endpoint (Deployments, RegisteredModels, ModelPackageDetail, ServingRuntimes, DeploymentDetail), pipeline vs Recipe/Workflow/Model (ModelCard, DeploymentDetail, Orchestration, OrchestrationDetail, GitRepositories), machine/agent vs Worker (ModelPackages, ModelPackageDetail, ComputeAgents, ComputePools), job/trial vs Run (ModelPackages, ModelPackageDetail, RegisteredModelDetail, ComputePools, ComputeAgents), "Saved models" vs "Registered models" vs "Models".
2. Empty states are plain text or lack a primary action (b): Agents, Knowledge, Orchestration, Schedules, Webhooks, ComputeAgents, Costs budgets, Approvals, QueueAdmin, ModelPackageDetail (`pkg.serve.noAgents`), RagOps. Several give two actions or a "see above" pointer instead of one button.
3. Destructive or disruptive actions with no confirm (f): Costs (delete budget, remove price), ComputePools (turn off pool, stop idle nodes, reset quota), ServingRuntimes (Stop), and `window.confirm` in OrchestrationDetail.tsx:209. Bespoke confirm dialogs (RegisteredModelDetail, Approvals) instead of `ConfirmDialog`/`TypedConfirmDialog`.
4. Long forms with no AdvancedSection (c)(g): ServingRuntimes dialog, ComputePools pool form, Agents Builder, Deploy dialog (auth mode), Webhooks secret, DeploymentDetail with 14 tabs, ModelPackageDetail with 7 stacked cards, Costs prices.
5. Raw error text (e): `errorMessage()` shown verbatim with no cause or fix, and often no Retry, on Costs, Orchestration (list, detail), Schedules, Webhooks, GitRepositories (`publishFailed`), EvidenceVerify, ModelCard, PublicAgentChat, QueueAdmin, LLMSettings ("fail with 400"). Only Deployments, ModelPackages and RegisteredModels use `RetryErrorCard`/retry.
6. Inconsistent verbs (d): New/Create/Add/Connect/Link/Register for create; Delete/Remove/Unlink/Clear/Revoke ("Remove" for ComputeAgents revoke and ComputePools clusters, "Delete" for Knowledge, Costs budgets, ServingRuntimes, Schedules); Save/Save changes/Save prices/Save as new version; "Request promote" vs "Promote run" vs "Execute promotion".
7. Jargon without HelpTip (a): HMAC/JWT/PAT/DAG/cron/Kubeconfig/Namespace/p50/p95/replicas/scale-to-zero/cold start/leader lock/gang/Redis, plus raw env var names (`PYCARET_PUBLIC_BASE_URL`) and enum-like option text in the deploy dialog; pages with the lowest HelpTip counts relative to jargon: ComputePools (1), QueueAdmin (1), Deployments (1), ModelPackageDetail (2), Approvals (2).
8. Colliding names across areas (h): "Approvals" (models, agents, endpoints), "Subscriptions" (Webhooks section vs scheduled reports), "Runs" tabs (workflows, agents, experiments), "Compute"/"Managed compute"/"Workers", "Pipelines" tab in RagOps vs Workflows; each needs a scope word in the title.

## Pages with nothing significant to report
None fully clean. Closest to clean: PublicAgentChat (only the raw send error), LLMSettings (only copy tweaks), EvidenceVerify (copy only).


# Part 4: account, admin, workspace and auth pages

Read-only audit of `apps/web/src/pages/*`. Paths are relative to `apps/web/src`. Locale keys are in `i18n/locales/en`. Severity: P1 = user gets stuck or loses data, P2 = confusing or inconsistent, P3 = polish. Categories (a)-(h) follow the brief. No source file was edited.

## Login
- P3 (e) `pages/Login.tsx:267`: the sign-in error shows `errorMessage(loginError)` only. A wrong password or a locked account gets no next step, such as a link to "Forgot password?" next to the error.
- P3 (d) `pages/Login.tsx:270`: the submit button uses `btn-accent`, but `Setup.tsx:177` uses `btn-primary` for the same kind of full-width submit. See Cross-page patterns.
- Rest of the page is good: HelpLabel on email, HelpTip on SSO, and clear SSO and Google error copy.

## Signup
- P2 (e) `pages/Signup.tsx:228-232`: the "Create account" button stays disabled until the terms checkbox is ticked and the passwords match. Nothing says which condition is missing. Someone who skips the checkbox sees a dead button.
- P3 (a) `pages/Signup.tsx:190`: the rule line reads "At least 10 characters, at most 72 bytes." "Bytes" is meaningless to most users. Only `account.passwordRules` explains it, and that is a (?) behind a tooltip. The error variant says "(accented and special characters take more than one)", but the inline hint does not.

## Setup
- P2 (e) `pages/Setup.tsx:175`: `boot.error` renders as `<p className="error">` with no `role="alert"`. Every other auth page has the role.
- P2 (e) `pages/Setup.tsx:177`: the submit button is silently disabled (email, 10-character password, matching confirm and workspace name are all required). It has no hint like the one in Signup.
- P3 (a) `pages/Setup.tsx:122` / `auth.json setup.passwordHint`: "Keep it somewhere safe: it can't be recovered." is good. But when email is not configured, forgot-password cannot help either, and the page does not say so.
- P3 (d) `pages/Setup.tsx:177`: `btn-primary` here, `btn-accent` on Login, Signup, Forgot and Reset.
- P3 (g) `pages/Setup.tsx`: "Display name (optional)" sits in the middle of the required fields. Move it to the end, or into an optional block.

## ForgotPassword
- P3 (e) `pages/ForgotPassword.tsx:71`: the error is shown raw. After "sent" there is no "Back to sign in" or "Resend" shown next to the confirmation. (The line at `auth.json forgot.sent` already says the link expires in 30 minutes, which is good.)

## ResetPassword
- P2 (e) `pages/ResetPassword.tsx:77` / `auth.json reset.minHint`: the hint says only "At least 10 characters." The byte limit shows up only as an error ("Use at most 72 bytes (long or non-Latin passwords count more)"). Signup and Setup state both limits up front. The password rule is worded three different ways: Signup, Setup and Reset.
- P3 (d) `pages/ResetPassword.tsx:121-123`: on error the page links to "Request a new link". `reset.requestNew` is worded differently from Login's "Forgot password?" for the same action.

## VerifyEmail
- clean (resend countdown, 429 handling and expiry copy are all clear).

## GoogleCallback
- clean.

## DeviceApprove
- P2 (a) `pages/DeviceApprove.tsx:26-47` / `nbservers.json device.*`: the page is titled "Sign in the command line" and the body says "Type the code shown by mymlflow login". There is no hint about what is being approved (which client, from where). `device.approvedBody` names the client only after approval. Show the client name before the user decides, as GitHub and Google do.
- P3 (d) `pages/DeviceApprove.tsx:57-67`: "Deny" is a secondary button placed before "Approve". There is no confirmation that the denial was received other than the next screen.
- P3 (e) `pages/DeviceApprove.tsx:54`: the error is raw. An expired or unknown code gives no "run `mymlflow login` again" hint.

## NotFound
- clean.

## AreaPlaceholder
- P2 (b) `pages/AreaPlaceholder.tsx:20-56`: the "Arriving in the next update" page has no action. The "What you can use today" links go to other sections, but no action says "Notify me" or "Go back".
- P3 (a) `nav.json areas.bodies.*`: the text has jargon with no (?) ("SQL models", "semantic", "materializations").

## StatusPage
- P2 (e) `pages/StatusPage.tsx:98-99`: "We could not load the status. Try again in a minute." has no Retry button. A public page that is down for a minute is a bad place for a dead end.
- P3 (a) `pages/StatusPage.tsx:137-138`: "No data yet" on a day cell is fine. The 90-day bar has a (?) HelpTip only on uptime (line 139), not on the incident feed.

## StatusIncidentsAdmin
- P2 (f) `pages/StatusIncidentsAdmin.tsx:193`: "Publish" posts a public message with no confirm. `statusAdmin.warn` ("This text is public...") is the only guard. An incident cannot be edited or deleted afterwards. Only an update can be added.
- P2 (d) `pages/StatusIncidentsAdmin.tsx:76`: "Post update" (secondary) vs "Publish" (primary) for the same kind of action.
- P2 (g) `pages/StatusIncidentsAdmin.tsx:124-176`: the "New incident" form has 4 text fields (EN and ES title and message), impact and affected parts, all always visible. The Spanish copy is mandatory (`!es.trim()` disables the button at line 75). An English-only operator cannot publish. There is no "translate" helper or "copy to Spanish" option.
- P3 (b) `pages/StatusIncidentsAdmin.tsx:203`: "No incidents yet." is plain text, not `EmptyState`. The form is right above it, so this is acceptable.
- P3 (e) `pages/StatusIncidentsAdmin.tsx:199-200`: "We could not load the incidents." has no Retry.

## AccountSettings
- P2 (e) `pages/AccountSettings.tsx:121` / `account.json password.new`: the label is hard-coded "New password (min. 10 characters)". Signup, Setup and Reset use a `{{min}}` variable and a byte limit. The constant is baked into the string and shows no max.
- P2 (c) `pages/AccountSettings.tsx` (tabs Profile / Security / API keys / Connect your editor): the account page holds profile, password, theme, language, notifications, export and delete-account all on one Profile tab. The destructive "Delete my account" (line 280) sits right under "Download my data". That is fine (it uses a typed confirm), but it is easy to mis-click: put it in an `AdvancedSection` or in a "Danger zone" block.
- P3 (d) `pages/AccountSettings.tsx:78/135/295`: "Save profile", "Change password", "Delete account" are all primary buttons. Only the last is destructive and should use a danger variant. The dialog's "Delete account" button is `variant="primary"`.
- P3 (d) `account.json apiKeys.manage` says "Manage API keys" while the tab says "API keys" and the page says "API keys". OK, but the account tab list also has a duplicate "Workspace API keys" in Security (`security.keys.title`). Two screens manage keys with different words (see WorkspaceSecurity).

## ApiKeysScreen
- P2 (b) `pages/ApiKeysScreen.tsx:248-250`: the empty state is a plain card with "No API keys yet. Create one above." It does not use `EmptyState` and has no button. The form is above, so it is a small issue, but the create form is always expanded even when there are no keys, so the page is heavy.
- P2 (h) `settings.json apiKeys.scopesHint` / `apiKeys.scope.predict`: "predict only calls deployed models" and "call deployed models". The canonical word is Endpoint ("call Endpoints").
- P2 (c) `pages/ApiKeysScreen.tsx:179-198, 202-221`: workspace and scopes (read, write, predict, llm, admin, track) are shown inline. Most users need only name and scope. Move the workspace limit and expiry to an `AdvancedSection`. Scope names like "llm" and "track" have no explanation beyond the checkbox label.
- P2 (e) `pages/ApiKeysScreen.tsx:165-175`: expiry is "Expires in (days)" with the placeholder "leave blank for no expiry". The unsafe default (never expires) is the easiest path.
- P3 (e) `pages/ApiKeysScreen.tsx:245`: `keys.error` is shown raw with no Retry.
- P3 (a) `pages/ApiKeysScreen.tsx:28`: this page imports `HelpLabel` from `components/workspace/HelpLabel`, while other pages use `components/ui/HelpLabel`. Two components with the same name.

## Secrets
- P2 (b) `pages/Secrets.tsx:98-102`: a hand-made dashed box instead of `EmptyState`. It says "No secrets yet", but there is no action button. The only "New secret" button is in the header.
- P2 (f) `pages/Secrets.tsx:141-150`: "Delete" opens a `ConfirmDialog` (good) with "Delete secret "{{name}}"? This cannot be undone." It does not say which connections or Git repositories use the secret. Deleting a secret that is still in use breaks them silently.
- P2 (a) `settings.json secrets.kinds.*`: "Opaque (generic)", "Git PAT", "S3 secret key" have no HelpTip. `secrets.storageHint` says "Stored encrypted with the server's Fernet key". "Fernet" is an implementation detail that means nothing to the user.
- P3 (d) `pages/Secrets.tsx:223-227`: the dialog uses "Save" while the header button says "New secret". ApiKeys says "Create key" for the same flow.
- P3 (d) `pages/Secrets.tsx:141-150`: the row action is a bare red text link `<button class="text-xs ...">` and not a `Button`. It is not styled like the other destructive row actions (Roles uses `Button`).
- P3 (e) there is no way to rotate or edit a secret (only delete and recreate), and nothing tells the user that.

## AdminUsers
- P2 (a) `pages/AdminUsers.tsx:146-151`: column headers "Active", "Superuser" and "Two-step verification" have no (?). Neither does the page title "Platform admin" / "Superuser-only".
- P2 (d) `admin.json adminUsers.mfaReset` "Reset two-step" vs `security.removeTitle` "Remove ..." vs the account page's "Two-step verification". Three phrasings for the same MFA.
- P3 (d) `pages/AdminUsers.tsx:123-130`: the inline confirm bar uses "Confirm" / "Cancel". Every other page uses a `ConfirmDialog` with an action-specific verb ("Revoke", "Delete").
- P3 (e) `pages/AdminUsers.tsx:139`: "Could not load users." has no Retry.
- P3 (a) `pages/AdminUsers.tsx:189,206`: the toggles are labelled "Toggle active" / "Toggle superuser", which are button-like actions, not states.

## AdminWorkspace
- P2 (h) `admin.json adminWorkspace.modelLibrary` "Model library": the canonical term is "Models".
- P3 (a) `admin.json adminWorkspace.membersDesc` "Invite + manage roles", `auditDesc` "Every mutating call recorded", `auditStat` "immutable": developer wording ("mutating call") for a page opened by admins.
- P3 (d) `adminWorkspace.llmConfigure` "Configure Anthropic / OpenAI" vs `adminIntegrations.manage` / `connect` on the integrations page. The same LLM provider has two names and two flows.

## AdminIntegrations
- P1 (a/e) `pages/AdminIntegrations.tsx:63-69` / `admin.json adminIntegrations.ssoStatus` "Coming in V2", `ssoDesc` "SAML / OAuth / LDAP providers. Today, password + JWT only.": this is wrong now. SSO (OIDC) is on Security and SAML + SCIM is on "SSO & provisioning". The card tells an admin that SSO does not exist, and the "Roadmap" button sends them away from the feature they need.
- P2 (a) `adminIntegrations.llmDesc` "Powers the 6 AI advisories": the number and the word "advisories" are internal. `storageDesc` "Workspace defaults are V2." `webhooksDesc` "HMAC-signed POSTs on run / deployment / drift events." uses "run / deployment" (should be Run / Endpoint) and "HMAC" with no (?).
- P3 (d) the buttons are "Manage", "Connect", "Configure", "View data sources" and "Roadmap". Pick one verb for "go to the setup page".

## AuditLogViewer
- P2 (a) `pages/AuditLogViewer.tsx:112,124` / `admin.json auditLog.filterAction`, `filterTargetType`: the filter labels are the raw field names, "action" and "target_type", in lowercase. The placeholders ("e.g. workspaces.create") are the only help.
- P2 (e) `pages/AuditLogViewer.tsx:104-132`: the filter form has no submit button and no "Clear" button. The filters apply only when the user presses Enter, and the page does not say so.
- P3 (a) `admin.json auditLog.intro`: "Every mutating API call (POST / PATCH / PUT / DELETE) on /api/v1/* is recorded here with the caller + scrubbed payload." is written for API developers. Data analysts open this page too.
- P3 (e) `pages/AuditLogViewer.tsx:139`: the error is raw with no Retry.
- P3 (b) `pages/AuditLogViewer.tsx:159`: "No matching audit rows." with no "Clear filters" action.

## Clients
- P2 (g) `pages/Clients.tsx` (640 lines): one screen has the client list, the client dialog (name, contact person, email, colour hex and picker, logo), per-client view links, the agency profile ("Prepared by" name, toggle, logo) and a monthly usage table. Only the list should be inline. Agency profile and usage can sit in tabs or an `AdvancedSection`.
- P2 (a) `pages/Clients.tsx`: "Clients" collides with "API clients" and "client" in the device flow. Only `workspace.client` HelpTip on the project dialog explains it. The page title has no HelpTip.
- P2 (f) `pages/Clients.tsx:360` / `agency.linkRevoke` "Turn off": a share link is turned off with one click and no confirm. It cannot be turned on again, so this is destructive. API keys, by contrast, ask first.
- P3 (d) `pages/Clients.tsx:569-570` "Add client" / dialog `agency.dialogNew` "Add a client" / `agency.save` "Save": New vs Add vs Save. Elsewhere "New workspace", "New project", "New secret".
- P3 (d) `agency.linkRevoke` "Turn off" vs API keys "Revoke" vs `agency.delete` "Delete": three verbs for ending access.
- P3 (e) `pages/Clients.tsx:219,437`: "Remove logo" runs immediately, with no undo.

## UsagePlan
- P2 (g) `pages/UsagePlan.tsx:67-110, 436-440`: roughly 60 usage meters (`usagePlan.usageLabels.*`) render in a flat 2-column grid, with no grouping and no sort by "near limit". An evaluation user sees "Quarantined rows", "Stream consumers", "Pool nodes running", "Links added by hand" next to "Datasets". Group by area, sort at-limit first, and hide unused meters in an `AdvancedSection`.
- P2 (h) `usagePlan.usageLabels.deployments` "Deployments" (should be Endpoints), `concurrentTrials` "Concurrent trials" and `trainingJobs` "Training jobs running" (should be Runs), `aiAgents` "AI agents" (should be Agents), `usageFootnote` "Concurrent trials are queued or running now".
- P3 (a) `usagePlan.usageLabels.*`: many labels are jargon with no (?): "Serving runtimes", "Transform sets", "Quarantined rows", "Row-security policies", "Materialised datasets". The section has one HelpTip (`workspace.usage`) for all of them.
- P3 (d) `pages/UsagePlan.tsx:335-340`: "Buy a license" (primary) vs "Contact sales" (the `usagePlan.license.contact` key, unused here) vs "About the license". The page shows no clear primary action for an account that is at the limit.

## Workspaces
- P2 (h) `workspaces.json list.subtitle` "A workspace groups projects, datasets, pipelines and deployments", `create.description` "...pipelines, and deployments": Pipelines should be Recipes (or Workflows) and deployments should be Endpoints. `list.emptyBody` mentions "ML experiments" (should be Runs).
- P3 (e) `pages/Workspaces.tsx:50-53`: the list error is raw, with no Retry.
- P3 (d) `list.newButton` "New workspace" / `list.emptyCta` "Create your first workspace" / `create.submit` "Create workspace": New and Create alternate in the same flow. `pages/Workspaces.tsx:193` uses `btn-ghost` for Cancel, and other dialogs use `variant="ghost"`. OK, but `Cancel` vs `Close` differs in `account.security.*`.

## WorkspaceDetail
- P2 (h) `workspaces.json detail.emptyBody` / `newProject.description`: "A project groups experiments, runs, pipelines, and deployments around one ML problem." Experiments and Runs are the same thing here. Pipelines should be Recipes, and deployments should be Endpoints.
- P2 (e) `pages/WorkspaceDetail.tsx:184-186`: `projects.error` is a bare card, `text-danger-600`, with no Retry. The workspace error just above (line 107-111) has an `onRetry`, so this is inconsistent.
- P3 (d) `detail.newProject` "New project" (header) / `detail.emptyCta` "Create your first project" / `newProject.submit` "Create project".
- P3 (c) `pages/WorkspaceDetail.tsx:393-417`: the project dialog shows name, description, tags and client together. Tags and client are rare. Move them to an `AdvancedSection`.

## WorkspaceMembers
- P2 (d/a) `pages/WorkspaceMembers.tsx:161,225` / `workspaceMembers.inviteTitle` "Invite an existing user" / `invite` "Invite": the action adds the person at once (`inviteSuccess`: "{{email}} was added to this workspace."). No invitation is sent and no one accepts anything. "Invite" promises something it does not do. Use "Add member".
- P2 (b/e) `pages/WorkspaceMembers.tsx:228` / `workspaceMembers.inviteHint` "Only people who already have an account can be invited.": if the email has no account, the user gets a raw error (line 234-236 goes to `PlanLimitNotice`, which is for plan limits). The page shows no "ask them to sign up first" action.
- P2 (f) `pages/WorkspaceMembers.tsx:371-377`: the role dropdown in the row changes the role at once for anyone but yourself. Promoting someone to admin has no confirm.
- P3 (e) `pages/WorkspaceMembers.tsx:247,297,299`: raw `errorMessage` text in three places.
- P3 (a) `workspaceMembers.colStatus` "active" / "deactivated": no (?) says what deactivated means or who did it. The role names (ML engineer, Analyst, Annotator, Service account) are described only in WorkspaceRoles.

## WorkspaceRoles
- P2 (g) `pages/WorkspaceRoles.tsx:41-90`: the built-in roles x permissions matrix is always expanded above the custom roles. A user who came to create a custom role scrolls past a huge table. Collapse it behind an `AdvancedSection`.
- P3 (a) `roles.custom.intro` "A custom role is a built-in role with some permissions taken away, for example a data scientist who cannot deploy." is good. But "Based on" (line 197) and "Permissions" have no HelpTip beside the field.
- P3 (d) `pages/WorkspaceRoles.tsx:284-285` "New custom role" with a Plus icon vs Members' "Invite". OK, but the editor header says `roles.custom.createTitle` "New custom role" and the save button just says "Save".
- P3 (a) `roles.custom.deleteBody` "Members and group mappings that use this role must be moved to another role first." explains the rule only after the user clicks Delete. The delete button does not warn first and may fail.

## WorkspaceSecurity
- P2 (g) `pages/WorkspaceSecurity.tsx:467-472`: five cards on one scroll: SSO (OIDC), Activity record (export plus retention), Workspace API keys, Row security, Embedded views. `security.subtitle` ("Single sign-on, the activity record and the API keys of this workspace.") omits row security and embeds.
- P2 (a) `pages/WorkspaceSecurity.tsx:97-101` + `pages/WorkspaceIdentity.tsx`: SSO is configured in two places. OIDC is on Security and SAML + SCIM is on "SSO & provisioning". A link exists (`identity.oidcElsewhere`) but only on the second page. Security has no link back.
- P2 (f) `pages/WorkspaceSecurity.tsx:369-372` / `security.audit.saveRetention`: "Save retention" can start deleting audit records ("Older entries are deleted every day") with no confirm. Setting 30 days wipes history on the next run.
- P2 (d) `security.sso.remove` "Remove", `security.keys.revoke` "Revoke", `security.rls.delete` "Delete", `security.embed.revoke` "Revoke": mixed verbs on one page.
- P3 (a) `security.rls.*`: "Comparison", "Value", "Applies to" (twice, `subjectType` and `appliesTo`), "Names or ids" and "Frame header" are all unexplained fields.
- P3 (c) `security.audit.*`: From, To, Action and Format are shown inline. Action and the date range belong in an `AdvancedSection` ("Filter the export").

## WorkspaceSettings
- P2 (d) `settings.json hub.title` "Settings" (the page), `hub.subtitle` "Members, usage & limits, connections, integrations and automation": the page is a hub for 15+ sections reached by a `<select>` on mobile and a list on desktop. The section "Workspace administration" (`AdminWorkspace`) repeats links to Members, LLM and Audit, which are also in the nav list. Three paths to Members.
- Nav and sidebar are owned by another package and not reviewed here.

## WorkspaceIdentity
- P2 (a) `settings.json identity.*`: "SP entity ID (audience)", "ACS URL (reply URL)", "SCIM base URL" and "Attribute names" are fine for IT admins, but none of the labels has a (?) HelpTip. They are in the `SamlCard` components, outside this file.
- P3 (g) four large cards on one page (sign-in policy, SAML, SCIM, group mappings). Collapse SCIM and group mappings until SAML is set up.

## WorkspaceAuditLogs
- P3 (d) the title is "Audit log" here, "Activity record" on Security (`security.audit.title`), and "Audit log" under Platform admin. Pick one name and link the pages.

## WorkspaceTransfer
- P2 (f) `pages/WorkspaceTransfer.tsx:64-74`: "Accept" transfers ownership at once, with no confirm. `ownership.page.reconnect` says the user must replace credentials afterwards, but that text appears only after accepting. Show it before the Accept button.
- P3 (d) "Accept" / "Decline" are consistent with the banner (`ownership.banner.*`). OK.

## ProjectDetail
- P2 (h) `workspaces.json flow.steps.pipeline` "Pipeline", `flow.primary.pipeline` "New pipeline", `flow.primary.train` "Train a pipeline", `overview.recentPipelines` / `allPipelines` / `pipelinesEmptyTitle` "No pipelines yet", `overview.openPipelines`: a Pipeline Studio pipeline is a Recipe. `flow.primary.monitor` "Open deployment" should be "Open endpoint".
- P2 (h) `workspaces.json project.analyses` "Analyses" (menu, line 234): the canonical name is "Statistical tests". `project.tabExperiments` "Experiments" and `project.newExperiment` "New experiment" are the same object as "Run".
- P2 (e) `pages/ProjectDetail.tsx:305-307`: `loadError` is a card with raw `errorMessage(loadError)` and no Retry or back link. The project-level error just above (line 266-272) uses the retry/back pattern, so this is inconsistent.
- P3 (b) `overview.runsEmptyBody` "Train a pipeline to see results here." has the button "Open pipelines", which goes to the list and not to Train. The action label and the text do not match.
- P3 (d) `project.deleteDialogBody` mentions "pipelines and trained models" (Recipes, Models).
- Delete uses `TypedConfirmDialog` (good).

## Pages with nothing to report (clean)
VerifyEmail, GoogleCallback, NotFound.

## Cross-page patterns
1. **Stale or wrong canonical terms in subtitles and empty states (h).** "pipelines", "deployments", "experiments", "trials", "Analyses", "Model library" appear in `workspaces.json` (list, detail, newProject, flow, overview), `settings.json` (usagePlan, apiKeys scope text), `admin.json` (adminWorkspace, adminIntegrations). Use Recipe, Endpoint, Run, Statistical tests and Models.
2. **Raw `errorMessage()` with no Retry or next step (e).** Nearly every page renders `{errorMessage(x.error)}` in a `<p class="error">` or bare card (Workspaces, WorkspaceDetail projects, ProjectDetail, ApiKeys, AdminUsers, AuditLog, Members, StatusPage, StatusIncidentsAdmin). `RetryErrorCard` exists and is used on only two pages.
3. **Hand-made empty states with no action (b).** Secrets, ApiKeys, Clients links, StatusIncidentsAdmin, AuditLog, Members, Security keys, Roles use plain text or a dashed box. `EmptyState` with one primary action is used only on Workspaces, WorkspaceDetail and ProjectDetail.
4. **Mixed create/destroy verbs (d).** New / Create / Add / Invite for the same flow (workspace, project, secret, key, client, member). Revoke / Remove / Delete / Turn off for ending access. Save vs Create as the submit label. Post update vs Publish. Primary submit is `btn-primary` on Setup and `btn-accent` on Login, Signup, Forgot and Reset.
5. **Disabled submit buttons with no reason (e).** Signup, Setup, Reset and the audit filter form (no button at all) gate on hidden conditions. Show the unmet condition next to the button.
6. **Irreversible actions without a confirm (f).** Turn off a client share link, Accept workspace ownership, Publish a public incident, Save audit retention, change a member's role to admin, remove a client logo. `ConfirmDialog` is used well for deletes, but not for these.
7. **Too many sections on one screen, no AdvancedSection (c/g).** Clients (5 blocks), WorkspaceSecurity (5 cards), WorkspaceIdentity (4 cards), UsagePlan (about 60 meters), WorkspaceRoles (full matrix) and the ApiKeys / project dialogs show rare fields inline. `AdvancedSection` is not used by any page in this part.
8. **Password rule worded three ways (a/e).** Signup, Setup and Reset use different strings, and AccountSettings hard-codes "min. 10 characters". The 72-byte limit is shown only by some. Use one rule line, with "characters" language and the byte note in a tooltip.
9. **Stale feature copy contradicts the product (a).** AdminIntegrations says SSO is "Coming in V2" while Security and Identity ship OIDC, SAML and SCIM. Two audit-log names ("Audit log" / "Activity record"), and two places for API keys (Account and Security) and SSO (Security and Identity).
