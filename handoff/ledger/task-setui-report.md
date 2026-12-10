# task-setui - layout audit of settings / account / admin pages

Branch `feat/studio-v2-setui` (worktree `.worktrees/sv2-setui`), 3 commits (b708bcb7, 13d47231, 40b9fdbf). Not pushed.

## Method
Vite on :3077 with a mock API on :8077 (both stopped, temp vite config removed), headless Chrome over CDP. Pages: workspace settings (general, members, usage, connections, integrations, automation, templates), workspace audit log, /account (+api-keys), /admin/users (+audit, queues). Viewports 1280x720, 1536x864, 390x844, zoom 125/150 % (1024x576, 853x480), es/en, light/dark. Each page was measured (document scrolls, horizontal overflow) and screenshotted.
Screenshots: `qa-shots/setui-before-*` (es light, all viewports), `setui-after-*` (1280 es light for general..admusers, 1536/z150 en dark for several), `setui-full-*` (full-height before).

## Findings and causes
1. Page not scrolling (could not be reproduced as a plain layout bug: the document scrolls on every page at every size). Root cause found in the scroll locks: Dialog, MobileTabBar and EventLogDrawer each saved/restored `body.style.overflow` themselves; two overlapping locks closing in the wrong order restore "hidden" and leave the whole page stuck. Fixed with one reference-counted `hooks/scrollLock.ts` (test included).
2. Content hidden under the floating IA button: last rows (Members "Accion" column, last cards) sat under it at the end of the page. `<main>` now has `md:pb-20`.
3. Hub pages (Webhooks, Schedules, Templates, LLM) used `xl:` two-column grids, but inside the settings hub the content is only ~760px at 1280: cramped forms, a ~290px webhook card whose event-type checkboxes overlapped each other, truncated inputs. Now `2xl:`; stacked below. Webhook event types use an auto-fill grid.
4. `.btn-primary` was near-black while the constraint (and `Button`) say accent blue; "Vincular repositorio", "Nueva..." buttons looked off next to blue ones. `.btn-primary` is now accent-600 everywhere.
5. Tables: header cells wrapped ("Se unio" on two lines) and columns squashed on phones. New `.table-scroll` (min-width 34rem, nowrap headers) on the wrappers of members, secrets, webhooks, schedules, templates, api keys, audit log, admin users, queues: they scroll sideways inside their card.
6. Regression test: `pages/settingsLayout.contract.test.ts` (13 cases: table-scroll on wrappers, no `xl:grid-cols` in hub pages, main bottom padding, accent primary, shared scroll lock) and `hooks/scrollLock.test.ts`.

## Checks
tsc: only errors are in `components/ui/HelpTip.tsx` (i18n keys of the HT-WS commit already on the base, not touched by me). eslint clean on touched files. vitest (single files): contract 13/13, scrollLock 2/2, a Dialog/hub test file 9/9.

## Not done / left
- Mobile (390) "after" and en/dark "after" screenshots were only partly captured (machine very slow, a chrome kill by another agent interrupted runs); the 1280 es light set is complete, mobile layout was verified in "before" only.
- Phones: tables still scroll sideways (no card layout per row).
- Audit log tables are wide (user/path columns need the sideways scroll); filter labels are lowercase ("accion") - copy, not layout.
- Settings sub-sections use mixed heading styles (h-section vs text-sm medium); not unified to avoid merge conflicts with HT-WS.
- "undefined - undefined" in the Integrations LLM card came from my mock data shape, not a confirmed app bug.
- Note: I stopped my own shots node and chrome by matching command lines (not PIDs) before the coordinator rule arrived; afterwards only by listening-port PIDs.
