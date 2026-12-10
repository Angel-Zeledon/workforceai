# N13 report (empty states + progressive disclosure)
Branch feat/studio-v2-n13 (worktree sv2-n13). Status: DONE_WITH_CONCERNS.

## Changed
- ui/EmptyState.tsx: new `nextStep` prop ({label, to|onClick}); renders "Next step: <label> ->" under the action.
- ui/AdvancedSection.tsx (new): button toggle (aria-expanded/controls, Enter/Space), try/catch localStorage key `mlflow.advanced.<formId>`, children stay mounted (hidden) so form state is kept.
- AdvancedSection applied: ExperimentConfigForm (CV/seed/GPU + engine extras; preprocessing and split stay visible), DeployFromPipelineDialog (access mode), ConnectionForm (existing-secret picker), LLMSettings (base URL). Hyperparameter "?" tooltips untouched.
- nextStep wired: Data (DataSourcesSection -> build a pipeline), Models (RegisteredModels -> register best model of a run), Deployments (-> Monitor). i18n en/es added (common, data, models, deploy, experiments, settings).
- Tests: new ui/AdvancedSection.test.tsx; studio.a11y.test.tsx seeds the open state.

## Verification
vitest: ui, NewExperiment, experiments.i18n, studio.a11y, deploy.i18n, settings.i18n, data.i18n, groupD.a11y, ConnectionsMaturity pass, except settings.i18n "API keys: empty and with keys" which fails identically on base (pre-existing). typecheck OK. lint: only 2 pre-existing errors in api/types.ts (ProjectRunItem/ProjectRunList redeclared). build OK.

## Follow-ups (files owned by in-flight packages, not edited)
- Workspaces.tsx: uses a different local EmptyState (icon/cta props); Projects empty needs "Start from a use case" next step (N12c).
- PipelineStudioList.tsx (N12b): Pipelines empty -> New pipeline; add nextStep "Train it".
- DataProfile/Datasets/AllDatasets (N12a), UseCaseTemplates (N12c): empty states without nextStep.
- Overview empty state in ProjectDetail already has actions; Runs empty (ProjectRuns) is hand-rolled and already links to Pipelines.
- Deployment Monitor "no traffic / Test endpoint" (deploy/MonitorTab.tsx): no empty state exists there; not added.
- Drift alerts / retrain panels have no nextStep (not in spec table).
- NewExperiment.tsx already has its own collapsible "Advanced configuration" (N12c file), left alone.
