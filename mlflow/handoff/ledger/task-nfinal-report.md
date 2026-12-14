# NFINAL report (feat/studio-v2-nfinal)
Commits: BackButton delete; registry/palette cleanup; unrouted wrappers removed; nextStep empty states; test repairs; merge feat/studio-v2 (icon).
- Registry: 22 redirect-only entries removed; palette lists hub tabs (approvals, lineage, health, settings sections, API keys, audit/queues) and skips duplicate /workspaces.
- Approvals/Lineage wrappers, Monitoring, DriftDashboard pages deleted; tests target panels/bodies.
- nextStep: Workspaces (uses ui/EmptyState), PipelineStudioList, UseCaseTemplates (+en/es). Datasets version-empty box left (no project context).
- Full vitest: first run 8 failed/1063 passed (all stale expectations; fixed: Layout, RouteEffects, sharedUi, Setup branding, runs.i18n breadcrumb names). Re-run of those files passes. typecheck, lint (0 warnings), build pass.
- Browser QA (dev API 8021 restarted-ish, web :3020 from this worktree, Spanish locale): shots in qa-shots/final-*.jpg. Light 1440 + dark 1440 + 375px (iframe, as window resize does not change viewport). Breadcrumb + active nav correct on all pages; no Back buttons; no "pipeline-studio:"; mlflow branding.
- Defects left: run list shows stale run "En Ejecucion" in different casing/pill style than other statuses (minor); Account page has no active nav item (by design).
