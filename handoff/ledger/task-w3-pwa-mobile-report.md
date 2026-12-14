# task-w3-pwa-mobile report

Branch `feat/w3-pwa-mobile`, worktree `.worktrees/w3-pwa-mobile`, base `feat/studio-v2-int22` e96d35a25 (merge of int22: already up to date, no conflicts). Web + infra only: no API change, no migration (reserved id `fda9f44753ee` unused), no new dependency. Nothing pushed.

## Checks
All web (node) checks are **pending: integrated web build** (owner cancelled the web Docker runs): `tsc -b`, eslint, vitest (new: ResponsiveTable, pwaStore, PwaPrompts, sw.js sandbox, manifest; existing Dialog/Layout/ProjectRuns/WorkspaceRuns/nav/i18n suites touched by the changes). Nothing in this package has been type-checked or run yet, so expect small fixes at integration.
`pw-widths.mjs` (5-width Playwright audit) is written, not run (needs a live stack).

## PWA
- Manifest: id, standalone, scope, start_url, theme/background `#0f1e45`, icons 192/512 any + maskable (new `maskable-*.png/svg` from the brand tile), shortcuts Home/Inbox/Monitoring/Approvals via `/go/...` (`inbox` added to `nav/go.ts`). iOS meta + `viewport-fit=cover`.
- `public/sw.js` (no dependency): shell + static only; network-only (not even intercepted) for `/api /ws /llm /mcp /s /f /p /a /healthz /.well-known`, non-GET, Range, Authorization; no `no-store`/`private` responses stored; versioned caches (`SW_VERSION` or build time, stamped by an inline Vite plugin in `vite.config.ts`); old caches deleted on activate; update waits for the Reload tap.
- `src/pwa/`: `register.ts` (prod only, update check every 30 min and on focus), `pwaStore.ts`, `PwaPrompts.tsx` (update prompt, install prompt incl. iOS hint, 30-day snooze, signed-in only), mounted in `App.tsx`. en+es in `common.json` (`pwa.*`).
- `offline.html/.js` en+es. nginx: no-cache for `sw.js` (+ `Service-Worker-Allowed`), manifest, offline files, theme-init.
- Not done: an "Install app" entry outside the prompt (after "Not now" the person waits 30 days or uses the browser menu).

## Responsive
- Existing before this work: bottom tab bar + More sheet (nav-personas), tap-to-open `InfoTooltip`, Deployments phone list.
- New `ResponsiveTable` (table from md, cards below): alert rules, orchestration runs. New `RunCard` for project and workspace run lists below md.
- Dialog full-screen below sm (100dvh, safe areas, 44px close, wrapping footer).
- Coarse-pointer CSS: 44px `.btn/.nav-link/.input`, 16px inputs; top-bar buttons 44px under md; safe-area header/main padding; the one hover-only control (NewExperiment "Move") visible on touch.
- `DesktopHint` on pipeline studio, SQL editor, semantic model, notebook editor.
- Not done (needs the audit run): the other ~130 files with `<table>` still scroll sideways inside their cards on phones; monitoring dashboards, approvals/inbox and dashboards were not individually re-laid-out. Run `pw-widths.mjs` to list overflow and small-target offenders, then convert with `ResponsiveTable`.

## Files
`apps/web/public/{site.webmanifest,sw.js,offline.html,offline.js,brand/maskable-*}`, `apps/web/src/pwa/*`, `components/ui/{ResponsiveTable,DesktopHint}.tsx`, `components/{Dialog,Layout}.tsx`, `pages/{ProjectRuns,WorkspaceRuns,PipelineStudio,Queries,SemanticModels,NotebookEditor,NewExperiment}.tsx`, `index.css`, `index.html`, `vite.config.ts`, `infra/docker/nginx.ui.conf`, `handoff/testrig/pw-widths.mjs`.
