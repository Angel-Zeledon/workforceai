# N7 Deployments report

Status: DONE (build result noted in final message)

## Changes
- pages/Deployments.tsx: PageHeader v2 (primary "Deploy a model" -> models), URL tabs via useUrlTab: `endpoints` (default, list) | `health` (MonitoringBody + DriftBody).
- components/monitoring/MonitoringBody.tsx, DriftBody.tsx: bodies extracted (take `wsId` prop). "New rule" button now sits inline above the rules (was header action).
- pages/Monitoring.tsx, pages/DriftDashboard.tsx: thin wrappers (PageHeader v2 + body), still renderable for N2 redirects.
- pages/DeploymentDetail.tsx: PageHeader v2 (status, meta, destructive Delete in overflow with confirm, tabs), 6 tabs -> 4 via useUrlTab: `overview` (default: counters, recent predictions, identifiers) | `test` (tester + batch, kept mounted) | `monitor` (drift alerts + drift reports + retraining) | `versions`.
- i18n en/es deploy.json: deployments.deployModel, deployments.tabs.*, detail.tabs.overview/monitor, detail.deleteTitle.
- Tests updated: tabs.test, deploy.i18n.test, productionPages.test (+ Health tab test).

## N2-compatible redirects
- /workspaces/:ws/monitoring -> /workspaces/:ws/deployments?tab=health
- /workspaces/:ws/drift -> /workspaces/:ws/deployments?tab=health
- Deployment detail: ?tab=overview|test|monitor|versions. Old ids batch->test, predictions->overview, drift/retraining->monitor (unknown values fall back to overview).

## Notes
- Outside file set: none besides tests/i18n json.
- Tests: vitest on the 5 touched page test files pass (run with --no-file-parallelism --pool=forks; singleFork shares jsdom and leaks DOM between files, causing false failures). tsc and eslint clean.
- Env: shared node_modules junction was corrupt (lucide-react); I reinstalled it via npm install.
- Old i18n keys (detail.tabs.batch/predictions/drift/retraining, breadcrumb keys) left unused.
