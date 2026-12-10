# N2 report - Router + redirects (feat/studio-v2-n2)

Status: DONE_WITH_CONCERNS

Changed: apps/web/src/App.tsx, App.routing.test.tsx, src/nav/routes.ts (registry: global.workspacesList `/workspaces`, admin.hub `/admin`), src/pages/ProjectRuns.tsx (PLACEHOLDER returning null; N4a's real file replaces it on merge - add/add conflict, take N4's).

Routes: /workspaces/:ws/projects/:p/runs (lazy ProjectRuns), /workspaces, /workspaces/:ws/settings[/:settingsTab] (in-App SettingsHub maps slugs general, members, usage, connections, integrations, automation, templates to existing pages; N8 replaces it with WorkspaceSettings), /admin -> /admin/users, /account/profile -> /account. Unknown settings slug -> NotFound.

Redirects (Navigate replace, params/search/hash preserved): home -> /workspaces/:ws; runs/:id/results -> /runs/:id?tab=leaderboard; approvals/lineage -> models?tab=approvals|lineage; monitoring/drift -> deployments?tab=health; admin, members, billing, connections, secrets, llm, admin/integrations, webhooks, git, schedules, templates -> settings/<slug>.

Deliberately NOT redirected (spec says "becomes tab"; owning package decides): /runs/:id/compare, /forecast, /model-card, /datasets/:ds/profile, /account/api-keys keep their existing routes/elements. model-card "redirect via best trial" needs data, left to N6.
Until N7/N9/N5 land, ?tab= targets show the default tab of their page (approvals/lineage/health pages are unreachable until their tab owners render them). RunResults/WorkspaceHome/Approvals/Lineage/Monitoring/DriftDashboard are no longer routed from App.

Tests: src/App.routing.test.tsx + src/nav (110 passed). Existing tests moved from RunResults mock to RunDetail mock; stale "welcome to pycaret" assertion fixed to "mlflow". tsc, eslint (touched files), vite build clean.
Env: studio-v2 node_modules is partial; junctioned to sv2-p1's (same lockfile). Junction not committed.
