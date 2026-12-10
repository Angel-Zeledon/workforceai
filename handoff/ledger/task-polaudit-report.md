# POLAUDIT — polish audit of apps/web + services/api (base 05d8a866)

Auditor: POLAUDIT (opus), worktree `.worktrees/sv2-polaudit` (branch `feat/studio-v2-polaudit`), read-only. 2026-11-22.

## Method and limits

- **Code audit.** Four parallel Sonnet read-only sweeps, one per area: data, experiments/runs, models/deploy/monitoring, and workspace/admin/auth. I ran the cross-cutting scans myself:
  - i18n keys used vs defined
  - en/es catalogue parity
  - hard-coded JSX strings
  - native `confirm()` usage
  - delete endpoints with no UI
  - role gating coverage
  - dark-mode light-only classes
  - tables without an overflow wrapper
  - raw `error.message` rendering
  - API `str(exc)` details
- **P0 and high-impact P1 spot-checks.** I re-read every P0 and the higher-impact P1s in the code before including them. Line numbers are from `05d8a866`. A `~` before a line number means approximate. "(verify)" means it is plausible from the code but depends on runtime data.
- **The browser pass was NOT done.** The Vite dev server from this worktree came up on :3027, but the owner's Chrome was in active use in another window. Claude-in-Chrome could not inject into the background tab: every script call or screenshot timed out, while renderer CPU was 0. The same happened on the controller's :3020. I did not take focus from the owner's window. Everything below comes from the code.
  - **Cleanup done:** :3027 stopped, the temporary `node_modules` junction removed, the tab group closed.
  - **Possible leftover tab:** one tab I opened (`127.0.0.1:3027/login`) may still be open outside the group. The close call timed out.
- **Not re-reported (other agents own these):**
  - **ERRS:** raw API `detail` strings. There are 38 `HTTPException(..., str(exc))` sites plus all English `detail` texts, and the grid-size UX.
  - **NAVSTABLE:** Layout/sidebar/MobileTabBar composition.
  - **ENDPOINT:** external URL and the "how to call it" snippet on deployments.
  - **STEPUI:** Pipeline Studio steps UI: PipelineStudio*, StepCatalogPanel, StepConfigPanel, PipelineStepBlock, StepParamInput.
  - **BUGBASH:** training combination failures.
  - **ACADEMY:** learning site.

## Good news (verified, no action)

- en/es catalogues have identical key sets. `t()` keys are type-checked, so no undefined keys are rendered. Only three en=es strings remain, all proper nouns.
- Hard-coded English in JSX is almost gone. Only `PipelineDiagram` "Pipeline", `DownloadTab` "Full bundle (zip)" (unused fallback) and the legal pages remain.
- The app error boundary is friendly: a localized crash screen, with technical details collapsed.
- Ad-hoc `toLocaleString()` is gone. `i18n/format.ts` is used almost everywhere.

**The real Spanish leaks are server-generated prose.** This covers data-quality warnings, ensemble reasons, event-log lines, retrain/drift reasons, analysis interpretations, scheduler errors, LLM output (no locale is ever sent), and template catalogues. The API never receives the UI language: there is no `Accept-Language` and no `locale` param anywhere in `services/api` or `api/client.ts`.

## Counts

| Priority | Count | Meaning |
|---|---|---|
| P0 | 11 | broken: stuck state, dead feature/link, wrong data, security-relevant wrong default |
| P1 | 86 | confusing: English in es, silent failures, missing confirm, needs refresh, no role gating, no validation |
| P2 | 40 | cosmetic: dark mode, mobile overflow, naming, formatting, a11y nits, dead code |
| **Total** | **137** | |

### P0 index (fix first)

| ID | Where | What |
|---|---|---|
| E1 | `components/DeploymentVersionsCard.tsx:32-49` | `enabled: !!currentPipelineId` + `if (versions.isPending)`. In TanStack v5 a disabled query stays `pending`, so the Versions tab shows "loading" forever when `deployment.pipeline_id` is null (nullable, `api/types.ts:817`). |
| D1 | `pages/Lineage.tsx:75-96` | BFS re-queues a node whenever its level can grow. Any cycle, including the explicit "no zero in-degree" fallback at :84, loops forever and freezes the tab. (verify that cyclic data exists; the fallback shows the author expected it) |
| C1-1 | `pages/ExperimentDetail.tsx:106,397` | The "New run" dialog can never open: `setRunDialogOpen(true)` appears nowhere, and `PageHeader` has no primary action. About 130 lines of plan/model/source UI are unreachable, and you cannot start a new run from an experiment. |
| E2 | `pages/DeploymentDetail.tsx:95,~146` | Deployment 404 or 403: the title stays "Cargando…" forever and the query keeps polling every 3 s. |
| G2-1 | `pages/WorkspaceDetail.tsx:88`, `pages/ProjectDetail.tsx:134,229` | Workspace or project get fails (403/404/deleted): the title stays "Cargando…" forever. `loadError` omits `project.error`, and WorkspaceDetail has no `ws.error` branch. |
| G1-1 | `pages/ApiKeysScreen.tsx:65,159-174` + `api/api_keys.py:154` | Unchecking every scope omits `scopes`. The server maps that to `None`, which means the default read+write+predict, so a key meant to have no scopes gets full rights. |
| G1-2 | `App.tsx` (no route) ← `pages/AdminWorkspace.tsx:67`, `components/AIAdvisorWidget.tsx:240` | The "Registro de auditoría" tile and the advisor "history" link go to `/workspaces/:id/audit-logs`, which has no route, so they land on the full-page 404. The API `GET /workspaces/{id}/audit-logs` and `auditApi.listWorkspace` exist. |
| X-1 | `api/llm.py:169-181` → `pages/LLMSettings.tsx:81,154` | `GET /llm/settings` returns only the *enabled* row. Saving with "Enabled" unchecked makes the screen say "no key on file" and ask for the key again. The "Disabled" label at :154 can never render. AdminWorkspace and AdminIntegrations show "sin configurar". |
| A2-1 | `components/DataSourcesSection.tsx:221-247` + `api/data_sources.py` delete | Delete gives no warning about the experiments, analyses and schedules that use the source, and the API has no in-use check. Their next run fails with an English error. (verify the FK behaviour; at minimum the copy is wrong) |
| C2-1 | `pages/RunResults.tsx:94,314` + `runs/ensembles.py:163-194,300-325` | Blend/Stack disabled reasons are English prose (P1 for language). The P0 part: `TrialActionDialog.tsx:232-235` declares `max={200}`, but onChange clamps only the minimum, so 500+ estimators are sent and the server rejects them in English. |
| G1-3 | `components/BackupRestoreCard.tsx:31,65` | Raw `fetch` with the stored access token bypasses the 401-refresh interceptor. After the token TTL, backup and restore fail with `HTTP 401: {json}`. After a successful restore the caches are stale, with no reload or re-login step, on a wiped DB. |

## Fix packages (dispatch in parallel)

**Rules for every package:**
- i18n: new copy goes in BOTH en and es, inside your own top-level section of the namespace. The controller resolves trivial JSON merge conflicts.
- Replace native `confirm()` with the existing `Dialog` or `OverflowMenu`'s `confirm` option, as in `DeploymentDetail.tsx:130-138`. Do not add a new primitive.
- Use `errorMessage()` from `api/client.ts`, never `(e as Error).message`.
- Role gating: use `useWorkspaceAccess(wsId).canWrite/isAdmin` or `useProjectAccess(projectId).canEdit`. Hide or disable the action, with a one-line reason.
- Error states get a Retry button, following `RunDetail.tsx:152`.
- **Server prose → codes, the shared pattern:** keep the English `message` and ADD `code` plus `params` (a numeric/str dict). The UI renders `t('<ns>:<section>.<code>', params)` and falls back to `message` for unknown codes. Never remove an existing response field, because the SDK and MCP read them.
- `npm run typecheck` (not `tsc -p .`). Run tests at most 2 files at a time. Release-notes line per user-visible change.

**Dependency notes:**
- X sets up `Accept-Language` and should merge first. If ERRS already adds an `Accept-Language` interceptor in `api/client.ts`, X reuses it and does not touch `client.ts`. Ask ERRS.
- E touches `DeploymentDetail.tsx`. Dispatch it **after ENDPOINT merges**, or have it avoid the Overview tab region.
- G2 touches `ContextSwitcher.tsx`. Check with NAVSTABLE first.
- N (terminology) runs **last**, after everything else merges.

**Size legend:** S = Sonnet-sized (most). O = Opus suggested.

---

### PKG-A1 — Analyses & notebooks (S)

**Owns:**
- `pages/Analyses.tsx`, `pages/Notebooks.tsx`
- `i18n/*/workspaces.json` (sections `analyses`, `notebooks`)
- `services/api/pycaret_server/analyses/procedures.py`, `api/analyses.py`, `api/notebooks.py` (read)

| ID | P | Evidence | Fix |
|---|---|---|---|
| A1-1 | P1 | `Analyses.tsx:379-388` | `saveMutation` has no error UI and no invalidation of `['analyses','for-project',projectId]`. The new analysis is missing from the list for up to 30 s (`staleTime`, `main.tsx:23`). Invalidate on success and render `errorMessage(saveMutation.error)`. |
| A1-2 | P1 | `Analyses.tsx:374,538` | Preview error uses `(e as Error).message` ("Request failed with status code 422"). "Run again" has no error UI. List, detail and results queries have no error state. Use `errorMessage`, and add error cards with retry. |
| A1-3 | P1 | `Analyses.tsx:391` | The source picker filters `kind === 'csv_upload'`, but the analyses API (`_resolve_df`) accepts Excel, Parquet and DB. Those sources never appear, and Preview/Save stay disabled with no reason. Drop the filter (allow-list the tabular kinds), and add an empty-state helper. |
| A1-4 | P1 | `Analyses.tsx:422-437` | Parameters are free-text column names with no required-field validation, so empty strings are sent. Use a `<select>` filled from `dataSourcesApi.profile()`, validate required fields client-side, and explain why Preview is disabled. |
| A1-5 | P1 | `Analyses.tsx:666` + `procedures.py:135-318,486` | `result.interpretation` is English prose with numbers, `effect_size_name` is a code (`cohens_d`), and table headers are raw. Return `interpretation_code` + params and map them to `workspaces:analyses.interpretation.*` and `analyses.effectSize.*`. |
| A1-6 | P1 | `Analyses.tsx` (whole) | No delete/rename for saved analyses, though `analysesApi.delete` and `patch` exist (`endpoints.ts:1030-1036`). No role gating on Save, Run or Preview. The mode is local state, so Back or refresh loses the view. Add an OverflowMenu (rename, delete with confirm), `useProjectAccess` gating, and a `?mode=` URL param. |
| A1-7 | P1 | `Notebooks.tsx:58-62` | `startSession`, `create` and `list` have no error UI: "Open" silently re-enables, and a list error renders blank. Add the error states. |
| A1-8 | P1 | `Notebooks.tsx:58-62,~244` | Closing the session dialog never calls `stopSession`, and there is no heartbeat, so containers run until the idle timeout. Call `stopSession` on close or add a "Stop session" button, and heartbeat while open. |
| A1-9 | P1 | `Notebooks.tsx:80,107` | "New notebook" and "Open" are not gated, so viewers get a 403. Gate with `useProjectAccess`. Also add delete with confirm (`notebooksApi.delete` exists, no UI). |
| A1-10 | P2 | `Analyses.tsx:562,157,610` | While loading, `kind ?? 'ttest'` flashes the wrong kind ("t-test"). Totals are not passed through `formatInteger`. |
| A1-11 | P2 | `workspaces.json` `notebooks.backendUnavailableBody` | Developer jargon: "set PYCARET_NOTEBOOK_BACKEND, restart the API". Rewrite in product language, with the admin detail behind a disclosure. |

### PKG-A2 — Datasets, connections, data quality (S; O if the profile_signals refactor grows)

**Owns:**
- `pages/{Datasets,DataProfile,Connections}.tsx`
- `components/{AddDataDialog,DatasetExploreModal,DataQualityPanel,dataQuality.helpers,DataSourcesSection,SampleDatasetsBrowserModal,ColumnPickerModal,PlotlyFigure}.tsx/.ts`
- `api/endpoints.ts` (connections test type only)
- `i18n/*/data.json`, `settings.json` (section `connections`)
- `services/api/pycaret_server/api/{profile_signals,connections,sample_data,data_sources}.py`

| ID | P | Evidence | Fix |
|---|---|---|---|
| A2-1 | P0 | `DataSourcesSection.tsx:221-247` | See the P0 index. Also: `remove.error` persists across reopen, and the confirm button is primary rather than danger. Warn about the experiments that use the source (count from the API), use danger styling, and reset on close. |
| A2-2 | P1 | `DataQualityPanel.tsx:109,119,149,238,387`; `DatasetExploreModal.tsx:581,595,845`; `DataProfile.tsx:~1033` | `c.detail`, `quality.explanation`, `suggestion.reason`, `w.message` and `score.measure` are English paragraphs in `data-i18n-ignore` spans. The API (`profile_signals.py:~735-800,~925-1004`) already sends `kind`, `column` and component `name`. Add `params` and map them to `data:quality.detail.<name>` and `data:warningText.<kind>`. |
| A2-3 | P1 | `dataQuality.helpers.ts:59-68` | `WARNING_KIND_KEY` lacks `duplicate_columns`, `high_correlation` and `outliers` (emitted at `profile_signals.py ~236,~645,~679`). They render as lowercase English ("high correlation"). Add them to the map and to `data.warningKinds`. |
| A2-4 | P1 | `AddDataDialog.tsx:352-355,466-474`; `endpoints.ts:~627` | A failed connection test shows English `result.error`. The API sends `error_code`, but the client type drops it. Add `error_code` to the type and reuse `testErrorText` (move it out of `Connections.tsx` into a helper). |
| A2-5 | P1 | `Connections.tsx:133` | `TEST_ERROR_CODES` lacks `invalid_config`. Add it and `settings:connections.testError.invalid_config`. |
| A2-6 | P1 | `Connections.tsx:50-58,89,94` | Test and delete have no error UI. Viewers can click Test (403). The list error renders blank. Delete is a native `confirm()` with no warning about dependent data sources (the API has no in-use check). Add the errors, gating and a Dialog confirm. |
| A2-7 | P1 | `Connections.tsx:197-215` | "Browse tables" registers a data source (a write) without `canWrite` gating. The success banner has no link onward. Gate it, and add "Ver en Conjuntos de datos". |
| A2-8 | P1 | `Datasets.tsx:50-55,61-67,77` | "Refresh now" is not gated (the API needs a writer). Refresh invalidates only versions, so the profile (`['datasets',id,'profile']`, 60 s stale) and explore caches stay stale. `versions.error` and `dataSource.error` render blank. |
| A2-9 | P1 | `SampleDatasetsBrowserModal.tsx:~305` + `sample_data.py:339` | "Added" is local state. Re-adding a sample gives the English 409 "data source 'x' already exists". Mark samples already in the workspace (from `['data-sources', ws]`) as "Ya está en tu espacio" and disable them. Add a "Ir a tus datos" next step. |
| A2-10 | P1 | `DataProfile.tsx`, `DatasetExploreModal.tsx` | No "what next" from the data views: no link to "Crear experimento con este dataset". Add a primary CTA to `NewExperiment?dataSource=`. |
| A2-11 | P1 | `PlotlyFigure.tsx:~182` | Plotly has no es locale, so modebar tooltips and date/number axes are English. Register `plotly.js-locales/es` and pass `config.locale` (lazy chunk only). |
| A2-12 | P2 | `DatasetExploreModal.tsx:516-517,550-551` | The `<Check>` icon is rendered twice (doubled checkmark). Delete the duplicates. |
| A2-13 | P2 | `DatasetExploreModal.tsx:213-215,236,415,830` | The two panes don't stack at 375 px. A sortable `<th onClick>` is not keyboard-operable. ``t(`kindsShort.${c.kind}`)`` can show a raw key, so use the `kindShort()` helper. The warnings strip is uncapped. |
| A2-14 | P2 | `ColumnPickerModal.tsx:50,291` | Stats use `String(min/median/max)`: not locale-formatted, and can show "undefined". The query key `['datasets',id,'profile']` collides with `DataProfile.tsx:113` (different sample size). |
| A2-15 | P2 | `DataProfile.tsx:~842,~1024` | The warnings row doesn't wrap at 375 px. `TopCorrelations` has no `overflow-x-auto` (2 of 3 tables wrapped). The profile error has no Retry. |
| A2-16 | P2 | `Datasets.tsx:84,205,238` | The kind pill shows raw `csv_upload`. Sample cells use `String(obj)`, which can render "[object Object]". |
| A2-17 | P2 | `AddDataDialog.tsx:240,256,649` | Cancel during upload has no `AbortController`. Success closes silently. "Add" is disabled with no hint. |
| A2-18 | P2 | `Connections.tsx:164,446` | Long `k=v` config strings don't wrap (`break-all`), and the table has no overflow wrapper. Create validates only the name. |
| A2-19 | P2 | `SampleDatasetsBrowserModal.tsx:225-246` | `default_task` and `name` are English catalogue strings. The disabled "not on disk" button has no tooltip. |

### PKG-C1 — Experiments, runs list, run/trial detail, role hook (S, large; O if combined with dead-code removal)

**Owns:**
- `pages/{ExperimentDetail,NewExperiment,ProjectRuns,RunDetail,ModelCard,TrialDetail}.tsx`
- `hooks/useProjectAccess.ts`
- Deletes `components/{TrialsCard,ExperimentTrialsCard,Leaderboard,EventStream,DynamicForm}.tsx` and their tests
- `i18n/*/experiments.json`, `runs.json` (sections `runPage`, `runDetail`, `projectRuns`, `trialDetail`, `modelCard`)
- `services/api/pycaret_server/api/profile_signals.py` is owned by A2, so C1 consumes `reason_code` only after A2 adds it. Otherwise C1 does the NewExperiment suggestion mapping UI with a fallback.

| ID | P | Evidence | Fix |
|---|---|---|---|
| C1-1 | P0 | `ExperimentDetail.tsx:106,397` | See the P0 index. Add `primary={{label: t('experimentDetail.newRun.title'), onClick: () => setRunDialogOpen(true)}}`, gated by `canEdit`. If the product decision is "runs only from Pipeline Studio", delete the dialog instead and link to Studio. |
| C1-2 | P1 | `NewExperiment.tsx:241-273` | Two-step submit: `experimentsApi.create` then `runsApi.submit`. If submit fails (plan limit, 5xx), the experiment is orphaned and a retry duplicates it. Keep the created `exp.id` in state and reuse it on retry. |
| C1-3 | P1 | `NewExperiment.tsx:~268,~508` | Submit is disabled with no reason. Show "Falta: nombre / objetivo / dataset" under the button, and add Retry to the schema-load error. |
| C1-4 | P1 | `NewExperiment.tsx:155`, `ExperimentDetail.tsx:149` | Only `csv_upload` sources are listed: training supports only CSV (`runs/dispatch.py:151`). Excel, Parquet and DB sources vanish with no explanation. Add a hint: "Solo fuentes CSV pueden entrenarse por ahora (N fuentes ocultas)". |
| C1-5 | P1 | `NewExperiment.tsx:361-380` | `suggestion.reason` is server English next to a localized sentence. Map `reason_code` (from A2) to `experiments:newExperiment.suggestion.reason.*`, falling back to the text. |
| C1-6 | P1 | `hooks/useProjectAccess.ts:25-31` | `canEdit` defaults to `true` while loading and on error, so viewers briefly see Train, Promote and Delete, and permanently on a fetch error. Return `canEdit=false` and `loading=true` until known. Callers render a skeleton or disabled state. Also adopt the hook in `NewExperiment`, `ModelCard` and the Studio entry button (not the Studio internals, which STEPUI owns). |
| C1-7 | P1 | `ModelCard.tsx:176-185,296,368` | Promote is shown to viewers. `onSuccess` invalidates only `['runs',runId]`, so the "Promoted" pill and the pipelines section stay stale. Gate it, and mirror the invalidations at `TrialDetail.tsx:288-290`. |
| C1-8 | P1 | `TrialDetail.tsx:~1360-1440` | `NotesCard` is editable by viewers. The comment says "autosaved on blur" but there is only a Save button, and nothing guards unsaved changes. Gate it, fix the comment or implement it, and add a `beforeunload` guard when dirty. |
| C1-9 | P1 | `ProjectRuns.tsx:43-56` | Search filters only the current server page while `Pagination` uses the server `total`, so results show false "no match". The main column is an 8-char run id. Send `q` to the API (or label it "filtrar esta página"). Lead with pipeline name + date, with the id as a tooltip. |
| C1-10 | P1 | `ProjectRuns.tsx:94-99`, `ExperimentDetail.tsx:284-288`, `TrialDetail.tsx:328-333` | Error states are dead ends with no Retry. `text-red-600` has no dark variant. Use the `RunDetail.tsx:152` pattern. |
| C1-11 | P1 | Lifecycle | No UI to delete an experiment, though `experimentsApi.remove` exists (`endpoints.ts:245-248`). Add an OverflowMenu "Eliminar experimento" on ExperimentDetail (canManage, typed-name confirm). Trials: `trialsApi.delete` exists with no UI; add it to the TrialDetail overflow (handle the 409 "referenced by pipeline" with a localized message). |
| C1-12 | P2 | `ExperimentDetail.tsx:~318,~213` | The Plan column shows raw `compare`/`create`/`search`. es plan options start with English ids ("compare — ranking"). The default `modelId='lr'` is hard-coded. |
| C1-13 | P2 | `RunDetail.tsx:245-258,265` | The disabled "Cancel run" item always shows on finished runs; hide it unless pending. The title is "Ejecución #a1b2c3"; use "{pipeline} · {date}". |
| C1-14 | P2 | `TrialDetail.tsx:1303-1320` | `PromoteHistoryCard` returns `null` on error, and it gates Deploy with `useWorkspaceAccess` while the page uses `useProjectAccess`. Pick one and show an error row. |
| C1-15 | P2 | Dead code | `TrialsCard`, `ExperimentTrialsCard`, `Leaderboard`, `EventStream` and `DynamicForm` have zero non-test importers (grep). Delete them and their tests so nobody "fixes" them again. |

### PKG-C2 — Live training, ensembles, event log localization (S)

**Owns:**
- `pages/RunResults.tsx`
- `components/{TrainingOverlay,TrainingChart,RunRunningCard,EventLogDrawer,TrialActionDialog,ensembles/EnsembleActions,ExperimentConfigForm,AlgorithmsStep}.tsx`
- `i18n/hyperparams.ts`, `scripts/gen_hyperparams_i18n.py`
- `i18n/*/runs.json` (sections `runResults`, `ensembles`, `eventLog`, `trainingOverlay`, `trialActions`), `hyperparams.json` (new section `setup`)
- `services/api/pycaret_server/runs/{ensembles,logger_bridge}.py`

**Coordinate with BUGBASH** on `AlgorithmsStep.tsx` and `ensembles.py` (ask which lines they touch).

| ID | P | Evidence | Fix |
|---|---|---|---|
| C2-1 | P0 | `TrialActionDialog.tsx:225-238` | `max={200}` is not enforced (only `Math.max(2, …)`), so oversized ensembles hit a server error. The `n_estimators` label is hard-coded English. Clamp both ends, and use the `trialActions.estimators` key. |
| C2-2 | P1 | `EnsembleActions.tsx:230-239`, `TrialActionDialog.tsx:~417,491` | Blend method label and description come from server English (`ensembles.py:52-87 BLEND_METHODS`). Map `id` (soft, hard, average; lr, rf, dt, ridge) to `runs:ensembles.method.<id>.*`. |
| C2-3 | P1 | `RunResults.tsx:94,314` + `ensembles.py:163-194,300-325` | Ensemble `reason` and `reproducible` blockers are English. Add `reason_code` + params, and map them to `runs:ensembles.reason.<code>`. |
| C2-4 | P1 | `ensembles.py:216-222` | Ensemble trial names are stored in English ("Stack (3 models, meta: Random Forest)"). Store `kind`, `n` and `method`, and compose the name client-side via `trialKind.*` (keep the stored name as fallback for old rows). |
| C2-5 | P1 | `RunRunningCard.tsx:122,152`, `EventLogDrawer.tsx:483-486` | Event-log lines and the running card show engine English `e.message`. `metaFor()` already maps `kind`. Render `t('eventLog.msg.<kind>', payload)` when a key exists, and show the raw message only for unknown kinds or in "details". |
| C2-6 | P1 | `RunRunningCard.tsx:~127`, `TrainingOverlay.tsx:99-106`, `RunResults.tsx:~450` | Failed-run and trial `error` columns show Python exception strings. Show a localized headline, with the raw text under "Detalles técnicos". The API part (an `error_code` on run and trial rows) is a separate path from the ERRS HTTP errors. Coordinate naming with ERRS. |
| C2-7 | P1 | `TrainingOverlay.tsx:110-165` | A long training run has progress and ETA but no Cancel, only "run in background". Add Cancel (`runsApi.cancel`, same confirm copy as `runPage.cancelBody`) and `aria-label` on the progressbar. |
| C2-8 | P1 | `TrainingChart.tsx:~109,~200` | X-axis ticks are `model_id` ('rbfsvm', 'et'). Use `useModelNames().resolve`. |
| C2-9 | P1 | `ExperimentConfigForm.tsx:99,157,169,220,231,842-862` | `describe_setup_params` descriptions are English under Spanish labels. Add a `setup.<param>.description` section to `hyperparams.json` via the generator, and pass it through `localizeParam`. `GenericFallback` shows the raw `param.name` as its label. |
| C2-10 | P1 | `AlgorithmsStep.tsx:~166` | Train is disabled with only a `title` (unreachable on touch or keyboard). Render a visible one-line reason with `aria-describedby`. (Grid-size messaging is ERRS's.) |
| C2-11 | P1 | `EventLogDrawer.tsx:~255-262,446,287` | Keeps only the last 1000 events silently, with no search. `aria-live="polite"` wraps the whole list, so screen readers announce every event. Show "mostrando últimos 1000", add a text filter, and move `aria-live` to a small status node. (The access token in the WS URL is a security note for SEC.) |
| C2-12 | P2 | `RunResults.tsx:~360-460` | Model table: no sortable headers, raw metric names ("TT (Sec)"). Add `aria-sort` and buttons, and map `metrics.<name>` with a fallback. |
| C2-13 | P2 | `RunRunningCard.tsx:~100`, `EventLogDrawer.tsx` `fmtTime` | Hand-rolled elapsed time and forced `hour12:false`. Use `formatDuration` and `formatDate`. |

### PKG-D — Registry, approvals, lineage (S)

**Owns:**
- `pages/{RegisteredModels,RegisteredModelDetail,Approvals,Lineage}.tsx`
- `components/DeployDialog*` (the dialog used by RegisteredModelDetail)
- `i18n/*/models.json`, `automation.json` (sections `approvals`, `lineage`)
- `services/api/pycaret_server/api/{governance,registry}.py` and the lineage endpoint (names in the response)

| ID | P | Evidence | Fix |
|---|---|---|---|
| D1 | P0 | `Lineage.tsx:75-96` | See the P0 index. Cap levels at `nodes.size`, or track a visited set per path. Add a unit test with a cycle. |
| D2 | P1 | `Lineage.tsx:~253,~282` | Nodes show a UUID prefix plus raw `kind`, and edges show raw `relation` ("run_produced_model"). No error state. Nodes are clickable `<g>` with no role or keyboard. Resolve names server-side, add `lineage.kinds.*` and `lineage.relations.*`, `role="button"`, `tabIndex` and Enter/Space. |
| D3 | P1 | `RegisteredModelDetail.tsx:132-171` | `setStatus`, `rollback`, `requestPromotion` and `executeApproval` have no error UI, so a failed promote or archive looks like nothing happened. Add one `role="alert"` line above the versions list. |
| D4 | P1 | `RegisteredModelDetail.tsx:132` | `requestPromotion` and `executeApproval` don't invalidate `['approvals', wsId]`, so the Approvals badge stays stale. |
| D5 | P1 | `RegisteredModelDetail.tsx:301,377` | Rollback (an admin action that puts a version into production) has no confirm, while Archive has one. Add `confirm:`. |
| D6 | P1 | `RegisteredModelDetail.tsx:322` + DeployDialog | After a successful deploy the dialog just closes: no link, no feedback. Navigate to `/deployments/:id` (like `DeployFromPipelineDialog`) and invalidate `['deployments']`. |
| D7 | P1 | `RegisteredModelDetail.tsx:168` | A model 404 leaves `name ?? '…'` forever, and the versions error is unhandled. Add error states. |
| D8 | P1 | `RegisteredModels.tsx:~126,~175,~242` | No `list.error`. The New-model dialog never shows `create.error`, so a duplicate name looks like a dead button. "Current version" shows a version-id prefix instead of "v3", and `promoted_by` is a UUID prefix. |
| D9 | P1 | `Approvals.tsx:58-76,179,228,246` | Approve, reject and execute have no `onError`, so a 403 or 409 is silent. The list has no error state. Reject and Execute have no confirm. The rows show raw `promote_to_production`, `target_kind`, UUID prefixes and signer UUIDs. Add `approvals.actions.*` and `approvals.targetKinds.*` keys and resolve names. |
| D10 | P1 | Lifecycle | No UI to delete a registered model (`DELETE /registered-models/{id}` exists, `endpoints.ts:830`). Add it to the RegisteredModelDetail overflow with a typed-name confirm (block it while a production version is deployed). |
| D11 | P2 | `RegisteredModels.tsx`, `RegisteredModelDetail.tsx`, `models.json`/`deploy.json` (es) | "Despliegue", "endpoint", "Modelo registrado" and "Pipeline" are mixed for the same concept. Auth-mode tokens `workspace`/`api-key`/`public` are shown raw. Hand the copy to PKG-N, and translate the auth-mode labels here. |

### PKG-E — Deployments & monitoring (S) — dispatch after ENDPOINT merges

**Owns:**
- `pages/{Deployments,DeploymentDetail}.tsx` (non-Overview regions)
- `components/{DeploymentVersionsCard,PredictTester,PredictionLogsCard,DriftReportsCard,WorkerLoadCard}.tsx`, `components/monitoring/*`
- `i18n/*/deploy.json` (sections `versions`, `tester`, `logs`), `monitoring.json`
- `services/api/pycaret_server/{retraining,drift_monitor}.py`, `api/{retraining,drift_alerts,monitoring}.py`

| ID | P | Evidence | Fix |
|---|---|---|---|
| E1 | P0 | `DeploymentVersionsCard.tsx:32-49` | See the P0 index. Check `!currentPipelineId` first and render `versions.single`. Handle `versions.error`. |
| E2 | P0 | `DeploymentDetail.tsx:95,~146` | See the P0 index. On error: title + back link, and stop polling (`refetchInterval` returns false on error). |
| E3 | P1 | `RetrainingPanel.tsx:462` + `retraining.py:324-376,444-466,549-633` | `{d.reason}` is English with run ids baked in. Add `reason_code` + params, mapped to `monitoring:retrain.reasons.*`. |
| E4 | P1 | `DriftAlertsPanel.tsx:158` + `drift_monitor.py:351-366` | The "check now" note shows English `res.message`. Same `code` + params pattern, mapped to `monitoring:alerts.reasons.*`. |
| E5 | P1 | `DriftAlertsPanel`, `RetrainingPanel`, `DriftReportsCard` | No `canWrite` gating: viewers see Save, Check now, Run retrain now, Record report and Acknowledge. Pass `canWrite` from `DeploymentDetail` (it already computes it). |
| E6 | P1 | `MonitoringBody.tsx:~406-417,145,262` | The new alert rule destination is a raw JSON textarea defaulting to a Slack URL for every kind. Threshold and window are not validated (empty becomes 0, window ≤ 0 allowed). The form is not reset after save. Delete is native `confirm()`. Raw `last_error` text. Add per-kind fields (URL or email), finite threshold, window > 0, reset on close, Dialog confirm. |
| E7 | P1 | `PredictTester.tsx:23,53,94` | Iris sample rows are pre-seeded and overwritten when the schema arrives, and can be sent to an unrelated model. No check that the deployment is active. `jsonError` shows the browser's English `SyntaxError`. Disable Send until the schema loads, label the sample as an example, block when the deployment is not active, and localize the JSON error. |
| E8 | P1 | `DeploymentVersionsCard.tsx:113` | Rollback uses native `confirm()`. Use a Dialog. |
| E9 | P1 | `Deployments.tsx:68-153` | Slug only: no model name or version, no search. Every row polls every 5 s. Add a model/version column, a search box, and poll only while the tab is visible. |
| E10 | P1 | `PredictionLogsCard.tsx:120-122`, `WorkerLoadCard.tsx:223` | Raw server error text. Localized summary + details. |
| E11 | P2 | `DriftReportsCard.tsx:246-249` | `hover:bg-ink-50` has no dark variant. The list is unbounded; use `paginate`. |
| E12 | P2 | `DeploymentVersionsCard.tsx:94` | The Model column shows raw `model_id` (`lr`). Use `useModelNames`. |
| E13 | P2 | `MonitoringBody.tsx:316` | Chart uses hard-coded `#2563eb` and a fixed grey font, so it ignores the theme and dark mode. Use `usePlotlyTheme`. |

### PKG-F — Automation pages: schedules, webhooks, templates, git, model library (S)

**Owns:**
- `pages/{Schedules,scheduleSpec,Webhooks,ExperimentTemplates,UseCaseTemplates,GitRepositories}.tsx`
- `components/{ModelLibrarySection,PipelineDiagram}.tsx`
- `i18n/*/automation.json` (sections `schedules`, `webhooks`, `experimentTemplates`, `gitRepositories`), `workspaces.json` (section `useCases`)
- `services/api/pycaret_server/{scheduler,use_case_templates}.py`, `api/{schedules,webhooks,git_repos,templates}.py`

| ID | P | Evidence | Fix |
|---|---|---|---|
| F1 | P1 | `Schedules`, `Webhooks`, `ExperimentTemplates`, `UseCaseTemplates`, `ModelLibrarySection` | No `useWorkspaceAccess`, while the routes call `_require_admin` (`webhooks.py:128`, `schedules.py:312`, `templates.py:100`). Viewers and members see create, delete, toggle, run-now, "Usar plantilla" and library switches, then get a 403. Gate with `isAdmin`/`canWrite` (as `GitRepositories` does). |
| F2 | P1 | `Schedules.tsx:102-122,297` | The table shows the target as a UUID prefix, `kind` as raw `drift_monitor`, and the deployment picker appends a raw English status. Resolve names, and map to `schedules.kinds.*` and `statusLabel`. |
| F3 | P1 | `Schedules.tsx:122,282` + `scheduler.py:116,195-203` | The error chip never shows `last_error`, and server errors are English. Add a tooltip or detail, and `last_error_code` → `automation:schedules.errors.*`. |
| F4 | P1 | `Schedules.tsx:~282` + `scheduler.py:50,116` | Intervals are raw seconds ("cada 3600 s"). Nothing says jobs run in UTC. Cron is shown raw. Add a unit picker (min/h/days, reuse the monitoring frequency presets), a "Se ejecuta en UTC (tu hora: …)" hint, and a human cron summary. |
| F5 | P1 | `Schedules.tsx:36-52` | Patch, remove and run-now show no success or error feedback, so "Run now" looks dead. Add an inline status line and refresh the last-run column. |
| F6 | P1 | `Schedules.tsx:154` + `automation.json schedules.deleteConfirm` | Native `confirm()` naming the raw id ("¿Eliminar la programación 3f2a…?"). Use a Dialog naming kind + target. |
| F7 | P1 | `automation.json` (es) `schedules.subtitle`, `schedules.kinds.driftCheck` | Internal jargon: "en el proceso con APScheduler", "(Fase 10)". The "heredado" option is still offered. Reword in en and es, and hide the legacy option. |
| F8 | P1 | `Webhooks.tsx:160,168,227` | "Test" shows no result. No URL validation (http/https). Native confirm on delete. The secret field gets password-manager autofill. Show the test status inline, validate with `new URL()`, use a Dialog, and set `autoComplete="off"`. |
| F9 | P1 | `GitRepositories.tsx:~212,123,403` | `(save.error as Error).message` (axios English). No list error. `publish`, `remove` and `patch` errors are never shown. `last_push_error` is raw. Native confirm. |
| F10 | P1 | `UseCaseTemplates.tsx:148-170` + `use_case_templates.py:73-135` | Title, description, dataset and preprocessing type are English from the API. Add i18n keys by template id (`workspaces:useCases.items.<id>.*`) with an API fallback. |
| F11 | P2 | `ExperimentTemplates.tsx:110,111,166` | No list error. Delete errors not shown. Setup params are a raw JSON textarea, with the raw `SyntaxError` message. Native confirm. |
| F12 | P2 | `ModelLibrarySection.tsx:~58,~123` | Checkboxes have no `aria-label`. Mutation errors not shown. The header row overflows at 375 px. Disabling a model changes every compare run with no warning. |
| F13 | P2 | `PipelineDiagram.tsx:330` | Hard-coded `label="Pipeline"`. ("ColumnTransformer" and "FeatureUnion" are class names, so they are fine.) |
| F14 | P2 | `Schedules.tsx`, `Webhooks.tsx` tables | The Enabled checkbox has no `aria-label`. Row actions have no row-specific labels. |

### PKG-G1 — Security & admin settings (S)

**Owns:**
- `pages/{ApiKeysScreen,Secrets,AuditLogViewer,AdminUsers,QueueAdmin}.tsx`
- `components/BackupRestoreCard.tsx`
- New workspace audit route/page (`App.tsx` route line + `nav/settingsSections.ts` if needed; check with NAVSTABLE)
- `i18n/*/settings.json` (sections `apiKeys`, `secrets`), `admin.json`
- `services/api/pycaret_server/api/{api_keys,audit,backup}.py`

| ID | P | Evidence | Fix |
|---|---|---|---|
| G1-1 | P0 | `ApiKeysScreen.tsx:65,159-174` + `api_keys.py:154` | See the P0 index. Block submit with "Elige al menos un permiso", and have the API reject `scopes: []` (422) rather than silently granting the defaults. |
| G1-2 | P0 | `AdminWorkspace.tsx:67`, `AIAdvisorWidget.tsx:240` → no route | See the P0 index. Add the route `/workspaces/:id/audit-logs` (or a Settings → General "Auditoría" section) that renders the AuditLogViewer table with `auditApi.listWorkspace`, admin-gated. The existing links then work unchanged. |
| G1-3 | P0 | `BackupRestoreCard.tsx:31,65,110` | See the P0 index. Use the axios `api` client (blob and FormData). After a restore call `qc.clear()`, then show "Recarga e inicia sesión de nuevo". The file input is `className="hidden"` inside a label (not keyboard-reachable), so use `sr-only`. Restore uses native `confirm`, so use a typed confirm Dialog. |
| G1-4 | P1 | `AdminUsers.tsx:105-113,132` | You can untick your own superuser flag in one click and lose the page. Promote, demote and deactivate have no confirm. `patch.error` renders below the backup card, out of sight. Disable the checkbox for yourself, add a Dialog confirm, and move the error above the table. |
| G1-5 | P1 | `AuditLogViewer.tsx:237` | The "Usuario" column shows a raw UUID. Add `user_email` to `AuditLogRead` server-side. |
| G1-6 | P1 | `Secrets.tsx:60,108,122,208` | Create error uses `(create.error as Error).message`. `remove.error` is never shown. Native confirm. The kind pill shows raw `db_password` (`secrets.kinds.*` already exists). |
| G1-7 | P1 | `QueueAdmin.tsx:62-64,94-96,133-135` | Axios English for the queues error. `workers.error` and `system.error` are never rendered. Raw `redis.error` and `gpu.error`. Use `errorMessage` and per-section error cards. |
| G1-8 | P2 | `ApiKeysScreen.tsx:108,244,250,261` | Scopes column shows raw `read, write`. No-expiry shows "—" instead of "Nunca". Clipboard copy gives no feedback. Native confirm on revoke. |
| G1-9 | P2 | `AuditLogViewer.tsx:33-42` | No debounce (Apply is redundant). Capped at 500 with no offset paging, although the API has `offset`. No time-zone label. |
| G1-10 | P2 | `AdminUsers.tsx:32,152` | Hard cap of 200 users, no search. Non-superusers get a bare error card instead of NotFound. |

### PKG-G2 — Workspaces, projects, members, onboarding (S; O if the rename/delete API is included)

**Owns:**
- `pages/{Workspaces,WorkspaceDetail,ProjectDetail,WorkspaceMembers,WorkspaceSettings,UsagePlan}.tsx`
- `components/{ContextSwitcher,GetStartedChecklist,CommandPalette,CommandPalette.helpers,ProjectMembersSection}.tsx/.ts`
- `i18n/*/workspaces.json` (sections `detail`, `project`, `newProject`, `members`), `nav.json` (`commandPalette`), `settings.json` (`usagePlan`)
- `services/api/pycaret_server/api/{workspaces,projects,members}.py` (+ an alembic migration if the name uniqueness changes)

**Coordinate with NAVSTABLE** on ContextSwitcher.

| ID | P | Evidence | Fix |
|---|---|---|---|
| G2-1 | P0 | `WorkspaceDetail.tsx:88`, `ProjectDetail.tsx:134,229` | See the P0 index. Add `ws.error` and `project.error` branches (FullPageMessage look + "Volver a espacios"). Add `project.error` to `loadError`. |
| G2-2 | P1 | Lifecycle | No UI to rename or delete a workspace or project. The `delete_workspace` and `delete_project` handlers exist and enforce roles, but there is no PATCH. Add a "Zona de peligro" in Settings → General (rename + delete workspace, owner/admin, typed-name Dialog) and a project overflow "Renombrar / Eliminar proyecto" (project admin). Add `PATCH /workspaces/{id}` and `PATCH /projects/{id}` (name, description). |
| G2-3 | P1 | `WorkspaceDetail.tsx:89-95`, `ContextSwitcher.tsx:237`, `GetStartedChecklist.tsx:51,185` | "Nuevo proyecto", the switcher's "New project" and "Probar un dataset de ejemplo" are shown to viewers, and the API returns 403 (`projects.py:216`). Gate with `useWorkspaceAccess(wsId).canWrite`, and give viewers an empty state ("Solo lectura: pide acceso a un administrador"). |
| G2-4 | P1 | `workspaces.py:57-58` + `db/models.py:233` | Workspace names are globally unique (DB `unique=True`). A user creating "Ventas" collides with another tenant's workspace and sees an English 409, which also leaks that the workspace exists. Scope uniqueness per creator (migration: drop the global unique, add a check in the handler), or auto-suffix like `_create_personal_workspace` does. |
| G2-5 | P1 | `WorkspaceMembers.tsx:82-84,~215` | No success feedback after an invite. Nothing says that only existing accounts can be invited until the English 404. Self-demotion has no confirm. Remove uses native confirm. The AdminWorkspace members count key `['workspaces',ws,'members']` is not invalidated. Add a `role="status"` line, an `inviteHint`, a Dialog confirm, and invalidate both keys. |
| G2-6 | P1 | `ContextSwitcher.tsx:~209` | A query failure shows an empty popover with no message. Add an error line and retry. |
| G2-7 | P2 | `Workspaces.tsx:~123-137`, NewProjectDialog | `create.error` reappears on reopen. After create you stay on the list with no next step. Call `create.reset()` on close and navigate to the new workspace or project. |
| G2-8 | P2 | `workspaces.py:41-48`, `projects.py:~201` | No `order_by`, so the card order can reshuffle between loads. Sort by `created_at` desc. |
| G2-9 | P2 | `UsagePlan.tsx:181-182,283` | Raw `plan_status` ("past_due") is interpolated into Spanish. `price_label` and `plan_label` are server English. Map to `usagePlan.status.*`. |
| G2-10 | P2 | `WorkspaceMembers.tsx:187` | `<thead className="bg-white">` has no dark variant, so it is a white bar in dark mode. |
| G2-11 | P2 | `CommandPalette.helpers.ts:~251-268` | No action commands (new project, sign out, theme/language) and English-only search keywords. Add es keywords ("miembros", "claves", "auditoría"). |

### PKG-G3 — Auth & account (S, small; haiku-capable except G3-1)

**Owns:**
- `pages/{Setup,Login,Signup,ResetPassword,ForgotPassword,AccountSettings,VerifyEmail}.tsx`
- `components/{Demo,CookieNotice}.tsx`, `legal/*.tsx`
- `i18n/*/auth.json`, `account.json`, `common.json` (sections `legal`, `cookieNotice`)
- `services/api/pycaret_server/api/{setup,auth}.py` (validation constants only)

| ID | P | Evidence | Fix |
|---|---|---|---|
| G3-1 | P1 | `Setup.tsx:29-56,92-96` | The first-admin form has no confirm-password field and no show/hide toggle, while the hint says the password can't be recovered. The minimum is 8 here versus 10 in Signup, Reset and Account. Add a confirm field and an eye toggle (copy Signup), and align the minimum to 10 in the UI and in the bootstrap schema. |
| G3-2 | P1 | `AccountSettings.tsx:111` | `maxLength={72}` counts characters, but the API enforces 72 UTF-8 **bytes**, so an accented password gets an English 422. No show/hide toggle. Do a byte check client-side with a localized message, and add the toggle. Add the toggle in `Login.tsx` and `ResetPassword.tsx` too. |
| G3-3 | P1 | `Demo.tsx:106` | `detail?.message \|\| t('demo.alreadyUsed')` prefers the server English. Always use the key, and branch on the code only. |
| G3-4 | P2 | `AccountSettings.tsx:~261-270` | The delete-account dialog doesn't repeat that sole-member workspaces are deleted with the account. Notification toggles stay enabled when email is disabled. |
| G3-5 | P2 | `legal/{Privacy,Terms,Cookies}.tsx` | English-only. Titles are hard-coded ("Privacy Policy"). At least translate the chrome and titles, and add a "Versión en inglés legalmente vinculante" note. Full es text needs owner or lawyer sign-off. |
| G3-6 | P2 | `Setup.tsx` | The submit label says "Crear espacio de trabajo" on the form that creates the admin account. Use "Crear cuenta de administrador". |

### PKG-X — LLM: language, settings correctness, verdicts (S)

**Owns:**
- `pages/{LLMSettings,AdminIntegrations,AdminWorkspace}.tsx`
- `components/{AIAdvisorWidget,AnalyzeDatasetModal,RunExplainerCard,FailureDebuggerCard,ExperimentDesignerModal,DriftAnalysisModal,DeploymentReviewModal}.tsx`
- `components/PipelineAssistantPanel.tsx` (query-key line only; tell STEPUI)
- `api/client.ts` (Accept-Language interceptor, unless ERRS owns it)
- `i18n/*/settings.json` (`llmSettings`, `adminIntegrations`), `admin.json` (`adminWorkspace`), `common.json` (`aiAdvisor`)
- `services/api/pycaret_server/api/llm.py`, `services/api/pycaret_server/llm/**`

| ID | P | Evidence | Fix |
|---|---|---|---|
| X-1 | P0 | `llm.py:169-181` → `LLMSettings.tsx:81,154` | See the P0 index. Return the row regardless of `enabled` (keep `enabled` in the payload). Callers that need "usable" check `enabled && has_api_key`. |
| X-2 | P1 | `LLMSettings.tsx:61,96,105` vs `AdminIntegrations.tsx:24`, `AdminWorkspace.tsx:33`, `AIAdvisorWidget.tsx:108`, `PipelineAssistantPanel.tsx:108` | Two query keys for the same resource: `['llm','settings',ws]` and `['workspaces',ws,'llm','settings']`. Saving or clearing on the Integrations page leaves the card beside it stale. Use one exported key helper. |
| X-3 | P1 | Every LLM consultation (`llm/**`, `api/llm.py`) | No language is ever sent. Advice, risk flags, run explanations, failure debugging, dataset analysis and deployment reviews are always English. Send `Accept-Language` from `client.ts` (axios interceptor reading `currentLanguage()`), read it in `api/llm.py`, and append "Respond in {language}" to every system prompt. Keep JSON keys in English. |
| X-4 | P1 | `DriftAnalysisModal.tsx:27`, `DeploymentReviewModal.tsx:27` | The verdict tone matches English prefixes ("DO NOT DEPLOY", "INVESTIGATE"). It breaks once X-3 lands. Return a `verdict` enum (`approve`/`caveats`/`block`) from the API, and map the label and colour from it. |
| X-5 | P1 | `LLMSettings.tsx:~242-370` vs `llm.py:211,296` | Any member sees an editable form plus Test, Rotate and Clear, but PUT and DELETE are admin-only. Render read-only with an `llmSettings.adminOnly` note for non-admins. Clear uses native `confirm` → Dialog. |
| X-6 | P1 | `AdminIntegrations.tsx:40,57` | The LLM card is "Conectado" whenever any row exists, even if `has_api_key` is false. "Ver fuentes de datos" links to `/workspaces/:id` (Projects) instead of `/workspaces/:id/datasets`. |
| X-7 | P1 | `AIAdvisorWidget.tsx:107-142` | A settings query error renders "Conecta un proveedor". Viewers get a Connect button into an admin-only form. No Escape-to-close or focus handling. |
| X-8 | P1 | `AnalyzeDatasetModal.tsx:100-125` | Auto-fires a (paid) LLM call on open with no confirmation, and errors have no Retry. Add an explicit "Analizar" button, Retry, and the X-3 locale. |
| X-9 | P1 | `ExperimentDesignerModal.tsx:42` | Same `csv_upload`-only filter, with no hint (see C1-4). Add the same hint text. |
| X-10 | P2 | `RunExplainerCard.tsx`, `FailureDebuggerCard.tsx` | `text-ink-600` and `border-ink-200` have no dark variants. `risk_flags` render as `kbd`; use pills. |
| X-11 | P2 | `AdminWorkspace.tsx:~52`, `AdminIntegrations.tsx` | Raw provider id ("anthropic"). Map through `settings:llmSettings.providers.*`. |
| X-12 | P2 | `data.json analyze.advisory` | Developer jargon ("`RunConfig` … ROADMAP MVP-1 exit"). Rewrite it. |

### PKG-N — Terminology & copy pass (haiku after an owner decision; runs LAST, touches all `i18n/*/*.json` copy only)

| ID | P | Evidence | Fix |
|---|---|---|---|
| N1 | P2 | `runs.json`, `experiments.json`, `models.json`, `deploy.json` (en+es) | One concept has several names. en: Run / Trial / Model / Pipeline / Experiment / "Quick train wizard", and "Train" vs "Create & run experiment". es: Ejecución (Run), Pruebas (Trial, ×10), Modelo (same artifact, ×13), Pipeline (untranslated), Despliegue vs "endpoint", Conjuntos de datos vs Fuentes de datos (`DataSourcesSection.tsx:174`), two different "Explorar" actions on one row. **Owner decision needed.** Proposed glossary: Run = Ejecución (one training job); Trial = Modelo candidato (one algorithm inside a run); Pipeline = Pipeline (keep); Registered model = Modelo registrado; Deployment = Despliegue (never "endpoint" except for the URL); Dataset = Conjunto de datos (data source = "fuente" only for connections). Then do a mechanical copy sweep of en and es. |
| N2 | P2 | `common.json app.pageTitles.pipelines`, `workspaces.json project.studio` | "Pipeline Studio" left untranslated. Fine if it is the product name; confirm with the owner. |

---

## Suggested dispatch order

1. **Wave 1 (parallel):** X, A1, A2, C1, C2, D, F, G1, G3. All have disjoint file sets. X goes first or together; if ERRS owns `client.ts`, X waits only for the header.
2. **Wave 2:**
   - E, after ENDPOINT merges.
   - G2, after NAVSTABLE merges, because of ContextSwitcher.
3. **Wave 3:** N, after the owner approves the glossary.
4. **Then:** one integrated browser QA pass in es at 375 px and in dark mode. This audit could not do one: the owner's Chrome was busy. The controller should run it when the owner is away from the browser, or use a headless Chrome.

## Cross-package notes

- **Native `confirm()`** has 14 call sites. Each package replaces its own:
  - `ApiKeysScreen:261`, `Secrets:122`, `BackupRestoreCard:55` (G1)
  - `Connections:94` (A2)
  - `ExperimentTemplates:110`, `GitRepositories:123`, `Schedules:154`, `Webhooks:168` (F)
  - `LLMSettings:186` (X)
  - `DeploymentVersionsCard:113`, `MonitoringBody:145` (E)
  - `WorkspaceMembers:~215` (G2)

  The browser shows "127.0.0.1 dice" or "mlflow.es dice" in the browser's language, unstyled.
- **Server prose → codes** recurs in A1, A2, C2, E, F and X. Keep the field names the same everywhere: `code` (or `<thing>_code`) + `params`, with the English `message` kept. Tell ERRS so its HTTP error codes use the same naming.
- **Verify after merge:** `useProjectAccess` semantics change in C1-6 (`canEdit=false` while loading). Every caller must handle the loading state, otherwise editors see a flash of disabled buttons.
