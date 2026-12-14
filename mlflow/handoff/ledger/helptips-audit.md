# Help tips audit (feat/studio-v2-helptips)

Rule: every form field / select / toggle / slider / number box / settings panel gets a "(?)" (`HelpTip`) next to its label, never inside the `<label>` (use `HelpLabel`, `components/ui/HelpLabel.tsx`). Headings, metrics, columns and jargon use `WithHelp`. Texts: `i18n/locales/{en,es}/help/<area>.json`, checked by `i18n/helpCoverage.test.ts`.

## Pages that had no tip at all (28), page -> covered
- AllDatasets: title (data source). DeviceApprove: device code field. WorkspaceTransfer: ownership title.
- WorkspacePipelines: title, project filter. Setup: admin email, password rules, workspace name.
- WorkspaceRuns: run/project/status/best model/metric columns. Secrets: title, kind, value.
- AdminIntegrations: LLM, webhooks, storage, SSO cards (stretched link, tip beside it). AdminWorkspace: members, LLM, audit tiles.
- StatusIncidentsAdmin: status, impact, affected parts, new incident. ImageSource: classes. WorkspaceSettings: title.
- QueueAdmin: capabilities, runs backend, Redis, GPU, worker queues, queue, queued, failed, throughput, workers, in flight.
- HpoCharts: no own text (chart-only); tips live on the OptimizationStudy cards (history, trials added).
- Login/Signup/ForgotPassword/ResetPassword/VerifyEmail, AccountSettings, NotebookServers, ExperimentDetail, OrchestrationDetail, RunDetail, StartFlow, ForecastWorkbench: see fork A list below.
- Skipped, no concept or input: NotFound, GoogleCallback.

## Detail A
- AccountSettings: email, display name, current/new/confirm password, password card, theme, language, 4 notification switches (run failed/finished, drift, cost), your data/export, delete-confirm input.
- NotebookServers: start title, size, editor, compute agent, access, idle-stop fields; current-server rows (size, agent, idle); usage title + 3 bars.
- ExperimentDetail: new-run plan, model, data source fields; delete-confirm field; table headers status/plan/dataset.
- OrchestrationDetail: title (DAG), run params heading + each param input, step type select, version note, YAML editor, version source. (StepForm/TriggersPanel belong to fork B.)
- RunDetail: status pill, target; RegisterBestDialog (RunExtras) name + description.
- StartFlow: pick-question heading, use-cases link hint; DataStep: existing data source, column role selects, holiday country select.
- ForecastWorkbench: 5 chart titles (forecast, decomposition, residuals, ACF, PACF) via new PlotlyFigure `titleHelp` prop.
- Signup: name, email, confirm password, terms checkbox. Login: email (+ SSO from parent). ForgotPassword: email. ResetPassword: new + confirm password. VerifyEmail: link hint.
- Skipped: NotFound, GoogleCallback (no concept/inputs); Login/Signup password labels (parent added passwordRules tip), EventLogDrawer search box (plain search).

## Detail B

New tips: 129 (analysis 46, data 25, studio 58) in /tmp/ed/tips_B.py. Existing keys reused: data.joinKind/joinKey/asOfJoin/groupBy/formula/sampleSeed/procedure/dataSource/driversNarrated, runs.hpoSampler/hpoPruner/hpoConstraint/hpoLogScale, terms.cross_validation.

- components/dataprep/StepForms.tsx: every Field (join, as-of, union, filter, select, pivot, unpivot, compute, dedupe, sample) has a tip; added tips to join coerce, compute overwrite, group calc, filter/rename/sort "add" rows. Moved the as-of toggle tip out of its label. Skipped: per-row column/operator/value selects (covered by section tip), remove buttons.
- components/orchestration/StepForm.tsx: all 13 fields, needs/params legends, cache toggle (HelpLabel, tip outside label).
- components/orchestration/TriggersPanel.tsx: kind, cron, interval, source, deployment, repo, branches, enabled toggle, form heading.
- components/StepParamInput.tsx, StepParamsForm.tsx, ParameterField.tsx: already covered by parent per-parameter InfoTooltip; no change.
- components/StepEditor.tsx: four section headings (operation, columns, settings, result). Skipped: column search box.
- components/AlgorithmList.tsx / AlgorithmCard.tsx: model checkbox list and search not tipped (per-model suitability note exists; card has paramMode tip).
- components/AlgorithmTuning.tsx: iterations, folds added (trials/timeout/sampler/pruner/ranges already had tips).
- components/HpoSpaceEditor.tsx: name, type, low/high, choices, when, space legend; log-scale tip moved out of its label.
- components/HpoRunOptions.tsx: already covered.
- components/ForecastSettings.tsx: retail events toggle added; rest already had InfoTooltips.
- components/ExperimentConfigForm.tsx: folds, four preprocessing cards (tip is a sibling of the card button). Others already covered.
- components/ExperimentDesignerModal.tsx: dataset, goal, four result headings.
- components/drivers/DriversPanel.tsx: date, compare, unit, days, segment column, baseline/compare value, denominator, product column, period legend.
- components/drivers/DigestDialog.tsx: name, frequency, weekday, day, hour, zone, language, email toggle; AI toggle tip moved out of its label.
- components/AskDataPanel.tsx: calculate, column, group how, order, limit, chart, filters legend. Skipped: free-text question box (askPlan tip nearby), per-filter row selects.
- pages/Optimization.tsx: all 11 dialog fields; sampler/pruner/constraint tips moved out of labels.
- pages/Analyses.tsx: procedure (moved out of label), name, data source, parameters heading, all 17 parameter kinds via PARAM_HELP map.
- pages/NewExperiment.tsx: experiment name. Skipped: collapsible section headers (clickable), data source cards.
- pages/PipelineStudio.tsx: no form inputs of its own (save-as/duplicate dialogs live in components/PipelineManagement, out of scope).
- components/rai/CounterfactualSearch.tsx: fixed legend, wanted outcome (class/value), max changes.
- components/fairness/CustomGroupsEditor.tsx: legend, set name, group name, rule row.

## Detail C

Pattern: `HelpLabel` (wrapping form) where the label wraps the control; otherwise the label stays and a `HelpTip` sits beside it in a flex row (never inside the `<label>`).

| File | Controls covered |
|---|---|
| deploy/PublicFormCard | form title, description, decision class/limit, yes/no text |
| deploy/ReasonCodesCard | code, input columns, EN/ES reason text |
| deploy/ValidationPanel | severity, finding, due date, decision, rationale |
| deploy/MonitorTab, ApprovalsPanel, BatchPredictPanel, ChallengersPanel, CrmPushTab, DeployExportPanel, HoldoutPanel, SavedBatchCard | name, resubmit note, formats, model/share/label, connection/source/id, export model, holdout file/target, batch name |
| monitoring/MonitoringBody, DriftAlertsPanel, RetrainingPanel | rule form (deployment, name, metric, comparator, threshold, window, destination), scheduled-checks and auto-retrain toggles |
| modelmonitor/RuleEditor, ModelMonitorPanel, CustomMetricEditor | name, metric, comparison, threshold, open/close after, retrain, enabled, reference start/end, custom metric name |
| serving/RolloutCard, StreamsCard, BatchingCard, LoadTestCard, RuntimeCard, SloCard | challenger, step minutes, guards, min requests, start-from, batch, rate, runtime, load test, SLO targets |
| actions/ActionRuleWizard, DestinationForm | rule name, sample, schedule, condition column/op/value, min rows, destination kind/name/url/token/chat |
| predsched/PredScheduleWizard | name, source, frequency, weekday, day, hour, filter operator/value, top N, email, webhook |
| recsys/RecommendersBody | name, source, customer/product/quantity/date columns, method |
| valreport/MonitoringCard, ValidationReportPanel | cadence, source, lookback, data source, target, positive class |
| llm/EndpointDialog, ProviderDialog, LlmPanel | provider, model, max tokens, rate, enabled, name, base URL, API key, prices |
| genai/PromptEditorDialog, PromptDetailView, PromptsPanel, TraceActions, TracesPanel, TraceDetailView, OnlineEvalPanel, TraceSettingsPanel | prompt fields, aliases, diff, filters, judge, test set, online eval, retention, apps, masking |
| llmeval/RunDialog, EndpointQuality, LlmEvalPanel | endpoint, label, system prompt, checks, tolerance, quality settings, test set |
| llmvs/LlmCandidatesPanel | text column, rows, endpoint, shots, send confirmation |
| featstore/CreateFeatureViewDialog, TrainingSetDialog, FeatureLookupsCard, FeatureViewDetail | name, description, dataset, time, lookback, tags, schedule, labels, entity key, lookups |
| integrations/HuggingFaceImportDialog, PushToHubDialog, WandbImportDialog, ExportRunDialog, ObjectBrowserDialog | repo, split, name, license, private, entity, project |
| DataRefreshCard | frequency, weekday, hour, keep, retrain, rerun, drift check, notify |
| backtest/BacktestPanel, automl/ChallengerDialog, AutodocTemplateCard, LeaderboardInsights | dataset, target, positive, deployment/mode/percent, template text, metric |
| uplift/UpliftPanel, whatif/WhatIfPanel | treatment, outcome, model, top, value, cost, redeem, vary, class, wanted outcome/value |
| pages Connections, GitRepositories, Schedules, FeatureStore, Webhooks, ServingRuntimes, LLMSettings | create/browse fields, git fields, schedule kind/source, show archived, webhook URL, runtime name, SLO targets, enabled |

Left (no label to attach to or custom widgets): Switch/Checkbox lists generated from data (sections, check types, per-event checkboxes, retrain mode radios), playground inputs, Deployments.tsx and DeploymentDetail.tsx (no un-tipped labelled inputs found by the scan).

## Detail D
- pages/NewTrainingJob.tsx: name, source kind, repo, ref, archive, subdir, command, environment, cpu, memory, gpu count/type, distribution, nodes, processes, retries, timeout, register name, input rows (source/version/name), limits heading. Env var/hyperparam/connections/agents via section legends (existing).
- pages/MetricDefinitions.tsx: name, synonyms en/es, aggregation, count column, numerator, denominator, formula, time column, unit, currency, description, source. Filter rows covered by the filters legend tip.
- pages/Labeling.tsx: name, source, data type, task, text column, labels, instructions, annotators per item. LabelingProject.tsx: person, role, export column + export heading.
- pages/Clients.tsx: name, contact, email, colour, link label, validity, agency name, show-prepared-by switch. Customers.tsx: column role selects, data source, VAT rate; existing tips moved out of labels.
- pages/Costs.tsx: price fields (cpu/gpu/mem/default cores/mem/currency), period, group by, budget name/scope/scope id/amount/warn %/block/include LLM.
- pages/TrainingEnvironments.tsx + training/EnvironmentPicker + ImportPackageDialog: name, kind, spec, python, GPU, archived toggle, package name, env, gpu, register.
- pages/Knowledge.tsx: upload + library headings (question box covered by existing). WorkspaceSecurity: audit export format/from/to/action. ApiKeysScreen: key workspace. AuditLogViewer: action filter.
- pages/PrepareData.tsx: new dataset name, extra input, auto-recompute (tip moved out of label). Notebooks.tsx / NotebookEditor.tsx: name, template, kernel, dataset. ModelCard: pipeline name, description. RegisteredModelDetail: endpoint slug, access mode, delete confirm. RegisteredModels: name, description.
- Reports.tsx / ReportEditor.tsx: title, project, note. ComputeAgents: name. ExperimentTemplates: name, task, description, setup params (tips moved out of label wrappers). TrialCompare: trial pickers. TrackedRunPage: log-scale (out of label), model name. Approvals: decision comment. TrainingJobs: status filter.
- components: AddDataDialog/AddDataImport (name, connection name, source name, table, synthetic rows, also-pipeline), PipelineManagement (7 fields), WorkspaceOwnership (new owner, invite email, reason, leave, confirm), tracking/ImportRunsDialog (url, experiments, max runs, csv, history, files, models), RunPickerDialog, compareViews, BlockEditor (text, metric, x axis, smoothing, log y), RunJobDialog params, RenameDialog, ModelLibrarySection task, finetune/FinetunePanel (dataset, columns, name, ack), TrialActionDialog (goal, trials, iterations, optimize, estimators, meta-learner), LabelExtractPanel (column, examples, instruction, truth, mask PII, confirm; tips moved out of labels), CopilotBox (task, target), RecipeSwitcher name, ConnectionForm (all fields; fallback data.connection), ShareButton (4 toggles + expiry), BackupRestoreCard confirm word.
- Skipped (read-only/search/per-row): AdminUsers search + row toggles (column headers have tips), DataProfile search, TrackingRuns row checkboxes + column search, KeyValueRows (legend tips), UseCaseTemplates/ProjectDetail/UsagePlan/TrainingJobDetail (no form controls), PreferencePickers (none found).

