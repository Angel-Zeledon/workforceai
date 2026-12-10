# Polish package P2 — web style minors (report)

Worktree `.worktrees/sv2-p2`, branch `feat/studio-v2-p2`, base 9530a970.

## Items

1. T40b — ApiKeys rows dark variants (`apps/web/src/pages/ApiKeysScreen.tsx`): thead `dark:bg-ink-900`; rows
   `dark:border-ink-800 dark:hover:bg-ink-800/40`; key-name cell and both `h2`s `dark:text-ink-50` (explicit
   `text-ink-900` beats the global `html.dark h2` rule, so they were near-black on dark); created-title
   `dark:text-accent-400`; one-time token `<pre>` `dark:bg-ink-950 dark:border-ink-800 dark:text-ink-50`;
   breadcrumb hover `dark:hover:text-ink-50` and breadcrumb indentation fixed.
2. T40b — LLMSettings indentation (`LLMSettings.tsx`): breadcrumb and the two grid columns re-indented (whitespace
   only). Dark-mode audit of the file found real bugs: the failed-test banner and Clear button used
   `danger-300/700/950`, which the theme does not define (danger has 50/500/600 only), so they rendered with no
   border/dark colours. Now `border-danger-500/40 bg-danger-50 text-danger-600 dark:bg-danger-500/15
   dark:text-danger-500` (same recipe as `pill-danger`) and `dark:text-danger-500` on Clear. Success banner gets
   `dark:border-emerald-700/40`; Enabled checkbox gets `dark:border-ink-700 dark:bg-ink-900`.
3. T40b — Lineage/ACF hex -> tokens: `Lineage.tsx` `KIND_COLOR` hex map replaced by `KIND_CLASS` Tailwind
   fill/stroke classes (accent/sky/purple/pink/warn/success/danger/indigo, fallback ink-500); edges, arrowhead,
   relation labels and node text use `fill-/stroke-ink-*` with `dark:` variants (node id text was `#0f172a`,
   unreadable on dark cards; now `dark:fill-ink-50`). No hex left in the file. ACF: `ForecastWorkbench.tsx` has no
   hex left (tokenised in T40b, confirmed by re-review 1); ACF/PACF figures come from the backend Plotly JSON, so
   nothing to change there.
4. T25 — AccountSettings API-keys Card: the `<Link to=... className=...>` props were split across mis-indented
   lines; now one prop per line with the closing `>` aligned.

Release notes: one `FIXED` line appended at the end of "### Fixed" in "Session 2026-11-11 — Studio v2".
No copy changes, so no i18n catalogue changes.

## Verification

- `npm run typecheck` clean; eslint clean on the 4 touched files.
- vitest: AccountSettings + ApiKeysScreen 11/11; automation.i18n + settings.i18n (cover Lineage, LLMSettings) 18/18.
- `npm run build` passes (6m 12s); built CSS contains the new utilities (fill-sky-500, stroke-purple-500,
  fill-indigo-500, dark:fill-ink-50, dark:stroke-ink-500, dark:bg-danger-500/15, dark:hover:bg-ink-800/40).

## Commit

- e4c8dc44 fix(web): dark-mode and token polish for API keys, LLM settings, lineage

## Concerns / not done

- Undefined danger shades (`danger-300/700/950`) also appear in DatasetExploreModal, EventLogDrawer,
  PipelineStudioRunStatus, SampleDatasetsBrowserModal, WorkerLoadCard, DataProfile (out of P2 scope). Either fix
  them or add those shades to `tailwind.config.js`.
- The `bg-white border border-ink-200 ... text-ink-900` token `<pre>` pattern without dark variants exists on
  ~8 other pages (one-time secret boxes); only ApiKeys was fixed here.
- TrialDetail tuning/compare Plotly charts still hard-code hex/rgb (the compare chart's font/grid ignore dark
  mode); not in the P2 list.
- Visual check was by reading only; no browser screenshot in dark mode.
