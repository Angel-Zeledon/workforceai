# Accessibility fix packages (from a11y-audit.md), base 38ee22fa

Groups and file ownership = the i18n phase-B groups in task-36-extraction-guide.md §8 (A workspaces/data, B studio, C runs, D deploy/monitoring, E settings/admin/shared UI incl. src/components/ui/*, Dialog.tsx, index.css, Layout). Only edit files your group owns; list other files in your report.

Controller rulings (apply uniformly):
- Contrast rule for TEXT (not borders/icons-with-labels): light mode min `text-ink-500`; dark mode min `dark:text-ink-400`. So `text-ink-400` used as text -> `text-ink-500 dark:text-ink-400`; `text-ink-500` with no dark variant -> add `dark:text-ink-400`; headings/body `text-ink-900`/`text-ink-800` with no dark variant -> add `dark:text-ink-100`/`dark:text-ink-200`. Do not change the token hex values in tailwind.config (design tokens are fixed).
- Dialogs: group E fixes the shared `Dialog.tsx` (focus trap, initial focus, Escape, focus return, aria-labelledby/-describedby). Groups A/B/D migrate their bespoke modals to the shared `Dialog` (its current props API) instead of hand-rolling focus logic; E's fix lands at merge.
- Charts: every chart gets a text alternative (aria-label summary + an accessible data table or "View as table" toggle where cheap); group C owns PlotlyFigure and fixes its title colour for dark mode.
- Clickable rows/divs: real buttons/links, or role+tabIndex+Enter/Space handlers.
- 375px: tables in overflow-hidden cards get an inner `overflow-x-auto` wrapper.
- New/changed visible or aria text goes through i18n (en + es) in your group's namespace.

Common rules: worktree .worktrees/sv2-x<g> (branch feat/studio-v2-x<g>); never push/merge; `npm ci --no-audit --no-fund` first in apps/web if needed; `npm run typecheck` (not tsc -p .), eslint on changed files, vitest 2-3 files at a time (add tests for keyboard/focus behaviour where meaningful); commits with trailers; write task-x<g>-report.md here.
