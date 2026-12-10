# N8 report - Settings hub

Branch feat/studio-v2-n8. Status: DONE.

## Route shape (for N2)
- `/workspaces/:wsId/settings` = General; `/workspaces/:wsId/settings/:settingsTab`, tab in
  general | members | usage | connections | integrations | automation | templates.
  Unknown tab falls back to General. Sub-areas by hash: connections#connections|secrets,
  integrations#overview|llm|webhooks|git.
- Both routes were already in the registry (`workspace.settings`, `workspace.settingsSection`); I made the
  section crumb resolve to the section label with parent `workspace.settings`.
- N2: `<Route path="/workspaces/:wsId/settings" element={<WorkspaceSettings/>}/>` and `.../settings/:settingsTab` (export `WorkspaceSettings` from pages/WorkspaceSettings.tsx).
- Redirect table: `LEGACY_SETTINGS_REDIRECTS` + `settingsPath(wsId, section, hash)` in `src/nav/settingsSections.ts`
  (/admin, /members, /billing, /connections, /secrets, /llm, /admin/integrations, /webhooks, /git, /schedules, /templates).

## Changes
- New: pages/WorkspaceSettings.tsx (header + sub-nav: vertical list from md, select below; lazy sections),
  nav/settingsSections.ts, components/ui/SectionHeader.tsx (h2 header with description/action), pages/WorkspaceSettings.test.tsx.
- 11 pages: PageHeader/breadcrumb/BackButton replaced by SectionHeader; logic kept. Unused ws query removed from LLMSettings/UsagePlan/WorkspaceMembers.
- AdminWorkspace/AdminIntegrations cards now link to the new settings URLs.
- i18n: `settings.hub.*` en+es; section labels reuse nav:crumbs.*.
- Tests: pageHeaders (removed 4 cases now sections), automation.i18n (Spanish heading level 2), resolve.test (settings crumbs).

## Outside file set
nav/routes.ts, nav/resolve.test.ts, i18n settings.json, 2 test files, new SectionHeader.
Not touched (N2 redirects cover them): AIAdvisorWidget and ProjectMembersSection still link to old /llm and /members.

## Verification
vitest: WorkspaceSettings, automation.i18n, UsagePlan, WorkspaceMembers, pageHeaders, resolve (pass; earlier
admin/settings.i18n/pagination/nav runs passed apart from load timeouts that passed on rerun). typecheck, lint, build pass.
node_modules is a junction to studio-v2's (not committed). No browser pass at 375px/dark was done.
